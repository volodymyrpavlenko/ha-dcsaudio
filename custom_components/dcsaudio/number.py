"""Number entities for dCS DAC."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.number import NumberEntity, NumberEntityDescription
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DCSCoordinator
from .entity import DCSEntity


@dataclass(frozen=True, kw_only=True)
class DCSNumberDescription(NumberEntityDescription):
    """Describe a dCS number entity."""

    data_key: str
    set_method: str


NUMBERS: tuple[DCSNumberDescription, ...] = (
    DCSNumberDescription(
        key="display_brightness",
        translation_key="display_brightness",
        data_key="display_brightness",
        set_method="set_display_brightness",
        native_min_value=0,
        native_max_value=14,
        native_step=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:brightness-6",
    ),
    DCSNumberDescription(
        key="balance",
        translation_key="balance",
        data_key="balance",
        set_method="set_balance",
        native_min_value=-1.0,
        native_max_value=1.0,
        native_step=0.1,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:scale-balance",
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DCSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        DCSNumber(coordinator, desc) for desc in NUMBERS
    )


class DCSNumber(DCSEntity, NumberEntity):
    """Number entity for dCS DAC numeric settings."""

    entity_description: DCSNumberDescription

    def __init__(
        self, coordinator: DCSCoordinator, description: DCSNumberDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.data_key)

    async def async_set_native_value(self, value: float) -> None:
        method = getattr(self.coordinator.client, self.entity_description.set_method)
        await method(value)
