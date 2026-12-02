"""Base entity for dCS integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_NETWORK_MAC, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import DCSCoordinator


class DCSEntity(CoordinatorEntity[DCSCoordinator]):
    """Base entity for all dCS entities."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: DCSCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.serial_number}_{key}"

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, self.coordinator.serial_number)},
            connections={(CONNECTION_NETWORK_MAC, self.coordinator.mac_address)},
            name=self.coordinator.device_name,
            manufacturer="dCS",
            model=self.coordinator.unit_type,
            sw_version=self.coordinator.software_version,
        )
