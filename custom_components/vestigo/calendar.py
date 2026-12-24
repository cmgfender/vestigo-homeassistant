"""The games you wait for, and what you played, as a calendar."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .api import VestigoError
from .const import CONF_CALENDAR_SESSIONS
from .entity import VestigoEntity
from .hub import VestigoConfigEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VestigoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the calendar."""
    if entry.runtime_data.client:
        async_add_entities([VestigoCalendar(entry, "calendar")])


class VestigoCalendar(VestigoEntity, CalendarEntity):
    """Releases, and sessions when you want them."""

    @property
    def event(self) -> CalendarEvent | None:
        """The next release with a day of its own."""
        state = self.data.state
        release = state["next_release"] if state else None
        day = dt_util.parse_date(release["on"]) if release else None
        # (one known only to its month or quarter starts nothing on its first day)
        if not release or not release["exact"] or not day or day < dt_util.now().date():
            return None
        return CalendarEvent(
            start=day,
            end=day + timedelta(days=1),
            summary=release["title"],
            description=release["about"],
        )

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """Everything between two moments."""
        client = self.hub.client
        assert client
        start = dt_util.as_local(start_date).date()
        # (two years at most in one go)
        end = min(dt_util.as_local(end_date).date(), start + timedelta(days=730))
        sessions = self.hub.entry.options.get(CONF_CALENDAR_SESSIONS, False)
        try:
            found = await client.calendar(start.isoformat(), end.isoformat(), sessions)
        except VestigoError:
            return []
        events = [
            CalendarEvent(
                start=day,
                end=day + timedelta(days=1),
                summary=f"{r['title']} comes out",
                description=r.get("url") or "",
                uid=r["id"],
            )
            for r in found["releases"]
            if (day := _day(r["on"]))
        ]
        for s in found["sessions"]:
            began, ended = (dt_util.parse_datetime(s[k]) for k in ("start", "end"))
            if began and ended and ended > start_date and began < end_date:
                events.append(
                    CalendarEvent(
                        start=dt_util.as_local(began),
                        end=dt_util.as_local(ended),
                        summary=s["title"],
                        description=f"{s['minutes']} minutes on {s['platform']}",
                        uid=s["id"],
                    )
                )
        return events


def _day(text: str) -> date | None:
    return dt_util.parse_date(text)
