"""Vestigo inside a real Home Assistant: setting up, receiving, and what stops holding with time."""

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

STATE = {
    "v": 1,
    "from": "server",
    "day": "2026-05-04",
    "playing": [],
    "playing_seconds": 1500,
    "today_minutes": 90,
    "week_minutes": 600,
    "usual_week_minutes": None,
    "total_minutes": 6000,
    "streak_days": 4,
    "last_played": {"title": "Example Racer", "day": "2026-05-04"},
    "something_newer": True,
}
GAME = {
    "title": "Example Quest",
    "platform": "Steam",
    "since": "2026-05-04T17:00:00.000Z",
    "cover": "https://images.example/q.jpg",
}


@pytest.fixture
async def vestigo(
    hass: HomeAssistant, hass_client_no_auth, freezer: FrozenDateTimeFactory
):
    """Set it up through its own screens and return a function that sends to its link."""
    freezer.move_to("2026-05-04T19:00:00+00:00")
    await hass.config.async_update(
        time_zone="America/New_York",
        internal_url="http://192.168.1.5:8123",
        external_url="https://ha.example",
    )
    assert await async_setup_component(hass, "http", {})
    flow = await hass.config_entries.flow.async_init(
        "vestigo", context={"source": "user"}
    )
    assert flow["type"] is FlowResultType.MENU
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "link"}
    )
    assert flow["type"] is FlowResultType.FORM
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = done["result"]
    path = f"/api/webhook/{entry.data['webhook_id']}"
    shown = done["description_placeholders"]["links"]
    assert f"http://192.168.1.5:8123{path}" in shown
    assert f"https://ha.example{path}" in shown
    client = await hass_client_no_auth()

    async def send(body, **kwargs):
        res = await client.post(
            path, **({"json": body} if body is not None else kwargs)
        )
        await hass.async_block_till_done()
        return res.status, await res.json()

    send.entry = entry
    return send


def value(hass: HomeAssistant, entity: str) -> str:
    """Return the state of one of our entities."""
    return hass.states.get(entity).state


async def test_receives(hass: HomeAssistant, vestigo) -> None:
    """Nothing is known at first; then every figure arrives, and the answer says who we are."""
    assert value(hass, "binary_sensor.vestigo_playing") == "unavailable"
    status, answer = await vestigo({"v": 1, "test": True})
    assert (status, answer["vestigo"]) == (200, True)
    assert value(hass, "binary_sensor.vestigo_playing") == "unavailable"

    assert (await vestigo(STATE))[0] == 200
    assert value(hass, "binary_sensor.vestigo_playing") == "off"
    assert value(hass, "sensor.vestigo_now_playing") == "Nothing"
    assert float(value(hass, "sensor.vestigo_played_today")) == 1.5
    assert float(value(hass, "sensor.vestigo_played_in_the_last_7_days")) == 10
    assert float(value(hass, "sensor.vestigo_played_in_all")) == 100
    assert value(hass, "sensor.vestigo_streak") == "4"
    assert value(hass, "sensor.vestigo_last_played") == "Example Racer"

    await vestigo({**STATE, "playing": [GAME, {"title": "Other", "cover": "http://x"}]})
    state = hass.states.get("sensor.vestigo_now_playing")
    assert state.state == "Example Quest"
    assert state.attributes["entity_picture"] == GAME["cover"]
    assert state.attributes["games"] == ["Example Quest", "Other"]
    assert value(hass, "binary_sensor.vestigo_playing") == "on"
    await vestigo(STATE)
    assert value(hass, "binary_sensor.vestigo_playing") == "off"


