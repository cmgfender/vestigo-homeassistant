"""Your days before Home Assistant was there, as long-term statistics for its own graphs."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTime
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_time_change
from homeassistant.util import dt as dt_util

from .api import VestigoError
from .const import CONF_STATISTIC, CONF_STATISTICS, DOMAIN, LOGGER
from .hub import VestigoHub

MAIN = "hours_played"


def statistic_id(entry: ConfigEntry) -> str:
    """Return the name of an entry's statistic."""
    return f"{DOMAIN}:{entry.data.get(CONF_STATISTIC, MAIN)}"


@callback
def async_name_hours(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give an entry's statistic its name for good: a plain one for the first, so a dashboard can count on it."""
    if CONF_STATISTIC in entry.data:
        return
    others = {
        e.data.get(CONF_STATISTIC) for e in hass.config_entries.async_entries(DOMAIN)
    }
    name = MAIN if MAIN not in others else f"{MAIN}_{entry.entry_id.lower()}"
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_STATISTIC: name}
    )


def _daily_minutes(days: object, today: date) -> dict[str, int] | None:
    """Accept a complete reading or leave the previous graph untouched."""
    if not isinstance(days, list):
        return None
    minutes: dict[str, int] = {}
    seen: set[str] = set()
    for row in days:
        if not isinstance(row, dict):
            return None
        key, value = row.get("day"), row.get("minutes")
        if not isinstance(key, str) or key in seen:
            return None
        try:
            when = date.fromisoformat(key)
        except ValueError:
            return None
        if (
            when.year < 1970
            or when.isoformat() != key
            or not isinstance(value, int)
            or isinstance(value, bool)
            or not 0 <= value <= 2**53 - 1
        ):
            return None
        seen.add(key)
        # The server can already be on tomorrow's date. Do not cache
        # tomorrow's minutes until that day exists here too.
        if when <= today:
            minutes[key] = value
    return minutes if minutes or not days else None


class DailyHours:
    """Hands Home Assistant the tracked hours of every day, and again each night."""

    def __init__(self, hub: VestigoHub) -> None:
        """Follow one Vestigo."""
        self.hub = hub
        self._sent: list[tuple[str, int]] | None = None

    @callback
    def start(self) -> CALLBACK_TYPE:
        """Send them now and every night."""
        hass, entry = self.hub.hass, self.hub.entry
        if not entry.options.get(CONF_STATISTICS, True):
            async_forget_hours(hass, entry)
            return lambda: None
        entry.async_create_background_task(hass, self.send(), "vestigo hours")

        async def again(_now: datetime) -> None:
            await self.send()

        return async_track_time_change(hass, again, hour=0, minute=20, second=0)

    async def send(self) -> None:
        """Send every day from the first, so a day you corrected is right too."""
        hass, entry = self.hub.hass, self.hub.entry
        if "recorder" not in hass.config.components:
            return
        from homeassistant.components.recorder.models import (  # noqa: PLC0415
            StatisticData,
            StatisticMeanType,
            StatisticMetaData,
        )
        from homeassistant.components.recorder.statistics import (  # noqa: PLC0415
            async_add_external_statistics,
        )

        assert self.hub.client
        try:
            days = await self.hub.client.days()
        except VestigoError as err:
            LOGGER.debug("The days could not be read: %s", err)
            return
        today = dt_util.now().date()
        minutes = _daily_minutes(days, today)
        if minutes is None:
            LOGGER.debug("Ignored incomplete daily hours from Vestigo")
            return
        sent = sorted(minutes.items())
        if sent == self._sent:
            return
        # A correction can move the first game later or remove the last
        # tracked play. Send zeroes over the old dates even after a reload.
        previous = self.hub.data.hours_from
        first = date.fromisoformat(sent[0][0]) if sent else None
        if isinstance(previous, str):
            try:
                prior = date.fromisoformat(previous)
            except ValueError:
                pass
            else:
                if prior.year >= 1970 and prior <= today:
                    first = min(first, prior) if first else prior
        if first is None:
            return
        rows: list[StatisticData] = []
        total = 0.0
        day = first
        # (days without play are sent too: one that lost its play would keep it otherwise)
        while day <= today:
            hours = minutes.get(day.isoformat(), 0) / 60
            total += hours
            rows.append(
                StatisticData(
                    start=dt_util.start_of_local_day(day), state=hours, sum=total
                )
            )
            day += timedelta(days=1)
        async_add_external_statistics(
            hass,
            StatisticMetaData(
                mean_type=StatisticMeanType.NONE,
                has_sum=True,
                name=f"{entry.title} hours played",
                source=DOMAIN,
                statistic_id=statistic_id(entry),
                unit_class="duration",
                unit_of_measurement=UnitOfTime.HOURS,
            ),
            rows,
        )
        # A failed submission must remain eligible for the next attempt.
        self._sent = sent
        if previous != first.isoformat():
            self.hub.data.hours_from = first.isoformat()
            self.hub.data.save_soon()


@callback
def async_forget_hours(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove them. A private link never had any, and must not take a server's along."""
    if CONF_STATISTIC not in entry.data:
        return
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415

        get_instance(hass).async_clear_statistics([statistic_id(entry)])
