"""
Async dCS DAC API Client

Async HTTP client for dCS network-connected DACs (Bartók, Rossini, Vivaldi, Lina).
Built on the StreamUnlimited NSDK tree-based API. Designed for Home Assistant integration.

Usage:
    async with DCSClient("dac.example") as dac:
        # Read state
        info = await dac.info()
        volume = await dac.get_volume()
        filters = await dac.get_filters()  # enum options for HA UI

        # Change settings
        await dac.set_input("Network")
        await dac.set_filter(2)
        await dac.set_volume(-20.0)
        await dac.set_mute(True)

        # Subscribe to changes
        dac.subscribe(lambda changes: print(changes))
        await dac.start([
            "dcsworker:/dcs/settings/inputMode",
            "player:attenuation",
        ])
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from collections import defaultdict
from collections.abc import Callable
from typing import Any

import aiohttp

from .const import MAPPER_PATH, MAPPER_V3_PATH, PCM_PEAK_CONTROL_PATH

_LOGGER = logging.getLogger(__name__)

# Paths for info() snapshot
_INFO_PATHS = [
    "dcsworker:/dcs/unitType",
    "settings:/deviceName",
    "dcsworker:/information/unitStatus/serialNumber",
    "settings:/version",
    "settings:/versionString",
    "dcsworker:/information/version/controlBoardVersion",
    "dcsworker:/information/version/networkBoardVersion",
    "network:state/current_mac",
    "dcsworker:/dcs/settings/inputMode",
    "dcsworker:/dcs/inputSampleRateCurrent",
    "dcsworker:/dcs/currentBitDepth",
    "dcsworker:/dcs/settings/outputSampleRate",
    "dcsworker:/dcs/controls/filter",
    "dcsworker:/dcs/settings/DSDFilter",
    "dcsworker:/dcs/unitSettings/upsamplingMode",
    "dcsworker:/dcs/controls/phase",
    "player:attenuation",
    "player:volume",
    "settings:/mediaPlayer/mute",
    "dcsworker:/dcs/unitSettings/outputLevel",
    "dcsworker:/dcs/unitSettings/outputMode",
    "dcsworker:/dcs/unitSettings/syncMode",
    "dcsworker:/dcs/unitSettings/bufferMode",
    "dcsworker:/dcs/unitSettings/displayOff",
    "dcsworker:/dcs/unitSettings/displayBrightness",
    "dcsworker:/information/unitStatus/temperature",
    "dcsworker:/dcs/unitSettings/powerSleep",
]

# Enum container paths → human-readable method names
_ENUM_CONTAINERS = {
    "input_modes": "settings:/dcs/settings/inputModes",
    "filters": "settings:/dcs/controls/filterMode",
    "dsd_filters": "settings:/dcs/controls/upsamplingFilterModeVivaldiOne",
    "mapper_modes": "settings:/dcs/controls/dacMapperModes",
    "mapper_modes_v3": "settings:/dcs/controls/dacMapperModesV3",
    "upsampling_modes": "settings:/dcs/unitSettings/upsamplingStatesVivaldiOne",
    "upsampling_modes_v3": "settings:/dcs/unitSettings/upsamplingStatesV3",
    "sync_modes": "settings:/dcs/unitSettings/syncModeStates",
    "output_levels": "settings:/dcs/unitSettings/outputLevels",
    "output_modes": "settings:/dcs/unitSettings/outputModeValues",
    "headphone_levels": "settings:/dcs/unitSettings/headphoneLevelValues",
    "dual_aes_modes": "settings:/dcs/unitSettings/dualAESValues",
    "usb_class_modes": "settings:/dcs/controls/USBClassMode",
}


class DCSClient:
    """Async HTTP client for dCS DAC API."""

    def __init__(
        self,
        host: str,
        port: int = 80,
        session: aiohttp.ClientSession | None = None,
    ):
        self._base = f"http://{host}:{port}" if port != 80 else f"http://{host}"
        self._own_session = session is None
        self._session = session
        self.mapper_path = MAPPER_PATH
        self.supports_pcm_peak_control = False
        self._v3_audio = False
        self._state: dict[str, Any] = {}
        self._listeners: list[Callable[[dict[str, Any]], None]] = []
        self._poll_task: asyncio.Task | None = None
        self._refresh_task: asyncio.Task | None = None
        self._queue_id: str | None = None
        self._tracked_paths: list[str] = []
        self._running = False

    async def __aenter__(self) -> DCSClient:
        if self._session is None:
            self._session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        await self.stop()
        if self._own_session and self._session:
            await self._session.close()
            self._session = None

    # ── Low-level API ──────────────────────────────────────────────

    async def _get(self, endpoint: str, params: dict, timeout: int = 30) -> Any:
        assert self._session is not None
        url = self._base + endpoint
        async with self._session.get(
            url, params=params, timeout=aiohttp.ClientTimeout(total=timeout)
        ) as resp:
            resp.raise_for_status()
            return await resp.json(content_type=None)

    async def get_data(self, path: str, roles: str = "value") -> list:
        """Read one or more roles from a path."""
        return await self._get("/api/getData", {"path": path, "roles": roles})

    async def get_rows(
        self,
        path: str,
        from_: int = 0,
        to: int = 100,
        roles: str = "path,type,value,title",
    ) -> dict:
        """Browse children of a container node."""
        return await self._get(
            "/api/getRows",
            {"path": path, "roles": roles, "from": from_, "to": to},
        )

    async def set_data(self, path: str, value: Any, role: str = "value") -> Any:
        """Write a typed value to a path."""
        return await self._get(
            "/api/setData",
            {"path": path, "role": role, "value": json.dumps(value)},
        )

    async def activate(self, path: str, value: Any = True) -> Any:
        """Trigger an action node."""
        return await self.set_data(path, value, role="activate")

    # ── Event queue ────────────────────────────────────────────────

    async def _create_queue(self, paths: list[str]) -> str:
        subs = [{"path": p, "type": "item"} for p in paths]
        result = await self._get(
            "/api/event/modifyQueue",
            {
                "queueId": "",
                "subscribe": json.dumps(subs),
                "unsubscribe": json.dumps([]),
            },
        )
        if type(result) not in (str, int):
            raise ValueError("Invalid event queue ID")
        qid = result.strip('"') if isinstance(result, str) else str(result)
        if not qid.strip():
            raise ValueError("Missing event queue ID")
        _LOGGER.debug("Created event queue: %s", qid)
        return qid

    async def _poll_queue(self, queue_id: str, timeout: int = 30) -> list:
        return await self._get(
            "/api/event/pollQueue",
            {"queueId": queue_id, "timeout": str(timeout)},
            timeout=timeout + 10,
        )

    # ── Value helpers ──────────────────────────────────────────────

    @staticmethod
    def typed_value(value: Any) -> dict:
        """Wrap a Python value into NSDK typed envelope."""
        if isinstance(value, bool):
            return {"type": "bool_", "bool_": value}
        if isinstance(value, int):
            return {"type": "i32_", "i32_": value}
        if isinstance(value, float):
            return {"type": "double_", "double_": value}
        if isinstance(value, str):
            return {"type": "string_", "string_": value}
        if isinstance(value, dict):
            return value
        raise ValueError(f"Cannot auto-type {type(value)}: {value}")

    @staticmethod
    def extract_value(typed: Any) -> Any:
        """Unwrap an NSDK typed value to a Python value."""
        if not isinstance(typed, dict) or "type" not in typed:
            return typed
        t = typed["type"]
        return typed[t] if t in typed else typed

    async def read_value(self, path: str) -> Any:
        """Read a single value, unwrapped."""
        result = await self.get_data(path, "value")
        if isinstance(result, list) and len(result) > 0:
            return self.extract_value(result[0])
        return result

    async def write_value(self, path: str, value: Any) -> Any:
        """Write a single value, auto-typed."""
        result = await self.set_data(path, self.typed_value(value))
        if self._running and path in self._tracked_paths:
            try:
                async with asyncio.timeout(3):
                    await self._update_paths([path], require_all=True)
            except Exception:
                # The write already completed. Do not retry it on a read failure.
                _LOGGER.warning("Could not confirm write to %s", path, exc_info=True)
        return result

    # ── Batch reads ────────────────────────────────────────────────

    async def read_many(self, paths: list[str]) -> dict[str, Any]:
        """Read multiple paths with minimal HTTP requests.

        Groups settings: paths by parent for getRows batching.
        All other paths use concurrent getData calls.
        """
        if not paths:
            return {}

        # Group settings: paths by parent container
        settings_groups: dict[str, list[str]] = defaultdict(list)
        individual: list[str] = []

        for p in paths:
            if p.startswith("settings:/"):
                # Find parent: everything up to the last /
                last_slash = p.rfind("/")
                if last_slash > len("settings:"):
                    parent = p[:last_slash]
                    settings_groups[parent].append(p)
                else:
                    # Top-level like settings:/version — parent is settings:
                    settings_groups["settings:"].append(p)
            else:
                individual.append(p)

        # Move single-path groups back to individual
        for parent, group_paths in list(settings_groups.items()):
            if len(group_paths) < 2:
                individual.extend(group_paths)
                del settings_groups[parent]

        # Build concurrent tasks
        result: dict[str, Any] = {}
        tasks: list[tuple[str, asyncio.Task]] = []

        # getRows tasks for settings groups
        for parent, group_paths in settings_groups.items():
            task = asyncio.create_task(self._read_settings_group(parent, group_paths))
            tasks.append(("group", task))

        # getData tasks for individual paths
        for p in individual:
            task = asyncio.create_task(self._read_single(p))
            tasks.append((p, task))

        # Await all
        for key, task in tasks:
            try:
                val = await task
                if key == "group":
                    result.update(val)
                else:
                    result[key] = val
            except Exception:
                _LOGGER.debug("Failed to read %s", key, exc_info=True)

        return result

    async def _read_settings_group(
        self, parent: str, paths: list[str]
    ) -> dict[str, Any]:
        """Read a group of settings paths via single getRows call."""
        rows_data = await self.get_rows(parent, 0, 200, "path,type,value,title")
        result = {}
        wanted = set(paths)
        for row in rows_data.get("rows", []):
            row_path = row[0]
            if row_path in wanted:
                result[row_path] = self.extract_value(row[2])
        return result

    async def _read_single(self, path: str) -> Any:
        """Read a single path via getData."""
        result = await self.get_data(path, "value")
        if isinstance(result, list) and len(result) > 0:
            return self.extract_value(result[0])
        return result

    # ── Enum / options discovery ───────────────────────────────────

    async def probe_audio_capabilities(self, info: dict[str, Any]) -> None:
        """Check model and control-board version before probing v3 controls."""
        model = str(info.get("unit_type") or "").casefold()
        firmware = str(info.get("control_board_version") or "").strip()
        version = re.match(r"^v?(\d+)(?:\.|$)", firmware, re.I)
        self._v3_audio = (
            model.startswith(("bartok", "bartók", "rossini"))
            and version is not None
            and int(version[1]) >= 3
        )
        if self._v3_audio:
            values = await self.read_many([PCM_PEAK_CONTROL_PATH])
            self.supports_pcm_peak_control = isinstance(
                values.get(PCM_PEAK_CONTROL_PATH), bool
            )

    async def get_options(self, container_path: str) -> list[dict[str, Any]]:
        """Fetch enum options from a container. Returns [{value, title}, ...]."""
        data = await self.get_rows(container_path, 0, 100, "path,type,value,title")
        options = []
        for row in data.get("rows", []):
            options.append({
                "value": self.extract_value(row[2]),
                "title": row[3],
            })
        return options

    async def get_input_modes(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["input_modes"])

    async def get_filters(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["filters"])

    async def get_dsd_filters(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["dsd_filters"])

    async def get_mapper_modes(self) -> list[dict[str, Any]]:
        if self._v3_audio:
            values = await self.read_many([MAPPER_V3_PATH])
            current = values.get(MAPPER_V3_PATH)
            if type(current) is int:
                options = await self._get_optional_options(
                    _ENUM_CONTAINERS["mapper_modes_v3"]
                )
                if any(option["value"] == current for option in options):
                    self.mapper_path = MAPPER_V3_PATH
                    return options
        return await self.get_options(_ENUM_CONTAINERS["mapper_modes"])

    async def get_upsampling_modes(self) -> list[dict[str, Any]]:
        if self._v3_audio:
            options = await self._get_optional_options(
                _ENUM_CONTAINERS["upsampling_modes_v3"]
            )
            if options:
                return options
        return await self.get_options(_ENUM_CONTAINERS["upsampling_modes"])

    async def _get_optional_options(self, path: str) -> list[dict[str, Any]]:
        try:
            return await self.get_options(path)
        except (
            aiohttp.ClientError,
            TimeoutError,
            ValueError,
            TypeError,
            IndexError,
            AttributeError,
        ):
            _LOGGER.debug("Could not read optional enum %s", path, exc_info=True)
            return []

    async def get_sync_modes(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["sync_modes"])

    async def get_output_levels(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["output_levels"])

    async def get_output_modes(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["output_modes"])

    async def get_headphone_levels(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["headphone_levels"])

    async def get_dual_aes_modes(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["dual_aes_modes"])

    async def get_usb_class_modes(self) -> list[dict[str, Any]]:
        return await self.get_options(_ENUM_CONTAINERS["usb_class_modes"])

    # ── High-level getters ─────────────────────────────────────────

    async def get_input(self) -> str:
        return await self.read_value("dcsworker:/dcs/settings/inputMode")

    async def get_filter(self) -> int:
        return await self.read_value("dcsworker:/dcs/controls/filter")

    async def get_dsd_filter(self) -> int:
        return await self.read_value("dcsworker:/dcs/settings/DSDFilter")

    async def get_mapper(self) -> int:
        return await self.read_value(self.mapper_path)

    async def get_upsampling(self) -> str:
        return await self.read_value("dcsworker:/dcs/unitSettings/upsamplingMode")

    async def get_phase(self) -> bool:
        return await self.read_value("dcsworker:/dcs/controls/phase")

    async def get_channel_swap(self) -> bool:
        return await self.read_value("dcsworker:/dcs/controls/channelSwap")

    async def get_balance(self) -> float:
        return await self.read_value("dcsworker:/dcs/controls/balance")

    async def get_volume(self) -> float:
        """Digital volume in dB (-80 to 0)."""
        return await self.read_value("player:attenuation")

    async def get_volume_index(self) -> int:
        """Volume as index (0-130) into volume map."""
        return await self.read_value("player:volume")

    async def get_mute(self) -> bool:
        return await self.read_value("settings:/mediaPlayer/mute")

    async def get_output_level(self) -> str:
        return await self.read_value("dcsworker:/dcs/unitSettings/outputLevel")

    async def get_output_mode(self) -> str:
        return await self.read_value("dcsworker:/dcs/unitSettings/outputMode")

    async def get_sync_mode(self) -> str:
        return await self.read_value("dcsworker:/dcs/unitSettings/syncMode")

    async def get_usb_class(self) -> int:
        return await self.read_value("dcsworker:/dcs/controls/USBClass")

    async def get_buffer_mode(self) -> bool:
        return await self.read_value("dcsworker:/dcs/unitSettings/bufferMode")

    async def get_display_off(self) -> bool:
        return await self.read_value("dcsworker:/dcs/unitSettings/displayOff")

    async def get_display_brightness(self) -> int:
        return await self.read_value("dcsworker:/dcs/unitSettings/displayBrightness")

    async def get_logo_illumination(self) -> bool:
        return await self.read_value("dcsworker:/dcs/unitSettings/logoIllumination")

    async def get_sample_rate(self) -> int:
        return await self.read_value("dcsworker:/dcs/inputSampleRateCurrent")

    async def get_bit_depth(self) -> int:
        return await self.read_value("dcsworker:/dcs/currentBitDepth")

    async def get_output_sample_rate(self) -> int:
        return await self.read_value("dcsworker:/dcs/settings/outputSampleRate")

    async def get_temperature(self) -> float:
        return await self.read_value("dcsworker:/information/unitStatus/temperature")

    async def get_unit_type(self) -> str:
        return await self.read_value("dcsworker:/dcs/unitType")

    async def get_device_name(self) -> str:
        return await self.read_value("settings:/deviceName")

    async def get_serial_number(self) -> str:
        return await self.read_value("dcsworker:/information/unitStatus/serialNumber")

    async def get_software_version(self) -> str:
        return await self.read_value("settings:/version")

    async def get_mac_address(self) -> str:
        return await self.read_value("network:state/current_mac")

    # ── High-level setters ─────────────────────────────────────────

    async def set_input(self, value: str) -> Any:
        return await self.write_value("dcsworker:/dcs/settings/inputMode", value)

    async def select_input(self, source: str) -> Any:
        """Select input via UI action (network, aes1, spdif3, usb, etc.)."""
        return await self.activate(f"dcsUiMenu:/ui/digital/{source}")

    async def set_filter(self, value: int) -> Any:
        return await self.write_value("dcsworker:/dcs/controls/filter", value)

    async def set_dsd_filter(self, value: int) -> Any:
        return await self.write_value("dcsworker:/dcs/settings/DSDFilter", value)

    async def set_mapper(self, value: int) -> Any:
        return await self.write_value(self.mapper_path, value)

    async def set_pcm_peak_control(self, value: bool) -> Any:
        return await self.write_value(PCM_PEAK_CONTROL_PATH, value)

    async def set_upsampling(self, value: str) -> Any:
        return await self.write_value(
            "dcsworker:/dcs/unitSettings/upsamplingMode", value
        )

    async def set_phase(self, value: bool) -> Any:
        return await self.write_value("dcsworker:/dcs/controls/phase", value)

    async def set_channel_swap(self, value: bool) -> Any:
        return await self.write_value("dcsworker:/dcs/controls/channelSwap", value)

    async def set_balance(self, value: float) -> Any:
        return await self.write_value("dcsworker:/dcs/controls/balance", value)

    async def set_volume(self, value: float) -> Any:
        """Set digital volume in dB (-80 to 0)."""
        return await self.write_value("player:attenuation", value)

    async def set_volume_index(self, value: int) -> Any:
        """Set volume by index (0-130) into volume map."""
        return await self.write_value("player:volume", value)

    async def set_mute(self, value: bool) -> Any:
        return await self.write_value("settings:/mediaPlayer/mute", value)

    async def get_power_sleep(self) -> bool:
        return await self.read_value("dcsworker:/dcs/unitSettings/powerSleep")

    async def set_power_sleep(self, value: bool) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/powerSleep", value)

    async def set_output_level(self, value: str) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/outputLevel", value)

    async def set_output_mode(self, value: str) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/outputMode", value)

    async def set_sync_mode(self, value: str) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/syncMode", value)

    async def set_usb_class(self, value: int) -> Any:
        return await self.write_value("dcsworker:/dcs/controls/USBClass", value)

    async def set_buffer_mode(self, value: bool) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/bufferMode", value)

    async def set_display_off(self, value: bool) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/displayOff", value)

    async def set_display_brightness(self, value: int) -> Any:
        return await self.write_value(
            "dcsworker:/dcs/unitSettings/displayBrightness", value
        )

    async def set_logo_illumination(self, value: bool) -> Any:
        return await self.write_value(
            "dcsworker:/dcs/unitSettings/logoIllumination", value
        )

    async def set_device_name(self, value: str) -> Any:
        return await self.write_value("settings:/deviceName", value)

    async def set_dual_aes_mode(self, value: Any) -> Any:
        return await self.write_value("dcsworker:/dcs/unitSettings/dualAES", value)

    async def set_headphone_level(self, value: Any) -> Any:
        return await self.write_value(
            "dcsworker:/dcs/unitSettings/headphoneLevel", value
        )

    # ── Play media ──────────────────────────────────────────────

    async def play_uri(self, uri: str, title: str = "") -> None:
        """Play a stream URI via the native NSDK player control."""
        await self.activate("/player/control", {
            "control": "play",
            "mediaRoles": {
                "path": "",
                "title": title,
                "type": "audio",
                "mediaData": {
                    "metaData": {"live": True, "serviceID": "Custom Radio"},
                    "resources": [
                        {"mimeType": "audio/unrecognized", "uri": uri}
                    ],
                },
            },
        })

    async def play_custom_radio(self, name: str) -> bool:
        """Play a saved custom radio by name. Returns True if found."""
        # Get the browse data for the station (includes mediaData with URI)
        radios = await self.get_rows(
            "customradio:", 0, 50,
            "path,title,description,longDescription,type,mediaData,context,containerPlayable",
        )
        for row in radios.get("rows", []):
            if row[1] == name:
                await self.activate("/player/control", {
                    "control": "play",
                    "mediaRoles": {
                        "path": row[0],
                        "title": row[1],
                        "description": row[2] or "",
                        "longDescription": row[3] or "",
                        "type": row[4],
                        "mediaData": row[5],
                        "context": row[6],
                        "containerPlayable": row[7],
                    },
                })
                return True
        return False

    async def get_favorite_radios(self) -> list[dict[str, str]]:
        """Read the Airable favorites exposed by the DAC's radio menu."""
        menu = await self.get_rows("dcsUiMenu:/ui/radio", 0, 100, "path,type")
        for path, kind in menu.get("rows", []):
            if (
                kind == "container"
                and isinstance(path, str)
                and path.startswith("airable:")
                and path.rstrip("/").endswith("/radios/favorites")
            ):
                break
        else:
            return []

        stations: dict[str, str] = {}
        offset = 0
        while True:
            page = await self.get_rows(path, offset, offset + 100, "path,type,title")
            rows = page.get("rows", [])
            for station_path, kind, title in rows:
                if (
                    kind in ("container", "audio")
                    and isinstance(station_path, str)
                    and station_path.startswith("airable:")
                    and isinstance(title, str)
                    and title.strip()
                ):
                    stations[station_path] = title
            offset += len(rows)
            if not rows or offset >= (page.get("rowsCount") or offset):
                break
        return [{"path": path, "name": name} for path, name in stations.items()]

    async def play_favorite_radio(self, path: str) -> bool:
        """Play a favorite with the media roles supplied by Airable."""
        roles = "path,title,description,longDescription,type,mediaData,context,containerPlayable"
        station = await self.get_rows(path, 0, 10, roles)
        for row in station.get("rows", []):
            if row[4] == "audio" and isinstance(row[5], dict):
                await self.activate(
                    "/player/control",
                    {"control": "play", "mediaRoles": dict(zip(roles.split(","), row))},
                )
                return True
        return False

    async def get_custom_radios(self) -> list[dict[str, str]]:
        """Get list of custom radios: [{name, url}, ...]."""
        result = await self.read_value("settings:/customRadio/radioList")
        if isinstance(result, dict):
            return result.get("radioList", [])
        if isinstance(result, list):
            return result
        return []

    # Player control
    async def player_play(self) -> Any:
        return await self.activate("/player/control", {"control": "play"})

    async def player_pause(self) -> Any:
        return await self.activate("/player/control", {"control": "pause"})

    async def player_stop(self) -> Any:
        return await self.activate("/player/control", {"control": "stop"})

    async def player_next(self) -> Any:
        return await self.activate("/player/control", {"control": "next"})

    async def player_previous(self) -> Any:
        return await self.activate("/player/control", {"control": "previous"})

    # ── Compound operations ────────────────────────────────────────

    async def info(self) -> dict[str, Any]:
        """Get full device snapshot using batched reads."""
        paths = [*_INFO_PATHS, self.mapper_path]
        if self.supports_pcm_peak_control:
            paths.append(PCM_PEAK_CONTROL_PATH)
        values = await self.read_many(paths)
        # Return with friendly keys
        key_map = {
            "dcsworker:/dcs/unitType": "unit_type",
            "settings:/deviceName": "device_name",
            "dcsworker:/information/unitStatus/serialNumber": "serial_number",
            "settings:/version": "software_version",
            "settings:/versionString": "mosaic_version",
            "dcsworker:/information/version/controlBoardVersion": "control_board_version",
            "dcsworker:/information/version/networkBoardVersion": "network_board_version",
            "network:state/current_mac": "mac_address",
            "dcsworker:/dcs/settings/inputMode": "input",
            "dcsworker:/dcs/inputSampleRateCurrent": "sample_rate",
            "dcsworker:/dcs/currentBitDepth": "bit_depth",
            "dcsworker:/dcs/settings/outputSampleRate": "output_sample_rate",
            "dcsworker:/dcs/controls/filter": "filter",
            "dcsworker:/dcs/settings/DSDFilter": "dsd_filter",
            self.mapper_path: "mapper",
            "dcsworker:/dcs/unitSettings/upsamplingMode": "upsampling",
            "dcsworker:/dcs/controls/phase": "phase",
            "player:attenuation": "volume_db",
            "player:volume": "volume_index",
            "settings:/mediaPlayer/mute": "mute",
            "dcsworker:/dcs/unitSettings/outputLevel": "output_level",
            "dcsworker:/dcs/unitSettings/outputMode": "output_mode",
            "dcsworker:/dcs/unitSettings/syncMode": "sync_mode",
            "dcsworker:/dcs/unitSettings/bufferMode": "buffer_mode",
            "dcsworker:/dcs/unitSettings/displayOff": "display_off",
            "dcsworker:/dcs/unitSettings/displayBrightness": "display_brightness",
            "dcsworker:/information/unitStatus/temperature": "temperature",
            "dcsworker:/dcs/unitSettings/powerSleep": "power_sleep",
        }
        info = {
            friendly: values.get(path)
            for path, friendly in key_map.items()
        }
        for key in ("unit_type", "software_version", "control_board_version"):
            if not isinstance(info[key], str):
                info[key] = None
        if self.supports_pcm_peak_control:
            peak_control = values.get(PCM_PEAK_CONTROL_PATH)
            info["pcm_peak_control"] = (
                peak_control if isinstance(peak_control, bool) else None
            )
        return info

    # ── State tracking & listeners ─────────────────────────────────

    def subscribe(self, callback: Callable[[dict[str, Any]], None]) -> Callable:
        """Register a listener. Returns an unsubscribe callable."""
        self._listeners.append(callback)
        def unsubscribe():
            self._listeners.remove(callback)
        return unsubscribe

    def _notify(self, changes: dict[str, Any]) -> None:
        for cb in self._listeners:
            try:
                cb(changes)
            except Exception:
                _LOGGER.exception("Listener error")

    async def start(
        self,
        paths: list[str],
        poll_timeout: int = 30,
        refresh_interval: float = 60.0,
    ) -> None:
        """Start event polling and periodic refresh for the given paths."""
        if self._running:
            await self.stop()

        self._tracked_paths = list(paths)
        self._running = True

        # Initial state fetch
        self._state = await self.read_many(self._tracked_paths)
        self._notify(self._state)

        # Queue creation belongs to the retry loop, including on first startup.
        self._queue_id = None

        # Start background loops
        self._poll_task = asyncio.create_task(
            self._poll_events_loop(poll_timeout)
        )
        self._refresh_task = asyncio.create_task(
            self._refresh_loop(refresh_interval, poll_timeout)
        )

    async def stop(self) -> None:
        """Stop all background tasks."""
        self._running = False
        for task in (self._poll_task, self._refresh_task):
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        self._poll_task = None
        self._refresh_task = None

    async def _update_paths(
        self, paths: list[str], *, require_all: bool = False
    ) -> None:
        """Publish confirmed changes without overwriting newer concurrent updates."""
        before = {path: self._state.get(path) for path in paths}
        values = await self.read_many(paths)
        values = {
            path: value
            for path, value in values.items()
            if not (isinstance(value, dict) and "error" in value)
        }
        diff = {
            path: value
            for path, value in values.items()
            if before[path] != value and self._state.get(path) == before[path]
        }
        if diff and self._running:
            self._state.update(diff)
            self._notify(diff)
        # read_many tolerates unavailable settings during a full refresh.
        if require_all and (missing := before.keys() - values.keys()):
            raise RuntimeError(f"Failed to read {sorted(missing)}")

    async def _poll_events_loop(self, timeout: int) -> None:
        retry_delay = 1.0
        recovering = False
        while self._running:
            try:
                if self._queue_id is None:
                    self._queue_id = await self._create_queue(self._tracked_paths)
                    if recovering:
                        # Changes during the outage are absent from the new queue.
                        await self._update_paths(self._tracked_paths)

                events = await self._poll_queue(self._queue_id, timeout)
                if not isinstance(events, list):
                    raise ValueError("Invalid event queue response")
                if events:
                    changed = list(dict.fromkeys(event["path"] for event in events))
                    await self._update_paths(changed, require_all=True)

                if recovering:
                    _LOGGER.info("DAC event polling recovered")
                    recovering = False
                retry_delay = 1.0
            except asyncio.CancelledError:
                raise
            except Exception:
                # Never poll a failed ID again, even if queue creation also fails.
                self._queue_id = None
                if not recovering:
                    _LOGGER.warning(
                        "DAC event polling failed, recreating queue", exc_info=True
                    )
                else:
                    _LOGGER.debug("DAC event recovery failed", exc_info=True)
                recovering = True
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 60.0)

    async def _refresh_loop(self, interval: float, poll_timeout: int) -> None:
        while self._running:
            await asyncio.sleep(interval)
            if not self._running:
                break
            if self._poll_task is not None and self._poll_task.done():
                task = self._poll_task
                _LOGGER.warning(
                    "DAC polling task stopped unexpectedly, restarting",
                    exc_info=None if task.cancelled() else task.exception(),
                )
                self._queue_id = None
                self._poll_task = asyncio.create_task(self._poll_events_loop(poll_timeout))
            try:
                await self._update_paths(self._tracked_paths)
            except asyncio.CancelledError:
                raise
            except Exception:
                _LOGGER.debug("Refresh error", exc_info=True)
