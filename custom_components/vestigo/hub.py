"""The connection: what a server or an iPhone sends, and reading the server in between."""

from __future__ import annotations

import asyncio
from datetime import datetime
from http import HTTPStatus
from typing import Any

from aiohttp.web import Request, Response, json_response

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_TOKEN, CONF_URL, CONF_VERIFY_SSL, CONF_WEBHOOK_ID
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .api import (
    VestigoAuthError,
    VestigoClient,
    VestigoError,
    VestigoTooOldError,
)
from .compat import vol
from .const import DOMAIN, LOGGER, READ_ALONE, READ_WHEN_PUSHED, VERSION
from .data import VestigoData

MAX_BYTES = 256 * 1024
MISSES = 2  # reads that fail in a row before the entities say so

type VestigoConfigEntry = ConfigEntry[VestigoHub]


class VestigoHub:
    """One Vestigo: its state, its server when there is one, and the link it sends to."""

    def __init__(self, hass: HomeAssistant, entry: VestigoConfigEntry) -> None:
        """Take the entry's settings."""
        self.hass = hass
        self.entry = entry
        self.data = VestigoData(hass, entry.entry_id)
        self.client: VestigoClient | None = None
        if token := entry.data.get(CONF_TOKEN):
            verify = entry.data.get(CONF_VERIFY_SSL, True)
            self.client = VestigoClient(
                async_get_clientsession(hass, verify_ssl=verify),
                entry.data[CONF_URL],
                token,
                verify_ssl=verify,
            )
        self.pushed: datetime | None = None
        self.linked: str | None = None
        self._revision = 0
        self._push_started = 0
        self._push_applied = 0
        self._read_lock = asyncio.Lock()
        self._read_started = 0
        self._read_done = 0
        self._misses = 0
        self._stopped = False
        self._next: CALLBACK_TYPE | None = None

    @property
    def webhook_id(self) -> str:
        """The secret in the link."""
        webhook_id: str = self.entry.data[CONF_WEBHOOK_ID]
        return webhook_id

    async def async_start(self) -> None:
        """Take up what was known, and ask the server."""
        await self.data.async_start()
        if self.client:
            try:
                self.data.receive(await self.client.state())
            except VestigoAuthError as err:
                self.data.stop()
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="key_ended"
                ) from err
            except (VestigoError, vol.Invalid) as err:
                self.data.stop()
                raise ConfigEntryNotReady(
                    translation_domain=DOMAIN,
                    translation_key="not_reached",
                    translation_placeholders={"error": str(err)},
                ) from err

    async def async_listen(self) -> None:
        """Open the link, and have the server send to it."""
        # The iPhone sends from wherever it is, so the link also works from outside.
        webhook.async_register(
            self.hass,
            DOMAIN,
            "Vestigo",
            self.webhook_id,
            self._received,
            local_only=False,
            allowed_methods=["POST"],
        )
        if self.client:
            await self._link()
            self._read_later()

    @callback
    def stop(self) -> None:
        """Stop listening and reading."""
        self._stopped = True
        webhook.async_unregister(self.hass, self.webhook_id)
        self.data.stop()
        if self._next:
            self._next()
            self._next = None

    async def _received(
        self, hass: HomeAssistant, webhook_id: str, request: Request
    ) -> Response:
        """Take in what Vestigo sent. The answer tells it that it reached us."""
        hello = {"vestigo": True, "version": VERSION}
        if (request.content_length or 0) > MAX_BYTES:
            return json_response(
                {**hello, "error": "too long"},
                status=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
            )
        self._push_started += 1
        ticket = self._push_started
        try:
            payload = await request.json()
            if self._stopped:
                return json_response({"error": "unloaded"}, status=HTTPStatus.GONE)
            if ticket < self._push_applied:
                return json_response(hello)
            if not (isinstance(payload, dict) and payload.get("test") is True):
                self.data.receive(payload)
                self._push_applied = ticket
                self._revision += 1
                self.pushed = dt_util.utcnow()
                self._misses = 0
        except (ValueError, vol.Invalid):
            return json_response(
                {**hello, "error": "not understood"}, status=HTTPStatus.BAD_REQUEST
            )
        return json_response(hello)

    async def _link(self) -> None:
        """Tell the server where to send. Without that it is read every minute."""
        assert self.client
        try:
            base = get_url(self.hass, allow_cloud=False, prefer_external=False)
        except NoURLAvailableError:
            return
        url = f"{base}{webhook.async_generate_path(self.webhook_id)}"
        try:
            await self.client.link(url, self.hass.config.location_name, VERSION)
            self.linked = base
        except VestigoError as err:
            LOGGER.debug("Vestigo did not take the link: %s", err)

    @callback
    def _read_later(self) -> None:
        if self._stopped:
            return
        # (it is quiet while nothing changes, so a link that worked once is trusted)
        wait = READ_WHEN_PUSHED if self.pushed else READ_ALONE
        self._next = async_call_later(self.hass, wait, self._read)

    async def _read(self, _now: datetime) -> None:
        self._next = None
        await self.async_refresh()
        if not self._stopped:
            self._read_later()

    async def async_refresh(self) -> None:
        """Read the server now."""
        if not self.client or self._stopped:
            return
        # A change during a read needs a fresh answer. All callers already
        # waiting when that next read starts can share it, even after a burst.
        after = self._read_started
        self._revision += 1
        async with self._read_lock:
            if self._stopped or self._read_done > after:
                return
            self._read_started += 1
            await self._read_state(self._revision)
            self._read_done = self._read_started

    async def _read_state(self, revision: int) -> None:
        """Apply the reply only if no newer action or push superseded it."""
        assert self.client
        try:
            state = await self.client.state()
            if self._stopped or revision != self._revision:
                return
            self.data.receive(state)
        except VestigoAuthError:
            if not self._stopped and revision == self._revision:
                self._key_ended()
        except (VestigoError, vol.Invalid) as err:
            if self._stopped or revision != self._revision:
                return
            self._misses += 1
            if self._misses == MISSES:
                LOGGER.warning("Vestigo can't be read: %s", err)
                self.data.set_reachable(False)
        else:
            if self._misses >= MISSES:
                LOGGER.info("Vestigo can be read again")
                await self._link()
            self._misses = 0

    @callback
    def _key_ended(self) -> None:
        """Ask for a new key at once."""
        if self._stopped:
            return
        self.data.set_reachable(False)
        self.entry.async_start_reauth(self.hass)

    async def async_call(
        self, method: str, path: str, body: dict[str, Any] | None = None
    ) -> Any:
        """Have the server do something, and show what came of it."""
        assert self.client
        if self._stopped:
            raise VestigoError("Vestigo has disconnected. Check the integration.")
        if path in {"timer/pause", "timer/resume", "timer/stop", "timer/discard"}:
            # Capture the displayed timer before any await. Never substitute the
            # replacement if the caller pinned an earlier timer or the server refuses.
            timer = self.data.timer
            if not timer or not timer["id"].strip():
                raise VestigoError("No timer is shown. Check the timer in Vestigo.")
            if body and body.get("id", timer["id"]) != timer["id"]:
                raise VestigoError("That timer has changed. Check it in Vestigo.")
            body = {**(body or {}), "id": timer["id"]}
        try:
            answer = await self.client.call(method, f"homeassistant/{path}", body)
        except VestigoAuthError:
            self._key_ended()
            raise
        except VestigoTooOldError as err:
            if path == "timer/discard":
                raise VestigoError(
                    "Update the Vestigo server to discard a timer safely."
                ) from err
            raise
        except VestigoError as err:
            if err.code in {"timer_changed", "no_timer", "timer_unavailable"}:
                await self.async_refresh()
            raise
        await self.async_refresh()
        return answer
