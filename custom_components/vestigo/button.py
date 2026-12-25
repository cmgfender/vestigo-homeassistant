"""Sync now."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import VestigoEntity
from .errors import shown
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the button."""
    if entry.runtime_data.client:
        async_add_entities([SyncButton(entry, "sync")])


class SyncButton(VestigoEntity, ButtonEntity):
    """Reads every account now."""

    async def async_press(self) -> None:
        """Ask for it."""
        with shown():
            await self.hub.async_call("POST", "sync")
