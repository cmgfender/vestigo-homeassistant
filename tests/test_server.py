"""Vestigo as a server: connecting, reading, acting, and what happened."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import timedelta
from ipaddress import ip_address
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.vestigo.api import (
    VestigoAuthError,
    VestigoClient,
    VestigoConnectionError,
    VestigoError,
    VestigoTooOldError,
    server_url,
)
from homeassistant.components import automation
from homeassistant.config_entries import ConfigEntryState, ConfigSubentryData
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import intent, issue_registry as ir
from homeassistant.helpers.service_info.zeroconf import ZeroconfServiceInfo
from homeassistant.setup import async_setup_component

NOW = "2026-05-04T19:00:00+00:00"
URL = "http://192.168.1.10:7720"
CAPTURE = "a" * 64
GAME = {
    "title": "Example Quest",
    "platform": "Steam",
    "platform_id": "steam",
    "since": "2026-05-04T18:30:00.000Z",
    "cover": "https://images.example/q.jpg",
    "game_id": 7,
    "timer": False,
    "forecast": {"percent": 50, "remaining_minutes": 600, "text": "Halfway."},
}
TROPHY = {
    "id": "trophy:steam:1:a",
    "type": "trophy",
    "at": "2026-05-04T18:59:00.000Z",
    "title": "Example Quest",
    "name": "First Steps",
    "platform": "Steam",
    "rarity": 4.2,
}
PLAY = {
    "id": "0123456789ab",
    "name": "Old console",
    "console": "Nintendo 64",
    "start": "2026-05-04T17:00:00.000Z",
    "end": "2026-05-04T18:00:00.000Z",
    "minutes": 60,
    "games": [{"game_id": 9, "title": "Example Kart"}],
}
STATE: dict[str, Any] = {
    "v": 1,
    "id": "abc123",
    "version": "1.2.0",
    "from": "server",
    "changes": True,
    "playing": [],
    "playing_seconds": 1500,
    "today_minutes": 90,
    "week_minutes": 600,
    "usual_week_minutes": 500,
    "total_minutes": 6000,
    "year_minutes": 3000,
    "streak_days": 4,
    "longest_streak": 9,
    "streak_kept": True,
    "last_played": {"title": "Example Racer", "day": "2026-05-04", "game_id": 3},
    "timer": None,
    "up_next": {"title": "Example Saga", "reason": "You bought it last week"},
    "next_release": {"title": "Example II", "on": "2026-06-01", "exact": True},
    "finished_this_year": 6,
    "trophies_week": 11,
    "backlog": {"games": 40, "minutes": 30000},
    "platforms": [
        {"id": "steam", "label": "Steam", "week_minutes": 600, "total_minutes": 6000}
    ],
    "accounts": [{"id": 1, "platform": "Steam", "name": "Mine", "ok": True}],
    "plays": [],
    "news": [],
}


class Server:
    """A stand-in for a Vestigo server."""

    def __init__(self) -> None:
        """Start with the usual state."""
        self.now = deepcopy(STATE)
        self.asked: list[tuple[str, str, Any]] = []
        self.fail: dict[str, Exception] = {}
        self.typed_in = True

    async def call(self, _client, method, path, body=None, params=None):
        """Answer."""
        self.asked.append((method, path, body or params))
        if error := self.fail.get(path):
            raise error
        if path == "pair":
            return {"id": "p1", "code": "KXMRTA", "expires_in": 600}
        if path == "pair/p1":
            return (
                {"status": "paired", "token": "secret"}
                if self.typed_in
                else {"status": "pending"}
            )
        rest = path.removeprefix("homeassistant/")
        if rest in ("state", "link"):
            return deepcopy(self.now)
        if rest == "consoles":
            return [{"id": "n64", "label": "Nintendo 64"}, {"id": "pc", "label": "PC"}]
        if rest == "days":
            return [{"day": "2026-05-02", "minutes": 60}]
        if rest == "games":
            return [{"game_id": 7, "title": "Example Quest"}]
        if rest == "calendar":
            return {
                "releases": [{"id": "r", "title": "Example II", "on": "2026-06-01"}],
                "sessions": [],
            }
        if rest == "captures":
            return (
                {"items": [_capture(False), _capture(True)], "games": []}
                if params
                else {"games": [_folder()], "items": []}
            )
        if rest == "device":
            return {"ok": True, "play": None}
        if rest == "timer/stop":
            session = {"minutes": 75, "title": "Example Quest"}
            return {"saved": True, "session": session}
        return {"ok": True, "title": "Example Quest"}

    def did(self, path: str) -> list[Any]:
        """What was asked of one path."""
        return [b for _m, p, b in self.asked if p == f"homeassistant/{path}"]


def _folder() -> dict[str, Any]:
    return {"game_id": 7, "title": "Example Quest", "count": 2, "picture": CAPTURE}


def _capture(video: bool) -> dict[str, Any]:
    kind = "video/mp4" if video else "image/png"
    return {"id": CAPTURE, "name": "x", "video": video, "time": 0, "type": kind}


@pytest.fixture
def server():
    """Put the stand-in where the client would call."""
    it = Server()

    async def call(client, *args, **kwargs):
        return await it.call(client, *args, **kwargs)

    with patch.object(VestigoClient, "call", call):
        yield it


@pytest.fixture
async def entry(hass: HomeAssistant, server: Server, freezer) -> MockConfigEntry:
    """Return a connected entry."""
    hass.vestigo_server = server
    freezer.move_to(NOW)
    return await connect(hass)


async def connect(hass: HomeAssistant, **more: Any) -> MockConfigEntry:
    """Set an entry up."""
    await hass.config.async_update(internal_url="http://192.168.1.5:8123")
    entry = MockConfigEntry(
        domain="vestigo",
        title="Vestigo",
        unique_id="abc123",
        data={"url": URL, "token": "secret", "webhook_id": "hook", "verify_ssl": True},
        **more,
    )
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def push(hass: HomeAssistant, entry: MockConfigEntry, **change: Any) -> None:
    """Take in a changed state: the same that a read would bring."""
    if server := getattr(hass, "vestigo_server", None):
        server.now = {**deepcopy(STATE), **change}
    entry.runtime_data.data.receive({**deepcopy(STATE), **change})
    await hass.async_block_till_done()


def value(hass: HomeAssistant, entity: str) -> str:
    """Return a state."""
    return hass.states.get(entity).state


# ---------- connecting ----------


async def start(hass: HomeAssistant, step: str = "server") -> dict[str, Any]:
    """Open the window."""
    flow = await hass.config_entries.flow.async_init(
        "vestigo", context={"source": "user"}
    )
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": step}
    )


async def test_connect_with_a_code(hass: HomeAssistant, server: Server) -> None:
    """An address, a code, and the key is kept."""
    flow = await start(hass)
    server.fail["homeassistant/state"] = VestigoTooOldError("Not found")
    fill = {"url": "192.168.1.10:7720/", "verify_ssl": True}
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], fill)
    assert flow["errors"] == {"base": "too_old"}
    server.fail["homeassistant/state"] = VestigoConnectionError("no")
    flow = await hass.config_entries.flow.async_configure(flow["flow_id"], fill)
    assert flow["errors"] == {"base": "cannot_connect"}
    server.fail.clear()
    bad = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {**fill, "url": "ftp://x"}
    )
    assert bad["errors"] == {"url": "invalid_url"}

    server.typed_in = False
    with patch("custom_components.vestigo.config_flow.ASK_EVERY", 0):
        flow = await hass.config_entries.flow.async_configure(flow["flow_id"], fill)
        assert flow["type"] is FlowResultType.SHOW_PROGRESS
        shown = flow["description_placeholders"]
        assert shown["code"] == "KXMRTA"
        assert shown["link"] == f"{URL}/settings?pair=KXMRTA#homeassistant"
        server.typed_in = True
        await hass.async_block_till_done()
    done = await hass.config_entries.flow.async_configure(flow["flow_id"])
    assert done["type"] is FlowResultType.CREATE_ENTRY
    entry = done["result"]
    assert entry.unique_id == "abc123"
    assert (entry.data["url"], entry.data["token"]) == (URL, "secret")
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED


async def test_code_expires(hass: HomeAssistant, server: Server) -> None:
    """Nobody typed it: a new one is offered."""
    server.fail["pair/p1"] = VestigoError("expired")
    flow = await start(hass)
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": URL, "verify_ssl": True}
    )
    assert flow["step_id"] == "expired"
    server.fail.clear()
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert done["type"] is FlowResultType.CREATE_ENTRY


def found(host: str = "192.168.1.10") -> ZeroconfServiceInfo:
    """Return a server as the network tells of it."""
    return ZeroconfServiceInfo(
        ip_address=ip_address(host),
        ip_addresses=[ip_address(host)],
        port=7720,
        hostname="vestigo.local.",
        type="_vestigo._tcp.local.",
        name="Vestigo._vestigo._tcp.local.",
        properties={"version": "1.2.0"},
    )


async def test_found_on_the_network(hass: HomeAssistant, server: Server) -> None:
    """One tap, the code, done. The one that is connected is not offered again."""
    source = {"source": "zeroconf"}
    flow = await hass.config_entries.flow.async_init(
        "vestigo", context=source, data=found()
    )
    assert flow["step_id"] == "found"
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    again = await hass.config_entries.flow.async_init(
        "vestigo", context=source, data=found()
    )
    assert again["reason"] == "already_configured"
    server.fail["homeassistant/state"] = VestigoTooOldError("Not found")
    old = await hass.config_entries.flow.async_init(
        "vestigo", context=source, data=found("192.168.1.11")
    )
    assert old["reason"] == "too_old"


@pytest.mark.parametrize("same", [True, False])
async def test_key_ended(hass: HomeAssistant, server: Server, entry, same) -> None:
    """The key is revoked in Vestigo: Home Assistant asks for a new one, and keeps the entry."""
    server.fail["homeassistant/state"] = VestigoAuthError("Unauthorized")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert value(hass, "sensor.vestigo_streak") == "unavailable"
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"
    server.fail.clear()
    if not same:
        server.now["id"] = "another"
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert done["reason"] == ("reauth_successful" if same else "another_library")
    # a key that is turned down is not left behind
    assert (("DELETE", "homeassistant/link", None) in server.asked) is not same


async def test_key_ended_while_used(hass: HomeAssistant, server: Server, entry) -> None:
    """An action finds out first: it says so, and a new key is asked for at once."""
    server.fail["homeassistant/sync"] = VestigoAuthError("Unauthorized")
    with pytest.raises(HomeAssistantError, match="no longer accepts"):
        await hass.services.async_call("vestigo", "sync", blocking=True)
    await hass.async_block_till_done()
    (flow,) = hass.config_entries.flow.async_progress()
    assert flow["context"]["source"] == "reauth"


async def test_moves(hass: HomeAssistant, server: Server, entry) -> None:
    """Another address, the same library."""
    flow = await entry.start_reconfigure_flow(hass)
    new = {"url": "https://vestigo.example", "verify_ssl": False}
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], new)
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.data["url"] == "https://vestigo.example"
    assert entry.data["token"] == "secret"
    assert entry.state is ConfigEntryState.LOADED


async def test_from_link_to_server(hass: HomeAssistant, server: Server) -> None:
    """An entry from version 0.1 becomes one with a server, and keeps its entities."""
    entry = MockConfigEntry(domain="vestigo", title="Vestigo", data={"webhook_id": "h"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("button.vestigo_sync_now") is None
    flow = await entry.start_reconfigure_flow(hass)
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "server"}
    )
    done = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"url": URL, "verify_ssl": True}
    )
    assert done["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.unique_id == "abc123"
    assert entry.data["webhook_id"] == "h"
    assert hass.states.get("button.vestigo_sync_now") is not None


@pytest.mark.parametrize(
    ("typed", "address"),
    [
        ("vestigo.lan:7720", "http://vestigo.lan:7720"),
        (" https://x.example/ ", "https://x.example"),
        ("http://x.example/games/settings/", "http://x.example/games/settings"),
        ("http://x.example/settings", "http://x.example"),
        ("http://[fd00::1]:7720", "http://[fd00::1]:7720"),
    ],
)
def test_address(typed: str, address: str) -> None:
    """However it is typed."""
    assert server_url(typed) == address


# ---------- running ----------


async def test_entities(hass: HomeAssistant, server: Server, entry) -> None:
    """Every figure, and the server has the link."""
    assert server.did("link")[0]["url"] == "http://192.168.1.5:8123/api/webhook/hook"
    assert value(hass, "sensor.vestigo_up_next") == "Example Saga"
    assert value(hass, "sensor.vestigo_next_release") == "Example II"
    assert value(hass, "sensor.vestigo_finished_this_year") == "6"
    assert value(hass, "binary_sensor.vestigo_accounts") == "off"
    assert value(hass, "binary_sensor.vestigo_streak_kept_today") == "on"
    assert value(hass, "media_player.vestigo_player") == "idle"
    assert hass.states.get("calendar.vestigo_games").attributes["message"] == (
        "Example II"
    )
    await push(hass, entry, playing=[GAME])
    player = hass.states.get("media_player.vestigo_player")
    assert player.state == "playing"
    assert player.attributes["media_title"] == "Example Quest"
    assert player.attributes["media_position"] == 1800
    assert float(value(hass, "sensor.vestigo_time_left_in_this_game")) == 10


async def test_away_and_back(
    hass: HomeAssistant, server: Server, entry, freezer
) -> None:
    """One miss is nothing. Two in a row, and nothing is claimed until it answers again."""
    server.fail["homeassistant/state"] = VestigoConnectionError("no")
    for expected in ("4", "unavailable"):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert value(hass, "sensor.vestigo_streak") == expected
    server.fail.clear()
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert value(hass, "sensor.vestigo_streak") == "4"


async def test_not_there_at_first(hass: HomeAssistant, server: Server) -> None:
    """Home Assistant started before Vestigo: it tries again."""
    server.fail["homeassistant/state"] = VestigoConnectionError("no")
    entry = await connect(hass)
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_what_happened(
    hass: HomeAssistant, server: Server, entry, freezer
) -> None:
    """Each thing once: a start, a trophy, an end. What was there before is no news."""
    happened: list[tuple[str, str, dict[str, Any]]] = []
    data = entry.runtime_data.data
    data.listen_news(lambda *what: happened.append(what))
    await push(hass, entry, playing=[GAME])
    await push(hass, entry, playing=[GAME], news=[TROPHY])
    await push(hass, entry, playing=[GAME], news=[TROPHY])
    assert [(w, k) for w, k, _ in happened] == [
        ("session", "started"),
        ("trophy", "unlocked"),
    ]
    trophy = hass.states.get("event.vestigo_trophy")
    assert trophy.attributes["event_type"] == "unlocked"
    assert trophy.attributes["name"] == "First Steps"
    # A live game receives a heartbeat before the 25-minute timeout.
    freezer.tick(timedelta(minutes=15))
    await push(hass, entry, playing=[GAME], news=[TROPHY])
    freezer.tick(timedelta(minutes=15))
    await push(hass, entry, news=[TROPHY])
    assert happened[-1][:2] == ("session", "ended")
    assert happened[-1][2]["minutes"] == 60
    # another library behind the same address: its past is no news either
    n = len(happened)
    await push(hass, entry, id="other", news=[TROPHY, {**TROPHY, "id": "trophy:2"}])
    assert len(happened) == n


async def test_restart_tells_nothing_twice(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """A restart in the middle of a game is no new start."""
    await push(hass, entry, playing=[GAME], news=[TROPHY])
    server.now |= {"playing": [GAME], "news": [TROPHY]}
    happened = async_capture_events(hass, "state_changed")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    told = [
        e
        for e in happened
        if e.data["entity_id"] in ("event.vestigo_session", "event.vestigo_trophy")
        and e.data["old_state"]
        and e.data["old_state"].state not in ("unavailable", "unknown")
        and e.data["new_state"]
        and e.data["new_state"].state not in ("unavailable", "unknown")
    ]
    assert not told
    sessions = list(entry.runtime_data.data._sessions.values())
    assert len(sessions) == 1
    assert sessions[0]["game_id"] == 7


async def test_a_break_is_no_end(
    hass: HomeAssistant, server: Server, entry, freezer
) -> None:
    """The timer paused: the session goes on, and the pause doesn't count."""
    happened: list[tuple[str, str, dict[str, Any]]] = []
    entry.runtime_data.data.listen_news(lambda *what: happened.append(what))
    game = {**GAME, "timer": True}
    timer = {"id": "t", "title": "Example Quest", "game_id": 7, "minutes": None}
    on = {**timer, "paused": False, "since": GAME["since"]}
    await push(hass, entry, playing=[game], timer=on)
    freezer.tick(timedelta(minutes=10))
    await push(hass, entry, timer={**timer, "paused": True, "minutes": 40})
    player = hass.states.get("media_player.vestigo_player")
    assert (player.state, player.attributes["media_position"]) == ("paused", 2400)
    freezer.tick(timedelta(minutes=30))
    # carried on half an hour later: as if it had begun half an hour later
    late = {**on, "since": "2026-05-04T19:00:00.000Z"}
    await push(hass, entry, playing=[game], timer=late)
    freezer.tick(timedelta(minutes=10))
    await push(hass, entry, playing=[game], timer=late)
    freezer.tick(timedelta(minutes=10))
    await push(hass, entry)
    assert [k for _, k, _ in happened] == ["started", "ended"]
    assert happened[-1][2]["minutes"] == 60


