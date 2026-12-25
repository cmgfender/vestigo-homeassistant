"""What every Vestigo entity shares."""

from __future__ import annotations

from homeassistant.const import CONF_URL
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .hub import VestigoConfigEntry


class VestigoEntity(Entity):
    """An entity that follows what Vestigo sends."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    # what the server must know to send for the entity to say anything (None: the first version did)
    needs: str | None = None

    def __init__(self, entry: VestigoConfigEntry, key: str) -> None:
        """Belong to the entry's one device."""
        self.hub = entry.runtime_data
        self.data = self.hub.data
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Vestigo",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=entry.data.get(CONF_URL),
            sw_version=self.data.state["version"] if self.data.state else None,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the changes."""
        await super().async_added_to_hass()
        self.async_on_remove(self.data.listen(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        """Nothing is known before Vestigo first sends, or while its server is away."""
        return self.data.state is not None and self.data.reachable


def no_server() -> HomeAssistantError:
    """Return the error for what only a server can do."""
    return HomeAssistantError(translation_domain=DOMAIN, translation_key="no_server")
