"""The "Song liked" switch."""

from __future__ import annotations

import pytest
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, STATE_OFF, STATE_ON, STATE_UNAVAILABLE

from .test_hub import until

SWITCH = "switch.wavehouse_tester_song_liked"


@pytest.fixture
async def setup(hass, wavehouse, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: hass.states.get(SWITCH) is not None and hass.states.get(SWITCH).state != STATE_UNAVAILABLE)
    yield entry.runtime_data
    await hass.config_entries.async_unload(entry.entry_id)


async def test_switch_follows_current_song(hass, wavehouse, setup):
    assert hass.states.get(SWITCH).state == STATE_OFF
    # song b was liked on another device (wavehouse sends a likes event), then b plays
    wavehouse.tracks["b"]["liked"] = True
    wavehouse.push("likes", {"trackId": "b", "liked": True})
    await until(lambda: setup.player["queue"][1]["liked"])
    assert hass.states.get(SWITCH).state == STATE_OFF
    wavehouse.state.update(index=1, version=6)
    wavehouse.push_player()
    await until(lambda: hass.states.get(SWITCH).state == STATE_ON)


async def test_turn_on_likes(hass, wavehouse, setup):
    await hass.services.async_call("switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert wavehouse.tracks["a"]["liked"] is True
    assert hass.states.get(SWITCH).state == STATE_ON
    await hass.services.async_call("switch", SERVICE_TURN_OFF, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert wavehouse.tracks["a"]["liked"] is False
    # the likes event of the first call may still come in: the end state counts
    await until(lambda: hass.states.get(SWITCH).state == STATE_OFF)


async def test_like_event_from_elsewhere_updates(hass, wavehouse, setup):
    wavehouse.push("likes", {"trackId": "a", "liked": True})
    await until(lambda: hass.states.get(SWITCH).state == STATE_ON)


async def test_switch_unavailable_without_song(hass, wavehouse, setup):
    wavehouse.queue, wavehouse.original = [], []
    wavehouse.state.update(index=0, queueVersion=5, version=9, playing=False)
    wavehouse.push_player()
    await until(lambda: hass.states.get(SWITCH).state == STATE_UNAVAILABLE)


async def test_failed_like_reverts(hass, wavehouse, setup):
    del wavehouse.tracks["a"]  # the server answers 404
    with pytest.raises(Exception):
        await hass.services.async_call("switch", SERVICE_TURN_ON, {ATTR_ENTITY_ID: SWITCH}, blocking=True)
    assert hass.states.get(SWITCH).state == STATE_OFF
