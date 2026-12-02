"""The dCS Audio DAC integration."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_HOST, CONF_PORT, DEFAULT_PORT, DOMAIN, PLATFORMS
from .coordinator import DCSCoordinator
from .dcs_client import DCSClient

_LOGGER = logging.getLogger(__name__)


async def _fetch_enums(client: DCSClient) -> dict[str, list[dict[str, Any]]]:
    """Fetch all enum option lists in parallel."""
    fetchers = {
        "input_modes": client.get_input_modes,
        "filters": client.get_filters,
        "dsd_filters": client.get_dsd_filters,
        "mapper_modes": client.get_mapper_modes,
        "upsampling_modes": client.get_upsampling_modes,
        "sync_modes": client.get_sync_modes,
        "output_levels": client.get_output_levels,
        "output_modes": client.get_output_modes,
        "headphone_levels": client.get_headphone_levels,
        "dual_aes_modes": client.get_dual_aes_modes,
        "usb_class_modes": client.get_usb_class_modes,
    }

    results = await asyncio.gather(
        *[fn() for fn in fetchers.values()],
        return_exceptions=True,
    )

    enums: dict[str, list[dict[str, Any]]] = {}
    for key, result in zip(fetchers, results):
        if isinstance(result, Exception):
            _LOGGER.warning("Failed to fetch enum %s: %s", key, result)
            enums[key] = []
        else:
            enums[key] = result

    return enums


# Map dcsUiMenu digital input path suffixes to inputMode enum values
_UI_INPUT_TO_VALUE = {
    "network": "Network",
    "aes1": "AES1",
    "aes2": "AES2",
    "aes3": "AES3",
    "aes4": "AES4",
    "aes1_2": "AES1_2",
    "aes3_4": "AES3_4",
    "spdif": "SPDIF",
    "spdif1": "SPDIF1",
    "spdif2": "SPDIF2",
    "spdif3": "SPDIF3",
    "toslink": "TOSLINK",
    "usb": "USB1",
    "usb1": "USB1",
    "usb2": "USB2",
    "ipod": "iPod",
    "transport": "Transport",
    "dualAES": "AES1_2",
}


async def _probe_available_inputs(client: DCSClient) -> set[str]:
    """Probe which digital inputs exist on this unit via dcsUiMenu paths."""
    available: set[str] = set()

    async def _check(suffix: str, value: str) -> None:
        try:
            result = await client.get_data(
                f"dcsUiMenu:/ui/digital/{suffix}", "type"
            )
            if result and result[0] == "action":
                available.add(value)
        except Exception:
            pass

    await asyncio.gather(
        *[_check(k, v) for k, v in _UI_INPUT_TO_VALUE.items()]
    )
    return available


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up dCS from a config entry."""
    host = entry.data[CONF_HOST]
    port = entry.data.get(CONF_PORT, DEFAULT_PORT)
    session = async_get_clientsession(hass)

    client = DCSClient(host, port, session=session)

    try:
        device_info = await client.info()
        await client.probe_audio_capabilities(device_info)
        enums = await _fetch_enums(client)
        available_inputs = await _probe_available_inputs(client)
    except Exception as err:
        raise ConfigEntryNotReady(f"Cannot connect to dCS DAC at {host}") from err

    # Filter input_modes enum to only inputs available on this unit
    if available_inputs:
        enums["input_modes"] = [
            opt for opt in enums["input_modes"]
            if opt["value"] in available_inputs
        ]

    # Headphone level and output mode only exist on headphone-amp models
    unit_type = device_info.get("unit_type") or ""
    if "headphone" not in unit_type.lower():
        enums["headphone_levels"] = []
        enums["output_modes"] = []

    # Fetch custom radio list for media browser / scripts
    try:
        custom_radios = await client.get_custom_radios()
    except Exception:
        custom_radios = []

    coordinator = DCSCoordinator(hass, entry, client, enums, device_info, custom_radios)
    await coordinator.async_refresh_favorite_radios()
    await coordinator.async_config_entry_first_refresh()

    try:
        await coordinator.async_setup()
    except Exception as err:
        _LOGGER.warning("Failed to start push subscription: %s", err)

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    if unload_ok := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        coordinator: DCSCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_shutdown()
    return unload_ok
