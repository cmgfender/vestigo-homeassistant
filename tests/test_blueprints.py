"""The blueprints run."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from homeassistant.components import automation
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml

from .test_server import GAME, PLAY, STATE, TROPHY, entry, push, server  # noqa: F401

HERE = Path(__file__).parent.parent / "blueprints/automation/vestigo"


async def use(hass: HomeAssistant, name: str, inputs: dict[str, Any]) -> None:
    """Make an automation of a blueprint."""
    path = HERE / f"{name}.yaml"
    data = await hass.async_add_executor_job(load_yaml, str(path))
    blueprint = Blueprint(
        data,
        expected_domain="automation",
        schema=automation.config.AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert blueprint.metadata["source_url"].endswith(path.name)
    filled = BlueprintInputs(
        blueprint, {"use_blueprint": {"path": path.name, "input": inputs}}
    )
    filled.validate()
    config = filled.async_substitute()
    config.pop("use_blueprint", None)
    config["alias"] = name
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()
    state = hass.states.get(f"automation.{name}")
    assert state is not None
    assert state.state == "on"


async def meanwhile(entry: MockConfigEntry, **change: Any) -> None:  # noqa: F811
    """Take in a changed state, while an automation goes on waiting."""
    entry.runtime_data.data.receive({**deepcopy(STATE), **change})
    for _ in range(100):
        await asyncio.sleep(0)


async def test_lights(hass: HomeAssistant, server, entry) -> None:  # noqa: F811
    """Dimmed for a game, and back after."""
    before = async_mock_service(hass, "scene", "create")
    back = async_mock_service(hass, "scene", "turn_on")
    dim = async_mock_service(hass, "light", "turn_on")
    await use(
        hass,
        "game_lights",
        {
            "playing": "binary_sensor.vestigo_playing",
            "lights": ["light.a"],
            "dark_only": False,
            "wait": 0,
        },
    )
    await meanwhile(entry, playing=[GAME])
    assert before[0].data["snapshot_entities"] == ["light.a"]
    assert dim[0].data["brightness_pct"] == 30
    assert not back
    await meanwhile(entry)
    assert back[0].data["entity_id"] == [f"scene.{before[0].data['scene_id']}"]


@pytest.mark.parametrize(("rarity", "times"), [(100, 1), (5, 1), (4, 0)])
async def test_trophy(hass: HomeAssistant, server, entry, rarity, times) -> None:  # noqa: F811
    """The rare ones only, when asked."""
    flash = async_mock_service(hass, "light", "turn_on")
    told = async_capture_events(hass, "told")
    more = [{"event": "told", "event_data": {"name": "{{ trigger.name }}"}}]
    await use(
        hass, "trophy_flash", {"lights": ["light.a"], "rarity": rarity, "more": more}
    )
    await push(hass, entry, news=[TROPHY])
    assert len(flash) == times
    assert [e.data["name"] for e in told] == ["First Steps"] * times


async def test_long_enough(hass: HomeAssistant, server, entry) -> None:  # noqa: F811
    """Once, when the hours pass the mark in a game."""
    told = async_capture_events(hass, "told")
    tell = [{"event": "told", "event_data": {"message": "{{ message }}"}}]
    await use(
        hass,
        "long_enough",
        {
            "playing": "binary_sensor.vestigo_playing",
            "today": "sensor.vestigo_played_today",
            "hours": 3,
            "tell": tell,
        },
    )
    await push(hass, entry, playing=[GAME], today_minutes=170)
    assert not told
    await push(hass, entry, playing=[GAME], today_minutes=186)
    await push(hass, entry, playing=[GAME], today_minutes=190)
    assert [e.data["message"] for e in told] == ["You have played 3.1 hours today."]
    await hass.services.async_call(
        "automation", "turn_off", blocking=True, target={"entity_id": "all"}
    )


async def test_which_game(hass: HomeAssistant, server, entry) -> None:  # noqa: F811
    """Asked on the phone, answered there."""
    phone = MockConfigEntry(
        domain="mobile_app",
        data={"webhook_id": "w", "device_name": "Phone", "app_data": {}},
    )
    phone.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=phone.entry_id, identifiers={("mobile_app", "x")}
    )
    sent = async_mock_service(hass, "notify", "mobile_app_phone")
    assert await async_setup_component(hass, "mobile_app", {})
    from unittest.mock import patch

    with (
        patch(
            "homeassistant.components.mobile_app.device_action.get_notify_service",
            return_value="mobile_app_phone",
        ),
        patch(
            "homeassistant.components.mobile_app.device_action.webhook_id_from_device_id",
            return_value="w",
        ),
    ):
        await use(hass, "which_game", {"phone": device.id})
        await push(hass, entry, plays=[PLAY])
        assert sent[0].data["message"] == "Old console was on for 60 minutes."
        kart, none = sent[0].data["data"]["actions"]
        assert (kart["title"], none["title"]) == ("Example Kart", "Not a game")
        for button in (kart, none, {"action": "OTHER"}):
            hass.bus.async_fire(
                "mobile_app_notification_action", {"action": button["action"]}
            )
            await hass.async_block_till_done()
    asked = [(m, b) for m, p, b in server.asked if p.endswith(PLAY["id"])]
    assert asked == [("POST", {"game_id": 9, "anyway": False}), ("DELETE", None)]
