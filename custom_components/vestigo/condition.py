"""Conditions of their own: a game is on, and how much was played."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_OPTIONS
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.condition import Condition, ConditionConfig
from homeassistant.helpers.typing import ConfigType

from .compat import vol
from .const import DOMAIN
from .data import VestigoData
from .trigger import named


def _all(hass: HomeAssistant) -> list[VestigoData]:
    return [
        e.runtime_data.data
        for e in hass.config_entries.async_entries(DOMAIN)
        if e.state is ConfigEntryState.LOADED
    ]


class VestigoCondition(Condition):
    """Something about what was last heard."""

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

    def __init__(self, hass: HomeAssistant, config: ConditionConfig) -> None:
        """Take the options."""
        super().__init__(hass, config)
        self._home = hass
        self._options = config.options or {}

    def _async_check(self, **kwargs: Any) -> bool:
        return any(self.holds(data) for data in _all(self._home))

    def holds(self, data: VestigoData) -> bool:
        """Whether it is so."""
        raise NotImplementedError


class IsPlaying(VestigoCondition):
    """A game is being played."""

    options = {vol.Optional("game"): cv.string, vol.Optional("platform"): cv.string}

    def holds(self, data: VestigoData) -> bool:
        """Whether one of them is the one asked for."""
        return any(
            named(self._options.get("game"), g["title"])
            and named(self._options.get("platform"), g["platform"])
            for g in data.playing
        )


class PlayedAtLeast(VestigoCondition):
    """So much was played today or in the last seven days."""

    options = {
        vol.Required("minutes"): cv.positive_int,
        vol.Optional("period", default="today"): vol.In(["today", "week"]),
    }

    def holds(self, data: VestigoData) -> bool:
        """Whether it was that much."""
        if data.state is None:
            return False
        today = self._options.get("period", "today") == "today"
        played = data.today_minutes if today else data.state["week_minutes"]
        return (played or 0) >= self._options["minutes"]


CONDITIONS: dict[str, type[Condition]] = {
    "is_playing": IsPlaying,
    "played_at_least": PlayedAtLeast,
}


async def async_get_conditions(hass: HomeAssistant) -> dict[str, type[Condition]]:
    """Return them."""
    return CONDITIONS
