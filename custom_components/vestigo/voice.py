"""What Assist can be asked about your games, and what it answers."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_when_setup

from .api import VestigoError
from .const import LOGGER
from .errors import shown
from .services import async_get_hub

TODAY, WEEK, YEAR, TOTAL = "today", "week", "year", "total"


def spoken(minutes: float | None) -> str:
    """Return a length as it is said."""
    total = round(minutes or 0)
    hours, rest = divmod(total, 60)
    if hours >= 20:
        hours, rest = round(total / 60), 0
    parts = [
        f"{n:,} {word}{'' if n == 1 else 's'}"
        for n, word in ((hours, "hour"), (rest, "minute"))
        if n
    ]
    return " and ".join(parts) or "no time"


def played(hass: HomeAssistant, period: str) -> str:
    """How long was played."""
    data = async_get_hub(hass).data
    assert data.state
    if period == TODAY:
        minutes, when = data.today_minutes, "today"
    elif period == WEEK:
        minutes, when = data.state["week_minutes"], "in the last seven days"
    elif period == YEAR:
        minutes, when = data.state["year_minutes"], "this year"
    else:
        minutes, when = data.state["total_minutes"], "in all"
    if not round(minutes or 0):
        return f"You haven't played {when}."
    return f"You played {spoken(minutes)} {when}."


def now_playing(hass: HomeAssistant) -> str:
    """What is on."""
    data = async_get_hub(hass).data
    if playing := data.playing:
        names = list(dict.fromkeys(g["title"] for g in playing))
        accounts = {g["account_id"] for g in playing if g["account_id"] is not None}
        if len(names) == 1 and len(accounts) > 1:
            return f"{len(accounts)} people are playing {names[0]}."
        return (
            f"{' and '.join(names)} {'is' if len(names) == 1 else 'are'} being played."
        )
    if data.timer and data.timer["paused"]:
        return f"{data.timer['title']} is paused."
    return "Nothing is being played."


def up_next(hass: HomeAssistant) -> str:
    """What to play."""
    data = async_get_hub(hass).data
    game = data.state["up_next"] if data.state else None
    if not game:
        return "Vestigo has no suggestion yet."
    return f"How about {game['title']}?"


def next_release(hass: HomeAssistant) -> str:
    """What comes out."""
    data = async_get_hub(hass).data
    release = data.state["next_release"] if data.state else None
    if not release:
        return "No release is coming up on your wishlist."
    return f"{release['title']}, {release['about'] or release['on']}."


async def start_timer(hass: HomeAssistant, game: str) -> str:
    """Start on a game."""
    with shown():
        answer = await async_get_hub(hass).async_call(
            "POST", "timer/start", {"game": game}
        )
    return f"The timer is on for {answer.get('title') or game}."


async def stop_timer(hass: HomeAssistant) -> str:
    """Stop, and say what was saved."""
    with shown():
        answer = await async_get_hub(hass).async_call("POST", "timer/stop")
    if not answer.get("saved"):
        return "That was under a minute, so nothing was saved."
    session = answer["session"]
    return f"Saved {spoken(session['minutes'])} of {session['title']}."


type Answer = Callable[[HomeAssistant, dict[str, str]], str | Awaitable[str]]

SENTENCES: list[tuple[list[str], Answer]] = [
    (
        ["how (long|much) (did|have) I (play|played|game|gamed) today"],
        lambda hass, said: played(hass, TODAY),
    ),
    (
        [
            "how (long|much) (did|have) I (play|played|game|gamed) this week",
            "how (long|much) (did|have) I (play|played|game|gamed) in the last (7|seven) days",
        ],
        lambda hass, said: played(hass, WEEK),
    ),
    (
        ["how (long|much) (did|have) I (play|played|game|gamed) this year"],
        lambda hass, said: played(hass, YEAR),
    ),
    (
        ["(what|which) game (is on|is being played|am I playing)", "what am I playing"],
        lambda hass, said: now_playing(hass),
    ),
    (
        ["(what|which) game should I play [next]"],
        lambda hass, said: up_next(hass),
    ),
    (
        ["(what|which) game comes out next", "what is the next game to come out"],
        lambda hass, said: next_release(hass),
    ),
    (
        [
            "start (the|a|my) (game|play) timer (for|on) {game}",
            "[I am|I'm] start[ing] to play {game}",
        ],
        lambda hass, said: start_timer(hass, said["game"]),
    ),
    (
        ["stop (the|my) (game|play) timer", "I (am|have) stopped playing"],
        lambda hass, said: stop_timer(hass),
    ),
]


async def answered(hass: HomeAssistant, answer: Answer, said: dict[str, str]) -> str:
    """Return the answer, or what went wrong in words that can be spoken."""
    try:
        reply = answer(hass, said)
        return reply if isinstance(reply, str) else await reply
    except HomeAssistantError as err:
        return str(err)


@callback
def async_setup_sentences(hass: HomeAssistant) -> None:
    """Teach Assist the sentences, once it is there. They are in English."""

    async def teach(hass: HomeAssistant, _component: str) -> None:
        try:
            from homeassistant.components.conversation.agent_manager import (  # noqa: PLC0415
                get_agent_manager,
            )

            manager = get_agent_manager(hass)
            for sentences, answer in SENTENCES:

                async def reply(
                    _input: Any, result: Any, answer: Answer = answer
                ) -> str:
                    said = {
                        name: str(entity.value or entity.text).strip()
                        for name, entity in result.entities.items()
                    }
                    return await answered(hass, answer, said)

                manager.register_trigger(sentences, reply)
        except (ImportError, AttributeError, TypeError, VestigoError) as err:
            # (no public way to do this yet: without it the intents are still there)
            LOGGER.debug("Assist did not take the sentences: %s", err)

    async_when_setup(hass, "conversation", teach)
