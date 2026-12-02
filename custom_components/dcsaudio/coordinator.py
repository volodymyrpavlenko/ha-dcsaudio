"""DataUpdateCoordinator for dCS DAC."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CORE_SUBSCRIBE_PATHS,
    DOMAIN,
    ENTITY_SUBSCRIBE_PATHS,
    PATH_TO_KEY,
    PCM_PEAK_CONTROL_PATH,
)
from .dcs_client import DCSClient

_LOGGER = logging.getLogger(__name__)

# Additional paths to read on initial load (not in info())
_EXTRA_PATHS = [
    "dcsworker:/dcs/controls/channelSwap",
    "dcsworker:/dcs/controls/balance",
    "dcsworker:/dcs/unitSettings/logoIllumination",
    "dcsworker:/dcs/unitSettings/headphoneLevel",
    "dcsworker:/dcs/unitSettings/dualAES",
    "dcsworker:/dcs/controls/USBClass",
]


class DCSCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Push-based coordinator wrapping DCSClient."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        client: DCSClient,
        enums: dict[str, list[dict[str, Any]]],
        device_info: dict[str, Any],
        custom_radios: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(
            hass, _LOGGER, name="dCS", update_interval=None, config_entry=entry
        )
        self.client = client
        self.enums = enums
        self._device_info = device_info
        self.custom_radios: list[dict[str, str]] = custom_radios or []
        self.favorite_radios: list[dict[str, str]] = []
        self._unsubscribe_registry: Callable | None = None
        self._current_paths: list[str] = []

    @property
    def serial_number(self) -> str:
        return self._device_info.get("serial_number", "unknown")

    @property
    def mac_address(self) -> str:
        return self._device_info.get("mac_address", "")

    @property
    def device_name(self) -> str:
        return self._device_info.get("device_name", "dCS DAC")

    @property
    def unit_type(self) -> str:
        return self._device_info.get("unit_type", "DAC")

    @property
    def software_version(self) -> str:
        return self._device_info.get("software_version", "")

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch initial state."""
        info = await self.client.info()

        model = [
            f"{label}{value.strip()}"
            for key, label in (
                ("unit_type", ""),
                ("software_version", "Software "),
                ("control_board_version", "Control board "),
            )
            if isinstance(value := info.get(key), str) and value.strip()
        ]
        info["model"] = " · ".join(model) or None

        # Read additional paths not in info()
        extra_values = await self.client.read_many(_EXTRA_PATHS)
        for path, value in extra_values.items():
            key = PATH_TO_KEY.get(path)
            if key:
                info[key] = value

        # Read player data (use read_value for consistency with push events)
        try:
            info["player_data"] = await self.client.read_value("/player/data") or {}
        except Exception:
            info["player_data"] = {}

        # Read play time
        try:
            info["play_time"] = await self.client.read_value(
                "/player/data/playTime"
            )
        except Exception:
            info["play_time"] = {}

        # Read play mode
        try:
            info["play_mode"] = await self.client.read_value(
                "settings:/mediaPlayer/playMode"
            )
        except Exception:
            info["play_mode"] = {}

        return info

    def _build_subscribe_paths(self) -> list[str]:
        """Build subscription paths based on enabled entities."""
        paths = list(CORE_SUBSCRIBE_PATHS)

        registry = er.async_get(self.hass)
        entries = er.async_entries_for_config_entry(registry, self.config_entry.entry_id)

        # Build set of disabled entity keys
        disabled_keys: set[str] = set()
        prefix = f"{self.serial_number}_"
        for entry in entries:
            if entry.unique_id and entry.unique_id.startswith(prefix):
                key = entry.unique_id[len(prefix):]
                if entry.disabled_by is not None:
                    disabled_keys.add(key)

        entity_subscribe_paths = {
            **ENTITY_SUBSCRIBE_PATHS,
            "dac_mapper": [self.client.mapper_path],
        }
        if self.client.supports_pcm_peak_control:
            entity_subscribe_paths["pcm_peak_control"] = [PCM_PEAK_CONTROL_PATH]

        for entity_key, entity_paths in entity_subscribe_paths.items():
            if entity_key in disabled_keys:
                _LOGGER.debug("Skipping paths for disabled entity %s", entity_key)
            else:
                paths.extend(entity_paths)

        return paths

    async def async_refresh_radios(self) -> None:
        """Refresh the cached custom radio list from the DAC."""
        try:
            self.custom_radios = await self.client.get_custom_radios()
        except Exception:
            _LOGGER.debug("Failed to refresh custom radios", exc_info=True)

    async def async_refresh_favorite_radios(self) -> None:
        """Refresh Airable favorites without requiring the service for setup."""
        try:
            self.favorite_radios = await self.client.get_favorite_radios()
        except Exception:
            _LOGGER.debug("Failed to refresh favorite radios", exc_info=True)

    async def async_setup(self) -> None:
        """Start push subscription."""
        self.client.subscribe(self._on_state_change)
        self._current_paths = self._build_subscribe_paths()
        _LOGGER.debug("Subscribing to %d paths", len(self._current_paths))
        await self.client.start(self._current_paths)

        # Listen for entity registry changes (enable/disable)
        self._unsubscribe_registry = self.hass.bus.async_listen(
            er.EVENT_ENTITY_REGISTRY_UPDATED, self._on_entity_registry_updated
        )

    @callback
    def _on_entity_registry_updated(self, event: Event) -> None:
        """React to entity enable/disable changes."""
        data = event.data
        if data["action"] != "update" or "disabled_by" not in data.get("changes", {}):
            return

        # Check if this entity belongs to our config entry
        registry = er.async_get(self.hass)
        entity_entry = registry.async_get(data["entity_id"])
        if (
            entity_entry is None
            or entity_entry.config_entry_id != self.config_entry.entry_id
        ):
            return

        _LOGGER.debug(
            "Entity %s disabled_by changed, restarting subscriptions",
            data["entity_id"],
        )
        self.hass.async_create_task(self._restart_subscriptions())

    async def _restart_subscriptions(self) -> None:
        """Rebuild and restart event subscriptions."""
        new_paths = self._build_subscribe_paths()
        if sorted(new_paths) == sorted(self._current_paths):
            return

        _LOGGER.info("Restarting subscriptions (%d paths)", len(new_paths))
        await self.client.stop()
        self._current_paths = new_paths
        await self.client.start(new_paths)

    @callback
    def _on_state_change(self, changes: dict[str, Any]) -> None:
        """Handle push state changes from DCSClient."""
        if self.data is None:
            return

        updated = dict(self.data)
        for path, value in changes.items():
            key = PATH_TO_KEY.get(path, path)
            updated[key] = value

        self.async_set_updated_data(updated)

    async def async_shutdown(self) -> None:
        """Stop the client event loop and clean up listeners."""
        if self._unsubscribe_registry:
            self._unsubscribe_registry()
            self._unsubscribe_registry = None
        await self.client.stop()
