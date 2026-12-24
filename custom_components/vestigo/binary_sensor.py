"""Whether a game is being played, and whether something needs you."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VestigoEntity
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    entities: list[VestigoEntity] = [PlayingBinarySensor(entry, "playing")]
    if entry.runtime_data.client:
        entities += [
            StreakBinarySensor(entry, "streak_kept"),
            AccountsBinarySensor(entry, "accounts"),
        ]
    async_add_entities(entities)


class PlayingBinarySensor(VestigoEntity, BinarySensorEntity):
    """On while a game is being played."""

    @property
    def is_on(self) -> bool:
        """Is anything being played?"""
        return bool(self.data.playing)


class StreakBinarySensor(VestigoEntity, BinarySensorEntity):
    """On once today counts for the streak."""

    @property
    def is_on(self) -> bool | None:
        """Has today been played?"""
        minutes = self.data.today_minutes
        return None if minutes is None else minutes >= 1


class AccountsBinarySensor(VestigoEntity, BinarySensorEntity):
    """On when an account no longer syncs."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool:
        """Does any of them fail?"""
        return any(not a["ok"] for a in self._accounts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return which."""
        return {
            "accounts": [
                {
                    "platform": a["platform"],
                    "name": a["name"],
                    "ok": a["ok"],
                    "last_sync": a["last_sync"],
                }
                for a in self._accounts
            ]
        }

    @property
    def _accounts(self) -> list[dict[str, Any]]:
        return self.data.state["accounts"] if self.data.state else []