# ---------- acting ----------


TIMER = {"id": "timer-a", "game_id": 7, "title": GAME["title"], "since": GAME["since"]}


def player(account: int) -> dict[str, Any]:
    """Two identical titles with the same platform and start time."""
    return {**GAME, "account_id": account, "session_key": f"play-{account}"}


@pytest.mark.parametrize("first", [1, 2])
async def test_two_players_same_game(
    hass: HomeAssistant, entry, freezer, first
) -> None:
    """Reordering and repeated updates leave two independent sessions."""
    events = []
    data = entry.runtime_data.data
    data.listen_news(lambda _, kind, about: events.append((kind, about)))
    other = 3 - first
    await push(hass, entry, playing=[player(1), player(2)])
    await push(hass, entry, playing=[player(2), player(1)])
    sensor = hass.states.get("sensor.vestigo_now_playing")
    players = sensor.attributes["players"]
    assert [p["account_id"] for p in players] == [2, 1]
    assert players[1]["player"] == "Mine"
    assert players[0]["player"] is None
    freezer.tick(timedelta(minutes=5))
    await push(hass, entry, playing=[player(other)])
    assert value(hass, "binary_sensor.vestigo_playing") == "on"
    freezer.tick(timedelta(minutes=10))
    await push(hass, entry)
    assert [(kind, e["account_id"]) for kind, e in events] == [
        ("started", 1),
        ("started", 2),
        ("ended", first),
        ("ended", other),
    ]
    assert [e["minutes"] for _, e in events[-2:]] == [35, 45]
    assert events[-1][1]["session_key"] == f"play-{other}"


