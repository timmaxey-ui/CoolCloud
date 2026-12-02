"""Sensor platform for CoolCloud HVAC."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    ATTR_BASELINE_REASON,
    ATTR_BASELINE_SAVED_AT,
    ATTR_BASELINE_SETTINGS,
    ATTR_CURRENT_SETTINGS,
    ATTR_DRIFT_COUNT,
    ATTR_DRIFT_ITEMS,
    ATTR_DRIFT_MISSING,
    ATTR_DRIFT_TEXT,
    ATTR_DRIFT_UNREADABLE,
    ATTR_FAULT_CHANGED_AT,
    ATTR_FAULT_RECENT,
    ATTR_LAST_NEW,
    DOMAIN,
)
from .coordinator import CoolCloudCoordinator
from .entity import CoolCloudEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up CoolCloud HVAC sensors from a config entry."""
    coordinator: CoolCloudCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[SensorEntity] = [
        CoolCloudModeSensor(coordinator),
        CoolCloudAirflowSensor(coordinator),
        CoolCloudHeatDemandSensor(coordinator),
        CoolCloudBoardTempSensor(coordinator),
        CoolCloudActiveFaultsSensor(coordinator),
        CoolCloudFaultHistorySensor(coordinator),
        CoolCloudDriftSensor(coordinator),
        CoolCloudLinkStatusSensor(coordinator),
        CoolCloudFanRunStatusSensor(coordinator),
        CoolCloudSettingWriteStatusSensor(coordinator),
        CoolCloudBoardSettingsSensor(coordinator),
    ]

    async_add_entities(entities)


class CoolCloudModeSensor(CoolCloudEntity, SensorEntity):
    """Current operating mode translated into human-readable text."""

    _attr_name = "Operating Mode"
    _attr_icon = "mdi:hvac"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "operating_mode")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.get("operating_mode", "Unavailable")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "raw_mode": self.coordinator.data.get("operating_mode_raw"),
            "profile_id": self.coordinator.data.get("profile_id"),
            "profile": self.coordinator.data.get("profile_name"),
            "model": self.coordinator.data.get("model"),
        }


class CoolCloudAirflowSensor(CoolCloudEntity, SensorEntity):
    """Current blower airflow CFM."""

    _attr_name = "Blower Airflow"
    _attr_native_unit_of_measurement = "CFM"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:fan"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "airflow")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get("airflow_cfm")


class CoolCloudHeatDemandSensor(CoolCloudEntity, SensorEntity):
    """Current heat demand percentage."""

    _attr_name = "Heat Demand"
    _attr_native_unit_of_measurement = "%"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:fire"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "heat_demand")

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get("heat_demand_percent")


class CoolCloudBoardTempSensor(CoolCloudEntity, SensorEntity):
    """Internal control board temperature."""

    _attr_name = "Board Temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:thermometer"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "board_temperature")

    @property
    def native_unit_of_measurement(self) -> str:
        return self.coordinator.data.get("board_temperature_unit", UnitOfTemperature.FAHRENHEIT)

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.get("board_temperature")


class CoolCloudActiveFaultsSensor(CoolCloudEntity, SensorEntity):
    """Active real-time fault codes."""

    _attr_name = "Active Faults"
    _attr_icon = "mdi:alert-circle"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "active_faults")

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.get("active_faults") is not None

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.get("active_faults")


class CoolCloudFaultHistorySensor(CoolCloudEntity, SensorEntity):
    """Historical 6-slot fault codes with first-seen timestamps."""

    _attr_name = "Fault History"
    _attr_icon = "mdi:history"
    _requires_live_device = False  # persisted log stays valid while the board is offline

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "fault_history")

    @property
    def native_value(self) -> str:
        history = self.coordinator.data.get("fault_history", [])
        return ", ".join(history) if history else "None"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_FAULT_RECENT: self.coordinator.data.get(ATTR_FAULT_RECENT, []),
            ATTR_LAST_NEW: self.coordinator.data.get(ATTR_LAST_NEW, []),
            ATTR_FAULT_CHANGED_AT: self.coordinator.data.get(ATTR_FAULT_CHANGED_AT),
            "fault_age_seconds": self.coordinator.data.get("fault_age"),
        }


