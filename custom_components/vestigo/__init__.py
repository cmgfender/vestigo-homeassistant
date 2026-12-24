"""Vestigo: what you are playing and your hours, from your Vestigo server or iPhone."""

from __future__ import annotations

import contextlib
from typing import Any

from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.typing import ConfigType

from .api import VestigoClient, VestigoError
from .consoles import Consoles
from .const import DOMAIN, SIGNAL_HAPPENED
from .data import VestigoData
from .hub import VestigoConfigEntry, VestigoHub
from .issues import Issues, async_forget_issues
from .media_source import CaptureView
from .services import async_setup_services
from .statistics import DailyHours, async_forget_hours, async_name_hours
from .voice import async_setup_sentences

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CALENDAR,
    Platform.EVENT,
    Platform.MEDIA_PLAYER,
    Platform.SENSOR,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up what is there with or without an entry."""
    async_setup_services(hass)
    async_setup_sentences(hass)
    hass.http.register_view(CaptureView())
    return True


async def async_setup_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> bool:
    """Set up the entities, then listen."""
    hub = VestigoHub(hass, entry)
    await hub.async_start()
    entry.runtime_data = hub

    @callback
    def happened(what: str, kind: str, about: dict[str, Any]) -> None:
        async_dispatcher_send(hass, SIGNAL_HAPPENED, what, kind, about)

    # the entities hear of it first, then the triggers
    consoles = Consoles(hub)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(hub.data.listen_news(happened))
    await hub.async_listen()
    entry.async_on_unload(hub.stop)
    entry.async_on_unload(consoles.start())
    entry.async_on_unload(Issues(hub).start())
    if hub.client:
        async_name_hours(hass, entry)
        entry.async_on_unload(DailyHours(hub).start())
    entry.async_on_unload(entry.add_update_listener(_reload))
    return True


async def _reload(hass: HomeAssistant, entry: VestigoConfigEntry) -> None:
    """Start again with the new settings or consoles."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> bool:
    """Stop."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.data.async_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> None:
    """Remove what was kept, and tell the server that it can forget us."""
    await VestigoData(hass, entry.entry_id).async_forget()
    async_forget_issues(hass, entry.entry_id)
    async_forget_hours(hass, entry)
    if token := entry.data.get(CONF_TOKEN):
        verify = entry.data.get(CONF_VERIFY_SSL, True)
        client = VestigoClient(
            async_get_clientsession(hass, verify_ssl=verify),
            entry.data[CONF_URL],
            token,
            verify_ssl=verify,
        )
        # (when it is off or gone, its Settings list the key, with a button to end it)
        with contextlib.suppress(VestigoError):
            await client.unlink()
