"""Your days before Home Assistant was there, as long-term statistics for its own graphs."""

from __future__ import annotations

from datetime import datetime, timedelta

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
        minutes = {d["day"]: int(d["minutes"]) for d in days}
        sent = sorted(minutes.items())
        if not sent or sent == self._sent:
            return
        self._sent = sent
        first, today = dt_util.parse_date(sent[0][0]), dt_util.now().date()
        rows: list[StatisticData] = []
        total = 0.0
        day = first
        # (days without play are sent too: one that lost its play would keep it otherwise)
        while day and day <= today:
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


@callback
def async_forget_hours(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Remove them."""
    if "recorder" in hass.config.components:
        from homeassistant.components.recorder import get_instance  # noqa: PLC0415

        get_instance(hass).async_clear_statistics([statistic_id(entry)])
