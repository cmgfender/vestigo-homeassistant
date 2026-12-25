"""Setting up Vestigo: a code for a server, a private link for an iPhone."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import contextlib
import time
from typing import Any

from homeassistant.components import webhook
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, CONF_WEBHOOK_ID
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import AbortFlow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo

from .api import (
    VestigoClient,
    VestigoConnectionError,
    VestigoError,
    VestigoTooOldError,
    server_url,
)
from .compat import vol
from .const import (
    CONF_CALENDAR_SESSIONS,
    CONF_CONSOLE,
    CONF_ENERGY,
    CONF_ENTITY,
    CONF_STATISTICS,
    CONF_WATTS,
    DEFAULT_WATTS,
    DOMAIN,
    SUBENTRY_CONSOLE,
)

ASK_EVERY = 2  # seconds between two looks at whether the code was typed in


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
    """Connect to a server, or make a link."""

    VERSION = 1
    MINOR_VERSION = 2

    def __init__(self) -> None:
        """Start with nothing known."""
        self._url = ""
        self._verify = True
        self._pair: dict[str, Any] = {}
        self._task: asyncio.Task[str | None] | None = None
        self._token: str | None = None
        self._offered = False

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Consoles, where there is a server to tell."""
        if CONF_TOKEN not in config_entry.data:
            return {}
        return {SUBENTRY_CONSOLE: ConsoleFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """What a server's entry lets you choose."""
        return VestigoOptionsFlow()

    @classmethod
    @callback
    def async_supports_options_flow(cls, config_entry: ConfigEntry) -> bool:
        """Only where there is a server."""
        return CONF_TOKEN in config_entry.data

    def _client(self, token: str | None = None) -> VestigoClient:
        return VestigoClient(
            async_get_clientsession(self.hass, verify_ssl=self._verify),
            self._url,
            token,
            verify_ssl=self._verify,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask who sends."""
        return self.async_show_menu(step_id="user", menu_options=["server", "link"])

    # ---------- a server ----------

    async def async_step_zeroconf(
        self, discovery_info: ZeroconfServiceInfo
    ) -> ConfigFlowResult:
        """Handle a server found on the network."""
        host = discovery_info.host
        host = f"[{host}]" if ":" in host else host
        self._url = f"http://{host}:{discovery_info.port}"
        for entry in self._async_current_entries(include_ignore=False):
            if entry.data.get(CONF_URL) == self._url:
                return self.async_abort(reason="already_configured")
        # (its library's id is told only to who has a key: until then the name it goes by)
        await self.async_set_unique_id(discovery_info.name)
        self._abort_if_unique_id_configured()
        try:
            await self._client().check()
        except VestigoTooOldError:
            return self.async_abort(reason="too_old")
        except VestigoError:
            return self.async_abort(reason="cannot_connect")
        self.context["title_placeholders"] = {"name": discovery_info.host}
        return await self.async_step_found()

    async def async_step_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask whether to connect to it."""
        if user_input is not None:
            return await self.async_step_code()
        return self.async_show_form(
            step_id="found", description_placeholders={"url": self._url}
        )

    async def async_step_server(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask where the server is."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._verify = user_input[CONF_VERIFY_SSL]
            try:
                self._url = server_url(user_input[CONF_URL])
                await self._client().check()
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            except VestigoTooOldError:
                errors["base"] = "too_old"
            except VestigoError:
                errors["base"] = "cannot_connect"
            else:
                return await self.async_step_code()
        return self.async_show_form(
            step_id="server",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_URL): str,
                        vol.Required(CONF_VERIFY_SSL, default=True): bool,
                    }
                ),
                user_input
                or {CONF_URL: self._url or "http://", CONF_VERIFY_SSL: self._verify},
            ),
            errors=errors,
        )

    async def _typed_in(self) -> str | None:
        """Wait until someone types the code into Vestigo. None once it has expired."""
        client = self._client()
        until = time.monotonic() + self._pair["expires_in"]
        while time.monotonic() < until:
            try:
                if token := await client.paired(self._pair["id"]):
                    return token
            except VestigoConnectionError:
                pass  # (it may be restarting)
            except VestigoError:
                return None
            await asyncio.sleep(ASK_EVERY)
        return None

    async def async_step_code(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the code until it was typed in."""
        if self._task is None:
            try:
                self._pair = await self._client().pair(
                    self.hass.config.location_name or "Home Assistant"
                )
            except VestigoError:
                return self.async_abort(reason="cannot_connect")
            self._task = self.hass.async_create_task(self._typed_in())
        if not self._task.done():
            code = self._pair["code"]
            return self.async_show_progress(
                step_id="code",
                progress_action="code",
                description_placeholders={
                    "code": code,
                    "link": f"{self._url}/settings?pair={code}#homeassistant",
                },
                progress_task=self._task,
            )
        self._token, self._task = self._task.result(), None
        return self.async_show_progress_done(
            next_step_id="connected" if self._token else "expired"
        )

    async def async_step_expired(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer a new code."""
        # (what comes along the first time is the answer to an earlier question)
        if user_input is not None and self._offered:
            self._offered = False
            return await self.async_step_code()
        self._offered = True
        return self.async_show_form(step_id="expired")

    async def async_step_connected(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Keep the key."""
        assert self._token
        try:
            state = await self._client(self._token).state()
        except VestigoError:
            return self.async_abort(reason="cannot_connect")
        await self.async_set_unique_id(state["id"], raise_on_progress=False)
        data = {
            CONF_URL: self._url,
            CONF_VERIFY_SSL: self._verify,
            CONF_TOKEN: self._token,
        }
        if self.source in (SOURCE_REAUTH, SOURCE_RECONFIGURE):
            entry = (
                self._get_reauth_entry()
                if self.source == SOURCE_REAUTH
                else self._get_reconfigure_entry()
            )
            # (an entry with a private link becomes one with a server: its first id is none)
            try:
                if entry.unique_id:
                    self._abort_if_unique_id_mismatch(reason="another_library")
                else:
                    self._abort_if_unique_id_configured()
            except AbortFlow:
                # nobody will use the key that was just made
                with contextlib.suppress(VestigoError):
                    await self._client(self._token).unlink()
                raise
            return self._changed(entry, state["id"], data)
        self._abort_if_unique_id_configured(updates=data)
        return self.async_create_entry(
            title="Vestigo",
            data={**data, CONF_WEBHOOK_ID: webhook.async_generate_id()},
        )

    def _changed(
        self, entry: ConfigEntry, unique_id: str, data: dict[str, Any]
    ) -> ConfigFlowResult:
        """Save, and start again: an entry that runs does so by itself."""
        save = (
            self.async_update_and_abort
            if entry.update_listeners
            else self.async_update_reload_and_abort
        )
        return save(entry, unique_id=unique_id, data_updates=data)

    @callback
    def async_remove(self) -> None:
        """Stop waiting when the window is closed."""
        if self._task:
            self._task.cancel()

    # ---------- a private link ----------

    async def async_step_link(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm, then show the link."""
        if user_input is None:
            return self.async_show_form(step_id="link")
        webhook_id = webhook.async_generate_id()
        return self.async_create_entry(
            title="Vestigo",
            data={CONF_WEBHOOK_ID: webhook_id},
            description="link",
            description_placeholders={"links": links(self.hass, webhook_id)},
        )

    async def async_step_show_link(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the link again."""
        if user_input is not None:
            return self.async_abort(reason="link_shown")
        entry = self._get_reconfigure_entry()
        return self.async_show_form(
            step_id="show_link",
            description_placeholders={
                "links": links(self.hass, entry.data[CONF_WEBHOOK_ID])
            },
        )

    # ---------- again ----------

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """The key ended: get a new one."""
        self._url = entry_data[CONF_URL]
        self._verify = entry_data.get(CONF_VERIFY_SSL, True)
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask first: the code shows up only while someone looks."""
        if user_input is not None:
            return await self.async_step_code()
        return self.async_show_form(
            step_id="reauth_confirm", description_placeholders={"url": self._url}
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Move to another address, or from a link to a server."""
        entry = self._get_reconfigure_entry()
        if CONF_TOKEN not in entry.data:
            return self.async_show_menu(
                step_id="reconfigure", menu_options=["show_link", "server"]
            )
        errors: dict[str, str] = {}
        if user_input is not None:
            self._verify = user_input[CONF_VERIFY_SSL]
            try:
                self._url = server_url(user_input[CONF_URL])
                state = await self._client(entry.data[CONF_TOKEN]).state()
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            except VestigoError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(state["id"])
                self._abort_if_unique_id_mismatch(reason="another_library")
                return self._changed(
                    entry,
                    state["id"],
                    {CONF_URL: self._url, CONF_VERIFY_SSL: self._verify},
                )
        return self.async_show_form(
            step_id="address",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_URL): str,
                        vol.Required(CONF_VERIFY_SSL): bool,
                    }
                ),
                user_input or entry.data,
            ),
            errors=errors,
        )

    async_step_address = async_step_reconfigure


class VestigoOptionsFlow(OptionsFlow):
    """What to do with your history."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_STATISTICS, default=True): BooleanSelector(),
                        vol.Required(
                            CONF_CALENDAR_SESSIONS, default=False
                        ): BooleanSelector(),
                    }
                ),
                self.config_entry.options,
            ),
        )