async def test_session_survives_match_and_restart(hass: HomeAssistant, entry) -> None:
    """First import and a reload preserve both starts."""
    first = {**player(1), "title": "Quest", "game_id": None}
    await push(hass, entry, playing=[first, player(2)])
    events = []
    entry.runtime_data.data.listen_news(lambda *e: events.append(e))
    await push(hass, entry, playing=[player(1), player(2)])
    assert not events
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    data = entry.runtime_data.data
    assert len(data._sessions) == 2
    data.listen_news(lambda *e: events.append(e))
    await push(hass, entry, playing=[player(2)])
    assert [(k, e["account_id"], e["game_id"]) for _, k, e in events] == [
        ("ended", 1, 7)
    ]


async def test_old_server_keeps_both_rows(hass: HomeAssistant, entry) -> None:
    """An older server has no player IDs. Repeated rows still have a count."""
    events = []
    entry.runtime_data.data.listen_news(lambda _, k, e: events.append(k))
    for rows in [[GAME, GAME], [GAME, GAME], [GAME], []]:
        await push(hass, entry, playing=rows)
    assert events == ["started", "started", "ended", "ended"]


async def test_upgrade_during_shared_game(hass: HomeAssistant, entry) -> None:
    """A server starting to send player IDs must not replay a single start."""
    events = []
    entry.runtime_data.data.listen_news(lambda _, k, e: events.append((k, e)))
    await push(hass, entry, playing=[GAME, GAME])
    await push(hass, entry, playing=[player(2), player(1)])
    await push(hass, entry, playing=[player(1), player(2)])
    assert [k for k, _ in events] == ["started", "started"]
    await push(hass, entry, playing=[player(2)])
    assert events[-1][0] == "ended"
    assert events[-1][1]["account_id"] == 1
    await push(hass, entry)
    assert events[-1][1]["account_id"] == 2
    assert len(events) == 4


