"""Client of the wavehouse REST API (/api/v1) with an API key."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import quote, urlencode

import aiohttp


class WavehouseError(Exception):
    """An error answer of wavehouse ({code, message})."""

    def __init__(self, status: int, code: str, message: str = "") -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code


class WavehouseAuthError(WavehouseError):
    """The key is unknown or was deleted (401)."""


class WavehouseConflict(WavehouseError):
    """The queue changed meanwhile (409 QUEUE_CHANGED)."""


class WavehouseConnectionError(Exception):
    """wavehouse cannot be reached."""


def normalize_url(url: str) -> str:
    """The base address without a trailing slash."""
    return url.strip().rstrip("/")


class WavehouseClient:
    """Calls one wavehouse server as the user of the key."""

    def __init__(self, session: aiohttp.ClientSession, url: str, key: str) -> None:
        self.session = session
        self.url = normalize_url(url)
        self.key = key

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"}

    async def _request(self, method: str, path: str, body: Any = None) -> Any:
        try:
            async with self.session.request(
                method,
                self.url + "/api/v1" + path,
                headers=self._headers,
                json=body,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status == 204:
                    return None
                text = await resp.text()
                data = json.loads(text) if text else None
                if resp.status >= 400:
                    code = (data or {}).get("code", f"HTTP_{resp.status}") if isinstance(data, dict) else f"HTTP_{resp.status}"
                    message = (data or {}).get("message", "") if isinstance(data, dict) else ""
                    if resp.status == 401:
                        raise WavehouseAuthError(resp.status, code, message)
                    if resp.status == 409 and code == "QUEUE_CHANGED":
                        raise WavehouseConflict(resp.status, code, message)
                    raise WavehouseError(resp.status, code, message)
                return data
        except (aiohttp.ClientError, TimeoutError) as err:
            raise WavehouseConnectionError(str(err)) from err
        except json.JSONDecodeError as err:
            raise WavehouseConnectionError("no wavehouse answer") from err

    async def me(self) -> dict:
        """The user of the key and the server version."""
        return await self._request("GET", "/me")

    async def player(self) -> dict | None:
        """The shared player with the songs of the queue (None: none yet)."""
        return await self._request("GET", "/me/player")

    async def devices(self) -> list[dict]:
        """Browser tabs and speakers that can play the sound."""
        return await self._request("GET", "/me/devices") or []

    async def put_player(self, body: dict) -> dict:
        """Sends a change of the player."""
        return await self._request("PUT", "/me/player", body)

    async def transfer(self, device: str) -> dict:
        """Moves the sound to a device."""
        return await self._request("POST", "/me/player/transfer", {"device": device})

    async def like(self, track_id: str, liked: bool) -> None:
        """Likes or unlikes a song."""
        await self._request("PUT" if liked else "DELETE", f"/tracks/{quote(track_id, safe='')}/like")

    async def cover(self, track_id: str) -> tuple[bytes, str]:
        """The cover picture of a song and its content type."""
        try:
            async with self.session.get(
                f"{self.url}/api/v1/tracks/{quote(track_id, safe='')}/cover",
                headers=self._headers,
                timeout=aiohttp.ClientTimeout(total=20),
            ) as resp:
                if resp.status >= 400:
                    raise WavehouseError(resp.status, f"HTTP_{resp.status}")
                return await resp.read(), resp.headers.get("Content-Type", "image/jpeg")
        except (aiohttp.ClientError, TimeoutError) as err:
            raise WavehouseConnectionError(str(err)) from err

    async def tracks(self, **query: str) -> list[dict]:
        """Songs of the library (e.g. liked="true", album=…, artist=…)."""
        data = await self._request("GET", "/tracks?" + urlencode(query))
        return data["tracks"] if data else []

    async def playlists(self) -> list[dict]:
        """The user's playlists."""
        return await self._request("GET", "/playlists") or []

    async def playlist(self, playlist_id: str) -> dict:
        """A playlist with its items."""
        return await self._request("GET", f"/playlists/{quote(playlist_id, safe='')}")

    async def albums(self) -> list[dict]:
        """Albums of the library."""
        return await self._request("GET", "/albums") or []

    async def artists(self) -> list[dict]:
        """Artists of the library."""
        return await self._request("GET", "/artists") or []

    async def events(self) -> AsyncIterator[dict]:
        """The live events of the user (Server-Sent Events) until the stream ends.

        First {"topic": "_open"} once the stream is open (load the full state
        then, so no change is missed); a ping of the server comes as
        {"topic": "ping"}.
        """
        try:
            async with self.session.get(
                self.url + "/api/v1/events",
                headers={**self._headers, "Accept": "text/event-stream"},
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=20),
            ) as resp:
                if resp.status == 401:
                    raise WavehouseAuthError(401, "NOT_LOGGED_IN")
                if resp.status >= 400:
                    raise WavehouseError(resp.status, f"HTTP_{resp.status}")
                yield {"topic": "_open"}
                name, data = "", []
                async for raw in resp.content:
                    line = raw.decode("utf-8", "replace").rstrip("\r\n")
                    if line == "":
                        if name == "ping":
                            yield {"topic": "ping"}
                        elif data:
                            try:
                                yield json.loads("\n".join(data))
                            except json.JSONDecodeError:
                                pass
                        name, data = "", []
                    elif line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        data.append(line[5:].lstrip())
        except (aiohttp.ClientError, TimeoutError) as err:
            raise WavehouseConnectionError(str(err)) from err
