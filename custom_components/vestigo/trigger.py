"""Triggers of their own: a game starts, a session ends, a trophy, a finished game, a question."""

from __future__ import annotations

from typing import Any

from homeassistant.const import CONF_OPTIONS
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.trigger import Trigger, TriggerActionRunner, TriggerConfig
from homeassistant.helpers.typing import ConfigType

from .compat import vol
from .const import (
    EVENT_NEWS,
    EVENT_QUESTION,
    EVENT_SESSION,
    EVENT_TROPHY,
    SESSION_ENDED,
    SESSION_STARTED,
    SIGNAL_HAPPENED,
)

GAME = {vol.Optional("game"): cv.string}
PLATFORM = {vol.Optional("platform"): cv.string}
_RARE = vol.All(vol.Coerce(float), vol.Range(min=0, max=100))


def named(wanted: str | None, name: str | None) -> bool:
    """Whether a name is the one asked for: part of it will do, in any case."""
    return not wanted or wanted.casefold().strip() in (name or "").casefold()


class VestigoTrigger(Trigger):
    """Something happened that Vestigo tells."""

    what: str
    kinds: tuple[str, ...]
    says: str
    options: dict[Any, Any] = {}

    @classmethod
    async def async_validate_config(
        cls, hass: HomeAssistant, config: ConfigType
    ) -> ConfigType:
        """Check the options."""
        checked: ConfigType = vol.Schema(
            {vol.Optional(CONF_OPTIONS, default=dict): cls.options}
        )(config)
        return checked

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        """Take the options."""
        super().__init__(hass, config)
        self._options = config.options or {}

    def wanted(self, kind: str, about: dict[str, Any]) -> bool:
        """Whether this is one to act on."""
        return (
            kind in self.kinds
            and named(self._options.get("game"), about.get("title"))
            and named(self._options.get("platform"), about.get("platform"))
        )

    async def async_attach_runner(
        self, run_action: TriggerActionRunner, did_not_trigger: Any = None
    ) -> CALLBACK_TYPE:
        """Listen."""

        @callback
        def happened(what: str, kind: str, about: dict[str, Any]) -> None:
            if what == self.what and self.wanted(kind, about):
                title = about.get("title") or about.get("text") or about.get("name")
                run_action({"kind": kind, **about}, f"{self.says}: {title}")

        return async_dispatcher_connect(self._hass, SIGNAL_HAPPENED, happened)


class GameStarted(VestigoTrigger):
    """A game was started."""

    what, kinds, says = EVENT_SESSION, (SESSION_STARTED,), "game started"
    options = {**GAME, **PLATFORM}


class SessionEnded(VestigoTrigger):
    """A game was stopped."""

    what, kinds, says = EVENT_SESSION, (SESSION_ENDED,), "session ended"
    options = {**GAME, **PLATFORM, vol.Optional("minutes"): cv.positive_int}

    def wanted(self, kind: str, about: dict[str, Any]) -> bool:
        """Long enough, too."""
        return super().wanted(kind, about) and about["minutes"] >= self._options.get(
            "minutes", 0
        )


class TrophyUnlocked(VestigoTrigger):
    """A trophy or achievement was unlocked."""

    what, kinds, says = EVENT_TROPHY, ("unlocked",), "trophy unlocked"
    options = {**GAME, **PLATFORM, vol.Optional("rarity"): _RARE}

    def wanted(self, kind: str, about: dict[str, Any]) -> bool:
        """Rare enough, too: one whose rarity isn't known is not called rare."""
        most, rarity = self._options.get("rarity"), about.get("rarity")
        return super().wanted(kind, about) and (
            most is None or (rarity is not None and rarity <= most)
        )


class GameFinished(VestigoTrigger):
    """A game was beaten or completed."""

    what, kinds, says = EVENT_NEWS, ("beaten", "completed"), "game finished"
    options = dict(GAME)


class MilestoneReached(VestigoTrigger):
    """A milestone was reached."""

    what, kinds, says = EVENT_NEWS, ("milestone",), "milestone reached"


class GameReleased(VestigoTrigger):
    """A game on the wishlist comes out."""

    what, kinds, says = EVENT_NEWS, ("release_today",), "game released"
    options = {
        **GAME,
        vol.Optional("when", default="today"): vol.In(["today", "tomorrow"]),
    }

    def wanted(self, kind: str, about: dict[str, Any]) -> bool:
        """On the day, or the day before."""
        return kind == f"release_{self._options.get('when', 'today')}" and named(
            self._options.get("game"), about.get("title")
        )


class PlayWaiting(VestigoTrigger):
    """A console was on, and Vestigo asks which game it was."""

    what, kinds, says = EVENT_QUESTION, ("asked",), "which game was it"


TRIGGERS: dict[str, type[Trigger]] = {
    "game_started": GameStarted,
    "session_ended": SessionEnded,
    "trophy_unlocked": TrophyUnlocked,
    "game_finished": GameFinished,
    "milestone_reached": MilestoneReached,
    "game_released": GameReleased,
    "play_waiting": PlayWaiting,
}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    """Return them."""
    return TRIGGERS
