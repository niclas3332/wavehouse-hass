"""The media player entity: state, metadata, commands and the output rule."""

from __future__ import annotations

import asyncio

import pytest
from homeassistant.components.media_player import (
    ATTR_INPUT_SOURCE,
    ATTR_MEDIA_SEEK_POSITION,
    ATTR_MEDIA_VOLUME_LEVEL,
    DOMAIN as MP,
    SERVICE_SELECT_SOURCE,
    MediaPlayerState,
)
from homeassistant.components.media_player.const import ATTR_MEDIA_REPEAT, ATTR_MEDIA_SHUFFLE
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
    SERVICE_MEDIA_PREVIOUS_TRACK,
    SERVICE_MEDIA_SEEK,
    SERVICE_REPEAT_SET,
    SERVICE_SHUFFLE_SET,
    SERVICE_VOLUME_SET,
    STATE_UNAVAILABLE,
)
from homeassistant.exceptions import HomeAssistantError

from custom_components.wavehouse import hub as hub_module
from custom_components.wavehouse.const import OPT_LAST_SOURCE

from .test_hub import until

ENTITY = "media_player.wavehouse_tester"


@pytest.fixture
async def setup(hass, wavehouse, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: entry.runtime_data.connected and hass.states.get(ENTITY).state != STATE_UNAVAILABLE)
    yield entry.runtime_data
    await hass.config_entries.async_unload(entry.entry_id)


async def call(hass, service, **data):
    await hass.services.async_call(MP, service, {ATTR_ENTITY_ID: ENTITY, **data}, blocking=True)


async def test_state_and_metadata(hass, wavehouse, setup):
    s = hass.states.get(ENTITY)
    assert s.state == MediaPlayerState.PLAYING
    assert s.attributes["media_title"] == "Song a"
    assert s.attributes["media_artist"] == "Artist"
    assert s.attributes["media_album_name"] == "Album"
    assert s.attributes["media_duration"] == 200
    assert s.attributes["volume_level"] == 0.5
    assert s.attributes["source"] == "Chrome on macOS"
    assert s.attributes["source_list"] == ["Chrome on macOS", "Kitchen"]
    assert s.attributes["friendly_name"] == "wavehouse (tester)"


async def test_next_attributes(hass, wavehouse, setup):
    s = hass.states.get(ENTITY)
    assert s.attributes["next_title"] == "Song b"
    assert s.attributes["next_artist"] == "Artist"
    wavehouse.state.update(index=2, version=8)
    wavehouse.push_player()
    await until(lambda: hass.states.get(ENTITY).attributes.get("next_title") is None)


async def test_idle_without_queue(hass, wavehouse, setup):
    wavehouse.queue, wavehouse.original = [], []
    wavehouse.state.update(index=0, queueVersion=5, version=9, playing=False)
    wavehouse.push_player()
    await until(lambda: hass.states.get(ENTITY).state == MediaPlayerState.IDLE)
    assert "media_title" not in hass.states.get(ENTITY).attributes


async def test_unavailable_while_disconnected(hass, wavehouse, setup, monkeypatch):
    monkeypatch.setattr(hub_module, "BACKOFF", (0.3,))
    wavehouse.drop_streams()
    await until(lambda: hass.states.get(ENTITY).state == STATE_UNAVAILABLE)
    await until(lambda: hass.states.get(ENTITY).state == MediaPlayerState.PLAYING)


async def test_pause_play_next_previous_seek(hass, wavehouse, setup):
    await call(hass, SERVICE_MEDIA_PAUSE)
    assert wavehouse.puts()[-1]["playing"] is False
    await until(lambda: hass.states.get(ENTITY).state == MediaPlayerState.PAUSED)
    await call(hass, SERVICE_MEDIA_PLAY)
    assert wavehouse.puts()[-1]["playing"] is True
    await call(hass, SERVICE_MEDIA_NEXT_TRACK)
    assert wavehouse.puts()[-1]["trackId"] == "b"
    await until(lambda: hass.states.get(ENTITY).attributes["media_title"] == "Song b")
    await call(hass, SERVICE_MEDIA_SEEK, **{ATTR_MEDIA_SEEK_POSITION: 30})
    assert wavehouse.puts()[-1]["positionMs"] == 30_000 and wavehouse.puts()[-1]["seek"] is True
    await until(lambda: setup.player["positionMs"] == 30_000)
    await call(hass, SERVICE_MEDIA_PREVIOUS_TRACK)
    assert wavehouse.puts()[-1]["index"] == 1 and wavehouse.puts()[-1]["positionMs"] == 0
    for body in wavehouse.puts():
        assert body["device"].startswith("home-assistant-")


