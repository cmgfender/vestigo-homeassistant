"""What Vestigo last said, how long each part of it holds, and what is new in it."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_time_change,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .compat import vol
from .const import (
    DEFAULT_PLAYING_SECONDS,
    DOMAIN,
    EVENT_NEWS,
    EVENT_QUESTION,
    EVENT_SESSION,
    EVENT_TROPHY,
    MAX_PLAYING_SECONDS,
    SESSION_ENDED,
    SESSION_STARTED,
)

TOLD_MOST = 500  # how many pieces of news are remembered as told


def _text(value: Any) -> str:
    """Text, cut to what a Home Assistant state can hold."""
    return vol.Schema(str)(value)[:255]


def _cover(value: Any) -> str | None:
    """Return a picture's address, only over https."""
    return value if isinstance(value, str) and value.startswith("https://") else None


def _finite(value: float) -> float:
    if value != value or value in (float("inf"), float("-inf")):
        raise vol.Invalid("not a number")
    return value


_MINUTES = vol.All(vol.Coerce(float), _finite, vol.Range(min=0, max=100_000_000))
_COUNT = vol.All(int, vol.Range(min=0))
_MAYBE_TEXT = vol.Any(None, _text)
_ID = vol.Any(None, int)


def _part(fields: dict[Any, Any]) -> Any:
    """Return a schema for one part. A newer Vestigo may send more than this version knows."""
    return vol.Schema(fields, extra=vol.REMOVE_EXTRA)


def _maybe(fields: dict[Any, Any]) -> Any:
    return vol.Any(None, _part(fields))


def _optional(key: str, default: Any = None) -> Any:
    return vol.Optional(key, default=default)


FORECAST = _maybe(
    {
        _optional("percent"): vol.Any(None, vol.Coerce(float)),
        _optional("remaining_minutes"): vol.Any(None, _MINUTES),
        _optional("text"): _MAYBE_TEXT,
    }
)
PLAYING = _part(
    {
        vol.Required("title"): _text,
        _optional("platform"): _MAYBE_TEXT,
        _optional("platform_id"): _MAYBE_TEXT,
        _optional("since"): _MAYBE_TEXT,
        _optional("cover"): _cover,
        _optional("game_id"): _ID,
        _optional("timer", False): bool,
        _optional("account_id"): _ID,
        _optional("session_key"): _MAYBE_TEXT,
        _optional("forecast"): FORECAST,
    }
)
GAME = {vol.Required("title"): _text, _optional("game_id"): _ID}
PLAY = _part(
    {
        vol.Required("id"): _text,
        vol.Required("name"): _text,
        _optional("console"): _MAYBE_TEXT,
        vol.Required("start"): _text,
        vol.Required("end"): _text,
        vol.Required("minutes"): vol.All(_MINUTES, round),
        _optional("games", list): [_part(GAME)],
    }
)

