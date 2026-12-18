"""Bodies of PUT /me/player for each command, with the rules of the web player
(web/src/player/store.ts of wavehouse). Pure functions: no I/O."""

from __future__ import annotations

import random
from typing import Any

REPEAT_MODES = ("off", "all", "one")


def _ids(player: dict[str, Any]) -> list[str]:
    return [t["id"] for t in player["queue"]]


def _body(player: dict[str, Any], device: str, index: int, position_ms: int, playing: bool) -> dict[str, Any]:
    """A push of song, position and playing (the queue stays)."""
    ids = _ids(player)
    return {
        "device": device,
        "trackId": ids[index] if 0 <= index < len(ids) else "",
        "index": index,
        "positionMs": max(0, int(position_ms)),
        "playing": playing,
        "shuffle": player["shuffle"],
        "repeat": player["repeat"],
        # leaving the context out would clear it on the server
        "context": player.get("context"),
        "baseVersion": player["version"],
    }


def play_body(player: dict[str, Any], device: str, position_ms: int, playing: bool) -> dict[str, Any]:
    """Play or pause where the song is now."""
    return _body(player, device, player["index"], position_ms, playing)


def next_body(player: dict[str, Any], device: str) -> dict[str, Any]:
    """The next song; at the end the first one (it keeps playing if it played)."""
    index = player["index"]
    if index + 1 < len(player["queue"]):
        return _body(player, device, index + 1, 0, True)
    return _body(player, device, 0, 0, player["repeat"] == "all" or player["playing"])


def previous_body(player: dict[str, Any], device: str, position_ms: int) -> dict[str, Any]:
    """After 3 s (or on the first song) back to the start, else the song before."""
    index = player["index"]
    if position_ms > 3000 or index == 0:
        return seek_body(player, device, 0)
    return _body(player, device, index - 1, 0, True)


def seek_body(player: dict[str, Any], device: str, position_ms: int) -> dict[str, Any]:
    """A jump in the current song."""
    return {**_body(player, device, player["index"], position_ms, player["playing"]), "seek": True}


def repeat_body(player: dict[str, Any], device: str, position_ms: int, mode: str) -> dict[str, Any]:
    body = play_body(player, device, position_ms, player["playing"])
    body["repeat"] = mode if mode in REPEAT_MODES else "off"
    return body


def volume_body(player: dict[str, Any], device: str, position_ms: int, volume: float) -> dict[str, Any]:
    body = play_body(player, device, position_ms, player["playing"])
    body["volume"] = min(1.0, max(0.0, float(volume)))
    return body


def shuffle_body(
    player: dict[str, Any], device: str, position_ms: int, on: bool, rng: random.Random | None = None
) -> dict[str, Any]:
    """Shuffle on: the current song first, the rest shuffled. Off: back to the
    order before shuffling, at the current song."""
    ids = _ids(player)
    original = list(player.get("original") or ids)
    index = player["index"]
    current = ids[index] if 0 <= index < len(ids) else None
    if on:
        rest = [t for i, t in enumerate(ids) if i != index]
        (rng or random.Random()).shuffle(rest)
        queue = ([current] if current is not None else []) + rest
        new_index = 0
    else:
        queue = original
        new_index = queue.index(current) if current in queue else 0
    body = _body({**player, "queue": [{"id": t} for t in queue]}, device, new_index, position_ms, player["playing"])
    body.update(shuffle=on, queue=queue, original=original)
    return body


def queue_body(
    player: dict[str, Any] | None,
    device: str,
    ids: list[str],
    start: int,
    context: Any,
    playing: bool = True,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """A new queue that plays from ids[start] (with shuffle on: that song first,
    the rest shuffled), like play() of the web player."""
    shuffle = bool(player and player["shuffle"])
    queue, index = list(ids), start
    if shuffle and ids:
        rest = [t for i, t in enumerate(ids) if i != start]
        (rng or random.Random()).shuffle(rest)
        queue, index = [ids[start], *rest], 0
    return {
        "device": device,
        "queue": queue,
        "original": list(ids),
        "trackId": queue[index] if queue else "",
        "index": index,
        "positionMs": 0,
        "playing": playing,
        "shuffle": shuffle,
        "repeat": player["repeat"] if player else "off",
        "context": context,
        "baseVersion": player["version"] if player else 0,
    }