@pytest.mark.parametrize("same", [True, False])
async def test_upgrade_from_one_start(hass: HomeAssistant, entry, same) -> None:
    """A game ID from 1.0 alone is not enough to identify the same play."""
    data = entry.runtime_data.data
    await push(hass, entry, playing=[GAME])
    data._sessions = {"7": next(iter(data._sessions.values()))}
    events = []
    data.listen_news(lambda _, k, e: events.append(k))
    current = player(1)
    if not same:
        current["since"] = NOW
    await push(hass, entry, playing=[current])
    assert events == ([] if same else ["ended", "started"])


@pytest.mark.parametrize("timer_ends_first", [True, False])
async def test_timer_under_platform_game(
    hass: HomeAssistant, entry, timer_ends_first
) -> None:
    """The server hides the timer row when the platform already shows its game."""
    events = []
    entry.runtime_data.data.listen_news(lambda _, k, e: events.append((k, e)))
    both = [player(1), player(2)]
    await push(hass, entry, playing=both)
    await push(hass, entry, playing=both, timer=TIMER)
    sensor = hass.states.get("sensor.vestigo_now_playing")
    assert len(sensor.attributes["players"]) == 2
    assert sensor.attributes["timer_id"] == TIMER["id"]
    assert events[-1][1]["timer_id"] == TIMER["id"]
    assert events[-1][1]["account_id"] is None
    paused = {**TIMER, "paused": True, "minutes": 17}
    await push(hass, entry, playing=both, timer=paused)
    await push(hass, entry, playing=both, timer=TIMER)
    assert len(events) == 3
    if timer_ends_first:
        await push(hass, entry, playing=both)
        assert events[-1][1]["timer_id"] == TIMER["id"]
    else:
        await push(hass, entry, playing=[{**GAME, "timer": True}], timer=TIMER)
        assert len(events) == 5
    await push(hass, entry)
    assert len(events) == 6
    assert [k for k, e in events if e["timer"]] == ["started", "ended"]


async def test_timer_does_not_hold_a_player(hass: HomeAssistant, entry) -> None:
    """A paused timer belongs only to its own session."""
    events = []
    entry.runtime_data.data.listen_news(lambda *e: events.append(e))
    timed = {**GAME, "timer": True}
    await push(hass, entry, playing=[timed, player(1)], timer=TIMER)
    players = hass.states.get("sensor.vestigo_now_playing").attributes["players"]
    assert [p["timer_id"] for p in players] == [TIMER["id"], None]
    assert [p["game_id"] for p in players] == [7, 7]
    await push(hass, entry, timer={**TIMER, "paused": True, "minutes": 19})
    assert events[-1][1] == "ended"
    assert events[-1][2]["account_id"] == 1
    await push(hass, entry, playing=[timed], timer={**TIMER, "id": "timer-b"})
    assert [(kind, e["timer_id"]) for _, kind, e in events if e["timer"]] == [
        ("started", "timer-a"),
        ("ended", "timer-a"),
        ("started", "timer-b"),
    ]
    assert events[-2][2]["minutes"] == 19


async def test_both_players_expire(hass: HomeAssistant, entry, freezer) -> None:
    """An interrupted connection ends each session exactly once."""
    events = []
    entry.runtime_data.data.listen_news(lambda _, k, e: events.append((k, e)))
    await push(hass, entry, playing=[player(1), player(2)])
    freezer.tick(timedelta(minutes=26))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await push(hass, entry)
    assert [e["account_id"] for k, e in events if k == "ended"] == [1, 2]


@pytest.mark.parametrize("action", ["pause", "resume", "stop", "discard"])
async def test_timer_identity(
    hass: HomeAssistant, server: Server, entry, action
) -> None:
    """A delayed action cannot affect a replacement, even on the same game."""
    call = hass.services.async_call
    path = f"timer/{action}"
    extra = {"minutes": 37} if action == "stop" else {}
    with pytest.raises(ServiceValidationError, match="No timer"):
        await call("vestigo", f"{action}_timer", extra, blocking=True)
    assert server.did(path) == []
    await push(hass, entry, timer=TIMER)
    await call("vestigo", f"{action}_timer", extra, blocking=True)
    assert server.did(path) == [{"id": "timer-a", **extra}]
    await push(hass, entry, timer={**TIMER, "id": "timer-b"})
    with pytest.raises(ServiceValidationError, match="changed"):
        await call(
            "vestigo",
            f"{action}_timer",
            {**extra, "timer_id": "timer-a"},
            blocking=True,
        )
    assert len(server.did(path)) == 1
    await call(
        "vestigo",
        f"{action}_timer",
        {**extra, "timer_id": "timer-b"},
        blocking=True,
    )
    assert server.did(path)[-1] == {"id": "timer-b", **extra}
    assert server.did("timer") == []