PAYLOAD = _part(
    {
        vol.Required("v"): vol.All(int, vol.Range(min=1)),
        _optional("from", "server"): _text,
        _optional("playing", list): vol.All([PLAYING], vol.Length(max=20)),
        _optional("playing_seconds", DEFAULT_PLAYING_SECONDS): vol.All(
            vol.Coerce(int), vol.Range(min=60, max=MAX_PLAYING_SECONDS)
        ),
        vol.Required("today_minutes"): _MINUTES,
        vol.Required("week_minutes"): _MINUTES,
        _optional("usual_week_minutes"): vol.Any(None, _MINUTES),
        vol.Required("total_minutes"): _MINUTES,
        _optional("streak_days", 0): _COUNT,
        _optional("last_played"): _maybe(
            {**GAME, _optional("day"): _MAYBE_TEXT, _optional("cover"): _cover}
        ),
        # from here on: what a server from the time of integration 1.0 adds
        _optional("id"): _MAYBE_TEXT,
        _optional("version"): _MAYBE_TEXT,
        _optional("changes", False): bool,
        _optional("timer"): _maybe(
            {
                vol.Required("id"): vol.All(str, vol.Length(min=1, max=255)),
                **GAME,
                _optional("cover"): _cover,
                _optional("paused", False): bool,
                _optional("since"): _MAYBE_TEXT,
                _optional("minutes"): vol.Any(None, _MINUTES),
                _optional("forgotten", False): bool,
            }
        ),
        _optional("longest_streak"): vol.Any(None, _COUNT),
        _optional("streak_kept"): vol.Any(None, bool),
        _optional("year_minutes"): vol.Any(None, _MINUTES),
        _optional("finished_this_year"): vol.Any(None, _COUNT),
        _optional("trophies_week"): vol.Any(None, _COUNT),
        _optional("up_next"): _maybe(
            {**GAME, _optional("reason"): _MAYBE_TEXT, _optional("cover"): _cover}
        ),
        _optional("next_release"): _maybe(
            {
                vol.Required("title"): _text,
                vol.Required("on"): _text,
                _optional("exact", True): bool,
                _optional("about"): _MAYBE_TEXT,
                _optional("url"): _cover,
            }
        ),
        _optional("backlog"): _maybe(
            {
                vol.Required("games"): _COUNT,
                _optional("minutes"): vol.Any(None, _MINUTES),
            }
        ),
        _optional("platforms", list): [
            _part(
                {
                    vol.Required("id"): _text,
                    vol.Required("label"): _text,
                    vol.Required("week_minutes"): _MINUTES,
                    vol.Required("total_minutes"): _MINUTES,
                }
            )
        ],
        _optional("accounts", list): [
            _part(
                {
                    vol.Required("id"): int,
                    vol.Required("platform"): _text,
                    _optional("name"): _MAYBE_TEXT,
                    vol.Required("ok"): bool,
                    _optional("last_sync"): _MAYBE_TEXT,
                    _optional("sign_in_ends"): _MAYBE_TEXT,
                }
            )
        ],
        _optional("plays", list): [PLAY],
        # news keeps what it brings: automations may use a field this version doesn't know
        _optional("news", list): [
            vol.Schema(
                {vol.Required("id"): str, vol.Required("type"): str},
                extra=vol.ALLOW_EXTRA,
            )
        ],
    }
)


def _key(game: dict[str, Any]) -> str:
    """Return what makes a game in play the same one in the next news."""
    return str(game.get("game_id") or game["title"])


class Meter(Protocol):
    """Reads what a session used (see consoles.py)."""

    def session_started(self, key: str, session: dict[str, Any]) -> None:
        """Note where the meter stands."""

    def session_ended(self, key: str, session: dict[str, Any]) -> dict[str, Any]:
        """Return what to say about it."""


