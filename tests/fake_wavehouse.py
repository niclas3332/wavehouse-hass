"""A small wavehouse server for the tests: player, devices, library and a live event stream."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from aiohttp import web
from aiohttp.test_utils import TestServer

KEY = "wh_test-key"


def track(tid: str, title: str | None = None, artist: str = "Artist", album: str = "Album", liked: bool = False) -> dict:
    """A song as the API sends it."""
    return {
        "id": tid,
        "title": title or f"Song {tid}",
        "artist": artist,
        "album": album,
        "durationMs": 200_000,
        "hasCover": True,
        "liked": liked,
    }


class FakeWavehouse:
    """In-memory wavehouse. Tests change the fields and push events."""

    def __init__(self) -> None:
        self.user = {"id": "u1", "username": "tester", "isAdmin": False}
        self.tracks: dict[str, dict] = {t: track(t) for t in ("a", "b", "c", "d")}
        self.queue: list[str] = ["a", "b", "c"]
        self.original: list[str] = ["a", "b", "c"]
        self.state: dict[str, Any] = {
            "index": 0,
            "positionMs": 1000,
            "playing": True,
            "shuffle": False,
            "repeat": "off",
            "context": {"label": "Liked songs", "href": "/liked"},
            "activeDevice": "tab-1-abcdefgh",
            "volume": 0.5,
            "version": 1,
            "queueVersion": 1,
        }
        self.has_player = True
        # songs deleted from the library: GET /me/player leaves them out, the
        # stored queue keeps them (like the real server)
        self.deleted: set[str] = set()
        self.devices: list[dict] = [
            {"id": "tab-1-abcdefgh", "browser": "Chrome", "os": "macOS"},
            {"id": "cast-ap-kitchen", "browser": "", "os": "", "kind": "airplay", "name": "Kitchen"},
        ]
        self.playlists = [{"id": "p1", "name": "Morning", "itemCount": 2, "coverTrackId": "a"}]
        self.playlist_items = {"p1": ["c", "d"]}
        self.albums = [{"name": "Album", "artist": "Artist", "tracks": 4, "coverTrack": "a"}]
        self.artists = [{"name": "Artist", "tracks": 4, "coverTrack": "a"}]
        # requests the server got: (method, path, json body or None)
        self.requests: list[tuple[str, str, Any]] = []
        # the next n PUT /me/player answer 409 QUEUE_CHANGED
        self.conflicts = 0
        # a key that is no longer valid
        self.key_valid = True
        self.streams: list[asyncio.Queue] = []
        self.stream_opened = asyncio.Event()
        self.server: TestServer | None = None

    # ---------- helpers for tests ----------

    @property
    def url(self) -> str:
        assert self.server is not None
        return str(self.server.make_url("")).rstrip("/")

    def player_view(self) -> dict:
        tid = self.queue[self.state["index"]] if 0 <= self.state["index"] < len(self.queue) else ""
        return {**self.state, "trackId": tid}

    def push(self, topic: str, data: Any = None) -> None:
        """Sends an event to all open streams."""
        for q in self.streams:
            q.put_nowait({"topic": topic, "data": data})

    def push_player(self) -> None:
        self.push("player", {**self.player_view(), "by": "", "seek": False})

    def ping(self) -> None:
        for q in self.streams:
            q.put_nowait("ping")

    def drop_streams(self) -> None:
        """Ends all open streams (the connection drops)."""
        for q in self.streams:
            q.put_nowait(None)

    def puts(self) -> list[dict]:
        """Bodies of all PUT /me/player."""
        return [b for m, p, b in self.requests if m == "PUT" and p == "/api/v1/me/player"]

    # ---------- server ----------

    async def start(self) -> None:
        app = web.Application(middlewares=[self._auth])
        r = app.router
        r.add_get("/api/v1/me", self._me)
        r.add_get("/api/v1/me/player", self._player)
        r.add_put("/api/v1/me/player", self._put_player)
        r.add_post("/api/v1/me/player/transfer", self._transfer)
        r.add_get("/api/v1/me/devices", self._json(lambda: self.devices))
        r.add_put("/api/v1/tracks/{id}/like", self._like)
        r.add_delete("/api/v1/tracks/{id}/like", self._like)
        r.add_get("/api/v1/tracks/{id}/cover", self._cover)
        r.add_get("/api/v1/tracks", self._tracks)
        r.add_get("/api/v1/playlists", self._json(lambda: self.playlists))
        r.add_get("/api/v1/playlists/{id}", self._playlist)
        r.add_get("/api/v1/albums", self._json(lambda: self.albums))
        r.add_get("/api/v1/artists", self._json(lambda: self.artists))
        r.add_get("/api/v1/events", self._events)
        self.server = TestServer(app, host="127.0.0.1")
        await self.server.start_server()

    @staticmethod
    def _json(value):
        async def handler(_: web.Request) -> web.Response:
            return web.json_response(value())

        return handler

    async def close(self) -> None:
        self.drop_streams()
        if self.server:
            await self.server.close()

    @web.middleware
    async def _auth(self, request: web.Request, handler):
        body = None
        if request.can_read_body:
            try:
                body = await request.json()
            except json.JSONDecodeError:
                body = None
        self.requests.append((request.method, request.path, body))
        request["body"] = body
        if request.headers.get("Authorization") != f"Bearer {KEY}" or not self.key_valid:
            return web.json_response({"code": "NOT_LOGGED_IN", "message": "login required"}, status=401)
        return await handler(request)

    async def _me(self, _: web.Request) -> web.Response:
        return web.json_response({"user": self.user, "version": "test"})

    async def _player(self, _: web.Request) -> web.Response:
        if not self.has_player:
            return web.json_response(None)
        view = self.player_view()
        index, kept = 0, 0
        for i, t in enumerate(self.queue):
            if i == self.state["index"]:
                index = kept
                if t in self.deleted:
                    view["positionMs"] = 0
            if t not in self.deleted:
                kept += 1
        queue = [self.tracks[t] for t in self.queue if t not in self.deleted]
        index = min(index, max(0, len(queue) - 1))
        original = [t for t in self.original if t not in self.deleted]
        return web.json_response({**view, "index": index, "queue": queue, "original": original})

    async def _put_player(self, request: web.Request) -> web.Response:
        body = request["body"]
        if self.conflicts > 0:
            self.conflicts -= 1
            return web.json_response({"code": "QUEUE_CHANGED", "message": "changed"}, status=409)
        if body.get("queue") is not None:
            if self.queue != body["queue"] or self.original != body.get("original", []):
                self.state["queueVersion"] += 1
            self.queue = list(body["queue"])
            self.original = list(body.get("original") or [])
        elif not (0 <= body["index"] < len(self.queue)) or self.queue[body["index"]] != body["trackId"]:
            return web.json_response({"code": "QUEUE_CHANGED", "message": "changed"}, status=409)
        self.has_player = True
        if not self.state["activeDevice"] and body["playing"]:
            self.state["activeDevice"] = body["device"]
        for k in ("index", "positionMs", "playing", "shuffle", "repeat", "context"):
            self.state[k] = body[k]
        if body.get("volume") is not None:
            self.state["volume"] = body["volume"]
        self.state["version"] += 1
        self.push("player", {**self.player_view(), "by": body["device"], "seek": body.get("seek", False)})
        return web.json_response(self.player_view())

    async def _transfer(self, request: web.Request) -> web.Response:
        device = request["body"]["device"]
        if not self.has_player:
            return web.json_response({"code": "NOT_FOUND", "message": "no player yet not found"}, status=404)
        if device and device not in {d["id"] for d in self.devices}:
            return web.json_response({"code": "NOT_FOUND", "message": "device not connected"}, status=404)
        self.state["activeDevice"] = device
        self.state["playing"] = self.state["playing"] and device != ""
        self.state["version"] += 1
        self.push_player()
        return web.json_response(self.player_view())

    async def _like(self, request: web.Request) -> web.Response:
        tid = request.match_info["id"]
        if tid not in self.tracks:
            return web.json_response({"code": "NOT_FOUND", "message": "not found"}, status=404)
        liked = request.method == "PUT"
        self.tracks[tid]["liked"] = liked
        self.push("likes", {"trackId": tid, "liked": liked})
        return web.Response(status=204)

    async def _cover(self, request: web.Request) -> web.Response:
        return web.Response(body=b"\xff\xd8cover-" + request.match_info["id"].encode(), content_type="image/jpeg")

    async def _tracks(self, request: web.Request) -> web.Response:
        q = request.query
        out = list(self.tracks.values())
        if q.get("liked") == "true":
            out = [t for t in out if t["liked"]]
        if "album" in q:
            out = [t for t in out if t["album"] == q["album"]]
        if "artist" in q:
            out = [t for t in out if t["artist"] == q["artist"]]
        return web.json_response({"tracks": out, "total": len(out)})

    async def _playlist(self, request: web.Request) -> web.Response:
        pid = request.match_info["id"]
        pl = next((p for p in self.playlists if p["id"] == pid), None)
        if pl is None:
            return web.json_response({"code": "NOT_FOUND", "message": "not found"}, status=404)
        items = [{"position": i, "track": self.tracks.get(t)} for i, t in enumerate(self.playlist_items.get(pid, []))]
        return web.json_response({"playlist": pl, "items": items})

    async def _events(self, request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
        await resp.prepare(request)
        await resp.write(b"retry: 5000\n\n")
        q: asyncio.Queue = asyncio.Queue()
        self.streams.append(q)
        self.stream_opened.set()
        try:
            while True:
                e = await q.get()
                if e is None:
                    break
                if e == "ping":
                    await resp.write(b"event: ping\ndata: \n\n")
                else:
                    await resp.write(f"data: {json.dumps(e)}\n\n".encode())
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            self.streams.remove(q)
            self.stream_opened.clear()
        return resp
