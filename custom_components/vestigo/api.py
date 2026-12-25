"""Talking to a Vestigo server."""

from __future__ import annotations

from typing import Any

import aiohttp
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=20)
STREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, connect=20, sock_read=60)


class VestigoError(Exception):
    """The server said no. The text is written to be shown."""

    def __init__(self, message: str, code: str | None = None) -> None:
        """Keep what the server calls it."""
        super().__init__(message)
        self.code = code


class VestigoConnectionError(VestigoError):
    """The server could not be reached, or something else answered."""


class VestigoAuthError(VestigoError):
    """The key no longer works."""


class VestigoTooOldError(VestigoError):
    """The server has no part for Home Assistant yet."""


def server_url(text: str) -> str:
    """Return the address of a server as typed: with http when none is given, without a page.

    Raises ValueError for what is no address.
    """
    text = text.strip()
    if "://" not in text:
        text = f"http://{text}"
    url = URL(text)
    if url.scheme not in ("http", "https") or not url.host:
        raise ValueError("no address")
    path = url.path.rstrip("/")
    return str(url.origin()) + ("" if path in ("", "/settings") else path)


class VestigoClient:
    """The part of a Vestigo server's API that is for Home Assistant."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        url: str,
        token: str | None = None,
        *,
        verify_ssl: bool = True,
    ) -> None:
        """Remember where, and with which key."""
        self._session = session
        self._ssl = verify_ssl
        self._headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.url = url.rstrip("/")

    async def call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> Any:
        """Ask the server for one thing."""
        try:
            async with self._session.request(
                method,
                f"{self.url}/api/v1/{path}",
                json=body if body is not None or method in ("GET", "DELETE") else {},
                params=params,
                headers=self._headers,
                timeout=TIMEOUT,
                ssl=self._ssl,
                allow_redirects=False,
            ) as res:
                try:
                    data = await res.json()
                except (aiohttp.ContentTypeError, ValueError) as err:
                    raise VestigoConnectionError(
                        f"{self.url} answered with something that is not Vestigo"
                    ) from err
                if res.status < 400:
                    return data
                said = data if isinstance(data, dict) else {}
                message = str(said.get("error") or f"error {res.status}")
                details = said.get("details")
                code = said.get("code") or (
                    details.get("code") if isinstance(details, dict) else None
                )
                if res.status == 401:
                    raise VestigoAuthError(message, code)
                if message == "Not found":
                    raise VestigoTooOldError(message)
                if res.status >= 500:
                    raise VestigoConnectionError(message)
                raise VestigoError(message, code)
        except (aiohttp.ClientError, TimeoutError) as err:
            raise VestigoConnectionError(
                f"Could not reach Vestigo at {self.url}"
            ) from err

    async def check(self) -> None:
        """Raise unless this is a Vestigo server new enough for this integration."""
        try:
            await self.call("GET", "homeassistant/state")
        except VestigoAuthError:
            return  # it is there, and wants a key

    async def pair(self, name: str) -> dict[str, Any]:
        """Ask for a code to show. Someone signed in to Vestigo types it there."""
        return await self.call("POST", "pair", {"name": name, "for": "homeassistant"})

    async def paired(self, pair_id: str) -> str | None:
        """Return the key once the code was typed in."""
        answer = await self.call("GET", f"pair/{pair_id}")
        return answer["token"] if answer.get("status") == "paired" else None

    async def state(self) -> dict[str, Any]:
        """Everything there is to show."""
        return await self.call("GET", "homeassistant/state")

    async def link(self, url: str, name: str, version: str) -> dict[str, Any]:
        """Tell the server where to send changes as they happen."""
        return await self.call(
            "PUT", "homeassistant/link", {"url": url, "name": name, "version": version}
        )

    async def unlink(self) -> None:
        """Say goodbye: the server stops sending and the key ends."""
        await self.call("DELETE", "homeassistant/link")

    async def days(self) -> list[dict[str, Any]]:
        """Tracked minutes a day."""
        return await self.call("GET", "homeassistant/days")

    async def consoles(self) -> list[dict[str, str]]:
        """The consoles a device can be."""
        return await self.call("GET", "homeassistant/consoles")

    async def games(self, query: str) -> list[dict[str, Any]]:
        """Games by name, the closest first."""
        return await self.call("GET", "homeassistant/games", params={"q": query})

    async def calendar(self, start: str, end: str, sessions: bool) -> dict[str, Any]:
        """Releases and sessions between two days."""
        return await self.call(
            "GET",
            "homeassistant/calendar",
            params={"from": start, "to": end, "sessions": "true" if sessions else ""},
        )

    async def device(self, **what: Any) -> dict[str, Any]:
        """A console went on or off."""
        return await self.call("POST", "homeassistant/device", what)

    async def captures(self, game_id: int | None = None) -> dict[str, Any]:
        """The games with captures, or one game's."""
        return await self.call(
            "GET",
            "homeassistant/captures",
            params={} if game_id is None else {"game_id": str(game_id)},
        )

    def open_capture(self, kind: str, capture_id: str, headers: dict[str, str]):
        """Read a capture's file, as a context manager."""
        return self._session.get(
            f"{self.url}/api/v1/captures/{kind}/{capture_id}",
            headers={**self._headers, **headers},
            timeout=STREAM_TIMEOUT,
            ssl=self._ssl,
            allow_redirects=False,
        )
