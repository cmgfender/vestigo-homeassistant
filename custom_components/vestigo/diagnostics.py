"""What to send along with a bug report, without secrets or the names of your games."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant

from .const import VERSION
from .hub import VestigoConfigEntry

SECRET = {CONF_TOKEN, CONF_URL, CONF_WEBHOOK_ID}
PRIVATE = {
    "about", "cover", "description", "game_id", "games", "icon", "id", "last_played",
    "name", "next_release", "text", "title", "up_next", "url",
}  # fmt: skip


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: VestigoConfigEntry
) -> dict[str, Any]:
    """Return them."""
    hub = entry.runtime_data
    data = hub.data
    return {
        "version": VERSION,
        "entry": async_redact_data(dict(entry.data), SECRET),
        "options": dict(entry.options),
        "consoles": [dict(s.data) for s in entry.subentries.values()],
        "server": hub.client is not None,
        "reachable": data.reachable,
        "pushed": hub.pushed.isoformat() if hub.pushed else None,
        "linked": hub.linked is not None,
        "received": data.received.isoformat() if data.received else None,
        "state": async_redact_data(data.state or {}, PRIVATE),
        "energy_total": data.energy["total"],
    }
