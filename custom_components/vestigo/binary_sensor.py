"""Whether a game is being played."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import VestigoConfigEntry
from .entity import VestigoEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Add the sensor."""
    async_add_entities([PlayingBinarySensor(entry, "playing")])


class PlayingBinarySensor(VestigoEntity, BinarySensorEntity):
    """On while a game is being played."""

    @property
    def is_on(self) -> bool:
        """Is anything being played?"""
        return bool(self.data.playing)
