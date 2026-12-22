"""What every Vestigo entity shares."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import VestigoConfigEntry
from .const import DOMAIN


class VestigoEntity(Entity):
    """An entity that follows what Vestigo sends."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, entry: VestigoConfigEntry, key: str) -> None:
        """Belong to the entry's one device."""
        self.data = entry.runtime_data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Vestigo",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the changes."""
        self.async_on_remove(self.data.listen(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Nothing is known before Vestigo first sends."""
        return self.data.state is not None
