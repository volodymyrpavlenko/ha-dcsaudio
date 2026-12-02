"""Select entities for dCS DAC."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DCSCoordinator
from .entity import DCSEntity


@dataclass(frozen=True, kw_only=True)
class DCSSelectDescription(SelectEntityDescription):
    """Describe a dCS select entity."""

    enum_key: str  # Key in coordinator.enums
    data_key: str  # Key in coordinator.data
    set_method: str  # Method name on DCSClient


# Ordered by group: Audio, Device, Headphone (if available)
SELECTS: tuple[DCSSelectDescription, ...] = (
    # ── Audio ──
    DCSSelectDescription(
        key="upsampling",
        translation_key="upsampling",
        enum_key="upsampling_modes",
        data_key="upsampling",
        set_method="set_upsampling",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:arrow-up-bold",
    ),
    DCSSelectDescription(
        key="pcm_filter",
        translation_key="pcm_filter",
        enum_key="filters",
        data_key="filter",
        set_method="set_filter",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:tune-variant",
    ),
    DCSSelectDescription(
        key="dsd_filter",
        translation_key="dsd_filter",
        enum_key="dsd_filters",
        data_key="dsd_filter",
        set_method="set_dsd_filter",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:tune-variant",
    ),
    DCSSelectDescription(
        key="dac_mapper",
        translation_key="dac_mapper",
        enum_key="mapper_modes",
        data_key="mapper",
        set_method="set_mapper",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:map-outline",
    ),
    # ── Device ──
    DCSSelectDescription(
        key="sync_mode",
        translation_key="sync_mode",
        enum_key="sync_modes",
        data_key="sync_mode",
        set_method="set_sync_mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:clock-outline",
    ),
    DCSSelectDescription(
        key="dual_aes",
        translation_key="dual_aes",
        enum_key="dual_aes_modes",
        data_key="dual_aes",
        set_method="set_dual_aes_mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:audio-input-xlr",
    ),
    DCSSelectDescription(
        key="usb_class",
        translation_key="usb_class",
        enum_key="usb_class_modes",
        data_key="usb_class",
        set_method="set_usb_class",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:usb",
    ),
    DCSSelectDescription(
        key="output_level",
        translation_key="output_level",
        enum_key="output_levels",
        data_key="output_level",
        set_method="set_output_level",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:signal",
    ),
    # ── Headphone (filtered out if not available) ──
    DCSSelectDescription(
        key="output_mode",
        translation_key="output_mode",
        enum_key="output_modes",
        data_key="output_mode",
        set_method="set_output_mode",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:audio-input-stereo-minijack",
    ),
    DCSSelectDescription(
        key="headphone_level",
        translation_key="headphone_level",
        enum_key="headphone_levels",
        data_key="headphone_level",
        set_method="set_headphone_level",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:headphones",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DCSCoordinator = hass.data[DOMAIN][entry.entry_id]
    entities = []
    for desc in SELECTS:
        if coordinator.enums.get(desc.enum_key):
            entities.append(DCSSelect(coordinator, desc))
    async_add_entities(entities)


class DCSSelect(DCSEntity, SelectEntity):
    """Select entity for dCS DAC settings."""

    entity_description: DCSSelectDescription

    def __init__(
        self, coordinator: DCSCoordinator, description: DCSSelectDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

        # Build value <-> title mappings
        self._value_to_title: dict[str, str] = {}
        self._title_to_value: dict[str, Any] = {}
        for opt in coordinator.enums.get(description.enum_key, []):
            val = str(opt["value"])
            title = opt["title"]
            self._value_to_title[val] = title
            self._title_to_value[title] = opt["value"]

    @property
    def options(self) -> list[str]:
        return list(self._title_to_value)

    @property
    def current_option(self) -> str | None:
        if self.coordinator.data is None:
            return None
        raw = self.coordinator.data.get(self.entity_description.data_key)
        if raw is None:
            return None
        return self._value_to_title.get(str(raw), str(raw))

    async def async_select_option(self, option: str) -> None:
        value = self._title_to_value.get(option, option)
        method = getattr(self.coordinator.client, self.entity_description.set_method)
        await method(value)