async def test_playing_ends_without_news(hass: HomeAssistant, vestigo, freezer) -> None:
    """A phone put away in the middle of a game doesn't leave it playing."""
    await vestigo({**STATE, "playing": [GAME]})
    freezer.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert value(hass, "binary_sensor.vestigo_playing") == "on"
    await vestigo({**STATE, "playing": [GAME]})
    freezer.tick(timedelta(minutes=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert value(hass, "binary_sensor.vestigo_playing") == "on", "news extends it"
    freezer.tick(timedelta(minutes=6))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert value(hass, "binary_sensor.vestigo_playing") == "off"


async def test_today_ends_at_midnight(hass: HomeAssistant, vestigo, freezer) -> None:
    """Midnight here, not in UTC."""
    await vestigo(STATE)
    freezer.move_to("2026-05-05T00:30:00+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(value(hass, "sensor.vestigo_played_today")) == 1.5
    freezer.move_to("2026-05-05T04:00:01+00:00")
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(value(hass, "sensor.vestigo_played_today")) == 0
    assert float(value(hass, "sensor.vestigo_played_in_all")) == 100


@pytest.mark.parametrize("restart", [False, True])
async def test_missing_after_silence(
    hass: HomeAssistant, vestigo, freezer, restart
) -> None:
    """A late update must not add the time offline to a missing player."""
    entry = vestigo.entry
    player = {**GAME, "since": "2026-05-04T18:30:00.000Z"}
    ann = {**player, "account_id": 1, "session_key": "ann"}
    ben = {**player, "account_id": 2, "session_key": "ben"}
    await vestigo({**STATE, "playing": [ann, ben]})
    if restart:
        assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=8))
    if restart:
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    data = entry.runtime_data.data
    events = []
    data.listen_news(lambda _, k, e: events.append((k, e)))
    data.receive({**STATE, "playing": [ben]})
    data.receive({**STATE, "playing": [ben]})
    assert [(k, e["account_id"], e["minutes"]) for k, e in events] == [("ended", 1, 30)]
    assert len(data.playing) == 1


async def test_restart_and_removal(
    hass: HomeAssistant, vestigo, freezer, hass_storage
) -> None:
    """The figures survive a restart, an old "playing" does not, and removal leaves nothing."""
    entry = vestigo.entry
    await vestigo({**STATE, "playing": [GAME]})
    freezer.tick(timedelta(seconds=10))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    freezer.tick(timedelta(hours=1))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert value(hass, "sensor.vestigo_streak") == "4"
    assert value(hass, "binary_sensor.vestigo_playing") == "off"
    assert f"vestigo.{entry.entry_id}" in hass_storage
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert f"vestigo.{entry.entry_id}" not in hass_storage


@pytest.mark.parametrize(
    "body",
    [
        [],
        {},
        {**STATE, "today_minutes": -1},
        {**STATE, "today_minutes": "nan"},
        {**STATE, "playing": [{}]},
        {**STATE, "timer": {"id": "a" * 256, "title": "Quest"}},
        {**STATE, "timer": {"id": "", "title": "Quest"}},
        {**STATE, "streak_days": "many"},
    ],
)
async def test_refuses_nonsense(hass: HomeAssistant, vestigo, body) -> None:
    """What isn't a state changes nothing."""
    await vestigo(STATE)
    status, answer = await vestigo(body)
    assert status == 400
    assert answer["vestigo"] is True
    assert value(hass, "sensor.vestigo_streak") == "4"
    assert (await vestigo(None, data=b"not json"))[0] == 400
    assert (await vestigo(None, data=b"x" * 300_000))[0] == 413


async def test_link_again(hass: HomeAssistant, vestigo) -> None:
    """Reconfigure shows the same link and changes nothing."""
    entry = vestigo.entry
    before = dict(entry.data)
    flow = await hass.config_entries.flow.async_init(
        "vestigo", context={"source": "reconfigure", "entry_id": entry.entry_id}
    )
    assert flow["menu_options"] == ["show_link", "server"]
    flow = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "show_link"}
    )
    assert entry.data["webhook_id"] in flow["description_placeholders"]["links"]
    done = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert done["reason"] == "link_shown"
    assert dict(entry.data) == before
    assert entry.state is ConfigEntryState.LOADED