async def test_discard_on_older_server(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """A server without guarded discard must never get the old delete request."""
    await push(hass, entry, timer=TIMER)
    server.fail["homeassistant/timer/discard"] = VestigoTooOldError("Not found")
    with pytest.raises(ServiceValidationError, match="Update the Vestigo server"):
        await hass.services.async_call("vestigo", "discard_timer", {}, blocking=True)
    assert server.did("timer/discard") == [{"id": TIMER["id"]}]
    assert server.did("timer") == []


async def test_conflict_refreshes_once(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """Read the replacement after a refusal without retrying the command."""
    await push(hass, entry, timer=TIMER)
    server.now["timer"] = {**TIMER, "id": "timer-b"}
    server.fail["homeassistant/timer/stop"] = VestigoError("Changed", "timer_changed")
    with pytest.raises(ServiceValidationError, match="Changed"):
        await hass.services.async_call("vestigo", "stop_timer", {}, blocking=True)
    assert entry.runtime_data.data.timer["id"] == "timer-b"
    assert server.did("timer/stop") == [{"id": "timer-a"}]


async def test_player_buttons(hass: HomeAssistant, server: Server, entry) -> None:
    """The media player acts on the shown timer and never an unrelated one."""
    target = {"entity_id": "media_player.vestigo_player"}
    for button, action in [("pause", "pause"), ("play", "resume"), ("stop", "stop")]:
        paused = button == "play"
        await push(
            hass,
            entry,
            timer={**TIMER, "paused": paused},
            playing=[] if paused else [{**GAME, "timer": True}],
        )
        await hass.services.async_call(
            "media_player", f"media_{button}", target, blocking=True
        )
        assert server.did(f"timer/{action}") == [{"id": "timer-a"}]
    await push(hass, entry, playing=[GAME], timer={**TIMER, "paused": True})
    player = hass.states.get("media_player.vestigo_player")
    assert player.state == "playing"
    assert player.attributes["media_position"] == 1800


async def test_slow_poll_cannot_replace_a_push(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """A response requested before the webhook must not undo it."""
    hub = entry.runtime_data

    async def late():
        await hub._received(hass, hub.webhook_id, request)
        return {**STATE, "timer": TIMER, "playing": [GAME]}

    request = AsyncMock()
    request.content_length = 100
    request.json.return_value = {**STATE, "timer": {**TIMER, "id": "timer-b"}}
    with patch.object(hub.client, "state", late):
        await hub.async_refresh()
    assert hub.data.timer["id"] == "timer-b"
    assert hub.data.playing == []
    await hass.services.async_call("vestigo", "pause_timer", {}, blocking=True)
    assert server.did("timer/pause") == [{"id": "timer-b"}]


async def test_unordered_webhooks_keep_newer_timer(hass: HomeAssistant, entry) -> None:
    """The older push may finish reading its body after the next one."""
    hub = entry.runtime_data
    newer = AsyncMock(content_length=100)
    newer.json.return_value = {**STATE, "timer": {**TIMER, "id": "timer-b"}}

    async def old_body():
        await hub._received(hass, hub.webhook_id, newer)
        return {**STATE, "timer": TIMER}

    older = AsyncMock(content_length=100)
    older.json.side_effect = old_body
    response = await hub._received(hass, hub.webhook_id, older)
    assert response.status == 200
    assert hub.data.timer["id"] == "timer-b"


async def test_webhook_finishes_after_unload(hass: HomeAssistant, entry) -> None:
    """A disconnected entry must not publish events or accept another action."""
    hub = entry.runtime_data
    before = hub.data.received

    async def delayed():
        await hass.config_entries.async_unload(entry.entry_id)
        return {**STATE, "timer": TIMER, "playing": [GAME]}

    request = AsyncMock(content_length=100)
    request.json.side_effect = delayed
    response = await hub._received(hass, hub.webhook_id, request)
    assert response.status == 410
    assert hub.data.received == before
    with pytest.raises(VestigoError, match="disconnected"):
        await hub.async_call("POST", "sync")


async def test_burst_shares_one_follow_up(hass: HomeAssistant, entry) -> None:
    """Read once after the burst. The blocked poll cannot restore the previous timer."""
    hub = entry.runtime_data
    waiting = asyncio.Event()
    release = asyncio.Event()
    calls = 0
    active = 0

    async def state():
        nonlocal calls, active
        active += 1
        calls += 1
        assert active == 1
        if calls == 1:
            waiting.set()
            await release.wait()
        active -= 1
        return {**STATE, "timer": {**TIMER, "id": f"timer-{calls}"}}

    with patch.object(hub.client, "state", state):
        first = hass.async_create_task(hub.async_refresh())
        await waiting.wait()
        rest = [hass.async_create_task(hub.async_refresh()) for _ in range(49)]
        await asyncio.sleep(0)
        release.set()
        await asyncio.gather(first, *rest)
        assert calls == 2
        assert hub.data.timer["id"] == "timer-2"
        await hub.async_refresh()
        assert calls == 3
        assert hub.data.timer["id"] == "timer-3"


async def test_actions(hass: HomeAssistant, server: Server, entry) -> None:
    """They reach the server, and a refusal is shown in its words."""
    act = hass.services.async_call
    await act("vestigo", "start_timer", {"game": "quest"}, blocking=True)
    assert server.did("timer/start") == [{"game": "quest", "anyway": False}]
    await act("vestigo", "update_game", {"game_id": 7, "rating": 8.5}, blocking=True)
    assert server.did("games") == [{"game_id": 7, "rating": 8.5}]
    ended = "2026-05-04 20:00:00+02:00"
    await act(
        "vestigo",
        "log_play",
        {"game": "quest", "minutes": 30, "ended_at": ended},
        blocking=True,
    )
    assert server.did("sessions")[0]["ended_at"] == "2026-05-04T18:00:00+00:00"
    found = await act(
        "vestigo", "find_game", {"query": "q"}, blocking=True, return_response=True
    )
    assert found["games"][0]["game_id"] == 7
    for wrong in ({}, {"game": "quest"}):
        with pytest.raises(ServiceValidationError):
            await act("vestigo", "update_game", wrong, blocking=True)
    server.fail["homeassistant/timer/start"] = VestigoError("No", "changes_off")
    with pytest.raises(ServiceValidationError, match="does not let Home Assistant"):
        await act("vestigo", "start_timer", {"game": "quest"}, blocking=True)
    server.fail["homeassistant/timer/start"] = VestigoError("Several games match")
    with pytest.raises(ServiceValidationError, match="Several games match"):
        await act("vestigo", "start_timer", {"game": "quest"}, blocking=True)


async def test_link_cannot_act(hass: HomeAssistant, server: Server) -> None:
    """A private link only shows."""
    entry = MockConfigEntry(domain="vestigo", data={"webhook_id": "h"})
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    with pytest.raises(ServiceValidationError, match="needs a Vestigo server"):
        await hass.services.async_call("vestigo", "sync", {}, blocking=True)


async def test_triggers_and_conditions(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """An automation built from them runs for what it asks, and for nothing else."""
    ran = async_capture_events(hass, "ran")

    def auto(name: str, trigger: dict[str, Any], *conditions: Any) -> dict[str, Any]:
        event_data = {"which": name, "title": "{{ trigger.title }}"}
        return {
            "alias": name,
            "triggers": [trigger],
            "conditions": list(conditions),
            "actions": [{"event": "ran", "event_data": event_data}],
        }

    started = "vestigo.game_started"
    long = {"minutes": 60, "period": "today"}
    much = {"minutes": 91, "period": "today"}
    config = [
        auto("any", {"trigger": started}),
        auto("quest", {"trigger": started, "options": {"game": "QUEST"}}),
        auto("other", {"trigger": started, "options": {"game": "racer"}}),
        auto("rare", {"trigger": "vestigo.trophy_unlocked", "options": {"rarity": 5}}),
        auto("rarer", {"trigger": "vestigo.trophy_unlocked", "options": {"rarity": 4}}),
        auto(
            "enough",
            {"trigger": started},
            {"condition": "vestigo.played_at_least", "options": long},
            {"condition": "vestigo.is_playing", "options": {"platform": "steam"}},
        ),
        auto(
            "too much",
            {"trigger": started},
            {"condition": "vestigo.played_at_least", "options": much},
        ),
    ]
    assert await async_setup_component(hass, automation.DOMAIN, {"automation": config})
    await hass.async_block_till_done()
    await push(hass, entry, playing=[GAME], news=[TROPHY])
    assert sorted(e.data["which"] for e in ran) == ["any", "enough", "quest", "rare"]
    assert ran[0].data["title"] == "Example Quest"


@pytest.mark.parametrize("separate_row", [True, False])
async def test_queued_automation(hass: HomeAssistant, entry, separate_row) -> None:
    """The same automation can match each start and end, even in one push."""
    ran = async_capture_events(hass, "runs")
    event = {
        "event": "runs",
        "event_data": {
            "kind": "{{ trigger.kind }}",
            "key": "{{ trigger.session_key or trigger.timer_id }}",
            "library": "{{ trigger.config_entry_id }}",
        },
    }
    rule = {
        "alias": "Every play",
        "mode": "queued",
        "triggers": [
            {"trigger": "vestigo.game_started"},
            {"trigger": "vestigo.session_ended"},
        ],
        "actions": [event],
    }
    assert await async_setup_component(hass, automation.DOMAIN, {"automation": [rule]})
    await hass.async_block_till_done()
    rows = [{**GAME, "timer": True}] if separate_row else []
    await push(hass, entry, playing=[player(1), player(2), *rows], timer=TIMER)
    assert len(ran) == 3
    await push(hass, entry, playing=[player(2), *rows], timer=TIMER)
    await push(hass, entry)
    assert {e.data["library"] for e in ran} == {entry.entry_id}
    assert [(e.data["kind"], e.data["key"]) for e in ran] == [
        ("started", "play-1"),
        ("started", "play-2"),
        ("started", "timer-a"),
        ("ended", "play-1"),
        ("ended", "play-2"),
        ("ended", "timer-a"),
    ]


async def test_same_ids_in_two_libraries(
    hass: HomeAssistant, server: Server, entry
) -> None:
    """Two local account IDs, game IDs and timer IDs can all coincide."""
    other = MockConfigEntry(
        domain="vestigo",
        title="Second",
        unique_id="second",
        data={**entry.data, "webhook_id": "other", "url": "http://example.org"},
    )
    other.add_to_hass(hass)
    server.now["id"] = "second"
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    events = []
    timed = {**GAME, "timer": True}
    for home in (entry, other):
        home.runtime_data.data.listen_news(lambda _, k, e: events.append(e))
        await push(
            hass, home, id=home.unique_id, playing=[player(1), timed], timer=TIMER
        )
    assert [e["config_entry_id"] for e in events] == [
        entry.entry_id,
        entry.entry_id,
        other.entry_id,
        other.entry_id,
    ]
    call = hass.services.async_call
    with pytest.raises(ServiceValidationError):
        await call("vestigo", "pause_timer", {"timer_id": TIMER["id"]}, blocking=True)
    assert server.did("timer/pause") == []
    target = {key: events[-1][key] for key in ("config_entry_id", "timer_id")}
    with patch.object(entry.runtime_data, "async_call") as wrong:
        await call("vestigo", "pause_timer", target, blocking=True)
        wrong.assert_not_called()
    assert server.did("timer/pause") == [{"id": TIMER["id"]}]


async def test_voice(hass: HomeAssistant, server: Server) -> None:
    """Assist answers, in words that can be spoken."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    assert await async_setup_component(hass, "intent", {})
    entry = await connect(hass)

    async def ask(text: str) -> str:
        answer = await hass.services.async_call(
            "conversation",
            "process",
            {"text": text, "language": "en"},
            blocking=True,
            return_response=True,
        )
        return answer["response"]["speech"]["plain"]["speech"]

    assert await ask("how long did I play today") == (
        "You played 1 hour and 30 minutes today."
    )
    assert await ask("What game should I play?") == "How about Example Saga?"
    assert await ask("start the game timer for Example Quest") == (
        "The timer is on for Example Quest."
    )
    assert server.did("timer/start") == [{"game": "Example Quest"}]
    await push(hass, entry, playing=[player(1), player(2)])
    assert await ask("What am I playing?") == "2 people are playing Example Quest."
    timed = {**GAME, "timer": True}
    await push(hass, entry, playing=[timed, player(1)], timer=TIMER)
    assert await ask("What am I playing?") == "Example Quest is being played."
    await push(hass, entry, timer=TIMER)
    assert await ask("stop the game timer") == (
        "Saved 1 hour and 15 minutes of Example Quest."
    )
    assert server.did("timer/stop") == [{"id": TIMER["id"]}]
    answer = await intent.async_handle(
        hass, "test", "VestigoPlayed", {"period": {"value": "week"}}
    )
    assert answer.speech["plain"]["speech"] == (
        "You played 10 hours in the last seven days."
    )


# ---------- what needs you ----------


async def test_repairs(hass: HomeAssistant, server: Server, entry, hass_client) -> None:
    """A sign-in that ended, and which game it was, answered from the repair."""
    issues = ir.async_get(hass)
    account = {**STATE["accounts"][0], "ok": False}
    await push(hass, entry, accounts=[account], plays=[PLAY])
    assert issues.async_get_issue("vestigo", f"{entry.entry_id}_account_1")
    which = f"{entry.entry_id}_play_{PLAY['id']}"
    assert issues.async_get_issue("vestigo", which)
    assert hass.states.get("event.vestigo_question").attributes["play_id"] == PLAY["id"]

    assert await async_setup_component(hass, "repairs", {})
    web = await hass_client()
    res = await web.post(
        "/api/repairs/issues/fix", json={"handler": "vestigo", "issue_id": which}
    )
    flow = await res.json()
    assert flow["step_id"] == "game"
    server.now |= {"plays": [], "accounts": deepcopy(STATE["accounts"])}
    res = await web.post(
        f"/api/repairs/issues/fix/{flow['flow_id']}", json={"game": "id:9"}
    )
    assert (await res.json())["type"] == "create_entry"
    assert server.did(f"plays/{PLAY['id']}") == [{"game_id": 9}]
    await hass.async_block_till_done()
    assert issues.async_get_issue("vestigo", which) is None
    assert issues.async_get_issue("vestigo", f"{entry.entry_id}_account_1") is None


# ---------- consoles ----------


def console(**data: Any) -> dict[str, Any]:
    """Return a console as an entry keeps it."""
    return {
        "subentries_data": [
            ConfigSubentryData(
                data=data, subentry_type="console", title="Desk PC", unique_id=None
            )
        ]
    }


@pytest.mark.parametrize("first", [1, 2])
async def test_shared_meter(
    hass: HomeAssistant, server: Server, freezer, first
) -> None:
    """The same plug supplies just one total for two players on one game."""
    freezer.move_to(NOW)
    kwh = {"unit_of_measurement": "kWh"}
    hass.states.async_set("sensor.plug", "120")
    hass.states.async_set("sensor.meter", "10", kwh)
    options = {
        "entity_id": "sensor.plug",
        "console": "pc",
        "energy_entity": "sensor.meter",
    }
    entry = await connect(hass, **console(**options, watts=30))
    await push(hass, entry, playing=[player(1)])
    hass.states.async_set("sensor.meter", "10.2", kwh)
    await push(hass, entry, playing=[player(1), player(2)])
    hass.states.async_set("sensor.meter", "10.5", kwh)
    await push(hass, entry, playing=[player(3 - first)])
    hass.states.async_set("sensor.meter", "10.8", kwh)
    await push(hass, entry)
    energy = entry.runtime_data.data.energy
    assert energy["total"] == pytest.approx(0.8)
    assert energy["games"]["7"]["kwh"] == pytest.approx(0.8)
    assert len(energy["games"]) == 1


async def test_expired_meter(hass: HomeAssistant, server: Server, freezer) -> None:
    """A plug used while offline cannot tell how much either player used."""
    freezer.move_to(NOW)
    kwh = {"unit_of_measurement": "kWh"}
    hass.states.async_set("sensor.plug", "120")
    hass.states.async_set("sensor.meter", "10", kwh)
    options = {
        "entity_id": "sensor.plug",
        "console": "pc",
        "energy_entity": "sensor.meter",
    }
    entry = await connect(hass, **console(**options, watts=30))
    await push(hass, entry, playing=[player(1), player(2)])
    data = entry.runtime_data.data
    events = []
    data.listen_news(lambda _, k, e: events.append((k, e)))
    freezer.tick(timedelta(hours=8))
    hass.states.async_set("sensor.meter", "100", kwh)
    data.receive(STATE)
    assert [(k, e["minutes"]) for k, e in events] == [("ended", 30), ("ended", 30)]
    assert all("energy_kwh" not in e for _, e in events)
    assert data.energy["total"] == 0


async def test_console_and_energy(hass: HomeAssistant, server: Server, freezer) -> None:
    """A plug says on at once and off once it stays off; its meter gives each game's share."""
    freezer.move_to(NOW)
    kwh = {"unit_of_measurement": "kWh"}
    hass.states.async_set("sensor.plug", "3")
    hass.states.async_set("sensor.meter", "10.0", kwh)
    options = {
        "entity_id": "sensor.plug",
        "console": "pc",
        "energy_entity": "sensor.meter",
    }
    entry = await connect(hass, **console(**options, watts=30))
    settle = {"wait_background_tasks": True}
    assert [d["state"] for d in server.did("device")] == ["off"]
    hass.states.async_set("sensor.plug", "120")
    await hass.async_block_till_done(**settle)
    hass.states.async_set("sensor.plug", "130")
    await hass.async_block_till_done(**settle)
    assert [d["state"] for d in server.did("device")] == ["off", "on"]
    await push(hass, entry, playing=[GAME])
    hass.states.async_set("sensor.meter", "10.5", kwh)
    await push(hass, entry)
    assert float(value(hass, "sensor.vestigo_gaming_energy")) == 0.5
    ended = hass.states.get("event.vestigo_session").attributes
    assert ended["energy_kwh"] == 0.5
    assert "meter" not in ended
    # a dip is no end
    hass.states.async_set("sensor.plug", "2")
    await hass.async_block_till_done(**settle)
    hass.states.async_set("sensor.plug", "120")
    await hass.async_block_till_done(**settle)
    freezer.tick(timedelta(seconds=100))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(**settle)
    assert len(server.did("device")) == 2
    hass.states.async_set("sensor.plug", "unavailable")
    hass.states.async_set("sensor.plug", "2")
    await hass.async_block_till_done(**settle)
    went = hass.states.get("sensor.plug").last_changed
    freezer.tick(timedelta(seconds=100))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(**settle)
    assert server.did("device")[-1]["state"] == "off"
    assert server.did("device")[-1]["at"] == went.isoformat()


async def test_add_console(hass: HomeAssistant, server: Server, entry) -> None:
    """Through its own screen, and the same device only once."""
    hass.states.async_set("switch.n64", "off", {"friendly_name": "Old console"})
    kind = (entry.entry_id, "console")
    new = {"entity_id": "switch.n64", "console": "n64", "watts": 15}
    for expected in ("create_entry", "form"):
        flow = await hass.config_entries.subentries.async_init(
            kind, context={"source": "user"}
        )
        done = await hass.config_entries.subentries.async_configure(
            flow["flow_id"], new
        )
        await hass.async_block_till_done(wait_background_tasks=True)
        assert done["type"] == expected
    assert done["errors"] == {"entity_id": "already_watched"}
    assert [s.title for s in entry.subentries.values()] == ["Old console"]
    hass.states.async_set("switch.n64", "on")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert server.did("device")[-1]["console"] == "n64"
    assert server.did("device")[-1]["state"] == "on"


# ---------- history, captures, the report ----------


async def test_calendar(hass: HomeAssistant, server: Server, entry) -> None:
    """Releases on their day."""
    answer = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.vestigo_games",
            "start_date_time": "2026-05-31 00:00:00",
            "end_date_time": "2026-06-03 00:00:00",
        },
        blocking=True,
        return_response=True,
    )
    (event,) = answer["calendar.vestigo_games"]["events"]
    assert (event["start"], event["summary"]) == ("2026-06-01", "Example II comes out")


async def test_captures(hass: HomeAssistant, server: Server, entry) -> None:
    """Games, then captures, each with a link that carries no key."""
    from homeassistant.components import media_source

    root = await media_source.async_browse_media(hass, "media-source://vestigo")
    assert [c.title for c in root.children] == ["Example Quest"]
    game = await media_source.async_browse_media(
        hass, root.children[0].media_content_id
    )
    assert [c.media_class for c in game.children] == ["image", "video"]
    assert "authSig" in game.children[0].thumbnail
    media = await media_source.async_resolve_media(
        hass, game.children[1].media_content_id, None
    )
    assert media.mime_type == "video/mp4"
    assert media.url == f"/api/vestigo/{entry.entry_id}/media/{CAPTURE}"


async def test_diagnostics(hass: HomeAssistant, server: Server, entry) -> None:
    """Nothing secret, and no names."""
    from custom_components.vestigo.diagnostics import (
        async_get_config_entry_diagnostics,
    )

    await push(hass, entry, playing=[GAME], news=[TROPHY], plays=[PLAY])
    text = str(await async_get_config_entry_diagnostics(hass, entry))
    for secret in ("secret", "hook'", "192.168", "Example", "First Steps", "Mine"):
        assert secret not in text


async def test_removed(hass: HomeAssistant, server: Server, entry) -> None:
    """The server hears of it, so its key ends."""
    await hass.config_entries.async_remove(entry.entry_id)
    assert ("DELETE", "homeassistant/link", None) in server.asked


async def test_history(recorder_mock, hass: HomeAssistant, server: Server) -> None:
    """The days of before are there for Home Assistant's graphs, under a name that stays."""
    from pytest_homeassistant_custom_component.components.recorder.common import (
        async_wait_recording_done,
    )

    from homeassistant.components.recorder.statistics import statistics_during_period
    from homeassistant.util import dt as dt_util

    entry = await connect(hass)
    await async_wait_recording_done(hass)
    assert entry.data["statistic"] == "hours_played"
    name = "vestigo:hours_played"
    since = dt_util.as_utc(dt_util.parse_datetime("2026-05-01T00:00:00"))
    rows = await hass.async_add_executor_job(
        statistics_during_period, hass, since, None, {name}, "day", None, {"change"}
    )
    assert rows[name][0]["change"] == 1


async def test_history_kept_when_link_removed(
    recorder_mock, hass: HomeAssistant, server: Server
) -> None:
    """A private link has no history, so removing it leaves the server's alone."""
    from pytest_homeassistant_custom_component.components.recorder.common import (
        async_wait_recording_done,
    )

    from homeassistant.components.recorder.statistics import get_last_statistics

    async def kept() -> bool:
        await async_wait_recording_done(hass)
        name = "vestigo:hours_played"
        return name in await hass.async_add_executor_job(
            get_last_statistics, hass, 1, name, False, {"sum"}
        )

    entry = await connect(hass)
    link = MockConfigEntry(domain="vestigo", data={"webhook_id": "h"})
    link.add_to_hass(hass)
    await hass.config_entries.async_setup(link.entry_id)
    assert await kept()

    await hass.config_entries.async_remove(link.entry_id)
    assert await kept()

    await hass.config_entries.async_remove(entry.entry_id)
    assert not await kept()


async def test_history_corrections(recorder_mock, entry) -> None:
    """Moving the first play or removing every play also corrects old days."""
    from custom_components.vestigo.statistics import DailyHours

    hub = entry.runtime_data
    with (
        patch.object(hub.client, "days", new_callable=AsyncMock) as days,
        patch(
            "homeassistant.components.recorder.statistics.async_add_external_statistics"
        ) as submit,
    ):
        days.return_value = [{"day": "2026-05-01", "minutes": 90}]
        await DailyHours(hub).send()
        assert hub.data._saved()["hours_from"] == "2026-05-01"

        hours = DailyHours(hub)
        days.return_value = [{"day": "2026-05-03", "minutes": 90}]
        await hours.send()
        rows = submit.call_args.args[2]
        assert [row["state"] for row in rows[:3]] == [0, 0, 1.5]
        assert rows[-1]["sum"] == 1.5

        days.return_value = []
        await hours.send()
        rows = submit.call_args.args[2]
        assert len(rows) >= 3
        assert all(row["state"] == row["sum"] == 0 for row in rows)
        await hours.send()
        assert submit.call_count == 3


async def test_history_incomplete_or_failed(recorder_mock, entry) -> None:
    """Leave good history intact on bad input and retry a failed submission."""
    from custom_components.vestigo.statistics import DailyHours

    hub = entry.runtime_data
    hours = DailyHours(hub)
    with (
        patch.object(hub.client, "days", new_callable=AsyncMock) as days,
        patch(
            "homeassistant.components.recorder.statistics.async_add_external_statistics"
        ) as submit,
    ):
        valid = {"day": "2026-05-01", "minutes": 60}
        for bad in (
            valid,
            {"day": "2026-05-32", "minutes": 1},
            {"day": "2026-05-02", "minutes": -1},
            {"day": "2026-05-02", "minutes": True},
            {"day": "2026-05-02"},
        ):
            days.return_value = [valid, bad]
            await hours.send()
        submit.assert_not_called()

        days.return_value = [valid]
        submit.side_effect = RuntimeError("Recorder unavailable")
        with pytest.raises(RuntimeError, match="Recorder unavailable"):
            await hours.send()
        submit.side_effect = None
        await hours.send()
        assert submit.call_count == 2
        assert submit.call_args.args[2][-1]["sum"] == 1
