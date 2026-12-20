"""Home Assistant media player for Cider."""

from datetime import UTC, datetime

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    RepeatMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_NAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .api import CiderClient, CiderError
from .const import (
    CONF_APP_TOKEN,
    CONF_HOSTS,
    CONF_PORT,
    CONF_USE_SSL,
    DEFAULT_NAME,
    DEFAULT_PORT,
    DOMAIN,
)
from .library import browse, playback_request

REPEAT_MODES = {"none": RepeatMode.OFF, "one": RepeatMode.ONE, "all": RepeatMode.ALL}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Cider Media Player platform."""
    client = CiderClient(
        async_get_clientsession(hass),
        entry.data.get(CONF_HOSTS) or [entry.data[CONF_HOST]],
        entry.data.get(CONF_PORT, DEFAULT_PORT),
        entry.data[CONF_APP_TOKEN],
        entry.data.get(CONF_USE_SSL, False),
    )
    name = entry.data.get(CONF_NAME, DEFAULT_NAME)
    async_add_entities([CiderMediaPlayer(client, name)], True)


class CiderMediaPlayer(MediaPlayerEntity):
    """Representation of a Cider Media Player."""

    _attr_has_entity_name = True
    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_should_poll = True
    _attr_media_content_type = "music"
    _base_features = (
        MediaPlayerEntityFeature.PLAY
        | MediaPlayerEntityFeature.PAUSE
        | MediaPlayerEntityFeature.STOP
        | MediaPlayerEntityFeature.VOLUME_SET
        | MediaPlayerEntityFeature.NEXT_TRACK
        | MediaPlayerEntityFeature.PREVIOUS_TRACK
        | MediaPlayerEntityFeature.SEEK
        | MediaPlayerEntityFeature.VOLUME_MUTE
    )

    _v2_features = (
        MediaPlayerEntityFeature.BROWSE_MEDIA
        | MediaPlayerEntityFeature.PLAY_MEDIA
        | MediaPlayerEntityFeature.SHUFFLE_SET
        | MediaPlayerEntityFeature.REPEAT_SET
    )
    _attr_supported_features = _base_features

    def __init__(self, client: CiderClient, name: str) -> None:
        self._client = client
        self._attr_unique_id = f"{DOMAIN}_{name}"
        self._attr_name = name
        self._restore_volume: float | None = None

    @property
    def icon(self) -> str:
        if self.state == MediaPlayerState.PLAYING:
            return "mdi:speaker-pause"
        if self.state == MediaPlayerState.PAUSED:
            return "mdi:speaker-play"
        return "mdi:speaker-off"

    def _set_volume(self, level: float | None) -> None:
        self._attr_volume_level = level
        self._attr_is_volume_muted = level == 0 if level is not None else None
        if level:
            self._restore_volume = level

    async def async_update(self) -> None:
        """Fetch latest state."""
        try:
            data = await self._client.snapshot()
        except CiderError:
            self._attr_available = False
            return

        self._attr_available = True
        self._attr_supported_features = self._base_features
        if self._client.supports_v2:
            self._attr_supported_features |= self._v2_features
        self._attr_shuffle = data.get("shuffleMode")
        self._attr_repeat = REPEAT_MODES.get(data.get("repeatMode"))
        self._attr_state = {
            "playing": MediaPlayerState.PLAYING,
            "paused": MediaPlayerState.PAUSED,
            "stopped": MediaPlayerState.IDLE,
        }[data["state"]]
        self._set_volume(data.get("volume"))
        info = data.get("nowPlaying") or {}
        self._attr_extra_state_attributes = (
            {
                "in_favorites": info.get("inFavorites"),
                "in_library": info.get("inLibrary"),
            }
            if self._client.supports_v2 and info
            else {}
        )
        self._attr_media_title = info.get("name")
        self._attr_media_artist = info.get("artistName")
        self._attr_media_album_name = info.get("albumName")
        self._attr_media_album_artist = (
            info.get("albumArtistName") or self._attr_media_artist
        )
        self._attr_media_image_url = (info.get("artwork") or {}).get("url")
        timing = data.get("time") or {}
        self._attr_media_duration = timing.get("duration") if info else None
        if not self._attr_media_duration and info.get("durationInMillis") is not None:
            self._attr_media_duration = info["durationInMillis"] / 1000
        self._attr_media_position = timing.get("currentTime") if info else None
        self._attr_media_position_updated_at = (
            datetime.now(UTC) if self._attr_media_position is not None else None
        )

    async def _command(self, action: str, **body) -> None:
        try:
            await self._client.command(action, **body)
        except CiderError as err:
            raise HomeAssistantError(f"Cider {action} failed: {err}") from err

    async def async_browse_media(
        self, media_content_type=None, media_content_id=None
    ) -> BrowseMedia:
        return await browse(self._client, media_content_id)

    async def async_play_media(self, media_type: str, media_id: str, **kwargs) -> None:
        action, body = playback_request(media_id)
        await self._command(action, **body)

    async def async_set_shuffle(self, shuffle: bool) -> None:
        await self._command("shuffle", enabled=shuffle)
        self._attr_shuffle = shuffle

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        await self._command(
            "repeat", mode="none" if repeat == RepeatMode.OFF else repeat
        )
        self._attr_repeat = repeat

    async def async_set_favorite(self, favorite: bool) -> None:
        """Set or clear the current track's rating without disliking it."""
        if not self.extra_state_attributes:
            raise HomeAssistantError(
                "Favorites require Cider API v2 and a current track"
            )
        await self._command("favorite", rating=int(favorite))
        self._attr_extra_state_attributes = {
            **self._attr_extra_state_attributes,
            "in_favorites": favorite,
        }

    async def async_media_play(self) -> None:
        await self._command("play")
        self._attr_state = MediaPlayerState.PLAYING

    async def async_media_pause(self) -> None:
        await self._command("pause")
        self._attr_state = MediaPlayerState.PAUSED

    async def async_media_stop(self) -> None:
        await self._command("stop")
        self._attr_state = MediaPlayerState.IDLE

    async def async_media_next_track(self) -> None:
        await self._command("next")

    async def async_media_previous_track(self) -> None:
        await self._command("previous")

    async def async_set_volume_level(self, volume: float) -> None:
        await self._command("volume", volume=volume)
        self._set_volume(volume)

    async def async_mute_volume(self, mute: bool) -> None:
        if mute:
            await self.async_set_volume_level(0)
        elif self._restore_volume is not None:
            await self.async_set_volume_level(self._restore_volume)
        else:
            raise HomeAssistantError("Set the volume first; no previous level is known")

    async def async_media_seek(self, position: float) -> None:
        await self._command("seek", position=position)
