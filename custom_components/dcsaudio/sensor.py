"""Sensor entities for dCS DAC."""

from __future__ import annotations

from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import DCSCoordinator
from .entity import DCSEntity


@dataclass(frozen=True, kw_only=True)
class DCSSensorDescription(SensorEntityDescription):
    """Describe a dCS sensor entity."""

    data_key: str


SENSORS: tuple[DCSSensorDescription, ...] = (
    DCSSensorDescription(
        key="model",
        translation_key="model",
        data_key="model",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:information-outline",
    ),
    DCSSensorDescription(
        key="input_sample_rate",
        translation_key="input_sample_rate",
        data_key="sample_rate",
        native_unit_of_measurement="Hz",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:sine-wave",
    ),
    DCSSensorDescription(
        key="bit_depth",
        translation_key="bit_depth",
        data_key="bit_depth",
        native_unit_of_measurement="bit",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:music-note",
    ),
    DCSSensorDescription(
        key="temperature",
        translation_key="temperature",
        data_key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=1,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    coordinator: DCSCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        DCSSensor(coordinator, desc) for desc in SENSORS
    )


class DCSSensor(DCSEntity, SensorEntity):
    """Sensor entity for dCS DAC read-only values."""

    entity_description: DCSSensorDescription

    def __init__(
        self, coordinator: DCSCoordinator, description: DCSSensorDescription
    ) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> str | float | int | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.get(self.entity_description.data_key)
