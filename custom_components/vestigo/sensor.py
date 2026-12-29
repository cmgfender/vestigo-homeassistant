"""The game being played, and your hours."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_ENERGY, SUBENTRY_CONSOLE
from .data import VestigoData
from .entity import VestigoEntity
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 0

type Value = str | float | int | date | datetime | None


@dataclass(frozen=True, kw_only=True)
class VestigoSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[dict[str, Any], VestigoData], Value]
    attributes: Callable[[dict[str, Any]], dict[str, Any] | None] = lambda state: None
    picture: Callable[[dict[str, Any]], str | None] = lambda state: None
    # only with a server: the private link's first senders don't say it
    server: bool = False


def _hours(
    key: str,
    state_class: SensorStateClass | None,
    value: Callable[[dict[str, Any], VestigoData], Value],
    **more: Any,
) -> VestigoSensorDescription:
    return VestigoSensorDescription(
        key=key,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        suggested_unit_of_measurement=UnitOfTime.HOURS,
        suggested_display_precision=1,
        state_class=state_class,
        value=value,
        **more,
    )


def _of(state: dict[str, Any], part: str, key: str) -> Any:
    return (state[part] or {}).get(key)


def _day(text: str | None) -> date | None:
    return dt_util.parse_date(text) if text else None


def _forecast(state: dict[str, Any], data: VestigoData) -> dict[str, Any]:
    playing = data.playing
    return (playing[0]["forecast"] if playing else None) or {}


SENSORS = (
    _hours("today", SensorStateClass.TOTAL_INCREASING, lambda s, d: d.today_minutes),
    _hours(
        "week",
        SensorStateClass.MEASUREMENT,
        lambda s, d: s["week_minutes"],
        attributes=lambda s: {"usual_minutes": s["usual_week_minutes"]},
    ),
    _hours("total", SensorStateClass.TOTAL, lambda s, d: s["total_minutes"]),
    VestigoSensorDescription(
        key="streak",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda s, d: s["streak_days"],
        attributes=lambda s: {"longest": s["longest_streak"]},
    ),
    VestigoSensorDescription(
        key="last_played",
        value=lambda s, d: _of(s, "last_played", "title"),
        attributes=lambda s: {"day": _of(s, "last_played", "day")},
        picture=lambda s: _of(s, "last_played", "cover"),
    ),
    VestigoSensorDescription(
        key="updated",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda s, d: d.received,
        attributes=lambda s: {"sent_from": s["from"]},
    ),
    _hours(
        "year",
        SensorStateClass.MEASUREMENT,
        lambda s, d: s["year_minutes"],
        server=True,
    ),
    VestigoSensorDescription(
        key="finished_this_year",
        native_unit_of_measurement="games",
        value=lambda s, d: s["finished_this_year"],
        server=True,
    ),
    VestigoSensorDescription(
        key="trophies_week",
        native_unit_of_measurement="trophies",
        value=lambda s, d: s["trophies_week"],
        server=True,
    ),
    VestigoSensorDescription(
        key="up_next",
        value=lambda s, d: _of(s, "up_next", "title"),
        attributes=lambda s: {"reason": _of(s, "up_next", "reason")},
        picture=lambda s: _of(s, "up_next", "cover"),
        server=True,
    ),
    VestigoSensorDescription(
        key="next_release",
        value=lambda s, d: _of(s, "next_release", "title"),
        attributes=lambda s: {
            "date": _of(s, "next_release", "on")
            if _of(s, "next_release", "exact")
            else None,
            "about": _of(s, "next_release", "about"),
        },
        server=True,
    ),
    VestigoSensorDescription(
        key="next_release_date",
        device_class=SensorDeviceClass.DATE,
        value=lambda s, d: (
            _day(_of(s, "next_release", "on"))
            if _of(s, "next_release", "exact")
            else None
        ),
        entity_registry_enabled_default=False,
        server=True,
    ),
    _hours(
        "time_left",
        None,
        lambda s, d: _forecast(s, d).get("remaining_minutes"),
        attributes=lambda s: None,
        server=True,
    ),
    VestigoSensorDescription(
        key="backlog",
        native_unit_of_measurement="games",
        value=lambda s, d: _of(s, "backlog", "games"),
        attributes=lambda s: {"minutes": _of(s, "backlog", "minutes")},
        server=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    hub = entry.runtime_data
    entities: list[SensorEntity] = [GameSensor(entry, "game")]
    entities += [VestigoSensor(entry, d) for d in SENSORS if hub.client or not d.server]
    if any(
        s.subentry_type == SUBENTRY_CONSOLE and s.data.get(CONF_ENERGY)
        for s in entry.subentries.values()
    ):
        entities.append(EnergySensor(entry, "energy"))
    async_add_entities(entities)

    known: set[str] = set()

    @callback
    def platforms() -> None:
        """Add one for each platform that has play, as they come."""
        state = hub.data.state
        new = [p for p in (state["platforms"] if state else []) if p["id"] not in known]
        known.update(p["id"] for p in new)
        if new:
            async_add_entities(PlatformSensor(entry, p["id"], p["label"]) for p in new)

    if hub.client:
        platforms()
        entry.async_on_unload(hub.data.listen(platforms))


class VestigoSensor(VestigoEntity, SensorEntity):
    """One figure."""

    entity_description: VestigoSensorDescription

    def __init__(
        self, entry: VestigoConfigEntry, description: VestigoSensorDescription
    ) -> None:
        """Take its description."""
        super().__init__(entry, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Value:
        """The figure, or nothing before the first news."""
        state = self.data.state
        return self.entity_description.value(state, self.data) if state else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """What goes with it."""
        state = self.data.state
        return self.entity_description.attributes(state) if state else None

    @property
    def entity_picture(self) -> str | None:
        """A game's cover."""
        state = self.data.state
        return self.entity_description.picture(state) if state else None


