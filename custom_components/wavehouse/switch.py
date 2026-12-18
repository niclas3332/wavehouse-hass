"""Switch "Song liked": the like of the song that plays now."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WavehouseConfigEntry
from .api import WavehouseConnectionError, WavehouseError
from .hub import WavehouseHub
from .media_player import command_error, device_info, ha_error


async def async_setup_entry(
    hass: HomeAssistant, entry: WavehouseConfigEntry, add_entities: AddConfigEntryEntitiesCallback
) -> None:
    add_entities([LikedSwitch(entry)])


class LikedSwitch(SwitchEntity):
    """On: the current song is liked. Turning it likes or unlikes the song."""

    _attr_has_entity_name = True
    _attr_translation_key = "song_liked"

    def __init__(self, entry: WavehouseConfigEntry) -> None:
        self.hub: WavehouseHub = entry.runtime_data
        self._attr_unique_id = f"{entry.unique_id or entry.entry_id}-liked"
        self._attr_device_info = device_info(entry)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self.hub.add_listener(self.async_write_ha_state))

    @property
    def available(self) -> bool:
        return self.hub.connected and self.hub.current_track() is not None

    @property
    def is_on(self) -> bool | None:
        t = self.hub.current_track()
        return bool(t["liked"]) if t else None

    @property
    def icon(self) -> str:
        return "mdi:heart" if self.is_on else "mdi:heart-outline"

    async def _set(self, liked: bool) -> None:
        t = self.hub.current_track()
        if t is None:
            raise ha_error("nothing_to_play")
        before = t["liked"]
        t["liked"] = liked
        self.hub.notify()
        try:
            await self.hub.client.like(t["id"], liked)
        except (WavehouseError, WavehouseConnectionError) as err:
            t["liked"] = before
            self.hub.notify()
            raise command_error(self.hub, err) from err

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self._set(False)
