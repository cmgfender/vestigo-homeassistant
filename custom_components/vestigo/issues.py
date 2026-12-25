"""What needs you, as repairs: a sign-in that ended, and which game a console play was."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.const import CONF_URL
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .hub import VestigoHub

SOON = timedelta(days=7)


class Issues:
    """Keeps the repairs in step with the state."""

    def __init__(self, hub: VestigoHub) -> None:
        """Follow one Vestigo."""
        self.hub = hub

    @callback
    def start(self) -> CALLBACK_TYPE:
        """Follow the changes, until the returned function is called."""
        if not self.hub.client:
            return lambda: None
        self._check()
        return self.hub.data.listen(self._check)

    @callback
    def _check(self) -> None:
        state = self.hub.data.state
        if state is None:
            return
        hass, entry = self.hub.hass, self.hub.entry
        wanted: set[str] = set()
        for account in state["accounts"]:
            ends = account["sign_in_ends"]
            when = dt_util.parse_datetime(ends) if ends else None
            soon = when is not None and when - dt_util.utcnow() < SOON
            if account["ok"] and not soon:
                continue
            issue = f"{entry.entry_id}_account_{account['id']}"
            wanted.add(issue)
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue,
                is_fixable=False,
                learn_more_url=f"{entry.data[CONF_URL]}/accounts",
                severity=ir.IssueSeverity.WARNING,
                translation_key="account_ending" if account["ok"] else "account_failed",
                translation_placeholders={
                    "platform": account["platform"],
                    "name": account["name"] or account["platform"],
                    "when": dt_util.as_local(when).date().isoformat() if when else "",
                },
            )
        for play in state["plays"] if state["changes"] else []:
            issue = f"{entry.entry_id}_play_{play['id']}"
            wanted.add(issue)
            began = dt_util.parse_datetime(play["start"])
            data: dict[str, Any] = {"entry_id": entry.entry_id, "play_id": play["id"]}
            ir.async_create_issue(
                hass,
                DOMAIN,
                issue,
                data=data,
                is_fixable=True,
                severity=ir.IssueSeverity.WARNING,
                translation_key="which_game",
                translation_placeholders={
                    "console": play["console"] or play["name"],
                    "minutes": str(round(play["minutes"])),
                    "when": dt_util.as_local(began).strftime("%Y-%m-%d %H:%M")
                    if began
                    else "",
                },
            )
        for issue in _of(hass, entry.entry_id) - wanted:
            ir.async_delete_issue(hass, DOMAIN, issue)


def _of(hass: HomeAssistant, entry_id: str) -> set[str]:
    return {
        issue_id
        for domain, issue_id in ir.async_get(hass).issues
        if domain == DOMAIN and issue_id.startswith(f"{entry_id}_")
    }


@callback
def async_forget_issues(hass: HomeAssistant, entry_id: str) -> None:
    """Take them away with the entry."""
    for issue in _of(hass, entry_id):
        ir.async_delete_issue(hass, DOMAIN, issue)
