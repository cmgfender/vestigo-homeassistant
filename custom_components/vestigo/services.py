"""The actions: the timer, logging play, a status or rating, and finding a game."""

from __future__ import annotations

from collections.abc import Callable, Coroutine
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .compat import vol
from .const import DOMAIN, STATUSES
from .errors import shown
from .hub import VestigoConfigEntry, VestigoHub

ENTRY = {vol.Optional("config_entry_id"): cv.string}
GAME = {
    vol.Exclusive("game", "which"): vol.All(cv.string, vol.Length(min=1, max=200)),
    vol.Exclusive("game_id", "which"): cv.positive_int,
}
_MINUTES = vol.All(vol.Coerce(int), vol.Range(min=1, max=10080))


@callback
def async_get_hub(hass: HomeAssistant, entry_id: str | None = None) -> VestigoHub:
    """Return the server an action is for: the only one, or the one named."""
    entries: list[VestigoConfigEntry] = [
        e
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED and e.runtime_data.client
    ]
    if entry_id is not None:
        entries = [e for e in entries if e.entry_id == entry_id]
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="no_server"
        )
    if len(entries) > 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="which_server"
        )
    return entries[0].runtime_data


def _game(data: dict[str, Any]) -> dict[str, Any]:
    found: dict[str, Any] = {k: data[k] for k in ("game", "game_id") if k in data}
    if not found:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="which_game"
        )
    return found


def _start(data: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    return "POST", "timer/start", {**_game(data), "anyway": data["anyway"]}


def _stop(data: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    return "POST", "timer/stop", {k: data[k] for k in ("minutes",) if k in data}


def _log(data: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    body = {**_game(data), "minutes": data["minutes"], "anyway": data["anyway"]}
    if "ended_at" in data:
        body["ended_at"] = dt_util.as_utc(data["ended_at"]).isoformat()
    if "note" in data:
        body["note"] = data["note"]
    return "POST", "sessions", body


def _update(data: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    change: dict[str, Any] = {k: data[k] for k in ("status", "rating") if k in data}
    if not change:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="nothing_to_change"
        )
    return "PATCH", "games", {**_game(data), **change}


def _answer(data: dict[str, Any]) -> tuple[str, str, dict[str, Any] | None]:
    path = f"plays/{data['play_id']}"
    if data["not_a_game"]:
        return "DELETE", path, None
    return "POST", path, {**_game(data), "anyway": data["anyway"]}


type Request = Callable[[dict[str, Any]], tuple[str, str, dict[str, Any] | None]]
ANYWAY = {vol.Optional("anyway", default=False): cv.boolean}
TIMER = {vol.Optional("timer_id"): vol.All(str, vol.Length(min=1, max=255))}

ACTIONS: dict[str, tuple[dict[Any, Any], Request]] = {
    "start_timer": ({**GAME, **ANYWAY}, _start),
    "pause_timer": (TIMER, lambda data: ("POST", "timer/pause", {})),
    "resume_timer": (TIMER, lambda data: ("POST", "timer/resume", {})),
    "stop_timer": ({**TIMER, vol.Optional("minutes"): _MINUTES}, _stop),
    "discard_timer": (TIMER, lambda data: ("POST", "timer/discard", {})),
    "log_play": (
        {
            **GAME,
            **ANYWAY,
            vol.Required("minutes"): _MINUTES,
            vol.Optional("ended_at"): cv.datetime,
            vol.Optional("note"): vol.All(cv.string, vol.Length(max=2000)),
        },
        _log,
    ),
    "update_game": (
        {
            **GAME,
            vol.Optional("status"): vol.In(STATUSES),
            vol.Optional("rating"): vol.All(
                vol.Coerce(float), vol.Range(min=0, max=10)
            ),
        },
        _update,
    ),
    "answer_play": (
        {
            **GAME,
            **ANYWAY,
            vol.Required("play_id"): cv.matches_regex(r"^[0-9a-f]{12}$"),
            vol.Optional("not_a_game", default=False): cv.boolean,
        },
        _answer,
    ),
    "sync": ({}, lambda data: ("POST", "sync", {})),
}


def _handler(
    request: Request,
) -> Callable[[ServiceCall], Coroutine[Any, Any, ServiceResponse]]:
    async def handle(call: ServiceCall) -> ServiceResponse:
        hub = async_get_hub(call.hass, call.data.get("config_entry_id"))
        method, path, body = request(dict(call.data))
        if "timer_id" in call.data:
            body = {**(body or {}), "id": call.data["timer_id"]}
        with shown():
            answer = await hub.async_call(method, path, body)
        return answer if call.return_response else None

    return handle


async def _find(call: ServiceCall) -> ServiceResponse:
    hub = async_get_hub(call.hass, call.data.get("config_entry_id"))
    assert hub.client
    with shown():
        return {"games": list(await hub.client.games(call.data["query"]))}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register them."""
    for name, (fields, request) in ACTIONS.items():
        hass.services.async_register(
            DOMAIN,
            name,
            _handler(request),
            schema=vol.Schema({**fields, **ENTRY}),
            supports_response=SupportsResponse.OPTIONAL,
        )
    hass.services.async_register(
        DOMAIN,
        "find_game",
        _find,
        schema=vol.Schema(
            {
                vol.Required("query"): vol.All(cv.string, vol.Length(min=1, max=200)),
                **ENTRY,
            }
        ),
        supports_response=SupportsResponse.ONLY,
    )
