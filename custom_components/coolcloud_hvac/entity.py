"""Shared entity base class for CoolCloud HVAC."""
from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import CoolCloudCoordinator


class CoolCloudEntity(CoordinatorEntity[CoolCloudCoordinator]):
    """Base entity sharing device info and unique_id conventions."""

    _attr_has_entity_name = True
    # Entities that mirror live ESPHome telemetry or write to the board become
    # unavailable when the ESPHome device is offline (never a misleading "off"/"None").
    # Entities holding local/persisted state set this False.
    _requires_live_device = True

    def __init__(self, coordinator: CoolCloudCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._key = key
        self._attr_unique_id = f"{coordinator.esphome_prefix}_{key}"

    @property
    def available(self) -> bool:
        """Return False while the ESPHome device is offline, for live-data entities."""
        if not super().available:
            return False
        if not self._requires_live_device:
            return True
        return bool((self.coordinator.data or {}).get("esphome_online", False))

    @property
    def device_info(self) -> DeviceInfo:
        """Return dynamic device metadata."""
        return self.coordinator.device_info