class CoolCloudDriftSensor(CoolCloudEntity, SensorEntity):
    """Settings drift against baseline."""

    _attr_name = "Settings Drift"
    _attr_icon = "mdi:clipboard-check-outline"
    _requires_live_device = False  # reports "Settings Stale" itself when data is missing

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "settings_drift")

    @property
    def native_value(self) -> str:
        if not self.coordinator.data.get(ATTR_BASELINE_SAVED_AT):
            return "No Baseline Saved"
        if self.coordinator.data.get("settings_stale"):
            return "Settings Stale"
        if self.coordinator.data.get(ATTR_DRIFT_UNREADABLE):
            return "Settings Unreadable"
        count = self.coordinator.data.get(ATTR_DRIFT_COUNT, 0)
        return "OK" if count == 0 else f"Drifted ({count} setting{'s' if count > 1 else ''})"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            ATTR_DRIFT_COUNT: self.coordinator.data.get(ATTR_DRIFT_COUNT, 0),
            ATTR_DRIFT_ITEMS: self.coordinator.data.get(ATTR_DRIFT_ITEMS, []),
            ATTR_DRIFT_TEXT: self.coordinator.data.get(ATTR_DRIFT_TEXT, ""),
            ATTR_DRIFT_UNREADABLE: self.coordinator.data.get(ATTR_DRIFT_UNREADABLE, False),
            ATTR_DRIFT_MISSING: self.coordinator.data.get(ATTR_DRIFT_MISSING, []),
            ATTR_BASELINE_SAVED_AT: self.coordinator.data.get(ATTR_BASELINE_SAVED_AT),
            ATTR_BASELINE_REASON: self.coordinator.data.get(ATTR_BASELINE_REASON),
            ATTR_BASELINE_SETTINGS: self.coordinator.data.get(ATTR_BASELINE_SETTINGS, {}),
            ATTR_CURRENT_SETTINGS: self.coordinator.data.get(ATTR_CURRENT_SETTINGS, {}),
        }


class CoolCloudLinkStatusSensor(CoolCloudEntity, SensorEntity):
    """Bluetooth link and freshness status."""

    _attr_name = "BLE Link Status"
    _attr_icon = "mdi:bluetooth-connect"
    _requires_live_device = False  # reports "Unavailable" itself

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "link_status")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.get("link_status", "Unavailable")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "status_age_seconds": self.coordinator.data.get("status_age"),
            "settings_age_seconds": self.coordinator.data.get("settings_age"),
            "fault_age_seconds": self.coordinator.data.get("fault_age"),
            "connected": self.coordinator.data.get("is_connected", False),
            "model": self.coordinator.data.get("model"),
        }


class CoolCloudFanRunStatusSensor(CoolCloudEntity, SensorEntity):
    """ESP32 native fan-run controller status."""

    _attr_name = "Fan Run Status"
    _attr_icon = "mdi:fan-clock"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "fan_run_status")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.get("fan_run_status", "Unavailable")


class CoolCloudSettingWriteStatusSensor(CoolCloudEntity, SensorEntity):
    """ESP32 native setting write status."""

    _attr_name = "Setting Write Status"
    _attr_icon = "mdi:tune"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "setting_write_status")

    @property
    def native_value(self) -> str:
        return self.coordinator.data.get("setting_write_status", "Unavailable")


class CoolCloudBoardSettingsSensor(CoolCloudEntity, SensorEntity):
    """Summary sensor exposing all live profile settings and parameter metadata."""

    _attr_name = "Board Settings"
    _attr_icon = "mdi:tune-variant"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _requires_live_device = False  # summary reports "0/N readable" itself

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "board_settings")

    @property
    def native_value(self) -> str:
        settings = self.coordinator.data.get(ATTR_CURRENT_SETTINGS, {})
        readable = sum(1 for v in settings.values() if v is not None)
        return f"{readable}/{len(settings)} readable" if settings else "No profile parameters"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        params = self.coordinator.profile.get("parameters", {})
        specs = {
            k: {
                "name": s.get("name", k),
                "table": s.get("table"),
                "id": s.get("id"),
                "unit": s.get("unit", ""),
                "min": s.get("min"),
                "max": s.get("max"),
                "step": s.get("step"),
                "writeable": bool(s.get("writeable", False)),
                "optional": bool(s.get("optional", False)),
            }
            for k, s in params.items()
        }
        return {
            "settings": self.coordinator.data.get(ATTR_CURRENT_SETTINGS, {}),
            "specs": specs,
            "settings_age_seconds": self.coordinator.data.get("settings_age"),
            "settings_stale": self.coordinator.data.get("settings_stale", False),
            "profile_id": self.coordinator.data.get("profile_id"),
            "capabilities": self.coordinator.data.get("capabilities", {}),
        }
