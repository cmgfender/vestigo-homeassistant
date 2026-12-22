"""Setting up Vestigo: Home Assistant makes a private link, and you paste it into Vestigo."""

from __future__ import annotations

from typing import Any

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN


def links(hass: HomeAssistant, webhook_id: str) -> str:
    """The link at home and, when Home Assistant can be reached from outside, the one there."""
    path = webhook.async_generate_path(webhook_id)
    found: list[str] = []
    for options in ({"allow_external": False}, {"allow_internal": False}):
        try:
            url = f"{get_url(hass, allow_cloud=True, **options)}{path}"
        except NoURLAvailableError:
            continue
        if url not in found:
            found.append(url)
    if not found:
        found.append(f"http://homeassistant.local:8123{path}")
    names = ("At home", "From anywhere")
    if len(found) == 1:
        return f"`{found[0]}`"
    return "\n\n".join(
        f"{name}:\n`{url}`" for name, url in zip(names, found, strict=True)
    )


class VestigoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Make the link."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm, then show the link."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        webhook_id = webhook.async_generate_id()
        return self.async_create_entry(
            title="Vestigo",
            data={CONF_WEBHOOK_ID: webhook_id},
            description_placeholders={"links": links(self.hass, webhook_id)},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the link again."""
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            return self.async_abort(reason="link_shown")
        return self.async_show_form(
            step_id="reconfigure",
            description_placeholders={
                "links": links(self.hass, entry.data[CONF_WEBHOOK_ID])
            },
        )
