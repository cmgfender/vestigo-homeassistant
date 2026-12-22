"""Vestigo: what you are playing and your hours, sent by your Vestigo server or iPhone."""

from __future__ import annotations

from http import HTTPStatus

import voluptuous as vol
from aiohttp.web import Request, Response, json_response
from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_WEBHOOK_ID, Platform
from homeassistant.core import HomeAssistant

from .const import DOMAIN, VERSION
from .data import VestigoData

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
MAX_BYTES = 64 * 1024

type VestigoConfigEntry = ConfigEntry[VestigoData]


async def async_setup_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> bool:
    """Set up the sensors, then listen."""
    data = VestigoData(hass, entry.entry_id)
    await data.async_start()
    entry.runtime_data = data
    entry.async_on_unload(data.stop)

    async def receive(
        hass: HomeAssistant, webhook_id: str, request: Request
    ) -> Response:
        """Take in what Vestigo sent. The answer tells it that it reached us."""
        hello = {"vestigo": True, "version": VERSION}
        if (request.content_length or 0) > MAX_BYTES:
            return json_response(
                {**hello, "error": "too long"},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        try:
            payload = await request.json()
            if not (isinstance(payload, dict) and payload.get("test") is True):
                data.receive(payload)
        except (ValueError, vol.Invalid):
            return json_response(
                {**hello, "error": "not understood"}, status=HTTPStatus.BAD_REQUEST
            )
        return json_response(hello)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    # The iPhone sends from wherever it is, so the link also works from outside.
    webhook.async_register(
        hass,
        DOMAIN,
        "Vestigo",
        entry.data[CONF_WEBHOOK_ID],
        receive,
        local_only=False,
        allowed_methods=["POST"],
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> bool:
    """Stop listening."""
    webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID])
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: VestigoConfigEntry) -> None:
    """Remove what was kept."""
    await VestigoData(hass, entry.entry_id).async_forget()
