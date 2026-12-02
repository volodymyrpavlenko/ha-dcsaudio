"""Media player entity for dCS DAC."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.media_player import (
    BrowseMedia,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
    RepeatMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DCSCoordinator
from .entity import DCSEntity

_LOGGER = logging.getLogger(__name__)
_RESUME_RADIO = "dcsaudio:resume-radio"

# Map DAC state strings to HA states
_STATE_MAP = {
    "playing": MediaPlayerState.PLAYING,
    "paused": MediaPlayerState.PAUSED,
    "transitioning": MediaPlayerState.BUFFERING,
    "stopped": MediaPlayerState.IDLE,
}

# Base features always available
_BASE_FEATURES = (
    MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.SELECT_SOURCE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.TURN_ON
    | MediaPlayerEntityFeature.TURN_OFF
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DCSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([DCSMediaPlayer(coordinator)])


class DCSMediaPlayer(DCSEntity, MediaPlayerEntity):
    """Media player entity for dCS DAC."""

    _attr_name = None  # Use device name directly
    _attr_media_content_type = MediaType.MUSIC

    def __init__(self, coordinator: DCSCoordinator) -> None:
        super().__init__(coordinator, "media_player")
        self._last_radio: str | None = None
        self._last_station: tuple[str, str] | None = None

        # Build source list from input modes enum
        self._source_value_to_title: dict[str, str] = {}
        self._source_title_to_value: dict[str, str] = {}
        for opt in coordinator.enums.get("input_modes", []):
            val = str(opt["value"])
            title = opt["title"]
            self._source_value_to_title[val] = title
            self._source_title_to_value[title] = val

    @property
    def _player_data(self) -> dict[str, Any]:
        if self.coordinator.data is None:
            return {}
        return self.coordinator.data.get("player_data") or {}

    @property
    def _controls(self) -> dict[str, Any]:
        return self._player_data.get("controls") or {}

    @property
    def _track_roles(self) -> dict[str, Any]:
        return self._player_data.get("trackRoles") or {}

    @property
    def _media_roles(self) -> dict[str, Any]:
        return self._player_data.get("mediaRoles") or {}

    # ── State ──

    @property
    def state(self) -> MediaPlayerState | None:
        if self.coordinator.data and self.coordinator.data.get("power_sleep"):
            return MediaPlayerState.OFF
        dac_state = self._player_data.get("state")
        return _STATE_MAP.get(dac_state, MediaPlayerState.IDLE)

    @property
    def _radio_source(self) -> str | None:
        """Return the station list associated with the active radio stream."""
        if self.state not in (
            MediaPlayerState.PLAYING,
            MediaPlayerState.PAUSED,
            MediaPlayerState.BUFFERING,
        ):
            return None
        meta = (self._track_roles.get("mediaData") or {}).get("metaData") or {}
        return {"Custom Radio": "custom", "airableRadios": "favorite"}.get(
            meta.get("serviceID")
        )

    def _radio_stations(self, source: str) -> list[dict[str, str]]:
        if source == "favorite":
            return self.coordinator.favorite_radios
        return [
            radio
            for radio in self.coordinator.custom_radios
            if radio.get("name") and radio.get("url")
        ]

    def _current_radio_index(
        self, source: str, stations: list[dict[str, str]]
    ) -> int | None:
        roles = self._media_roles
        if source == "favorite":
            path = roles.get("path")
            return next(
                (index for index, station in enumerate(stations) if station["path"] == path),
                None,
            )
        resources = (roles.get("mediaData") or {}).get("resources") or []
        urls = {resource.get("uri") for resource in resources}
        saved_path = str(roles.get("path") or "").startswith("customradio:")
        return next(
            (
                index
                for index, station in enumerate(stations)
                if station["url"] in urls
                or (saved_path and not any(urls) and station["name"] == roles.get("title"))
            ),
            None,
        )

    @property
    def supported_features(self) -> MediaPlayerEntityFeature:
        features = _BASE_FEATURES
        controls = self._controls
        if controls.get("pause"):
            features |= MediaPlayerEntityFeature.PAUSE
        source = self._radio_source
        if source:
            stations = self._radio_stations(source)
            if len(stations) > 1 and (
                source == "favorite"
                or self._current_radio_index(source, stations) is not None
            ):
                features |= (
                    MediaPlayerEntityFeature.NEXT_TRACK
                    | MediaPlayerEntityFeature.PREVIOUS_TRACK
                )
        else:
            if controls.get("next_"):
                features |= MediaPlayerEntityFeature.NEXT_TRACK
            if controls.get("previous"):
                features |= MediaPlayerEntityFeature.PREVIOUS_TRACK
        if controls.get("seekTime"):
            features |= MediaPlayerEntityFeature.SEEK
        play_modes = controls.get("playMode", {})
        if any(play_modes.values()):
            features |= (
                MediaPlayerEntityFeature.SHUFFLE_SET
                | MediaPlayerEntityFeature.REPEAT_SET
            )
        return features

    # ── Volume ──

    @property
    def volume_level(self) -> float | None:
        if self.coordinator.data is None:
            return None
        idx = self.coordinator.data.get("volume_index")
        if idx is None:
            return None
        return idx / 130.0

    @property
    def is_volume_muted(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get("mute")

    async def async_set_volume_level(self, volume: float) -> None:
        await self.coordinator.client.set_volume_index(round(volume * 130))

    async def async_mute_volume(self, mute: bool) -> None:
        await self.coordinator.client.set_mute(mute)

    async def async_volume_up(self) -> None:
        if self.coordinator.data:
            idx = self.coordinator.data.get("volume_index", 0)
            await self.coordinator.client.set_volume_index(min(130, idx + 1))

    async def async_volume_down(self) -> None:
        if self.coordinator.data:
            idx = self.coordinator.data.get("volume_index", 0)
            await self.coordinator.client.set_volume_index(max(0, idx - 1))

    # ── Source ──

    @property
    def source(self) -> str | None:
        if self.coordinator.data is None:
            return None
        raw = self.coordinator.data.get("input")
        if raw is None:
            return None
        return self._source_value_to_title.get(str(raw), str(raw))

    @property
    def source_list(self) -> list[str]:
        return list(self._source_title_to_value)

    async def async_select_source(self, source: str) -> None:
        value = self._source_title_to_value.get(source, source)
        await self.coordinator.client.set_input(value)

    # ── Transport ──

    async def async_media_play(self) -> None:
        await self.coordinator.client.player_play()

    async def async_media_pause(self) -> None:
        await self.coordinator.client.player_pause()

    async def async_media_stop(self) -> None:
        await self.coordinator.client.player_stop()

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.client.set_power_sleep(False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.client.set_power_sleep(True)

    def _remember_radio(self, source: str, station: dict[str, str]) -> None:
        self._last_station = (source, station["path" if source == "favorite" else "url"])
        self._last_radio = station["name"]

    async def _play_saved_radio(self, source: str, station: dict[str, str]) -> bool:
        if source == "favorite":
            if not await self.coordinator.client.play_favorite_radio(station["path"]):
                return False
        else:
            await self.coordinator.client.play_uri(station["url"], station["name"])
        self._remember_radio(source, station)
        return True

    async def _play_radio_offset(self, source: str, offset: int) -> None:
        """Move within the saved station list for this source."""
        if source == "favorite":
            await self.coordinator.async_refresh_favorite_radios()
        else:
            await self.coordinator.async_refresh_radios()
        stations = self._radio_stations(source)
        if len(stations) < 2:
            return
        index = self._current_radio_index(source, stations)
        if index is None:
            if source != "favorite":
                return
            index = -1 if offset > 0 else 0
        await self._play_saved_radio(source, stations[(index + offset) % len(stations)])

    async def async_media_next_track(self) -> None:
        if source := self._radio_source:
            await self._play_radio_offset(source, 1)
        else:
            await self.coordinator.client.player_next()

    async def async_media_previous_track(self) -> None:
        if source := self._radio_source:
            await self._play_radio_offset(source, -1)
        else:
            await self.coordinator.client.player_previous()

    # ── Now Playing ──

    @property
    def media_title(self) -> str | None:
        return self._track_roles.get("title") or self._media_roles.get("title")

    @property
    def media_artist(self) -> str | None:
        artist_info = self._track_roles.get("dcsArtistInfo")
        if artist_info:
            return artist_info.get("title")
        meta = (self._track_roles.get("mediaData") or {}).get("metaData") or {}
        return meta.get("artist") or meta.get("organization")

    @property
    def media_album_name(self) -> str | None:
        album_info = self._track_roles.get("dcsAlbumInfo")
        if album_info:
            return album_info.get("title")
        meta = (self._track_roles.get("mediaData") or {}).get("metaData") or {}
        return meta.get("album")

    @property
    def media_image_url(self) -> str | None:
        album_info = self._track_roles.get("dcsAlbumInfo")
        if album_info:
            url = album_info.get("icon")
            if url:
                return url
        return self._track_roles.get("icon")

    @property
    def media_duration(self) -> int | None:
        status = self._player_data.get("status") or {}
        duration_ms = status.get("duration", 0)
        if duration_ms:
            return duration_ms // 1000
        return None

    @property
    def media_position(self) -> int | None:
        if self.coordinator.data is None:
            return None
        pt = self.coordinator.data.get("play_time")
        if isinstance(pt, (int, float)) and pt:
            return int(pt) // 1000
        return None

    # ── Shuffle / Repeat ──

    @property
    def shuffle(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        pm = self.coordinator.data.get("play_mode")
        if isinstance(pm, dict):
            mode = pm.get("playerPlayMode", "normal")
        elif isinstance(pm, str):
            mode = pm
        else:
            return None
        return mode in ("shuffle", "shuffleRepeatAll")

    @property
    def repeat(self) -> RepeatMode | None:
        if self.coordinator.data is None:
            return None
        pm = self.coordinator.data.get("play_mode")
        if isinstance(pm, dict):
            mode = pm.get("playerPlayMode", "normal")
        elif isinstance(pm, str):
            mode = pm
        else:
            return None
        if mode == "repeatOne":
            return RepeatMode.ONE
        if mode in ("repeatAll", "shuffleRepeatAll"):
            return RepeatMode.ALL
        return RepeatMode.OFF

    async def async_set_shuffle(self, shuffle: bool) -> None:
        current_repeat = self.repeat or RepeatMode.OFF
        if shuffle:
            mode = (
                "shuffleRepeatAll"
                if current_repeat == RepeatMode.ALL
                else "shuffle"
            )
        else:
            mode = "repeatAll" if current_repeat == RepeatMode.ALL else "normal"
        await self.coordinator.client.write_value(
            "settings:/mediaPlayer/playMode", mode
        )

    async def async_set_repeat(self, repeat: RepeatMode) -> None:
        is_shuffle = self.shuffle or False
        if repeat == RepeatMode.ONE:
            mode = "repeatOne"
        elif repeat == RepeatMode.ALL:
            mode = "shuffleRepeatAll" if is_shuffle else "repeatAll"
        else:
            mode = "shuffle" if is_shuffle else "normal"
        await self.coordinator.client.write_value(
            "settings:/mediaPlayer/playMode", mode
        )

    # ── Play Media ──

    async def async_play_media(
        self, media_type: MediaType | str, media_id: str, **kwargs: Any
    ) -> None:
        """Play a URL, a saved station name, or the resume-radio command."""
        _LOGGER.debug("play_media called: type=%s id=%s", media_type, media_id)

        if media_id == _RESUME_RADIO:
            await self._resume_radio()
            return

        if media_id.startswith(("http://", "https://")):
            await self.coordinator.client.play_uri(media_id)
            return

        # Try to find and play a matching custom radio by name
        await self.coordinator.async_refresh_radios()
        if await self.coordinator.client.play_custom_radio(media_id):
            for station in self._radio_stations("custom"):
                if station["name"] == media_id:
                    self._remember_radio("custom", station)
                    return
            self._last_station, self._last_radio = None, media_id
            return

        await self.coordinator.async_refresh_favorite_radios()
        for station in self._radio_stations("favorite"):
            if station["name"] == media_id and await self._play_saved_radio("favorite", station):
                return
        _LOGGER.warning("play_media: no radio named '%s'", media_id)

    async def _resume_radio(self) -> None:
        """Play the last saved station, or the first available list entry."""
        await asyncio.gather(
            self.coordinator.async_refresh_favorite_radios(),
            self.coordinator.async_refresh_radios(),
        )
        favorites = self._radio_stations("favorite")
        custom = self._radio_stations("custom")
        if self._last_station:
            source, identifier = self._last_station
            stations, key = (favorites, "path") if source == "favorite" else (custom, "url")
            for station in stations:
                if station[key] == identifier and await self._play_saved_radio(source, station):
                    return
        if favorites and await self._play_saved_radio("favorite", favorites[0]):
            return
        if custom:
            await self._play_saved_radio("custom", custom[0])

    async def async_browse_media(
        self,
        media_content_type: MediaType | str | None = None,
        media_content_id: str | None = None,
    ) -> BrowseMedia:
        """Show saved custom radios in the media browser."""
        radios = await self.coordinator.client.get_custom_radios()
        children = [
            BrowseMedia(
                title=radio.get("name", "Unknown"),
                media_class="music",
                media_content_type=MediaType.URL,
                media_content_id=radio.get("url", ""),
                can_play=True,
                can_expand=False,
                thumbnail=None,
            )
            for radio in radios
            if radio.get("url")
        ]
        return BrowseMedia(
            title="Custom Radios",
            media_class="directory",
            media_content_type="",
            media_content_id="",
            can_play=False,
            can_expand=True,
            children=children,
        )

    @staticmethod
    def _format_audio(sample_rate: int | None, bit_depth: int | None) -> str | None:
        """Format sample rate and bit depth as e.g. '16/44.1kHz', 'DSD64'."""
        if not sample_rate:
            return None
        # DSD: bit_depth==1 or sample rate is a DSD multiple of 2.8224 MHz
        dsd_base = 2_822_400
        if bit_depth == 1 or (sample_rate >= dsd_base and sample_rate % dsd_base == 0):
            multiplier = sample_rate // dsd_base
            return f"DSD{64 * multiplier}"
        # PCM: show as "bits/rate_kHz"
        rate_khz = sample_rate / 1000
        rate_str = f"{rate_khz:g}kHz"
        if bit_depth:
            return f"{bit_depth}/{rate_str}"
        return rate_str

    @property
    def app_name(self) -> str | None:
        """Source and audio format, e.g. 'Radio (16/44.1kHz)' or 'SPDIF 3 (24/96kHz)'."""
        if self.coordinator.data is None:
            return None
        fmt = self._format_audio(
            self.coordinator.data.get("sample_rate"),
            self.coordinator.data.get("bit_depth"),
        )
        # Determine source label
        raw_input = self.coordinator.data.get("input")
        is_network = str(raw_input).lower() == "network" if raw_input else False

        if is_network:
            # Use service ID from playing media (e.g. "Tidal", "Spotify", "Custom Radio")
            meta = (self._track_roles.get("mediaData") or {}).get("metaData") or {}
            label = meta.get("serviceID") or "Network"
        else:
            # Use the human-readable input name
            label = self._source_value_to_title.get(str(raw_input), str(raw_input)) if raw_input else None

        if label and fmt:
            return f"{label} ({fmt})"
        return label or fmt

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Expose additional audio info as attributes."""
        attrs: dict[str, Any] = {}
        meta = (self._track_roles.get("mediaData") or {})
        resources = meta.get("resources", [])
        if resources:
            r = resources[0]
            if "codec" in r:
                attrs["codec"] = r["codec"]
            if "bitRate" in r:
                attrs["bitrate"] = r["bitRate"]

        service_id = (meta.get("metaData") or {}).get("serviceID")
        if service_id:
            attrs["service"] = service_id

        # Track saved stations started from Mosaic as well.
        if source := self._radio_source:
            stations = self._radio_stations(source)
            index = self._current_radio_index(source, stations)
            if index is not None:
                self._remember_radio(source, stations[index])

        if self._last_radio:
            attrs["last_radio"] = self._last_radio

        if self.coordinator.custom_radios:
            attrs["custom_radios"] = [
                r.get("name", "") for r in self.coordinator.custom_radios
            ]
        attrs["favorite_radios"] = [radio["name"] for radio in self.coordinator.favorite_radios]

        return attrs
