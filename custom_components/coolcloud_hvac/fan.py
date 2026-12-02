"""Fan platform for CoolCloud HVAC."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.fan import FanEntity, FanEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, FAN_RUN_ACTIVE_PREFIXES
from .coordinator import CoolCloudCoordinator
from .entity import CoolCloudEntity
from .profiles import profile_manager

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up CoolCloud HVAC fan entity from a config entry."""
    coordinator: CoolCloudCoordinator = hass.data[DOMAIN][entry.entry_id]
    if not coordinator.profile.get("capabilities", {}).get("fan_run", False):
        return

    async_add_entities([CoolCloudBlowerFan(coordinator)])

    platform = entity_platform.async_get_current_platform()
    limits = profile_manager.get_fan_run_limits(coordinator.profile)
    platform.async_register_entity_service(
        "start_fan_run",
        {
            vol.Optional("percentage"): vol.All(
                vol.Coerce(int),
                vol.Range(min=limits["min_percent"], max=limits["max_percent"]),
            ),
            vol.Optional("duration"): vol.All(
                vol.Coerce(int),
                vol.Range(min=limits["min_minutes"], max=limits["max_minutes"]),
            ),
        },
        "async_start_fan_run",
    )


class CoolCloudBlowerFan(CoolCloudEntity, FanEntity):
    """Blower fan entity for direct ECM fan runs."""

    _attr_name = "Blower Fan"
    _attr_icon = "mdi:fan"
    _attr_supported_features = (
        FanEntityFeature.TURN_ON
        | FanEntityFeature.TURN_OFF
        | FanEntityFeature.SET_SPEED
    )

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        """Initialize the blower fan."""
        super().__init__(coordinator, "blower_fan")
        self._target_speed = 30

    @property
    def available(self) -> bool:
        """Unavailable when offline or when firmware built with fan_run_control: false."""
        return super().available and self.coordinator.control_model_supported and self.coordinator.data.get("fan_run_status") != "Disabled"

    def _limits(self) -> dict[str, int]:
        return profile_manager.get_fan_run_limits(self.coordinator.profile)

    @property
    def is_on(self) -> bool:
        """Return true only while a timed fan run owned by the ESP32 controller is active.

        An ordinary thermostat-driven constant fan is NOT a timed run; it is exposed
        separately as the ``constant_fan_active`` attribute.
        """
        fan_status = str(self.coordinator.data.get("fan_run_status", ""))
        return fan_status.startswith(FAN_RUN_ACTIVE_PREFIXES)

    @property
    def _constant_fan_active(self) -> bool:
        raw_mode = str(self.coordinator.data.get("operating_mode_raw", ""))
        mode_text = self.coordinator.data.get("operating_mode", "")
        airflow = self.coordinator.data.get("airflow_cfm") or 0.0
        return (raw_mode in ("2", "Constant Fan") or mode_text == "Constant Fan") and airflow > 50.0

    @property
    def percentage(self) -> int | None:
        """Return the current speed percentage."""
        if not self.is_on:
            return 0
        # ESPHome does not expose the measured or recovered run percentage.
        return None

    @property
    def speed_count(self) -> int:
        """Return number of discrete steps matching ESP32 step_percent (default 5% -> 20 steps)."""
        step = max(1, self._limits()["step_percent"])
        return 100 // step

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "fan_run_status": self.coordinator.data.get("fan_run_status"),
            "duration_minutes": self.coordinator.fan_duration,
            "constant_fan_active": self._constant_fan_active,
        }

    def _snap_percentage(self, percentage: int) -> int:
        limits = self._limits()
        step = max(1, limits["step_percent"])
        snapped = int(round(percentage / step) * step)
        return max(limits["min_percent"], min(limits["max_percent"], snapped))

    async def async_start_fan_run(
        self,
        percentage: int | None = None,
        duration: int | None = None,
    ) -> None:
        """Service handler for starting a timed fan run with explicit percentage & duration."""
        await self.async_turn_on(percentage=percentage, duration=duration)

    async def async_turn_on(
        self,
        percentage: int | None = None,
        preset_mode: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Start a timed fan run."""
        speed = self._snap_percentage(percentage if percentage is not None else self._target_speed)

        duration = kwargs.get("duration", self.coordinator.fan_duration)
        success, msg = await self.coordinator.async_fan_start(speed, duration)
        if not success:
            raise HomeAssistantError(msg)
        self._target_speed = speed
        _LOGGER.info("Blower fan run requested: %s", msg)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop active fan run."""
        success, msg = await self.coordinator.async_fan_stop()
        if not success:
            raise HomeAssistantError(msg)
        _LOGGER.info("Blower fan stop requested: %s", msg)

    async def async_set_percentage(self, percentage: int) -> None:
        """Set fan speed percentage."""
        if percentage == 0:
            await self.async_turn_off()
        else:
            await self.async_turn_on(percentage=percentage)
