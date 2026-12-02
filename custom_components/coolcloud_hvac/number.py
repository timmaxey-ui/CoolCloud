"""Number platform for CoolCloud HVAC allowlisted settings & fan duration."""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import CoolCloudCoordinator
from .entity import CoolCloudEntity
from .profiles import profile_manager

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up CoolCloud HVAC number entities from a config entry."""
    coordinator: CoolCloudCoordinator = hass.data[DOMAIN][entry.entry_id]

    params = coordinator.profile.get("parameters", {})
    entities: list[NumberEntity] = []

    for key, spec in params.items():
        if spec.get("writeable", False) and "enum" not in spec:
            entities.append(CoolCloudSettingNumber(coordinator, key, spec))

    if coordinator.profile.get("capabilities", {}).get("fan_run", False):
        entities.append(CoolCloudFanDurationNumber(coordinator))

    async_add_entities(entities)


class CoolCloudSettingNumber(CoolCloudEntity, NumberEntity):
    """Number entity for allowlisted furnace/air handler settings."""

    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        coordinator: CoolCloudCoordinator,
        key: str,
        spec: dict[str, Any],
    ) -> None:
        """Initialize the setting number entity."""
        super().__init__(coordinator, f"{key}_setting")
        self._param_key = key
        self._spec = spec

        self._attr_name = spec.get("name", key)
        self._attr_native_min_value = float(spec.get("min", 0.0))
        self._attr_native_max_value = float(spec.get("max", 100.0))
        self._attr_native_step = float(spec.get("step", 1.0))
        self._attr_native_unit_of_measurement = spec.get("unit") or None

    @property
    def available(self) -> bool:
        """Unavailable when offline or when firmware built with setting_write_control: false."""
        return super().available and self.coordinator.control_model_supported and self.coordinator.data.get("setting_write_status") != "Disabled"

    @property
    def native_value(self) -> float | None:
        """Return the current setting value from coordinator data."""
        val = self.coordinator.data.get("current_settings", {}).get(self._param_key)
        if val is None or not isinstance(val, (int, float)):
            return None
        return float(val)

    async def async_set_native_value(self, value: float) -> None:
        """Write the new setting value to the board."""
        success, msg = await self.coordinator.async_write_setting(self._param_key, value)
        if not success:
            raise HomeAssistantError(msg)
        _LOGGER.info("Successfully updated setting %s to %s", self._param_key, value)


class CoolCloudFanDurationNumber(CoolCloudEntity, NumberEntity):
    """Local duration setting (minutes) used by the Blower Fan entity."""

    _attr_name = "Fan Run Duration"
    _attr_icon = "mdi:timer-outline"
    _requires_live_device = False  # local setting
    _attr_mode = NumberMode.BOX
    _attr_native_unit_of_measurement = "min"
    _attr_native_step = 1.0

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "fan_run_duration")
        limits = profile_manager.get_fan_run_limits(coordinator.profile)
        self._attr_native_min_value = float(limits["min_minutes"])
        self._attr_native_max_value = float(limits["max_minutes"])

    @property
    def native_value(self) -> float:
        return float(self.coordinator.fan_duration)

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.control_model_supported

    async def async_set_native_value(self, value: float) -> None:
        limits = profile_manager.get_fan_run_limits(self.coordinator.profile)
        mins = max(limits["min_minutes"], min(limits["max_minutes"], int(round(value))))
        self.coordinator.fan_duration = mins
        self.async_write_ha_state()
