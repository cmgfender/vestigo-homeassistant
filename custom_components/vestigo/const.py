"""Constants for the Vestigo integration."""

from datetime import timedelta
import logging

DOMAIN = "vestigo"
VERSION = "1.0.0"
LOGGER = logging.getLogger(__package__)

# How long "playing" is believed when Vestigo doesn't say (seconds).
DEFAULT_PLAYING_SECONDS = 25 * 60
MAX_PLAYING_SECONDS = 6 * 60 * 60

# The server says what changes as it happens. Reading it is for what got lost,
# and stands in when it can't reach Home Assistant.
READ_WHEN_PUSHED = timedelta(minutes=5)
READ_ALONE = timedelta(minutes=1)

CONF_CONSOLE = "console"
CONF_ENERGY = "energy_entity"
CONF_ENTITY = "entity_id"
CONF_WATTS = "watts"
SUBENTRY_CONSOLE = "console"

CONF_CALENDAR_SESSIONS = "calendar_sessions"
CONF_STATISTICS = "statistics"
CONF_STATISTIC = "statistic"

DEFAULT_WATTS = 15

SIGNAL_HAPPENED = f"{DOMAIN}_happened"

EVENT_SESSION = "session"
EVENT_TROPHY = "trophy"
EVENT_NEWS = "news"
EVENT_QUESTION = "question"

SESSION_STARTED = "started"
SESSION_ENDED = "ended"

STATUSES = [
    "backlog",
    "playing",
    "paused",
    "beaten",
    "completed",
    "dropped",
    "wishlist",
    "unset",
]
