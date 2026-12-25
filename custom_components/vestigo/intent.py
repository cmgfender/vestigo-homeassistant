"""The same questions as intents: for a language model behind Assist, and sentences of your own."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, intent

from .compat import vol
from .const import DOMAIN
from .voice import (
    TODAY,
    TOTAL,
    WEEK,
    YEAR,
    next_release,
    now_playing,
    played,
    start_timer,
    stop_timer,
    up_next,
)

type Reply = Callable[[HomeAssistant, dict[str, Any]], str | Awaitable[str]]

INTENTS: list[tuple[str, str, dict[Any, Any], Reply]] = [
    (
        "VestigoPlayed",
        "Says how long the user played video games today, in the last week, this year or in all",
        {vol.Required("period"): vol.In([TODAY, WEEK, YEAR, TOTAL])},
        lambda hass, slots: played(hass, slots["period"]),
    ),
    (
        "VestigoNowPlaying",
        "Says which video game is being played now",
        {},
        lambda hass, slots: now_playing(hass),
    ),
    (
        "VestigoUpNext",
        "Suggests which video game from the user's library to play next",
        {},
        lambda hass, slots: up_next(hass),
    ),
    (
        "VestigoNextRelease",
        "Says which video game on the user's wishlist comes out next, and when",
        {},
        lambda hass, slots: next_release(hass),
    ),
    (
        "VestigoStartTimer",
        "Starts the play timer on a video game the user sits down to play",
        {vol.Required("game"): cv.string},
        lambda hass, slots: start_timer(hass, slots["game"]),
    ),
    (
        "VestigoStopTimer",
        "Stops the play timer and saves the time played",
        {},
        lambda hass, slots: stop_timer(hass),
    ),
]


class VestigoIntent(intent.IntentHandler):
    """One of them."""

    platforms = {DOMAIN}

    def __init__(
        self, kind: str, description: str, slots: dict[Any, Any], reply: Reply
    ) -> None:
        """Take its words."""
        self.intent_type = kind
        self.description = description
        self._slots = slots
        self._reply = reply

    @property
    def slot_schema(self) -> dict[Any, Any] | None:
        """What it needs to know."""
        return self._slots or None

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        """Answer."""
        slots = self.async_validate_slots(intent_obj.slots) if self._slots else {}
        reply = self._reply(intent_obj.hass, {k: v["value"] for k, v in slots.items()})
        response = intent_obj.create_response()
        response.async_set_speech(reply if isinstance(reply, str) else await reply)
        return response


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Register them."""
    for kind, description, slots, reply in INTENTS:
        intent.async_register(hass, VestigoIntent(kind, description, slots, reply))
