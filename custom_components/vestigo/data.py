"""What Vestigo last sent, and how long each part of it holds."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DEFAULT_PLAYING_SECONDS, DOMAIN, MAX_PLAYING_SECONDS


def _text(value: Any) -> str:
    """Text, cut to what a Home Assistant state can hold."""
    return vol.Schema(str)(value)[:255]


def _cover(value: Any) -> str | None:
    """Return a picture's address, only over https."""
    return value if isinstance(value, str) and value.startswith("https://") else None


_MINUTES = vol.All(vol.Coerce(float), vol.Range(min=0, max=100_000_000))

PAYLOAD = vol.Schema(
    {
        vol.Required("v"): vol.All(int, vol.Range(min=1)),
        vol.Optional("from", default="server"): _text,
        vol.Optional("playing", default=list): vol.All(
            [
                vol.Schema(
                    {
                        vol.Required("title"): _text,
                        vol.Optional("platform", default=None): vol.Any(None, _text),
                        vol.Optional("since", default=None): vol.Any(None, _text),
                        vol.Optional("cover", default=None): _cover,
                    },
                    extra=vol.REMOVE_EXTRA,
                )
            ],
            vol.Length(max=20),
        ),
        vol.Optional("playing_seconds", default=DEFAULT_PLAYING_SECONDS): vol.All(
            vol.Coerce(int), vol.Range(min=60, max=MAX_PLAYING_SECONDS)
        ),
        vol.Required("today_minutes"): _MINUTES,
        vol.Required("week_minutes"): _MINUTES,
        vol.Optional("usual_week_minutes", default=None): vol.Any(None, _MINUTES),
        vol.Required("total_minutes"): _MINUTES,
        vol.Optional("streak_days", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("last_played", default=None): vol.Any(
            None,
            vol.Schema(
                {
                    vol.Required("title"): _text,
                    vol.Optional("day", default=None): vol.Any(None, _text),
                },
                extra=vol.REMOVE_EXTRA,
            ),
        ),
    },
    # A newer Vestigo may send more than this version knows.
    extra=vol.REMOVE_EXTRA,
)


class VestigoData:
    """Keeps the last state Vestigo sent and tells the sensors when it changes."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Start with nothing received."""
        self.hass = hass
        self.state: dict[str, Any] | None = None
        self.received: datetime | None = None
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}")
        self._listeners: set[CALLBACK_TYPE] = set()
        self._over: CALLBACK_TYPE | None = None
        self._midnight: CALLBACK_TYPE | None = None

    async def async_start(self) -> None:
        """Take up what was known before a restart."""
        saved = await self._store.async_load()
        if saved and (received := dt_util.parse_datetime(saved.get("received", ""))):
            try:
                self.state = PAYLOAD(saved["state"])
                self.received = received
            except (KeyError, vol.Invalid):
                self.state = None
        self._watch_playing()
        # Today's hours start again at midnight, with or without news.
        self._midnight = async_track_time_change(
            self.hass, self._changed, hour=0, minute=0, second=0
        )

    @callback
    def stop(self) -> None:
        """Stop the timers."""
        for name in ("_over", "_midnight"):
            if cancel := getattr(self, name):
                cancel()
                setattr(self, name, None)

    async def async_forget(self) -> None:
        """Remove what is kept on disk."""
        await self._store.async_remove()

    @callback
    def receive(self, payload: Any) -> None:
        """Take in a new state. Raises vol.Invalid when it is not one."""
        self.state = PAYLOAD(payload)
        self.received = dt_util.utcnow()
        self._store.async_delay_save(self._saved, 5)
        self._watch_playing()
        self._changed()

    @callback
    def _saved(self) -> dict[str, Any]:
        return {"state": self.state, "received": self.received.isoformat()}

    @callback
    def _watch_playing(self) -> None:
        """A game counts as over when nothing more is heard of it."""
        if self._over:
            self._over()
            self._over = None
        if self.playing:
            self._over = async_track_point_in_utc_time(
                self.hass, self._playing_over, self._believed_until()
            )

    @callback
    def _playing_over(self, _now: datetime) -> None:
        self._over = None
        self._changed()

    def _believed_until(self) -> datetime:
        return self.received + timedelta(seconds=self.state["playing_seconds"])

    @property
    def playing(self) -> list[dict[str, Any]]:
        """The games being played now."""
        if self.state is None or dt_util.utcnow() >= self._believed_until():
            return []
        return self.state["playing"]

    @property
    def today_minutes(self) -> float | None:
        """Minutes played today: none yet when the last news is from another day."""
        if self.state is None:
            return None
        if dt_util.as_local(self.received).date() != dt_util.now().date():
            return 0
        return self.state["today_minutes"]

    @callback
    def listen(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener after each change, until the returned function is called."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def _changed(self, _now: datetime | None = None) -> None:
        for listener in list(self._listeners):
            listener()
