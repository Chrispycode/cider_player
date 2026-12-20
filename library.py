"""Translate Cider library pages to Home Assistant media browser nodes."""

import re

from homeassistant.components.media_player import BrowseError, BrowseMedia, MediaClass
from homeassistant.exceptions import HomeAssistantError

from .api import CiderClient, CiderError

SECTIONS = {
    "playlists": "Playlists",
    "albums": "Albums",
    "artists": "Artists",
    "songs": "Songs",
    "recently-added": "Recently added",
}
CLASSES = {
    "albums": MediaClass.ALBUM,
    "artists": MediaClass.ARTIST,
    "playlists": MediaClass.PLAYLIST,
    "songs": MediaClass.TRACK,
}
CHILDREN = {"artists": "albums", "albums": "songs", "playlists": "songs"}
PAGE_SIZE = 50
ITEM = re.compile(r"(albums|artists|playlists|songs)/([A-Za-z0-9_-][A-Za-z0-9._-]*)")


def _folder(key: str, title: str) -> BrowseMedia:
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_type="library",
        media_content_id=key,
        title=title,
        can_play=False,
        can_expand=True,
    )


def _item(kind: str, item: dict) -> BrowseMedia | None:
    if kind == "recently-added":
        kind = (item.get("type") or "").removeprefix("library-")
    key = f"{kind}/{item.get('id', '')}"
    if kind not in CLASSES or not item.get("id") or not ITEM.fullmatch(key):
        return None
    title = item.get("name") or item["id"]
    if item.get("artistName"):
        title += f" — {item['artistName']}"
    return BrowseMedia(
        media_class=CLASSES[kind],
        media_content_type=CLASSES[kind].value,
        media_content_id=key,
        title=title,
        can_play=kind != "artists",
        can_expand=kind in CHILDREN,
        thumbnail=(item.get("artwork") or {}).get("url"),
    )


async def browse(client: CiderClient, media_id: str | None) -> BrowseMedia:
    if not client.supports_v2:
        raise BrowseError("Library browsing requires Cider API v2")
    if not media_id or media_id == "library":
        root = _folder("library", "Cider")
        root.children = [_folder(key, label) for key, label in SECTIONS.items()]
        return root

    key, separator, page = media_id.partition(":")
    if separator and not re.fullmatch(r"[0-9]{1,9}", page):
        raise BrowseError("Invalid Cider page")
    offset = int(page or 0)
    if key in SECTIONS:
        path = kind = key
    elif (match := ITEM.fullmatch(key)) and match[1] in CHILDREN:
        kind = CHILDREN[match[1]]
        path = f"{key}/{kind}"
    else:
        raise BrowseError("Invalid Cider library folder")

    try:
        response = await client.library(path, offset, PAGE_SIZE)
    except CiderError as err:
        raise BrowseError(str(err)) from err
    data = response.get("data")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise BrowseError("Invalid Cider library page")
    items = data["items"]
    children = [
        node for item in items if isinstance(item, dict) and (node := _item(kind, item))
    ]
    total = (response.get("meta") or {}).get("total")
    end = offset + len(items)
    has_more = end < total if isinstance(total, int) else len(items) == PAGE_SIZE
    if items and has_more:
        children.append(_folder(f"{key}:{end}", "Next page"))
    folder = _folder(media_id, SECTIONS[kind])
    folder.children = children
    return folder


def playback_request(media_id: str) -> tuple[str, dict]:
    """Use library IDs, not Apple Music catalog IDs, for browser results."""
    match = ITEM.fullmatch(media_id)
    if not match or match[1] == "artists":
        raise HomeAssistantError("Select a Cider library song, album or playlist")
    kind, identifier = match.groups()
    if kind == "songs":
        return "play-href", {"href": f"/v1/me/library/songs/{identifier}"}
    return "play-collection", {"type": f"library-{kind}", "id": identifier}
