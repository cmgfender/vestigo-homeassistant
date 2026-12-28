"""The game being played as a media player: its cover on any card, and the timer behind its buttons."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import VestigoError
from .entity import VestigoEntity
from .errors import shown
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the player."""
    async_add_entities([VestigoPlayer(entry, "player")])


class VestigoPlayer(VestigoEntity, MediaPlayerEntity):
    """What is on now."""

    _attr_media_image_remotely_accessible = True
    _attr_device_class = MediaPlayerDeviceClass.RECEIVER

    @property
    def _timer(self) -> dict[str, Any] | None:
        """The timer, when it is what the player shows."""
        playing = self.data.playing
        timer = self.data.timer
        if timer is None or (playing and not playing[0]["timer"]):
            return None
        return timer

    @property
    def _now(self) -> dict[str, Any] | None:
        playing = self.data.playing
        return playing[0] if playing else self._timer

    @property
    def state(self) -> MediaPlayerState:
        """Playing, paused (the timer), or nothing on."""
        if self.data.playing:
            return MediaPlayerState.PLAYING
        return MediaPlayerState.PAUSED if self._timer else MediaPlayerState.IDLE

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        """The timer's buttons, where Vestigo lets us press them."""
        if not self.data.changes:
            return MediaPlayerEntityFeature(0)
        features = MediaPlayerEntityFeature.PLAY_MEDIA
        if self._timer:
            features |= (
                MediaPlayerEntityFeature.PLAY
                | MediaPlayerEntityFeature.PAUSE
                | MediaPlayerEntityFeature.STOP
            )
        return features

    @property
    def media_content_type(self) -> MediaType | None:
        """A game."""
        return MediaType.GAME if self._now else None

    @property
    def media_title(self) -> str | None:
        """Its title."""
        return self._now["title"] if self._now else None

    @property
    def media_image_url(self) -> str | None:
        """Its cover."""
        return self._now["cover"] if self._now else None

    @property
    def app_name(self) -> str | None:
        """Where it is played."""
        return self._now.get("platform") if self._now else None

    @property
    def media_position(self) -> int | None:
        """How long it has been on, at media_position_updated_at."""
        now = self._now
        if not now:
            return None
        if self._timer and self._timer["paused"]:
            return int((self._timer["minutes"] or 0) * 60)
        since = self._timer["since"] if self._timer else now["since"]
        began = dt_util.parse_datetime(since) if since else None
        if not began or not self.data.received:
            return None
        return max(0, int((self.data.received - began).total_seconds()))

    @property
    def media_position_updated_at(self) -> datetime | None:
        """When that was."""
        return self.data.received if self._now else None

    async def _control_timer(self, action: str) -> None:
        """Do not let a stale player button change a timer behind another game."""
        with shown():
            if not self._timer:
                raise VestigoError("The player is no longer showing that timer.")
            await self.hub.async_call("POST", f"timer/{action}")

    async def async_media_play(self) -> None:
        """Carry on with the timer."""
        await self._control_timer("resume")

    async def async_media_pause(self) -> None:
        """Pause the timer."""
        await self._control_timer("pause")

    async def async_media_stop(self) -> None:
        """Stop the timer and save the session."""
        await self._control_timer("stop")

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Start the timer on a game, by its name or number."""
        game = {"game_id": int(media_id)} if media_id.isdigit() else {"game": media_id}
        with shown():
            await self.hub.async_call("POST", "timer/start", game)
