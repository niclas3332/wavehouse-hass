"""The shared player of a wavehouse user as a Home Assistant media player."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerEnqueue,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import WavehouseConfigEntry
from .api import WavehouseAuthError, WavehouseConflict, WavehouseConnectionError, WavehouseError
from .browse import browse, parse, resolve
from .commands import (
    next_body,
    play_body,
    previous_body,
    queue_body,
    repeat_body,
    seek_body,
    shuffle_body,
    volume_body,
)
from .const import DOMAIN, MAX_QUEUE, OPT_LAST_SOURCE
from .hub import WavehouseHub

FEATURES = (
    MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.SEEK
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.SHUFFLE_SET
    | MediaPlayerEntityFeature.REPEAT_SET
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.MEDIA_ENQUEUE
)


async def async_setup_entry(
    hass: HomeAssistant, entry: WavehouseConfigEntry, add_entities: AddConfigEntryEntitiesCallback
) -> None:
    add_entities([WavehousePlayer(entry)])


def device_info(entry: WavehouseConfigEntry) -> DeviceInfo:
    """The device of a wavehouse user (one per entry)."""
    return DeviceInfo(
        identifiers={(DOMAIN, entry.unique_id or entry.entry_id)},
        name=entry.title,
        manufacturer="wavehouse",
        configuration_url=entry.runtime_data.client.url,
    )


def ha_error(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders)


def command_error(hub: WavehouseHub, err: Exception) -> HomeAssistantError:
    """The error of a failed request; a refused key starts the reauth."""
    if isinstance(err, WavehouseAuthError):
        hub.start_reauth()
    return ha_error("command_failed", error=str(err))


class WavehousePlayer(MediaPlayerEntity):
    """Mirrors and controls the shared player of the user."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_media_content_type = MediaType.MUSIC
    _attr_media_image_remotely_accessible = False
    _attr_supported_features = FEATURES

    def __init__(self, entry: WavehouseConfigEntry) -> None:
        self.entry = entry
        self.hub: WavehouseHub = entry.runtime_data
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}-player"
        self._attr_device_info = device_info(entry)
        # the device id of Home Assistant in wavehouse; it never plays the sound
        self.device_id = f"home-assistant-{entry.entry_id}"
        # one command after the other, like the pushes of the web player
        self._lock = asyncio.Lock()

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hub.add_listener(self.async_write_ha_state))

    # ---------- state ----------

    @property
    def available(self) -> bool:
        return self.hub.connected

    @property
    def state(self) -> MediaPlayerState:
        p = self.hub.player
        if not p or self.hub.current_track() is None:
            return MediaPlayerState.IDLE
        return MediaPlayerState.PLAYING if p["playing"] else MediaPlayerState.PAUSED

    def _track(self) -> dict[str, Any] | None:
        return self.hub.current_track()

    @property
    def media_content_id(self) -> str | None:
        t = self._track()
        return t["id"] if t else None

    @property
    def media_title(self) -> str | None:
        t = self._track()
        return t["title"] if t else None

    @property
    def media_artist(self) -> str | None:
        t = self._track()
        return t["artist"] if t else None

    @property
    def media_album_name(self) -> str | None:
        t = self._track()
        return t["album"] if t else None

    @property
    def media_duration(self) -> int | None:
        t = self._track()
        return round(t["durationMs"] / 1000) if t else None

    @property
    def media_position(self) -> int | None:
        p = self.hub.player
        return round(p["positionMs"] / 1000) if p and self._track() else None

    @property
    def media_position_updated_at(self) -> datetime | None:
        return self.hub.position_updated_at if self._track() else None

    @property
    def media_image_hash(self) -> str | None:
        t = self._track()
        return t["id"] if t and t.get("hasCover") else None

    async def async_get_media_image(self) -> tuple[bytes | None, str | None]:
        t = self._track()
        if not t or not t.get("hasCover"):
            return None, None
        try:
            return await self.hub.client.cover(t["id"])
        except (WavehouseError, WavehouseConnectionError):
            return None, None

    @property
    def volume_level(self) -> float | None:
        return self.hub.player["volume"] if self.hub.player else None

    @property
    def shuffle(self) -> bool | None:
        return self.hub.player["shuffle"] if self.hub.player else None

    @property
    def repeat(self) -> RepeatMode | None:
        return RepeatMode(self.hub.player["repeat"]) if self.hub.player else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        nxt = self.hub.next_track()
        if not nxt:
            return {}
        return {"next_title": nxt["title"], "next_artist": nxt["artist"]}

    # ---------- outputs ----------

    def _device_name(self, d: dict[str, Any]) -> str:
        if d.get("name"):
            return d["name"]
        browser = d.get("browser") or ""
        if not d.get("os"):
            return browser
        word = "auf" if (self.hass.config.language or "").startswith("de") else "on"
        return f"{browser} {word} {d['os']}"

    def _sources(self) -> list[tuple[str, str]]:
        """(name, device id) of every output the user can choose."""
        out: list[tuple[str, str]] = []
        seen: dict[str, int] = {}
        for d in self.hub.devices:
            if d.get("busy"):
                continue
            name = self._device_name(d)
            seen[name] = seen.get(name, 0) + 1
            out.append((name if seen[name] == 1 else f"{name} ({seen[name]})", d["id"]))
        active = self.hub.player["activeDevice"] if self.hub.player else ""
        if active and active not in {i for _, i in out} and "," in active:
            names = {d["id"]: self._device_name(d) for d in self.hub.devices}
            parts = active.split(",")
            if all(p in names for p in parts):
                out.append((", ".join(names[p] for p in parts), active))
        return out

    @property
    def source_list(self) -> list[str]:
        return [n for n, _ in self._sources()]

    @property
    def source(self) -> str | None:
        active = self.hub.player["activeDevice"] if self.hub.player else ""
        return next((n for n, i in self._sources() if i == active), None) if active else None

    def _online(self, device: str) -> bool:
        free = {d["id"] for d in self.hub.devices if not d.get("busy")}
        return bool(device) and all(p in free for p in device.split(","))

    async def _transfer(self, device: str) -> None:
        try:
            await self.hub.client.transfer(device)
        except (WavehouseError, WavehouseConnectionError) as err:
            raise command_error(self.hub, err) from err
        await self.hub.reload()

    async def _pick_output(self) -> None:
        """No device plays the sound: use the output chosen last in Home Assistant."""
        last = self.entry.options.get(OPT_LAST_SOURCE, "")
        if not self._online(last):
            raise ha_error("no_output")
        await self._transfer(last)

    def _position_ms(self) -> int:
        p = self.hub.player
        if not p:
            return 0
        pos = p["positionMs"]
        if p["playing"] and self.hub.position_updated_at:
            pos += int((dt_util.utcnow() - self.hub.position_updated_at).total_seconds() * 1000)
        return pos

    # ---------- commands ----------

    async def send(self, build: Callable[[dict[str, Any]], dict[str, Any]], need_queue: bool = True) -> None:
        async with self._lock:
            await self._send(build, need_queue)

    async def _send(self, build: Callable[[dict[str, Any]], dict[str, Any]], need_queue: bool = True) -> None:
        """Sends a change; on QUEUE_CHANGED it reloads and sends it once more
        with the whole queue (the stored one may still hold deleted songs).
        A change that plays picks an output first when none is online."""
        for attempt in (0, 1):
            if not self.hub.player or (need_queue and not self.hub.player["queue"]):
                raise ha_error("nothing_to_play")
            body = build(self.hub.player)
            if body["playing"] and not self._online(self.hub.player["activeDevice"]):
                await self._pick_output()
                body = build(self.hub.player)
            if attempt and "queue" not in body:
                p = self.hub.player
                body["queue"] = [t["id"] for t in p["queue"]]
                body["original"] = list(p.get("original") or body["queue"])
            try:
                view = await self.hub.client.put_player(body)
            except WavehouseConflict as err:
                if attempt:
                    raise ha_error("command_failed", error=str(err)) from err
                await self.hub.reload()
                continue
            except (WavehouseError, WavehouseConnectionError) as err:
                raise command_error(self.hub, err) from err
            await self.hub.apply_player(view)
            return

    async def async_media_play(self) -> None:
        await self.send(lambda p: play_body(p, self.device_id, self._position_ms(), True))

    async def async_media_pause(self) -> None:
        await self.send(lambda p: play_body(p, self.device_id, self._position_ms(), False))

    async def async_media_next_track(self) -> None:
        await self.send(lambda p: next_body(p, self.device_id))

    async def async_media_previous_track(self) -> None:
        await self.send(lambda p: previous_body(p, self.device_id, self._position_ms()))

    async def async_media_seek(self, position: float) -> None:
        await self.send(lambda p: seek_body(p, self.device_id, int(position * 1000)))

    async def async_set_volume_level(self, volume: float) -> None:
        await self.send(lambda p: volume_body(p, self.device_id, self._position_ms(), volume))

    async def async_set_shuffle(self, shuffle: bool) -> None:
        await self.send(lambda p: shuffle_body(p, self.device_id, self._position_ms(), shuffle))

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        await self.send(lambda p: repeat_body(p, self.device_id, self._position_ms(), str(repeat)))

    async def async_select_source(self, source: str) -> None:
        device = next((i for n, i in self._sources() if n == source), None)
        if device is None:
            raise ha_error("unknown_source", source=source)
        if self.hub.player is None:
            raise ha_error("nothing_to_play")
        async with self._lock:
            await self._transfer(device)
        self.hass.config_entries.async_update_entry(self.entry, options={**self.entry.options, OPT_LAST_SOURCE: device})

    # ---------- media browser ----------

    async def async_browse_media(
        self, media_content_type: MediaType | str | None = None, media_content_id: str | None = None
    ) -> BrowseMedia:
        return await browse(self.hub.client, self.hass.config.language, media_content_id)

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, enqueue: MediaPlayerEnqueue | None = None, **kwargs: Any
    ) -> None:
        try:
            ids, start, context = await resolve(self.hub.client, self.hass.config.language, media_id)
        except (WavehouseError, WavehouseConnectionError) as err:
            raise command_error(self.hub, err) from err
        if not ids:
            raise ha_error("nothing_to_play")
        async with self._lock:
            await self._play_media(ids, start, context, enqueue, parse(media_id)[2] is not None)

    async def _play_media(
        self, ids: list[str], start: int, context: Any, enqueue: MediaPlayerEnqueue | None, one_song: bool
    ) -> None:
        p = self.hub.player
        if enqueue in (MediaPlayerEnqueue.NEXT, MediaPlayerEnqueue.ADD) and p and p["queue"]:
            # a song inside a list ("?start=") adds only that song
            new = [ids[start]] if one_song else ids
            await self._send(lambda p: self._enqueue_body(p, new, enqueue == MediaPlayerEnqueue.NEXT))
            return
        if start >= MAX_QUEUE:
            ids, start = ids[start : start + MAX_QUEUE], 0
        else:
            ids = ids[:MAX_QUEUE]
        if not p or not self._online(p["activeDevice"]):
            last = self.entry.options.get(OPT_LAST_SOURCE, "")
            if not self._online(last):
                raise ha_error("no_output")
            if p is None:
                # a new user has no player yet: the queue first, without sound
                try:
                    await self.hub.client.put_player(queue_body(None, self.device_id, ids, start, context, playing=False))
                except (WavehouseError, WavehouseConnectionError) as err:
                    raise command_error(self.hub, err) from err
                await self.hub.reload()
            await self._transfer(last)
        await self._send(lambda p: queue_body(p, self.device_id, ids, start, context), need_queue=False)

    def _enqueue_body(self, p: dict[str, Any], ids: list[str], after_current: bool) -> dict[str, Any]:
        """Adds songs after the current one or at the end; song and playing stay."""
        cur = [t["id"] for t in p["queue"]]
        new = ids[: max(0, MAX_QUEUE - len(cur))]
        queue = cur[: p["index"] + 1] + new + cur[p["index"] + 1 :] if after_current else cur + new
        body = play_body(p, self.device_id, self._position_ms(), p["playing"])
        body.update(queue=queue, original=list(p.get("original") or cur) + new)
        return body
