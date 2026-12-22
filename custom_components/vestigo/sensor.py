"""The game being played, and your hours."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VestigoConfigEntry
from .data import VestigoData
from .entity import VestigoEntity


@dataclass(frozen=True, kw_only=True)
class VestigoSensorDescription(SensorEntityDescription):
    """A sensor and where its value comes from."""

    value: Callable[[VestigoData], str | float | int | datetime | None]
    attributes: Callable[[VestigoData], dict[str, Any] | None] = lambda data: None


def _hours(
    key: str, state_class: SensorStateClass, value, **more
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


SENSORS = (
    _hours("today", SensorStateClass.TOTAL_INCREASING, lambda d: d.today_minutes),
    _hours(
        "week",
        SensorStateClass.MEASUREMENT,
        lambda d: d.state["week_minutes"],
        attributes=lambda d: {"usual_minutes": d.state["usual_week_minutes"]},
    ),
    _hours("total", SensorStateClass.TOTAL, lambda d: d.state["total_minutes"]),
    VestigoSensorDescription(
        key="streak",
        native_unit_of_measurement=UnitOfTime.DAYS,
        state_class=SensorStateClass.MEASUREMENT,
        value=lambda d: d.state["streak_days"],
    ),
    VestigoSensorDescription(
        key="last_played",
        value=lambda d: (d.state["last_played"] or {}).get("title"),
        attributes=lambda d: {"day": (d.state["last_played"] or {}).get("day")},
    ),
    VestigoSensorDescription(
        key="updated",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: d.received,
        attributes=lambda d: {"sent_from": d.state["from"]},
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(
        [GameSensor(entry, "game"), *(VestigoSensor(entry, d) for d in SENSORS)]
    )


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
    def native_value(self) -> str | float | int | datetime | None:
        """The figure, or nothing before the first news."""
        return self.entity_description.value(self.data) if self.available else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """What goes with it."""
        return self.entity_description.attributes(self.data) if self.available else None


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
        return {
            "platform": first.get("platform"),
            "since": first.get("since"),
            "games": [game["title"] for game in playing],
        }