class ConsoleFlow(ConfigSubentryFlow):
    """A console or plug that tells when something is on."""

    async def _schema(self) -> vol.Schema:
        entry = self._get_entry()
        consoles = await entry.runtime_data.client.consoles()
        return vol.Schema(
            {
                vol.Required(CONF_ENTITY): EntitySelector(
                    EntitySelectorConfig(
                        filter=[
                            {
                                "domain": [
                                    "media_player",
                                    "switch",
                                    "binary_sensor",
                                    "remote",
                                    "device_tracker",
                                    "input_boolean",
                                ]
                            },
                            {"domain": "sensor", "device_class": "power"},
                        ]
                    )
                ),
                vol.Required(CONF_CONSOLE): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            SelectOptionDict(value=c["id"], label=c["label"])
                            for c in consoles
                        ],
                        mode=SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_WATTS, default=DEFAULT_WATTS): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=1000,
                        step=1,
                        mode=NumberSelectorMode.BOX,
                        unit_of_measurement="W",
                    )
                ),
                vol.Optional(CONF_ENERGY): EntitySelector(
                    EntitySelectorConfig(domain="sensor", device_class="energy")
                ),
            }
        )

    async def _step(
        self, step: str, user_input: dict[str, Any] | None, values: Mapping[str, Any]
    ) -> SubentryFlowResult:
        entry = self._get_entry()
        if getattr(entry, "runtime_data", None) is None:
            return self.async_abort(reason="cannot_connect")
        try:
            schema = await self._schema()
        except VestigoError:
            return self.async_abort(reason="cannot_connect")
        errors: dict[str, str] = {}
        if user_input is not None:
            mine = self._reconfigure_subentry_id if step == "reconfigure" else None
            if any(
                s.data.get(CONF_ENTITY) == user_input[CONF_ENTITY]
                for s in entry.subentries.values()
                if s.subentry_id != mine
            ):
                errors[CONF_ENTITY] = "already_watched"
            else:
                state = self.hass.states.get(user_input[CONF_ENTITY])
                title = state.name if state else user_input[CONF_ENTITY]
                if step == "reconfigure":
                    return self.async_update_and_abort(
                        entry,
                        self._get_reconfigure_subentry(),
                        title=title,
                        data=user_input,
                    )
                return self.async_create_entry(title=title, data=user_input)
        return self.async_show_form(
            step_id=step,
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or values
            ),
            errors=errors,
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Add one."""
        return await self._step("user", user_input, {})

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Change one."""
        return await self._step(
            "reconfigure", user_input, self._get_reconfigure_subentry().data
        )
