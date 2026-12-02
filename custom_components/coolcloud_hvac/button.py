"""Button platform for CoolCloud HVAC."""
from __future__ import annotations

import logging

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import CoolCloudCoordinator
from .entity import CoolCloudEntity

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up CoolCloud HVAC buttons from a config entry."""
    coordinator: CoolCloudCoordinator = hass.data[DOMAIN][entry.entry_id]

    entities: list[ButtonEntity] = [
        CoolCloudAcceptBaselineButton(coordinator),
    ]
    if coordinator.profile.get("capabilities", {}).get("fan_run", False):
        entities.extend((CoolCloudEmergencyStopButton(coordinator), CoolCloudInitializeFanStorageButton(coordinator)))

    async_add_entities(entities)


class CoolCloudAcceptBaselineButton(CoolCloudEntity, ButtonEntity):
    """Button to accept current live settings as the known-good baseline."""

    _attr_name = "Accept Current Settings as Baseline"
    _requires_live_device = False  # always attemptable; fails loudly if the board is unreachable
    _attr_icon = "mdi:clipboard-check"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "accept_baseline")

    async def async_press(self) -> None:
        """Handle button press."""
        success, msg = await self.coordinator.async_accept_baseline(
            "User accepted baseline via button"
        )
        if not success:
            raise HomeAssistantError(msg)


class CoolCloudEmergencyStopButton(CoolCloudEntity, ButtonEntity):
    """Button to immediately send STOP command to blower fan."""

    _attr_name = "Stop Blower Fan"
    _requires_live_device = False  # always attemptable; fails loudly if the board is unreachable
    _attr_icon = "mdi:fan-off"

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "emergency_stop")

    async def async_press(self) -> None:
        """Handle button press."""
        success, msg = await self.coordinator.async_fan_stop()
        if not success:
            raise HomeAssistantError(msg)


class CoolCloudInitializeFanStorageButton(CoolCloudEntity, ButtonEntity):
    """Button to initialize ESP32 fan-run recovery storage (first use only)."""

    _attr_name = "Initialize Fan Run Storage"
    _requires_live_device = False  # always attemptable; fails loudly if the board is unreachable
    _attr_icon = "mdi:database-check"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: CoolCloudCoordinator) -> None:
        super().__init__(coordinator, "initialize_fan_storage")

    @property
    def available(self) -> bool:
        return self.coordinator.control_model_supported and self.coordinator.data.get("fan_run_status") != "Disabled"

    async def async_press(self) -> None:
        """Handle button press."""
        success, msg = await self.coordinator.async_fan_initialize()
        if not success:
            raise HomeAssistantError(msg)
