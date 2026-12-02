"""Config flow for CoolCloud HVAC integration."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers import selector

from .const import (
    CONF_ESPHOME_PREFIX,
    CONF_ESPHOME_SERVICE_PREFIX,
    CONF_MODEL_OVERRIDE,
    DEFAULT_ESPHOME_PREFIX,
    DOMAIN,
    MODEL_AUTO_DETECT,
)
from .esphome_names import find_service
from .profiles import profile_manager

_LOGGER = logging.getLogger(__name__)

# Entities every compatible receiver must expose (see docs/ENTITY_CONTRACT.md).
CORE_ENTITY_SUFFIXES = ("operating_mode", "airflow", "link_status", "model")
# Services that exist when the firmware was built with fan_run_control / setting_write_control.
PROBE_SERVICE_ACTIONS = ("goodman_fan_run_stop", "goodman_write_setting_raw")


def _discover_esphome_prefixes(hass: HomeAssistant) -> list[str]:
    """Find candidate ESPHome sensor prefixes exposing CoolCloud/Goodman telemetry."""
    all_sensors = {
        st.entity_id for st in hass.states.async_all("sensor")
    }
    candidates: list[str] = []
    suffix = "_operating_mode"
    for eid in sorted(all_sensors):
        if not eid.startswith("sensor.") or not eid.endswith(suffix):
            continue
        prefix = eid[len("sensor."):-len(suffix)]
        if (
            f"sensor.{prefix}_airflow" in all_sensors
            or f"sensor.{prefix}_link_status" in all_sensors
            or f"sensor.{prefix}_model" in all_sensors
        ):
            candidates.append(prefix)
    return candidates


class CoolCloudConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for CoolCloud HVAC."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Handle the initial user step."""
        errors: dict[str, str] = {}
        placeholders: dict[str, str] = {"missing": ""}

        if user_input is not None:
            prefix = user_input.get(CONF_ESPHOME_PREFIX, DEFAULT_ESPHOME_PREFIX).strip()
            prefix = prefix.removeprefix("sensor.")
            service_prefix = (user_input.get(CONF_ESPHOME_SERVICE_PREFIX) or "").strip()
            model_sel = user_input.get(CONF_MODEL_OVERRIDE, MODEL_AUTO_DETECT)

            await self.async_set_unique_id(prefix)
            self._abort_if_unique_id_configured()

            missing = [
                f"sensor.{prefix}_{suffix}"
                for suffix in CORE_ENTITY_SUFFIXES
                if self.hass.states.get(f"sensor.{prefix}_{suffix}") is None
            ]
            if len(missing) == len(CORE_ENTITY_SUFFIXES):
                errors["base"] = "esphome_not_found"
            elif missing:
                errors["base"] = "missing_entities"
                placeholders["missing"] = ", ".join(missing)
            elif service_prefix and not any(
                find_service(self.hass.services.has_service, prefix, service_prefix, action)
                for action in PROBE_SERVICE_ACTIONS
            ):
                errors[CONF_ESPHOME_SERVICE_PREFIX] = "service_prefix_not_found"
            else:
                raw_model = self.hass.states.get(f"sensor.{prefix}_model")
                detected_name = (
                    raw_model.state
                    if raw_model and raw_model.state not in ("unknown", "unavailable", "None", "")
                    else "Unknown"
                )
                title = (
                    f"CoolCloud HVAC ({detected_name})"
                    if detected_name != "Unknown"
                    else f"CoolCloud HVAC ({prefix})"
                )

                data: dict[str, Any] = {
                    CONF_ESPHOME_PREFIX: prefix,
                    CONF_MODEL_OVERRIDE: model_sel,
                }
                if service_prefix:
                    data[CONF_ESPHOME_SERVICE_PREFIX] = service_prefix

                return self.async_create_entry(title=title, data=data)

        discovered = _discover_esphome_prefixes(self.hass)
        default_prefix = (
            (user_input or {}).get(CONF_ESPHOME_PREFIX)
            or (discovered[0] if discovered else DEFAULT_ESPHOME_PREFIX)
        )

        profile_options = {MODEL_AUTO_DETECT: "Auto-detect from equipment (Recommended)"}
        for pid, name in profile_manager.available_profiles.items():
            profile_options[pid] = f"{pid} - {name}"

        if discovered:
            prefix_field: Any = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=discovered,
                    custom_value=True,
                    mode=selector.SelectSelectorMode.DROPDOWN,
                )
            )
        else:
            prefix_field = str

        schema = vol.Schema(
            {
                vol.Required(CONF_ESPHOME_PREFIX, default=default_prefix): prefix_field,
                vol.Optional(
                    CONF_ESPHOME_SERVICE_PREFIX,
                    default=(user_input or {}).get(CONF_ESPHOME_SERVICE_PREFIX, ""),
                ): str,
                vol.Required(
                    CONF_MODEL_OVERRIDE,
                    default=(user_input or {}).get(CONF_MODEL_OVERRIDE, MODEL_AUTO_DETECT),
                ): vol.In(profile_options),
            }
        )

        return self.async_show_form(
            step_id="user",
            data_schema=schema,
            errors=errors,
            description_placeholders=placeholders,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> config_entries.OptionsFlow:
        """Create options flow handler."""
        return CoolCloudOptionsFlowHandler()


class CoolCloudOptionsFlowHandler(config_entries.OptionsFlow):
    """Handle options flow for changing profile or ESPHome service prefix."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Manage the options."""
        if user_input is not None:
            cleaned = dict(user_input)
            cleaned[CONF_ESPHOME_SERVICE_PREFIX] = (
                cleaned.get(CONF_ESPHOME_SERVICE_PREFIX) or ""
            ).strip()
            return self.async_create_entry(title="", data=cleaned)

        profile_options = {MODEL_AUTO_DETECT: "Auto-detect from equipment (Recommended)"}
        for pid, name in profile_manager.available_profiles.items():
            profile_options[pid] = f"{pid} - {name}"

        current_model = self.config_entry.options.get(
            CONF_MODEL_OVERRIDE,
            self.config_entry.data.get(CONF_MODEL_OVERRIDE, MODEL_AUTO_DETECT),
        )
        current_svc_prefix = self.config_entry.options.get(
            CONF_ESPHOME_SERVICE_PREFIX,
            self.config_entry.data.get(CONF_ESPHOME_SERVICE_PREFIX, ""),
        )

        schema = vol.Schema(
            {
                vol.Required(CONF_MODEL_OVERRIDE, default=current_model): vol.In(
                    profile_options
                ),
                vol.Optional(
                    CONF_ESPHOME_SERVICE_PREFIX, default=current_svc_prefix or ""
                ): str,
            }
        )

        return self.async_show_form(step_id="init", data_schema=schema)
