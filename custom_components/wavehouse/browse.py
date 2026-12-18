"""Media browser: liked songs, playlists, albums and artists of wavehouse.

Content ids: wavehouse://liked, wavehouse://playlists, wavehouse://albums,
wavehouse://artists, wavehouse://playlist/<id>, wavehouse://album/<album>|<artist>,
wavehouse://artist/<name>, wavehouse://track/<id>. A song inside a list is the
list with "?start=<index>": it plays the list from that song.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, unquote, urlencode

from homeassistant.components.media_player import BrowseError, BrowseMedia, MediaClass, MediaType

from .api import WavehouseClient

PREFIX = "wavehouse://"

TITLES = {
    "en": {"root": "wavehouse", "liked": "Liked songs", "playlists": "Playlists", "albums": "Albums", "artists": "Artists"},
    "de": {"root": "wavehouse", "liked": "Lieblingssongs", "playlists": "Playlists", "albums": "Alben", "artists": "Künstler"},
}


def titles(language: str | None) -> dict[str, str]:
    return TITLES["de" if (language or "").startswith("de") else "en"]


def album_id(name: str, artist: str) -> str:
    return f"{PREFIX}album/{quote(name, safe='')}|{quote(artist, safe='')}"


def parse(content_id: str) -> tuple[str, str, int | None]:
    """(kind, argument, start index) of a content id."""
    if not content_id.startswith(PREFIX):
        raise BrowseError(f"unknown media: {content_id}")
    rest, start = content_id[len(PREFIX) :], None
    if "?start=" in rest:
        rest, _, s = rest.partition("?start=")
        start = int(s) if s.isdigit() else 0
    kind, _, arg = rest.partition("/")
    return kind, arg, start


def _dir(title: str, content_id: str, media_class: MediaClass, playable: bool, children_class=None) -> BrowseMedia:
    return BrowseMedia(
        title=title,
        media_class=media_class,
        media_content_id=content_id,
        media_content_type=MediaType.MUSIC,
        can_play=playable,
        can_expand=True,
        children=[],
        children_media_class=children_class,
    )


async def songs(client: WavehouseClient, language: str | None, kind: str, arg: str) -> tuple[str, list[dict], dict | None]:
    """(title, songs, play context like the web UI) of a song list."""
    t = titles(language)
    if kind == "liked":
        return t["liked"], await client.tracks(liked="true", sort="custom"), {"label": t["liked"], "href": "/liked"}
    if kind == "playlist":
        data = await client.playlist(arg)
        name = data["playlist"]["name"]
        tracks = [i["track"] for i in data["items"] if i.get("track")]
        return name, tracks, {"label": name, "href": f"/playlist/{arg}"}
    if kind == "album":
        name, _, artist = (unquote(x) for x in arg.partition("|"))
        query = {"album": name, "sort": "title"} | ({"artist": artist} if artist else {})
        tracks = await client.tracks(**query)
        params = {"name": name} | ({"artist": artist} if artist else {})
        return name, tracks, {"label": name, "href": "/album?" + urlencode(params)}
    if kind == "artist":
        name = unquote(arg)
        tracks = await client.tracks(artist=name, sort="album")
        return name, tracks, {"label": name, "href": "/artist?" + urlencode({"name": name})}
    if kind == "track":
        return "", [{"id": arg}], None
    raise BrowseError(f"unknown media: {kind}")


async def browse(client: WavehouseClient, language: str | None, content_id: str | None) -> BrowseMedia:
    t = titles(language)
    if not content_id or content_id == PREFIX:
        root = _dir(t["root"], PREFIX, MediaClass.DIRECTORY, False, MediaClass.DIRECTORY)
        root.children = [
            _dir(t["liked"], PREFIX + "liked", MediaClass.PLAYLIST, True, MediaClass.TRACK),
            _dir(t["playlists"], PREFIX + "playlists", MediaClass.DIRECTORY, False, MediaClass.PLAYLIST),
            _dir(t["albums"], PREFIX + "albums", MediaClass.DIRECTORY, False, MediaClass.ALBUM),
            _dir(t["artists"], PREFIX + "artists", MediaClass.DIRECTORY, False, MediaClass.ARTIST),
        ]
        return root
    kind, arg, _ = parse(content_id)
    if kind == "playlists":
        node = _dir(t["playlists"], content_id, MediaClass.DIRECTORY, False, MediaClass.PLAYLIST)
        node.children = [
            _dir(p["name"], f"{PREFIX}playlist/{p['id']}", MediaClass.PLAYLIST, True, MediaClass.TRACK)
            for p in await client.playlists()
        ]
        return node
    if kind == "albums":
        node = _dir(t["albums"], content_id, MediaClass.DIRECTORY, False, MediaClass.ALBUM)
        node.children = [
            _dir(f"{a['name']} · {a['artist']}" if a.get("artist") else a["name"],
                 album_id(a["name"], a.get("artist") or ""), MediaClass.ALBUM, True, MediaClass.TRACK)
            for a in await client.albums()
        ]
        return node
    if kind == "artists":
        node = _dir(t["artists"], content_id, MediaClass.DIRECTORY, False, MediaClass.ARTIST)
        node.children = [
            _dir(a["name"], f"{PREFIX}artist/{quote(a['name'], safe='')}", MediaClass.ARTIST, True, MediaClass.TRACK)
            for a in await client.artists()
        ]
        return node
    title, tracks, _ = await songs(client, language, kind, arg)
    node = _dir(title, content_id, MediaClass.PLAYLIST, True, MediaClass.TRACK)
    base = content_id.partition("?")[0]
    node.children = [
        BrowseMedia(
            title=tr.get("title", tr["id"]),
            media_class=MediaClass.TRACK,
            media_content_id=f"{base}?start={i}",
            media_content_type=MediaType.TRACK,
            can_play=True,
            can_expand=False,
        )
        for i, tr in enumerate(tracks)
    ]
    return node


async def resolve(client: WavehouseClient, language: str | None, content_id: str) -> tuple[list[str], int, Any]:
    """(song ids, start index, context) to play a content id."""
    kind, arg, start = parse(content_id)
    _, tracks, context = await songs(client, language, kind, arg)
    ids = [t["id"] for t in tracks]
    return ids, min(start or 0, max(len(ids) - 1, 0)), context
