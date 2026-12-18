"""Live connection to wavehouse: one event stream per entry and a model of the player."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .api import WavehouseAuthError, WavehouseClient, WavehouseConnectionError, WavehouseError

_LOGGER = logging.getLogger(__name__)

# seconds without any line on the stream (the server pings every 25 s)
WATCHDOG = 60.0
# waits between connection attempts; the last one repeats
BACKOFF: tuple[float, ...] = (1, 2, 4, 8, 16, 30)


class WavehouseHub:
    """Keeps the shared player of one wavehouse user up to date."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: WavehouseClient) -> None:
        self.hass = hass
        self.entry = entry
        self.client = client
        self.user: dict[str, Any] = {}
        # GET /me/player: queue as song dicts, original as ids (None: no player yet)
        self.player: dict[str, Any] | None = None
        self.devices: list[dict[str, Any]] = []
        self.connected = False
        # when positionMs was true
        self.position_updated_at: datetime | None = None
        self._listeners: list[Callable[[], None]] = []
        self._task: asyncio.Task | None = None

    # ---------- model ----------

    @property
    def version(self) -> int:
        return self.player["version"] if self.player else 0

    def current_track(self) -> dict[str, Any] | None:
        p = self.player
        if not p or not 0 <= p["index"] < len(p["queue"]):
            return None
        return p["queue"][p["index"]]

    def next_track(self) -> dict[str, Any] | None:
        """The song that comes after the current one."""
        p = self.player
        if not p or not p["queue"] or not 0 <= p["index"] < len(p["queue"]):
            return None
        if p["repeat"] == "one":
            return p["queue"][p["index"]]
        if p["index"] + 1 < len(p["queue"]):
            return p["queue"][p["index"] + 1]
        return p["queue"][0] if p["repeat"] == "all" else None

    @callback
    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)

        def remove() -> None:
            if cb in self._listeners:
                self._listeners.remove(cb)

        return remove

    @callback
    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def reload(self) -> None:
        """Loads the whole player and the devices."""
        player, devices = await asyncio.gather(self.client.player(), self.client.devices())
        self.player, self.devices = player, devices
        self.position_updated_at = dt_util.utcnow()
        self.notify()

    # ---------- connection ----------

    async def start(self) -> None:
        self.user = (await self.client.me())["user"]
        self._task = self.entry.async_create_background_task(self.hass, self._run(), "wavehouse events")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            except Exception:  # noqa: BLE001 - the task already logged it
                pass
            self._task = None

    async def _run(self) -> None:
        attempt = 0
        while True:
            try:
                await self._stream()
            except WavehouseAuthError:
                self._set_connected(False)
                self.start_reauth()
                return
            except (WavehouseConnectionError, WavehouseError, TimeoutError) as err:
                _LOGGER.debug("wavehouse event stream ended: %s", err)
            except Exception:
                # an answer of an unexpected shape: connect again, do not stop
                _LOGGER.exception("unexpected error on the wavehouse event stream")
            if self.connected:
                attempt = 0
            self._set_connected(False)
            await asyncio.sleep(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            attempt += 1

    async def _stream(self) -> None:
        loop = asyncio.get_running_loop()
        async with asyncio.timeout(WATCHDOG) as watchdog:
            async for event in self.client.events():
                watchdog.reschedule(loop.time() + WATCHDOG)
                topic = event.get("topic")
                if topic == "_open":
                    await self.reload()
                    self._set_connected(True)
                elif topic == "player":
                    await self.apply_player(event.get("data") or {})
                elif topic == "devices":
                    self.devices = event.get("data") or []
                    self.notify()
                elif topic == "likes":
                    self._on_like(event.get("data") or {})

    @callback
    def start_reauth(self) -> None:
        """wavehouse refused the key (deleted): Home Assistant asks for a new one."""
        _LOGGER.warning("wavehouse refused the API key")
        self.entry.async_start_reauth(self.hass)

    def _set_connected(self, connected: bool) -> None:
        if self.connected != connected:
            self.connected = connected
            self.notify()

    async def apply_player(self, data: dict[str, Any]) -> None:
        """Takes a player view (event or answer of a push); a new queue is loaded."""
        p = self.player
        if p is not None and data.get("version", 0) <= p["version"]:
            # older than what Home Assistant knows (an answer that came late)
            return
        index = data.get("index", 0)
        if (
            p is None
            or data.get("queueVersion") != p["queueVersion"]
            or not 0 <= index < len(p["queue"])
            or p["queue"][index]["id"] != data.get("trackId")
        ):
            await self.reload()
            return
        for k in ("index", "positionMs", "playing", "shuffle", "repeat", "context", "activeDevice", "volume", "version"):
            if k in data:
                p[k] = data[k]
        self.position_updated_at = dt_util.utcnow()
        self.notify()

    def _on_like(self, data: dict[str, Any]) -> None:
        if not self.player:
            return
        for t in self.player["queue"]:
            if t["id"] == data.get("trackId"):
                t["liked"] = bool(data.get("liked"))
        self.notify()
