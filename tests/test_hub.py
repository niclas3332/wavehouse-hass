"""The live connection: model of the player, events, reconnect, reauth."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import pytest

from custom_components.wavehouse import hub as hub_module
from custom_components.wavehouse.hub import WavehouseHub


async def until(cond: Callable[[], bool], timeout: float = 3) -> None:
    """Waits until cond() is true."""
    async with asyncio.timeout(timeout):
        while not cond():
            await asyncio.sleep(0.01)


@pytest.fixture
async def hub(hass, wavehouse, entry) -> WavehouseHub:
    assert await hass.config_entries.async_setup(entry.entry_id)
    h: WavehouseHub = entry.runtime_data
    await until(lambda: h.connected)
    yield h
    await hass.config_entries.async_unload(entry.entry_id)


async def test_loads_player_and_devices_on_connect(hub, wavehouse):
    assert hub.user["username"] == "tester"
    assert [t["id"] for t in hub.player["queue"]] == ["a", "b", "c"]
    assert hub.current_track()["id"] == "a"
    assert [d["id"] for d in hub.devices] == ["tab-1-abcdefgh", "cast-ap-kitchen"]
    assert hub.version == 1


async def test_player_event_updates_model(hub, wavehouse):
    calls = []
    hub.add_listener(lambda: calls.append(1))
    wavehouse.state.update(index=1, positionMs=5000, playing=False, version=7, volume=0.3)
    wavehouse.push_player()
    await until(lambda: hub.version == 7)
    assert hub.current_track()["id"] == "b"
    assert hub.player["playing"] is False
    assert hub.player["positionMs"] == 5000
    assert hub.player["volume"] == 0.3
    assert calls


async def test_queue_change_reloads(hub, wavehouse):
    wavehouse.queue = ["d", "a"]
    wavehouse.state.update(index=0, queueVersion=2, version=3)
    wavehouse.push_player()
    await until(lambda: hub.version == 3)
    assert [t["id"] for t in hub.player["queue"]] == ["d", "a"]
    assert hub.current_track()["id"] == "d"


async def test_likes_event_marks_track(hub, wavehouse):
    wavehouse.push("likes", {"trackId": "a", "liked": True})
    await until(lambda: hub.current_track()["liked"])
    wavehouse.push("likes", {"trackId": "a", "liked": False})
    await until(lambda: not hub.current_track()["liked"])


async def test_devices_event_replaces_list(hub, wavehouse):
    wavehouse.push("devices", [{"id": "tab-2-abcdefgh", "browser": "Safari", "os": "iPhone"}])
    await until(lambda: [d["id"] for d in hub.devices] == ["tab-2-abcdefgh"])


async def test_disconnect_marks_unavailable_then_recovers(hub, wavehouse, monkeypatch):
    monkeypatch.setattr(hub_module, "BACKOFF", (0.05,))
    wavehouse.state.update(index=2, version=9)  # changed while the stream is down
    wavehouse.drop_streams()
    await until(lambda: not hub.connected)
    await until(lambda: hub.connected)
    assert hub.version == 9
    assert hub.current_track()["id"] == "c"


async def test_watchdog_reconnects(hass, wavehouse, entry, monkeypatch):
    monkeypatch.setattr(hub_module, "WATCHDOG", 0.3)
    monkeypatch.setattr(hub_module, "BACKOFF", (0.05,))
    assert await hass.config_entries.async_setup(entry.entry_id)
    h: WavehouseHub = entry.runtime_data
    await until(lambda: h.connected)
    opened = sum(1 for m, p, _ in wavehouse.requests if p == "/api/v1/events")
    # the stream stays open but silent: the hub gives up on it and connects again
    await until(lambda: sum(1 for m, p, _ in wavehouse.requests if p == "/api/v1/events") > opened)
    await until(lambda: h.connected)
    await hass.config_entries.async_unload(entry.entry_id)


async def test_ping_keeps_the_stream(hass, wavehouse, entry, monkeypatch):
    monkeypatch.setattr(hub_module, "WATCHDOG", 0.3)
    assert await hass.config_entries.async_setup(entry.entry_id)
    h: WavehouseHub = entry.runtime_data
    await until(lambda: h.connected)
    for _ in range(6):
        wavehouse.ping()
        await asyncio.sleep(0.1)
    assert sum(1 for m, p, _ in wavehouse.requests if p == "/api/v1/events") == 1
    await hass.config_entries.async_unload(entry.entry_id)


async def test_401_starts_reauth(hass, hub, wavehouse, entry, monkeypatch):
    monkeypatch.setattr(hub_module, "BACKOFF", (0.05,))
    wavehouse.key_valid = False
    wavehouse.drop_streams()
    await until(lambda: any(f["context"]["source"] == "reauth" for f in hass.config_entries.flow.async_progress()))
    assert not hub.connected


async def test_no_player_yet(hass, wavehouse, entry):
    wavehouse.has_player = False
    assert await hass.config_entries.async_setup(entry.entry_id)
    h: WavehouseHub = entry.runtime_data
    await until(lambda: h.connected)
    assert h.player is None
    assert h.current_track() is None
    assert h.next_track() is None
    await hass.config_entries.async_unload(entry.entry_id)


@pytest.mark.parametrize(
    ("index", "repeat", "want"),
    [
        (0, "off", "b"),
        (2, "off", None),
        (2, "all", "a"),
        (2, "one", "c"),
        (0, "one", "a"),
    ],
)
async def test_next_track_rules(hub, wavehouse, index, repeat, want):
    wavehouse.state.update(index=index, repeat=repeat, version=5)
    wavehouse.push_player()
    await until(lambda: hub.version == 5)
    nxt = hub.next_track()
    assert (nxt["id"] if nxt else None) == want
