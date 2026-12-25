"""What happened: a session, a trophy, a finished game, a question."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    EVENT_NEWS,
    EVENT_QUESTION,
    EVENT_SESSION,
    EVENT_TROPHY,
    SESSION_ENDED,
    SESSION_STARTED,
)
from .entity import VestigoEntity
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 0

EVENTS = {
    EVENT_SESSION: [SESSION_STARTED, SESSION_ENDED],
    EVENT_TROPHY: ["unlocked"],
    EVENT_NEWS: [
        "beaten",
        "completed",
        "milestone",
        "release_tomorrow",
        "release_today",
    ],
    EVENT_QUESTION: ["asked"],
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add one for each kind."""
    client = entry.runtime_data.client
    async_add_entities(
        VestigoEvent(entry, what, kinds)
        for what, kinds in EVENTS.items()
        if client or what != EVENT_QUESTION
    )


class VestigoEvent(VestigoEntity, EventEntity):
    """The latest of one kind."""

    def __init__(self, entry: VestigoConfigEntry, what: str, kinds: list[str]) -> None:
        """Take its kinds."""
        super().__init__(entry, what)
        self._what = what
        self._attr_event_types = kinds

    async def async_added_to_hass(self) -> None:
        """Listen."""
        await super().async_added_to_hass()
        self.async_on_remove(self.data.listen_news(self._happened))

    @callback
    def _happened(self, what: str, kind: str, about: dict[str, Any]) -> None:
        if what != self._what or kind not in self.event_types:
            return
        self._attr_entity_picture = about.get("icon") or about.get("cover")
        self._trigger_event(kind, about)
        self.async_write_ha_state()
