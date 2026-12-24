"""Consoles and plugs in Home Assistant that tell Vestigo when something is on.

Vestigo decides what it means: with an account that counts the console's play it looks at once what
is on, and without one it asks which game it was. Nothing here ever adds hours by itself.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import DOMAIN as SENSOR
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_HOME,
    STATE_OFF,
    STATE_ON,
    STATE_STANDBY,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.util.unit_conversion import EnergyConverter

from .api import VestigoError
from .const import (
    CONF_CONSOLE,
    CONF_ENERGY,
    CONF_ENTITY,
    CONF_WATTS,
    DEFAULT_WATTS,
    LOGGER,
    SUBENTRY_CONSOLE,
)
from .hub import VestigoHub

# A console that restarts, a plug whose power dips: off counts once it stays off.
OFF_FOR = 90
GAMES_MOST = 300

FAMILIES = {
    "psn": {"ps3", "ps4", "ps5", "vita"},
    "xbox": {"xbox", "x360", "xone", "xsx"},
    "nintendo": {"switch", "switch2"},
    "steam": {"pc", "steam", "mac"},
}


def same_console(platform: str | None, console: str) -> bool:
    """Whether play a platform reports can be this console's."""
    return platform is not None and (
        platform == console or console in FAMILIES.get(platform, ())
    )


def is_on(state: State | None, watts: float) -> bool | None:
    """Whether a device is on: None while that isn't known."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    if state.domain == SENSOR:
        try:
            return float(state.state) >= watts
        except ValueError:
            return None
    if state.domain == "media_player":
        return state.state not in (STATE_OFF, STATE_STANDBY)
    return state.state in (STATE_ON, STATE_HOME)


class Console:
    """One device being watched."""

    def __init__(self, hub: VestigoHub, key: str, name: str, data: Mapping[str, Any]):
        """Take its settings."""
        self.hub = hub
        self.key = key
        self.name = name
        self.console: str = data[CONF_CONSOLE]
        self.entity: str = data[CONF_ENTITY]
        self.watts = float(data.get(CONF_WATTS) or DEFAULT_WATTS)
        self.energy: str | None = data.get(CONF_ENERGY)
        self.on: bool | None = None
        self._title: Any = None
        self._waiting: CALLBACK_TYPE | None = None

    @property
    def hass(self) -> HomeAssistant:
        """Home Assistant."""
        return self.hub.hass

    @callback
    def look(self, state: State | None) -> None:
        """Take in the device's state."""
        on = is_on(state, self.watts)
        if on is None:
            return
        if on:
            if self._waiting:
                self._waiting()
                self._waiting = None
            title = state.attributes.get("media_title") if state else None
            # another game on the same console is a reason to look as well
            if not self.on or (title and title != self._title):
                self._say(STATE_ON)
            self.on, self._title = True, title
        elif self.on is None:
            # off as Home Assistant starts: it may have gone off while that was away
            self.on = False
            self._say(STATE_OFF)
        elif self.on and not self._waiting:
            off_at = state.last_changed if state else None

            @callback
            def stayed_off(_now: datetime) -> None:
                self._waiting = None
                self.on, self._title = False, None
                self._say(STATE_OFF, off_at)

            self._waiting = async_call_later(self.hass, OFF_FOR, stayed_off)

    @callback
    def stop(self) -> None:
        """Stop waiting."""
        if self._waiting:
            self._waiting()
            self._waiting = None

    @callback
    def _say(self, state: str, at: datetime | None = None) -> None:
        self.hub.entry.async_create_background_task(
            self.hass, self._tell(state, at), f"vestigo {self.name}"
        )

    async def _tell(self, state: str, at: datetime | None) -> None:
        assert self.hub.client
        what = {
            "device": self.key,
            "name": self.name,
            "console": self.console,
            "state": state,
        }
        if at:
            what["at"] = at.isoformat()
        try:
            answer = await self.hub.client.device(**what)
        except VestigoError as err:
            LOGGER.warning(
                "Vestigo was not told that %s is %s: %s", self.name, state, err
            )
            return
        if answer.get("play"):
            await self.hub.async_refresh()

    def meter(self) -> float | None:
        """Kilowatt-hours on its meter."""
        state = self.hass.states.get(self.energy) if self.energy else None
        if state is None:
            return None
        try:
            value = float(state.state)
            unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            return EnergyConverter.convert(value, unit, UnitOfEnergy.KILO_WATT_HOUR)
        except Exception:  # noqa: BLE001  (no number, or no unit of energy)
            return None


class Consoles:
    """All the devices of one Vestigo, and what they use while a game is on."""

    def __init__(self, hub: VestigoHub) -> None:
        """Find them in the settings."""
        self.hub = hub
        self.all = (
            [
                Console(hub, sub.subentry_id, sub.title, sub.data)
                for sub in hub.entry.subentries.values()
                if sub.subentry_type == SUBENTRY_CONSOLE
            ]
            if hub.client
            else []
        )
        if any(c.energy for c in self.all):
            hub.data.meter = self

    @callback
    def start(self) -> CALLBACK_TYPE:
        """Watch them, until the returned function is called."""
        stops: list[CALLBACK_TYPE] = []

        @callback
        def started(hass: HomeAssistant) -> None:
            for console in self.all:

                @callback
                def changed(
                    event: Event[EventStateChangedData], console: Console = console
                ) -> None:
                    console.look(event.data["new_state"])

                stops.append(
                    async_track_state_change_event(hass, console.entity, changed)
                )
                console.look(hass.states.get(console.entity))

        if self.all:
            # (every device says "unavailable" while Home Assistant starts)
            stops.append(async_at_started(self.hub.hass, started))

        @callback
        def stop() -> None:
            for off in stops:
                off()
            for console in self.all:
                console.stop()

        return stop

    # ---------- energy ----------

    def _metered(self, session: dict[str, Any]) -> Console | None:
        mine = [
            c
            for c in self.all
            if c.energy and same_console(session.get("platform_id"), c.console)
        ]
        # two of a kind: the one that is on
        return next((c for c in mine if c.on), mine[0] if mine else None)

    @callback
    def session_started(self, key: str, session: dict[str, Any]) -> None:
        """Note where the meter stands."""
        if console := self._metered(session):
            session["meter"] = {"console": console.key, "at": console.meter()}

    @callback
    def session_ended(self, key: str, session: dict[str, Any]) -> dict[str, Any]:
        """Return what was used since. A meter that was reset or away says nothing."""
        began = session.pop("meter", None)
        console = began and next(
            (c for c in self.all if c.key == began["console"]), None
        )
        now = console.meter() if console else None
        if now is None or began["at"] is None or now < began["at"]:
            return {}
        used = now - began["at"]
        energy = self.hub.data.energy
        energy["total"] += used
        game = energy["games"].setdefault(key, {"title": session["title"], "kwh": 0.0})
        game["title"] = session["title"]
        game["kwh"] += used
        if len(energy["games"]) > GAMES_MOST:
            least = min(energy["games"], key=lambda k: energy["games"][k]["kwh"])
            del energy["games"][least]
        return {"energy_kwh": round(used, 3)}
