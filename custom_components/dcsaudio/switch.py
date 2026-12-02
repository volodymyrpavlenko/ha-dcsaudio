"""Switch entities for dCS DAC."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DCSCoordinator
from .entity import DCSEntity


@dataclass(frozen=True, kw_only=True)
class DCSSwitchDescription(SwitchEntityDescription):
    """Describe a dCS switch entity."""

    data_key: str
    set_method: str
    inverted: bool = False  # If True, ON in HA = False on device


# Ordered by group: Audio, Display, Device
SWITCHES: tuple[DCSSwitchDescription, ...] = (
    # ── Audio ──
    DCSSwitchDescription(
        key="buffer_mode",
        translation_key="buffer_mode",
        data_key="buffer_mode",
        set_method="set_buffer_mode",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:buffer",
    ),
    DCSSwitchDescription(
        key="pcm_peak_control",
        translation_key="pcm_peak_control",
        data_key="pcm_peak_control",
        set_method="set_pcm_peak_control",
        entity_category=EntityCategory.CONFIG,
        icon="mdi:waveform",
    ),
    # ── Display ──
    DCSSwitchDescription(
        key="display",
        translation_key="display",
        data_key="display_off",
        set_method="set_display_off",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:monitor",
    ),
    DCSSwitchDescription(
        key="logo_illumination",
        translation_key="logo_illumination",
        data_key="logo_illumination",
        set_method="set_logo_illumination",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:led-on",
    ),
    # ── Device ──
    DCSSwitchDescription(
        key="phase",
        translation_key="phase",
        data_key="phase",
        set_method="set_phase",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:swap-horizontal",
    ),
    DCSSwitchDescription(
        key="channel_swap",
        translation_key="channel_swap",
        data_key="channel_swap",
        set_method="set_channel_swap",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:swap-horizontal-variant",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DCSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        DCSSwitch(coordinator, desc)
        for desc in SWITCHES
        if desc.key != "pcm_peak_control" or coordinator.client.supports_pcm_peak_control
    )


class DCSSwitch(DCSEntity, SwitchEntity):
    """Switch entity for dCS DAC toggles."""

    entity_description: DCSSwitchDescription

    def __init__(
        self, coordinator: DCSCoordinator, description: DCSSwitchDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        if self.coordinator.data is None:
            return None
        raw = self.coordinator.data.get(self.entity_description.data_key)
        if raw is None:
            return None
        return not raw if self.entity_description.inverted else raw

    async def async_turn_on(self, **kwargs) -> None:
        value = False if self.entity_description.inverted else True
        method = getattr(self.coordinator.client, self.entity_description.set_method)
        await method(value)

    async def async_turn_off(self, **kwargs) -> None:
        value = True if self.entity_description.inverted else False
        method = getattr(self.coordinator.client, self.entity_description.set_method)
        await method(value)