class GameSensor(VestigoEntity, SensorEntity):
    """The game being played now, with its cover."""

    @property
    def native_value(self) -> str:
        """Its title."""
        playing = self.data.playing
        return playing[0]["title"] if playing else "Nothing"

    @property
    def entity_picture(self) -> str | None:
        """Its cover."""
        playing = self.data.playing
        return playing[0]["cover"] if playing else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Where and since when, and everything being played when it is more than one."""
        playing = self.data.playing
        first = playing[0] if playing else {}
        accounts = self.data.state["accounts"] if self.data.state else []
        names = {a["id"]: a["name"] for a in accounts}
        timer_id = self.data.timer["id"] if self.data.timer else None
        return {
            "players": [
                {
                    "account_id": game["account_id"],
                    "player": names.get(game["account_id"]),
                    "game_id": game["game_id"],
                    "timer_id": timer_id if game["timer"] else None,
                    "title": game["title"],
                    "platform": game["platform"],
                    "since": game["since"],
                    "session_key": game["session_key"],
                }
                for game in playing
            ],
            "timer_id": timer_id,
            "platform": first.get("platform"),
            "since": first.get("since"),
            "games": [game["title"] for game in playing],
            "forecast": (first.get("forecast") or {}).get("text"),
        }


class PlatformSensor(VestigoEntity, SensorEntity):
    """All the hours on one platform."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_suggested_unit_of_measurement = UnitOfTime.HOURS
    _attr_suggested_display_precision = 1
    _attr_entity_registry_enabled_default = False

    def __init__(self, entry: VestigoConfigEntry, platform: str, label: str) -> None:
        """Take its platform."""
        super().__init__(entry, "platform")
        self._platform = platform
        self._attr_unique_id = f"{entry.entry_id}_platform_{platform}"
        self._attr_translation_placeholders = {"platform": label}

    @property
    def _row(self) -> dict[str, Any] | None:
        state = self.data.state
        rows = state["platforms"] if state else []
        return next((p for p in rows if p["id"] == self._platform), None)

    @property
    def native_value(self) -> float | None:
        """The hours."""
        return self._row["total_minutes"] if self._row else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The last seven days."""
        return {"week_minutes": self._row["week_minutes"] if self._row else None}


class EnergySensor(VestigoEntity, SensorEntity):
    """What the consoles used while a game was on."""

    _attr_device_class = SensorDeviceClass.ENERGY
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
    _attr_suggested_display_precision = 2

    @property
    def native_value(self) -> float:
        """Kilowatt-hours in all."""
        return round(float(self.data.energy["total"]), 4)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The games that used the most."""
        games = sorted(
            self.data.energy["games"].values(), key=lambda g: g["kwh"], reverse=True
        )
        return {
            "games": [
                {"title": g["title"], "kwh": round(g["kwh"], 3)} for g in games[:10]
            ]
        }