async def test_shuffle_repeat_volume(hass, wavehouse, setup):
    await call(hass, SERVICE_SHUFFLE_SET, **{ATTR_MEDIA_SHUFFLE: True})
    assert wavehouse.puts()[-1]["shuffle"] is True and wavehouse.puts()[-1]["queue"][0] == "a"
    await until(lambda: hass.states.get(ENTITY).attributes["shuffle"] is True)
    await call(hass, SERVICE_REPEAT_SET, **{ATTR_MEDIA_REPEAT: "all"})
    assert wavehouse.puts()[-1]["repeat"] == "all"
    await call(hass, SERVICE_VOLUME_SET, **{ATTR_MEDIA_VOLUME_LEVEL: 0.2})
    assert wavehouse.puts()[-1]["volume"] == 0.2
    await until(lambda: hass.states.get(ENTITY).attributes["volume_level"] == 0.2)


async def test_next_retries_once_on_conflict(hass, wavehouse, setup):
    wavehouse.conflicts = 1
    await call(hass, SERVICE_MEDIA_NEXT_TRACK)
    assert wavehouse.state["index"] == 1
    wavehouse.conflicts = 2
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_MEDIA_NEXT_TRACK)


async def test_never_sends_playing_without_active_device(hass, wavehouse, setup):
    wavehouse.state.update(activeDevice="", playing=False, version=11)
    wavehouse.push_player()
    await until(lambda: setup.version == 11)
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, SERVICE_MEDIA_PLAY)
    assert err.value.translation_key == "no_output"
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_MEDIA_NEXT_TRACK)
    assert not any(b["playing"] for b in wavehouse.puts())
    # pausing and seeking still work without an output
    await call(hass, SERVICE_MEDIA_SEEK, **{ATTR_MEDIA_SEEK_POSITION: 10})
    assert wavehouse.puts()[-1]["playing"] is False


async def test_play_without_output_uses_last_source(hass, wavehouse, setup, entry):
    hass.config_entries.async_update_entry(entry, options={OPT_LAST_SOURCE: "cast-ap-kitchen"})
    wavehouse.state.update(activeDevice="", playing=False, version=11)
    wavehouse.push_player()
    await until(lambda: setup.version == 11)
    await call(hass, SERVICE_MEDIA_PLAY)
    transfers = [b for m, p, b in wavehouse.requests if p == "/api/v1/me/player/transfer"]
    assert transfers == [{"device": "cast-ap-kitchen"}]
    assert wavehouse.puts()[-1]["playing"] is True
    assert wavehouse.state["activeDevice"] == "cast-ap-kitchen"


async def test_play_without_output_errors_when_last_source_offline(hass, wavehouse, setup, entry):
    hass.config_entries.async_update_entry(entry, options={OPT_LAST_SOURCE: "tab-9-gone0000"})
    wavehouse.state.update(activeDevice="", playing=False, version=11)
    wavehouse.push_player()
    await until(lambda: setup.version == 11)
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_MEDIA_PLAY)
    assert not any(p == "/api/v1/me/player/transfer" for m, p, b in wavehouse.requests)


async def test_select_source_transfers_and_remembers(hass, wavehouse, setup, entry):
    await call(hass, SERVICE_SELECT_SOURCE, **{ATTR_INPUT_SOURCE: "Kitchen"})
    assert [b for m, p, b in wavehouse.requests if p == "/api/v1/me/player/transfer"] == [{"device": "cast-ap-kitchen"}]
    assert entry.options[OPT_LAST_SOURCE] == "cast-ap-kitchen"
    await until(lambda: hass.states.get(ENTITY).attributes["source"] == "Kitchen")
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_SELECT_SOURCE, **{ATTR_INPUT_SOURCE: "Nowhere"})


