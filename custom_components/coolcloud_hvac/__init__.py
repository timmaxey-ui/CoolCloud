"""CoolCloud HVAC Home Assistant Custom Integration."""
from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .const import (
    CONF_ESPHOME_PREFIX,
    CONF_ESPHOME_SERVICE_PREFIX,
    CONF_MODEL_OVERRIDE,
    DOMAIN,
)
from .coordinator import CoolCloudCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.FAN,
    Platform.NUMBER,
    Platform.BUTTON,
]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up CoolCloud HVAC from a config entry."""
    hass.data.setdefault(DOMAIN, {})

    esphome_prefix = entry.data.get(CONF_ESPHOME_PREFIX)
    model_override = entry.options.get(
        CONF_MODEL_OVERRIDE, entry.data.get(CONF_MODEL_OVERRIDE)
    )
    service_prefix = entry.options.get(
        CONF_ESPHOME_SERVICE_PREFIX, entry.data.get(CONF_ESPHOME_SERVICE_PREFIX)
    )

    coordinator = CoolCloudCoordinator(
        hass,
        esphome_prefix=esphome_prefix,
        model_override=model_override,
        esphome_service_prefix=service_prefix,
        entry=entry,
    )

    await coordinator.async_setup()
    hass.data[DOMAIN][entry.entry_id] = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    entry.async_on_unload(entry.add_update_listener(async_reload_entry))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: CoolCloudCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_unload()

    return unload_ok


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry when options change."""
    await hass.config_entries.async_reload(entry.entry_id)
