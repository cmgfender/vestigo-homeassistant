"""Answering which game a console play was, from the repair itself."""

from __future__ import annotations

from typing import Any

from homeassistant.components.repairs import RepairsFlow
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import VestigoError
from .compat import vol
from .const import DOMAIN
from .hub import VestigoConfigEntry

NOT_A_GAME = "none"


class WhichGameFlow(RepairsFlow):
    """Pick the game, or type it."""

    def __init__(self, entry: VestigoConfigEntry | None, play_id: str) -> None:
        """Take the play."""
        self._entry = entry
        self._play_id = play_id

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> Any:
        """Start."""
        return await self.async_step_game(None)

    async def async_step_game(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult[Any, Any]:
        """Ask, and pass on the answer."""
        hub = getattr(self._entry, "runtime_data", None)
        state = hub.data.state if hub else None
        play = next(
            (p for p in (state["plays"] if state else []) if p["id"] == self._play_id),
            None,
        )
        if hub is None or play is None:
            return self.async_create_entry(data={})  # answered in the meantime
        errors: dict[str, str] = {}
        said = ""
        if user_input is not None:
            game = user_input["game"]
            path = f"plays/{self._play_id}"
            try:
                if game == NOT_A_GAME:
                    await hub.async_call("DELETE", path)
                elif game.startswith("id:"):
                    await hub.async_call("POST", path, {"game_id": int(game[3:])})
                else:
                    await hub.async_call("POST", path, {"game": game})
                return self.async_create_entry(data={})
            except VestigoError as err:
                errors["game"] = "refused"
                said = str(err)
        options = [
            SelectOptionDict(value=f"id:{g['game_id']}", label=g["title"])
            for g in play["games"]
        ]
        options.append(SelectOptionDict(value=NOT_A_GAME, label="It was not a game"))
        return self.async_show_form(
            step_id="game",
            data_schema=vol.Schema(
                {
                    vol.Required("game"): SelectSelector(
                        SelectSelectorConfig(
                            options=options,
                            custom_value=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    )
                }
            ),
            errors=errors,
            description_placeholders={
                "console": play["console"] or play["name"],
                "minutes": str(round(play["minutes"])),
                "error": said,
            },
        )


async def async_create_fix_flow(
    hass: HomeAssistant, issue_id: str, data: dict[str, Any] | None
) -> RepairsFlow:
    """Return the flow of a repair."""
    data = data or {}
    entry = hass.config_entries.async_get_entry(data.get("entry_id", ""))
    return WhichGameFlow(
        entry if entry and entry.domain == DOMAIN else None, data.get("play_id", "")
    )
