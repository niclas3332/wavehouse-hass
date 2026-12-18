"""Media browser and play_media."""

from __future__ import annotations

import pytest
from homeassistant.components.media_player import (
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_ENQUEUE,
    DOMAIN as MP,
    SERVICE_PLAY_MEDIA,
)
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError

from custom_components.wavehouse.const import OPT_LAST_SOURCE

from .fake_wavehouse import track
from .test_hub import until
from .test_media_player import ENTITY, setup  # noqa: F401 (fixture)


def entity(hass):
    return hass.data["entity_components"][MP].get_entity(ENTITY)


async def play(hass, content_id, enqueue=None):
    data = {ATTR_ENTITY_ID: ENTITY, ATTR_MEDIA_CONTENT_ID: content_id, ATTR_MEDIA_CONTENT_TYPE: "music"}
    if enqueue:
        data[ATTR_MEDIA_ENQUEUE] = enqueue
    await hass.services.async_call(MP, SERVICE_PLAY_MEDIA, data, blocking=True)


async def test_browse_root(hass, setup):  # noqa: F811
    root = await entity(hass).async_browse_media()
    assert [c.title for c in root.children] == ["Liked songs", "Playlists", "Albums", "Artists"]
    assert [c.media_content_id for c in root.children] == [
        "wavehouse://liked",
        "wavehouse://playlists",
        "wavehouse://albums",
        "wavehouse://artists",
    ]


async def test_browse_playlist_lists_songs(hass, setup):  # noqa: F811
    lists = await entity(hass).async_browse_media("music", "wavehouse://playlists")
    assert [(c.title, c.media_content_id, c.can_play, c.can_expand) for c in lists.children] == [
        ("Morning", "wavehouse://playlist/p1", True, True)
    ]
    pl = await entity(hass).async_browse_media("music", "wavehouse://playlist/p1")
    assert pl.title == "Morning"
    assert [c.title for c in pl.children] == ["Song c", "Song d"]
    assert [c.media_content_id for c in pl.children] == [
        "wavehouse://playlist/p1?start=0",
        "wavehouse://playlist/p1?start=1",
    ]


async def test_browse_albums_and_artists(hass, wavehouse, setup):  # noqa: F811
    albums = await entity(hass).async_browse_media("music", "wavehouse://albums")
    assert [(c.title, c.media_content_id) for c in albums.children] == [("Album · Artist", "wavehouse://album/Album|Artist")]
    songs = await entity(hass).async_browse_media("music", "wavehouse://album/Album|Artist")
    assert len(songs.children) == 4
    artists = await entity(hass).async_browse_media("music", "wavehouse://artists")
    assert [c.media_content_id for c in artists.children] == ["wavehouse://artist/Artist"]


async def test_play_playlist_sends_queue_and_context(hass, wavehouse, setup):  # noqa: F811
    await play(hass, "wavehouse://playlist/p1?start=1")
    body = wavehouse.puts()[-1]
    assert body["queue"] == ["c", "d"] and body["original"] == ["c", "d"]
    assert (body["index"], body["trackId"], body["positionMs"], body["playing"]) == (1, "d", 0, True)
    assert body["context"] == {"label": "Morning", "href": "/playlist/p1"}
    await until(lambda: hass.states.get(ENTITY).attributes["media_title"] == "Song d")


async def test_play_liked_album_artist_track(hass, wavehouse, setup):  # noqa: F811
    wavehouse.tracks["b"]["liked"] = True
    await play(hass, "wavehouse://liked")
    assert wavehouse.puts()[-1]["queue"] == ["b"]
    assert wavehouse.puts()[-1]["context"] == {"label": "Liked songs", "href": "/liked"}
    await play(hass, "wavehouse://album/Album|Artist")
    assert wavehouse.puts()[-1]["context"] == {"label": "Album", "href": "/album?name=Album&artist=Artist"}
    await play(hass, "wavehouse://artist/Artist")
    assert wavehouse.puts()[-1]["context"] == {"label": "Artist", "href": "/artist?name=Artist"}
    await play(hass, "wavehouse://track/d")
    assert wavehouse.puts()[-1]["queue"] == ["d"] and wavehouse.puts()[-1]["context"] is None
    sent = [p for m, p, b in wavehouse.requests if p == "/api/v1/tracks"]
    assert sent  # songs came from the library


async def test_play_media_caps_queue(hass, wavehouse, setup):  # noqa: F811
    for i in range(5003):
        wavehouse.tracks[f"x{i}"] = track(f"x{i}", album="Big")
    await play(hass, "wavehouse://album/Big|Artist")
    body = wavehouse.puts()[-1]
    assert len(body["queue"]) == 5000 and body["queue"][0] == "x0"


async def test_enqueue_next_and_add(hass, wavehouse, setup):  # noqa: F811
    await play(hass, "wavehouse://track/d", enqueue="next")
    body = wavehouse.puts()[-1]
    assert body["queue"] == ["a", "d", "b", "c"] and body["original"] == ["a", "b", "c", "d"]
    assert (body["index"], body["trackId"], body["playing"]) == (0, "a", True)
    await until(lambda: len(setup.player["queue"]) == 4)
    await play(hass, "wavehouse://playlist/p1", enqueue="add")
    body = wavehouse.puts()[-1]
    assert body["queue"] == ["a", "d", "b", "c", "c", "d"]
    assert body["index"] == 0


async def test_play_media_without_output_uses_last_source(hass, wavehouse, setup, entry):  # noqa: F811
    wavehouse.state.update(activeDevice="", playing=False, version=11)
    wavehouse.push_player()
    await until(lambda: setup.version == 11)
    with pytest.raises(HomeAssistantError):
        await play(hass, "wavehouse://playlist/p1")
    assert not any(b["playing"] for b in wavehouse.puts())
    hass.config_entries.async_update_entry(entry, options={OPT_LAST_SOURCE: "tab-1-abcdefgh"})
    await play(hass, "wavehouse://playlist/p1")
    assert wavehouse.state["activeDevice"] == "tab-1-abcdefgh"
    assert wavehouse.puts()[-1]["playing"] is True and wavehouse.queue == ["c", "d"]


async def test_play_media_for_a_new_user(hass, wavehouse, entry):
    wavehouse.has_player = False
    wavehouse.state.update(activeDevice="", playing=False)
    hass.config_entries.async_update_entry(entry, options={OPT_LAST_SOURCE: "tab-1-abcdefgh"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await until(lambda: entry.runtime_data.connected)
    await play(hass, "wavehouse://playlist/p1")
    assert wavehouse.state["activeDevice"] == "tab-1-abcdefgh"
    assert wavehouse.puts()[0]["playing"] is False  # the queue first, without sound
    assert wavehouse.puts()[-1]["playing"] is True
    await hass.config_entries.async_unload(entry.entry_id)


async def test_enqueue_one_song_of_a_list_adds_only_that_song(hass, wavehouse, setup):  # noqa: F811
    await play(hass, "wavehouse://playlist/p1?start=1", enqueue="add")
    assert wavehouse.puts()[-1]["queue"] == ["a", "b", "c", "d"]
    await until(lambda: len(setup.player["queue"]) == 4)
    await play(hass, "wavehouse://playlist/p1?start=0", enqueue="next")
    assert wavehouse.puts()[-1]["queue"] == ["a", "c", "b", "c", "d"]