async def test_source_names_deduplicated_and_group_shown(hass, wavehouse, setup):
    wavehouse.push(
        "devices",
        [
            {"id": "tab-1-abcdefgh", "browser": "Chrome", "os": "macOS"},
            {"id": "tab-2-abcdefgh", "browser": "Chrome", "os": "macOS"},
            {"id": "cast-ap-kitchen", "browser": "", "os": "", "kind": "airplay", "name": "Kitchen"},
            {"id": "cast-ap-living", "browser": "", "os": "", "kind": "airplay", "name": "Living room"},
            {"id": "cast-ap-busy", "browser": "", "os": "", "kind": "airplay", "name": "Office", "busy": "anna"},
        ],
    )
    await until(lambda: len(hass.states.get(ENTITY).attributes["source_list"]) == 4)
    assert hass.states.get(ENTITY).attributes["source_list"] == [
        "Chrome on macOS",
        "Chrome on macOS (2)",
        "Kitchen",
        "Living room",
    ]
    wavehouse.state.update(activeDevice="cast-ap-kitchen,cast-ap-living", version=12)
    wavehouse.push_player()
    await until(lambda: hass.states.get(ENTITY).attributes["source"] == "Kitchen, Living room")
    assert "Kitchen, Living room" in hass.states.get(ENTITY).attributes["source_list"]


async def test_cover_image(hass, wavehouse, setup):
    ent = hass.data["entity_components"][MP].get_entity(ENTITY)
    data, ctype = await ent.async_get_media_image()
    assert data == b"\xff\xd8cover-a"
    assert ctype == "image/jpeg"


async def test_deleted_song_in_queue_does_not_block_commands(hass, wavehouse, setup):
    # song a is deleted; the stored queue still has it, GET /me/player not
    wavehouse.deleted = {"a"}
    wavehouse.state.update(index=2, version=7)
    # Home Assistant loads the player after the song was deleted (e.g. at start)
    await setup.reload()
    assert setup.player["index"] == 1 and len(setup.player["queue"]) == 2
    await call(hass, SERVICE_MEDIA_PAUSE)
    assert wavehouse.state["playing"] is False
    assert wavehouse.queue == ["b", "c"] and wavehouse.state["index"] == 1
    await call(hass, SERVICE_MEDIA_PREVIOUS_TRACK)
    assert wavehouse.player_view()["trackId"] == "b"


async def test_offline_active_device_counts_as_no_output(hass, wavehouse, setup, entry):
    wavehouse.state.update(activeDevice="cast-ap-gone", playing=False, version=11)
    wavehouse.push_player()
    await until(lambda: setup.version == 11)
    with pytest.raises(HomeAssistantError) as err:
        await call(hass, SERVICE_MEDIA_PLAY)
    assert err.value.translation_key == "no_output"
    assert not any(b["playing"] for b in wavehouse.puts())
    hass.config_entries.async_update_entry(entry, options={OPT_LAST_SOURCE: "tab-1-abcdefgh"})
    await call(hass, SERVICE_MEDIA_PLAY)
    assert wavehouse.state["activeDevice"] == "tab-1-abcdefgh" and wavehouse.state["playing"] is True


async def test_older_answer_does_not_roll_back(hass, wavehouse, setup):
    newer = {**wavehouse.player_view(), "version": 9, "playing": False}
    await setup.apply_player(newer)
    await setup.apply_player({**wavehouse.player_view(), "version": 5, "playing": True})
    assert setup.player["version"] == 9 and setup.player["playing"] is False


async def test_commands_run_one_after_another(hass, wavehouse, setup):
    await asyncio.gather(call(hass, SERVICE_MEDIA_NEXT_TRACK), call(hass, SERVICE_MEDIA_NEXT_TRACK))
    assert wavehouse.state["index"] == 2


async def test_401_on_a_command_starts_reauth(hass, wavehouse, setup):
    wavehouse.key_valid = False
    with pytest.raises(HomeAssistantError):
        await call(hass, SERVICE_MEDIA_PAUSE)
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler("wavehouse")
    assert [f["context"]["source"] for f in flows] == ["reauth"]


async def test_unexpected_event_does_not_stop_the_hub(hass, wavehouse, setup):
    wavehouse.push("likes", ["not", "a", "dict"])
    wavehouse.state.update(index=1, version=5)
    wavehouse.push_player()
    # the hub connects again and loads the player
    await until(lambda: hass.states.get(ENTITY).attributes.get("media_title") == "Song b")
