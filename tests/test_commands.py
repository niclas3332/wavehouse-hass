"""Player commands: the same rules as the web player (web/src/player/store.ts)."""

from __future__ import annotations

import random

from custom_components.wavehouse import commands as c

DEV = "home-assistant-01TEST"


def player(index=0, repeat="off", playing=True, shuffle=False, queue=("a", "b", "c"), original=None) -> dict:
    return {
        "queue": [{"id": t} for t in queue],
        "original": list(original if original is not None else queue),
        "index": index,
        "positionMs": 0,
        "playing": playing,
        "shuffle": shuffle,
        "repeat": repeat,
        "context": {"label": "Liked songs", "href": "/liked"},
        "activeDevice": "tab-1",
        "volume": 0.5,
        "version": 4,
        "queueVersion": 2,
    }


def test_every_body_carries_context_and_version():
    p = player()
    for body in (
        c.play_body(p, DEV, 1000, False),
        c.next_body(p, DEV),
        c.previous_body(p, DEV, 5000),
        c.seek_body(p, DEV, 3000),
        c.repeat_body(p, DEV, 1000, "all"),
        c.volume_body(p, DEV, 1000, 0.2),
        c.shuffle_body(p, DEV, 1000, True, random.Random(1)),
    ):
        assert body["context"] == {"label": "Liked songs", "href": "/liked"}
        assert body["baseVersion"] == 4
        assert body["device"] == DEV
        assert body["trackId"] == body.get("queue", ["a", "b", "c"])[body["index"]]


def test_play_pause_keeps_song_and_position():
    body = c.play_body(player(index=1), DEV, 7000, False)
    assert (body["index"], body["trackId"], body["positionMs"], body["playing"]) == (1, "b", 7000, False)
    assert "queue" not in body


def test_next_mid_queue():
    body = c.next_body(player(index=0, playing=False), DEV)
    assert (body["index"], body["trackId"], body["positionMs"], body["playing"]) == (1, "b", 0, True)


def test_next_at_the_end_keeps_playing_when_it_played():
    body = c.next_body(player(index=2, playing=True), DEV)
    assert (body["index"], body["positionMs"], body["playing"]) == (0, 0, True)
    body = c.next_body(player(index=2, playing=False), DEV)
    assert (body["index"], body["playing"]) == (0, False)
    body = c.next_body(player(index=2, playing=False, repeat="all"), DEV)
    assert (body["index"], body["playing"]) == (0, True)


def test_previous():
    body = c.previous_body(player(index=1), DEV, 5000)
    assert (body["index"], body["positionMs"], body["seek"]) == (1, 0, True)
    body = c.previous_body(player(index=1, playing=False), DEV, 2000)
    assert (body["index"], body["trackId"], body["positionMs"], body["playing"]) == (0, "a", 0, True)
    body = c.previous_body(player(index=0), DEV, 1000)
    assert (body["index"], body["positionMs"], body["seek"]) == (0, 0, True)


def test_seek():
    body = c.seek_body(player(index=1), DEV, 42_000)
    assert (body["index"], body["positionMs"], body["seek"]) == (1, 42_000, True)


def test_repeat_only_known_modes():
    assert c.repeat_body(player(), DEV, 0, "one")["repeat"] == "one"
    assert c.repeat_body(player(), DEV, 0, "all")["repeat"] == "all"
    assert c.repeat_body(player(), DEV, 0, "off")["repeat"] == "off"
    assert c.repeat_body(player(), DEV, 0, "weird")["repeat"] == "off"


def test_volume():
    assert c.volume_body(player(), DEV, 0, 0.25)["volume"] == 0.25
    assert c.volume_body(player(), DEV, 0, 1.7)["volume"] == 1.0


def test_shuffle_on_keeps_current_first_and_original():
    p = player(index=1, queue=("a", "b", "c", "d", "e"))
    body = c.shuffle_body(p, DEV, 3000, True, random.Random(3))
    assert body["shuffle"] is True
    assert body["queue"][0] == "b"
    assert sorted(body["queue"]) == ["a", "b", "c", "d", "e"]
    assert body["original"] == ["a", "b", "c", "d", "e"]
    assert (body["index"], body["trackId"], body["positionMs"]) == (0, "b", 3000)


def test_shuffle_off_returns_to_original_at_the_current_song():
    p = player(index=0, shuffle=True, queue=("c", "a", "b"), original=("a", "b", "c"))
    body = c.shuffle_body(p, DEV, 3000, False, random.Random(1))
    assert body["shuffle"] is False
    assert body["queue"] == ["a", "b", "c"]
    assert (body["index"], body["trackId"]) == (2, "c")


def test_queue_body_with_shuffle_starts_with_the_chosen_song():
    body = c.queue_body(player(shuffle=True), DEV, ["p", "q", "r", "s"], 2, {"label": "L", "href": "/x"}, rng=random.Random(2))
    assert body["queue"][0] == "r" and sorted(body["queue"]) == ["p", "q", "r", "s"]
    assert body["original"] == ["p", "q", "r", "s"]
    assert (body["index"], body["trackId"], body["shuffle"]) == (0, "r", True)
    plain = c.queue_body(None, DEV, ["p", "q"], 1, None, playing=False)
    assert (plain["queue"], plain["index"], plain["playing"], plain["baseVersion"]) == (["p", "q"], 1, False, 0)
