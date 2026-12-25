"""Your captures in the media browser, by game."""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
from typing import Any

import aiohttp
from aiohttp import web

from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.components.http.auth import async_sign_path
from homeassistant.components.media_player import MediaClass, MediaType
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .api import VestigoError
from .const import DOMAIN
from .hub import VestigoConfigEntry, VestigoHub

PASSED_ON = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")


def _servers(hass: HomeAssistant) -> list[VestigoConfigEntry]:
    return [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED and e.runtime_data.client
    ]


def _hub(hass: HomeAssistant, entry_id: str) -> VestigoHub | None:
    return next(
        (e.runtime_data for e in _servers(hass) if e.entry_id == entry_id), None
    )


class CaptureView(HomeAssistantView):
    """Passes a capture on from the server, so its key stays here."""

    url = "/api/vestigo/{entry_id}/{kind:media|thumb}/{capture_id:[0-9a-f]{64}}"
    name = "api:vestigo:capture"

    async def get(
        self, request: web.Request, entry_id: str, kind: str, capture_id: str
    ) -> web.StreamResponse:
        """Stream it."""
        hub = _hub(request.app[KEY_HASS], entry_id)
        if hub is None or hub.client is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        asked = {"Range": r} if (r := request.headers.get("Range")) else {}
        try:
            async with hub.client.open_capture(kind, capture_id, asked) as res:
                sort = res.headers.get("Content-Type", "")
                if res.status not in (200, 206) or not sort.startswith(
                    ("image/", "video/")
                ):
                    return web.Response(status=HTTPStatus.NOT_FOUND)
                out = web.StreamResponse(
                    status=res.status,
                    headers={
                        **{k: v for k in PASSED_ON if (v := res.headers.get(k))},
                        "X-Content-Type-Options": "nosniff",
                        "Cache-Control": "private, max-age=3600",
                    },
                )
                await out.prepare(request)
                async for part in res.content.iter_chunked(64 * 1024):
                    await out.write(part)
                await out.write_eof()
                return out
        except aiohttp.ClientError, TimeoutError:
            return web.Response(status=HTTPStatus.BAD_GATEWAY)


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Return the source."""
    return VestigoMediaSource(hass)


class VestigoMediaSource(MediaSource):
    """Games, and under each its captures."""

    name = "Vestigo"

    def __init__(self, hass: HomeAssistant) -> None:
        """Be the source of our domain."""
        super().__init__(DOMAIN)
        self.hass = hass

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Return where a capture is read."""
        # entry/game/capture/type
        parts = (item.identifier or "").split("/", 3)
        if len(parts) != 4 or _hub(self.hass, parts[0]) is None:
            raise Unresolvable("Unknown capture")
        return PlayMedia(f"/api/vestigo/{parts[0]}/media/{parts[2]}", parts[3])

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Return the servers, the games of one, or a game's captures."""
        entry_id, _, game = (item.identifier or "").partition("/")
        servers = _servers(self.hass)
        if not entry_id and len(servers) != 1:
            return self._folder(
                "", "Vestigo", [self._folder(e.entry_id, e.title) for e in servers]
            )
        hub = _hub(self.hass, entry_id or servers[0].entry_id)
        if hub is None or hub.client is None:
            raise Unresolvable("Vestigo is not connected")
        entry_id = hub.entry.entry_id
        try:
            found = await hub.client.captures(int(game) if game.isdigit() else None)
        except VestigoError as err:
            raise Unresolvable(str(err)) from err
        if not game:
            return self._folder(
                entry_id,
                "Vestigo",
                [
                    self._folder(
                        f"{entry_id}/{g['game_id']}",
                        g["title"],
                        picture=self._thumb(entry_id, g["picture"]),
                    )
                    for g in found["games"]
                ],
            )
        return self._folder(
            f"{entry_id}/{game}",
            "Captures",
            [self._capture(entry_id, game, c) for c in found["items"]],
        )

    def _thumb(self, entry_id: str, capture_id: str | None) -> str | None:
        if capture_id is None:
            return None
        return async_sign_path(
            self.hass, f"/api/vestigo/{entry_id}/thumb/{capture_id}", timedelta(hours=1)
        )

    def _folder(
        self,
        identifier: str,
        title: str,
        children: list[BrowseMediaSource] | None = None,
        picture: str | None = None,
    ) -> BrowseMediaSource:
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=identifier,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.ALBUM,
            title=title,
            can_play=False,
            can_expand=True,
            thumbnail=picture,
            children=children,
            children_media_class=MediaClass.IMAGE,
        )

    def _capture(
        self, entry_id: str, game: str, capture: dict[str, Any]
    ) -> BrowseMediaSource:
        video = capture["video"]
        taken = dt_util.utc_from_timestamp(capture["time"] / 1000)
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=f"{entry_id}/{game}/{capture['id']}/{capture['type']}",
            media_class=MediaClass.VIDEO if video else MediaClass.IMAGE,
            media_content_type=capture["type"],
            title=dt_util.as_local(taken).strftime("%Y-%m-%d %H:%M"),
            can_play=True,
            can_expand=False,
            thumbnail=None if video else self._thumb(entry_id, capture["id"]),
        )
