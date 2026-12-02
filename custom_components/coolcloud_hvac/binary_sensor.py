"""Binary sensor platform for CoolCloud HVAC."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ATTR_BASELINE_SAVED_AT,
    ATTR_DRIFT_COUNT,
    ATTR_DRIFT_UNREADABLE,
    DOMAIN,
)
from .coordinator import CoolCloudCoordinator
from .entity import CoolCloudEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up CoolCloud HVAC binary sensors from a config entry."""
    coordinator: CoolCloudCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[BinarySensorEntity] = [
        CoolCloudDriftAlertBinarySensor(coordinator),
        CoolCloudDriftUnverifiedBinarySensor(coordinator),
        CoolCloudFaultAlertBinarySensor(coordinator),
        CoolCloudLinkBinarySensor(coordinator),
    ]

    async_add_entities(entities)


class CoolCloudDriftAlertBinarySensor(CoolCloudEntity, BinarySensorEntity):
    """Binary sensor indicating verified settings drift."""

    _attr_name = "Settings Drift Alert"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _requires_live_device = False

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "drift_alert")

    @property
    def is_on(self) -> bool:
        return (
            not self.coordinator.data.get(ATTR_DRIFT_UNREADABLE, False)
            and self.coordinator.data.get(ATTR_DRIFT_COUNT, 0) > 0
        )


class CoolCloudDriftUnverifiedBinarySensor(CoolCloudEntity, BinarySensorEntity):
    """On while a saved baseline exists but settings cannot currently be verified.

    Distinct from the drift alert (which only reports verified drift), so a stale,
    unreadable or wrong-identity reading is never mistaken for "no drift".
    """

    _attr_name = "Settings Drift Unverified"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _requires_live_device = False

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "drift_unverified")

    @property
    def is_on(self) -> bool:
        data = self.coordinator.data
        return bool(data.get(ATTR_BASELINE_SAVED_AT)) and bool(
            data.get(ATTR_DRIFT_UNREADABLE, False)
        )


class CoolCloudFaultAlertBinarySensor(CoolCloudEntity, BinarySensorEntity):
    """Binary sensor indicating active faults."""

    _attr_name = "Active Fault Alert"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "active_fault_alert")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.get("active_faults") is not None

    @property
    def is_on(self) -> bool:
        faults = self.coordinator.data.get("active_faults")
        return faults is not None and faults.strip().lower() not in (
            "none", "", "unknown", "unavailable"
        )


class CoolCloudLinkBinarySensor(CoolCloudEntity, BinarySensorEntity):
    """Binary sensor indicating BLE link connectivity."""

    _attr_name = "BLE Link Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _requires_live_device = False  # "off" is the truthful value while offline

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "link_connected")

    @property
    def is_on(self) -> bool:
        return self.coordinator.data.get("is_connected", False)