class VestigoData:
    """Keeps the last state Vestigo sent, and tells the entities and automations what changed."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Start with nothing received."""
        self.hass = hass
        self._entry_id = entry_id
        self.state: dict[str, Any] | None = None
        self.received: datetime | None = None
        self.reachable = True
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}")
        self._listeners: set[CALLBACK_TYPE] = set()
        self._news_listeners: set[Callable[[str, str, dict[str, Any]], None]] = set()
        self._over: CALLBACK_TYPE | None = None
        self._midnight: CALLBACK_TYPE | None = None
        # what was told, so nothing is told twice: None before the first state
        self._told: list[str] | None = None
        self._library: str | None = None
        self.hours_from: str | None = None
        # Active sessions are separate from the per-game energy totals.
        self._sessions: dict[str, dict[str, Any]] = {}
        # kilowatt-hours: in all, and by game (see consoles.py)
        self.energy: dict[str, Any] = {"total": 0.0, "games": {}}
        self.meter: Meter | None = None

    async def async_start(self) -> None:
        """Take up what was known before a restart."""
        saved = await self._store.async_load()
        if saved and (received := dt_util.parse_datetime(saved.get("received") or "")):
            try:
                self.state = PAYLOAD(saved["state"])
                self.received = received
            except KeyError, vol.Invalid:
                self.state = None
            self._told = saved.get("told")
            self._library = saved.get("library")
            self.hours_from = saved.get("hours_from")
            self._sessions = saved.get("sessions") or {}
            # Version 1.0 stored a single session under its game ID. Keep
            # its meter reading and the original timer across an upgrade.
            if self.state and (timer := self.state["timer"]):
                old = _key(timer)
                if self._sessions.get(old, {}).get("timer"):
                    session = self._sessions.pop(old)
                    session["timer_id"] = timer["id"]
                    self._sessions[f"timer:{timer['id']}"] = session
            self.energy = saved.get("energy") or self.energy
        self._watch_playing()
        # Today's hours start again at midnight, with or without news.
        self._midnight = async_track_time_change(
            self.hass, self._changed, hour=0, minute=0, second=0
        )

    @callback
    def stop(self) -> None:
        """Stop the timers."""
        for name in ("_over", "_midnight"):
            if cancel := getattr(self, name):
                cancel()
                setattr(self, name, None)

    async def async_save(self) -> None:
        """Write what is kept now, not in a few seconds."""
        if self.received:
            await self._store.async_save(self._saved())

    async def async_forget(self) -> None:
        """Remove what is kept on disk."""
        await self._store.async_remove()

    # ---------- taking in ----------

    @callback
    def receive(self, payload: Any) -> None:
        """Take in a new state. Raises vol.Invalid when it is not one."""
        before = self.state
        state = PAYLOAD(payload)
        for kept in ("id", "version"):  # (a push doesn't carry the version)
            if state[kept] is None and before is not None:
                state[kept] = before[kept]
        now = dt_util.utcnow()
        # After a restart or a delayed callback the previous report can have
        # expired before this one arrives. Keep its time for missing players.
        last_seen = None
        if before and self.received and now >= self._believed_until():
            last_seen = self.received
        self.state = state
        self.received = now
        self.reachable = True
        self._watch_playing()
        # the entities first: an automation started by an event reads them
        self._changed()
        self._tell(last_seen)
        self.save_soon()

    @callback
    def set_reachable(self, reachable: bool) -> None:
        """Note whether the server answers."""
        if self.reachable != reachable:
            self.reachable = reachable
            self._changed()

    @callback
    def save_soon(self) -> None:
        """Write what is kept in a few seconds."""
        if self.received:
            self._store.async_delay_save(self._saved, 5)

    @callback
    def _saved(self) -> dict[str, Any]:
        assert self.received
        return {
            "state": self.state,
            "received": self.received.isoformat(),
            "told": self._told,
            "library": self._library,
            "hours_from": self.hours_from,
            "sessions": self._sessions,
            "energy": self.energy,
        }

    @callback
    def _watch_playing(self) -> None:
        """A game counts as over when nothing more is heard of it."""
        if self._over:
            self._over()
            self._over = None
        if self.playing:
            self._over = async_track_point_in_utc_time(
                self.hass, self._playing_over, self._believed_until()
            )

    @callback
    def _playing_over(self, _now: datetime) -> None:
        self._over = None
        self._changed()
        self._tell_sessions(self.received)
        self.save_soon()

    def _believed_until(self) -> datetime:
        assert self.received and self.state
        return self.received + timedelta(seconds=self.state["playing_seconds"])

    # ---------- what is new ----------

    @callback
    def _tell(self, last_seen: datetime | None) -> None:
        """Tell what is in the news and was not told before."""
        assert self.state
        self._tell_sessions(last_seen)
        news = self.state["news"]
        plays = self.state["plays"]
        library = self.state["id"]
        # the first state of a library is where it starts: its last days are no news
        first = self._told is None or bool(
            library and self._library and library != self._library
        )
        self._library = library or self._library
        told = [] if first or self._told is None else self._told
        known = set(told)
        for item in (*news, *plays):
            if item["id"] in known:
                continue
            told.append(item["id"])
            known.add(item["id"])
            if first:
                continue
            if "type" not in item:
                self._fire(EVENT_QUESTION, "asked", item)
            elif item["type"] == "trophy":
                self._fire(EVENT_TROPHY, "unlocked", item)
            else:
                kind = item.get("how") if item["type"] == "finished" else item["type"]
                self._fire(EVENT_NEWS, str(kind), item)
        # what is still in the news is never forgotten, however long the list
        current = {i["id"] for i in (*news, *plays)}
        old = [i for i in told if i not in current]
        self._told = old[-TOLD_MOST:] + [i for i in told if i in current]

    def _active(self) -> dict[str, dict[str, Any]]:
        """Match reports by session even if two players start the same game at once."""
        active: dict[str, dict[str, Any]] = {}
        timer = self.timer
        for game in self.playing:
            if game["timer"] and timer:
                key = f"timer:{timer['id']}"
            elif game["session_key"]:
                key = f"live:{game['account_id']}:{game['session_key']}"
            else:
                # Older servers have no account or session key. Preserve
                # simultaneous rows without relying on the order of the list.
                identity = (
                    _key(game),
                    game["platform_id"] or game["platform"],
                    game["since"],
                    game["account_id"],
                )
                slot = 0
                while (key := f"legacy:{identity!r}:{slot}") in active:
                    slot += 1
            active[key] = game
        # Vestigo omits the timer row when a platform already shows its game.
        # Keep its own clock and events without inventing another player or
        # borrowing someone else's name, platform or meter.
        if (
            timer
            and not timer["paused"]
            and not timer["forgotten"]
            and timer["game_id"] is not None
            and f"timer:{timer['id']}" not in active
            and any(g["game_id"] == timer["game_id"] for g in active.values())
        ):
            active[f"timer:{timer['id']}"] = PLAYING({**timer, "timer": True})
        return active

    def _share_meter(self, session: dict[str, Any]) -> bool:
        """One game on one plug has one energy total, even with two players."""
        meter = session.get("meter")
        if not meter or meter["at"] is None:
            return False
        for other in self._sessions.values():
            shared = other.get("meter")
            if (
                shared
                and shared["console"] == meter["console"]
                and _key(other) == _key(session)
            ):
                if shared["at"] is None or meter["at"] < shared["at"]:
                    shared["at"] = meter["at"]
                other["shared_energy"] = session["shared_energy"] = True
                return True
        return False

    def _adopt_session(
        self, key: str, game: dict[str, Any], playing: dict[str, dict[str, Any]]
    ) -> None:
        """Carry one anonymous start across a server or integration update."""
        if game["timer"]:
            return
        for old, previous in list(self._sessions.items()):
            # Version 1.0 saved one start per game. A newer integration on
            # an older server can already have several anonymous starts.
            if old in playing or previous["timer"] or previous.get("session_key"):
                continue
            legacy = old.startswith("legacy:") and game["session_key"]
            if old != _key(game) and not legacy:
                continue
            if (
                _key(previous) == _key(game)
                and previous["game_id"] == game["game_id"]
                and previous["platform_id"] == game["platform_id"]
                and previous.get("account_id") in (None, game["account_id"])
                and (not game["since"] or previous["since"] == game["since"])
            ):
                self._sessions[key] = self._sessions.pop(old)
                return

    @callback
    def _tell_sessions(self, last_seen: datetime | None) -> None:
        """Tell which games were started and which were stopped."""
        assert self.state
        now = dt_util.utcnow()
        playing = self._active()
        timer = self.timer
        names = {a["id"]: a["name"] for a in self.state["accounts"]}
        for key, game in playing.items():
            if key not in self._sessions:
                self._adopt_session(key, game, playing)
            if key in self._sessions:
                # A game may have matched the library since it first appeared.
                current = self._sessions[key]
                if not current["platform_id"] and game["platform_id"]:
                    current["platform_id"] = game["platform_id"]
                    current["platform"] = game["platform"]
                    if self.meter and "meter" not in current:
                        self.meter.session_started(_key(game), current)
                current.update(
                    game_id=game["game_id"],
                    title=game["title"],
                    cover=game["cover"],
                    account_id=game["account_id"],
                    player=names.get(game["account_id"]),
                    session_key=game["session_key"],
                )
        for key, session in list(self._sessions.items()):
            if timer and key == f"timer:{timer['id']}":
                # a timer that is paused is a break, not the end, and breaks don't count
                if timer["paused"]:
                    session["played"] = timer["minutes"] or 0
                else:
                    session["played"] = None
                    session["since"] = timer["since"] or session["since"]
                continue
            if key in playing:
                continue
            del self._sessions[key]
            began = dt_util.parse_datetime(session["since"] or "") or now
            ended = last_seen or now
            played = session.pop("played", None)
            if played is None:
                played = max(0, round((ended - began).total_seconds() / 60))
            # A plug's reading now includes unrelated use during the outage.
            if self.meter and last_seen is None and not self._share_meter(session):
                session |= self.meter.session_ended(_key(session), session)
                self._changed()  # (its sensor has a new figure)
            self._fire(EVENT_SESSION, SESSION_ENDED, {**session, "minutes": played})
        for key, game in playing.items():
            if key in self._sessions:
                continue
            self._sessions[key] = {
                "title": game["title"],
                "platform": game["platform"],
                "platform_id": game["platform_id"],
                "game_id": game["game_id"],
                "cover": game["cover"],
                "since": game["since"] or now.isoformat(),
                "timer": game["timer"],
                "timer_id": timer["id"] if game["timer"] and timer else None,
                "account_id": game["account_id"],
                "player": names.get(game["account_id"]),
                "session_key": game["session_key"],
            }
            if self.meter:
                self.meter.session_started(_key(game), self._sessions[key])
            self._fire(EVENT_SESSION, SESSION_STARTED, dict(self._sessions[key]))

    @callback
    def _fire(self, what: str, kind: str, about: dict[str, Any]) -> None:
        about = {
            k: v
            for k, v in about.items()
            if k not in ("id", "type", "how", "meter", "played")
        } | ({"play_id": about["id"]} if what == EVENT_QUESTION else {})
        # IDs are local to a library. Only the receiving entry can say
        # which server an automation should send a timer action back to.
        about["config_entry_id"] = self._entry_id
        for listener in list(self._news_listeners):
            listener(what, kind, about)

    # ---------- what holds now ----------

    @property
    def playing(self) -> list[dict[str, Any]]:
        """The games being played now."""
        if self.state is None or dt_util.utcnow() >= self._believed_until():
            return []
        return self.state["playing"]

    @property
    def timer(self) -> dict[str, Any] | None:
        """The play timer, running or paused."""
        timer = self.state["timer"] if self.state else None
        if timer and not timer["paused"] and dt_util.utcnow() >= self._believed_until():
            return None
        return timer

    @property
    def changes(self) -> bool:
        """Whether Vestigo lets Home Assistant change anything."""
        return bool(self.state and self.state["changes"])

    @property
    def today_minutes(self) -> float | None:
        """Minutes played today: none yet when the last news is from another day."""
        if self.state is None or self.received is None:
            return None
        if dt_util.as_local(self.received).date() != dt_util.now().date():
            return 0
        return self.state["today_minutes"]

    # ---------- who listens ----------

    @callback
    def listen(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call listener after each change, until the returned function is called."""
        self._listeners.add(listener)
        return lambda: self._listeners.discard(listener)

    @callback
    def listen_news(
        self, listener: Callable[[str, str, dict[str, Any]], None]
    ) -> CALLBACK_TYPE:
        """Call listener(what, kind, about) for each thing that happens."""
        self._news_listeners.add(listener)
        return lambda: self._news_listeners.discard(listener)

    @callback
    def _changed(self, _now: datetime | None = None) -> None:
        for listener in list(self._listeners):
            listener()
