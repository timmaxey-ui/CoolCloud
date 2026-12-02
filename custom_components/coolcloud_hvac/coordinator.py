"""DataUpdateCoordinator for CoolCloud HVAC."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
from datetime import datetime, timezone
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.exceptions import HomeAssistantError

from .const import (
    ATTR_BASELINE_REASON,
    ATTR_BASELINE_SAVED_AT,
    ATTR_BASELINE_SETTINGS,
    ATTR_BASELINE_MODEL,
    ATTR_BASELINE_PROFILE,
    ATTR_BASELINE_PROFILE_SIGNATURE,
    ATTR_CURRENT_SETTINGS,
    ATTR_DRIFT_COUNT,
    ATTR_DRIFT_ITEMS,
    ATTR_DRIFT_MISSING,
    ATTR_DRIFT_TEXT,
    ATTR_DRIFT_UNREADABLE,
    ATTR_FAULT_CHANGED_AT,
    ATTR_FAULT_LAST_READ,
    ATTR_FAULT_LIST,
    ATTR_FAULT_RECENT,
    ATTR_LAST_MODEL,
    ATTR_LAST_NEW,
    CONTROL_VERIFIED_MODEL,
    DEFAULT_FAN_DURATION,
    DEFAULT_PROFILE,
    DOMAIN,
    EVENT_FAULT_CHANGED,
    FAN_RUN_ACTIVE_PREFIXES,
    FAN_START_ACCEPTED_PREFIXES,
    FAN_START_BLOCKED_PREFIXES,
    FAN_START_CONFIRM_TIMEOUT,
    FAN_START_REFUSED_PREFIXES,
    MODEL_AUTO_DETECT,
    SETTINGS_STALE_SECONDS,
    STATUS_STALE_SECONDS,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .esphome_names import find_service, service_device_candidates
from .profiles import profile_manager

_LOGGER = logging.getLogger(__name__)

# "None" is deliberately NOT here: it is a legitimate ESPHome text value (no active
# faults, empty fault history, an enum option such as outdoor unit type "None").
_UNAVAILABLE_STATES = frozenset({"unknown", "unavailable", ""})
_WRITE_IN_PROGRESS_PREFIXES = (
    "Checking furnace idle",
    "Writing to furnace board",
    "Command ACK received",
)
_WRITE_NON_TERMINAL_STATES = frozenset({"Idle", "Disabled", "unknown", "unavailable", ""})


def _norm_value(v: Any) -> Any:
    """Normalize a value to rounded float or string, or None if unknown."""
    if v is None:
        return None
    s = str(v).strip()
    if s.lower() in _UNAVAILABLE_STATES:
        return None
    try:
        return round(float(s), 1)
    except ValueError:
        return s


def _is_write_status_final(status: str | None) -> bool:
    """Return True when ESPHome setting_write_status has reached a final result."""
    if not status:
        return False
    if status in _WRITE_NON_TERMINAL_STATES:
        return False
    return not status.startswith(_WRITE_IN_PROGRESS_PREFIXES)


class CoolCloudCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Coordinator to manage CoolCloud HVAC telemetry, drift, faults, and writes."""

    @property
    def control_model_supported(self) -> bool:
        """Only the exact model verified for direct fan and setting controls may use them."""
        return self._get_esphome_state("model") == CONTROL_VERIFIED_MODEL

    def __init__(
        self,
        hass: HomeAssistant,
        esphome_prefix: str,
        model_override: str | None = None,
        esphome_service_prefix: str | None = None,
        entry: ConfigEntry | None = None,
    ) -> None:
        """Initialize coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{esphome_prefix}",
            update_interval=None,  # Event-driven via underlying state listeners
        )
        self.esphome_prefix = esphome_prefix
        self.model_override = model_override
        self.esphome_service_prefix = (esphome_service_prefix or "").strip() or None
        self.entry = entry
        self._store = Store(hass, STORAGE_VERSION, f"{STORAGE_KEY}_{esphome_prefix}")

        self.profile: dict[str, Any] = {}
        self.baseline: dict[str, Any] = {}
        self.baseline_saved_at: str | None = None
        self.baseline_reason: str | None = None
        self.baseline_model: str | None = None
        self.baseline_profile: str | None = None
        self.baseline_profile_signature: str | None = None
        self._write_lock = asyncio.Lock()

        self._fault_list: list[str] = []
        self._fault_recent: list[dict[str, Any]] = []
        self._last_new_faults: list[str] = []
        self._last_fault_read: str | None = None
        self._fault_changed_at: str | None = None

        self.fan_duration: int = profile_manager.get_fan_run_limits({}).get(
            "default_minutes", DEFAULT_FAN_DURATION
        )

        self._unsub_trackers: list[Any] = []
        self._reload_scheduled = False
        self._device_synced_model: str | None = None
        self._last_known_model: str | None = None

    @property
    def device_info(self) -> DeviceInfo:
        """Return device metadata shared across all entities."""
        raw_model = (self.data or {}).get("model")
        has_model = bool(raw_model and raw_model != "Unknown")
        # The name comes from the config-entry title, fixed when the entry is created, so
        # entity IDs (derived from the device name at first registration) never depend on
        # whether the equipment model happened to be readable at that moment.
        display_name = self.entry.title if self.entry else f"CoolCloud HVAC ({self.esphome_prefix})"
        return DeviceInfo(
            identifiers={(DOMAIN, self.esphome_prefix)},
            name=display_name,
            manufacturer=self.profile.get("brand", "Daikin / Goodman"),
            model=raw_model if has_model else self.profile.get("profile_id", "CoolCloud HVAC"),
            sw_version=self.profile.get("name", "1.0.0"),
        )

    async def async_setup(self) -> None:
        """Load stored baseline/fault history and attach state listeners."""
        stored = await self._store.async_load()
        if stored:
            self.baseline = stored.get(ATTR_BASELINE_SETTINGS, {})
            self.baseline_saved_at = stored.get(ATTR_BASELINE_SAVED_AT)
            self.baseline_reason = stored.get(ATTR_BASELINE_REASON)
            self.baseline_model = stored.get(ATTR_BASELINE_MODEL)
            self.baseline_profile = stored.get(ATTR_BASELINE_PROFILE)
            self.baseline_profile_signature = stored.get(ATTR_BASELINE_PROFILE_SIGNATURE)
            self._fault_recent = stored.get(ATTR_FAULT_RECENT, [])
            self._last_fault_read = stored.get(ATTR_FAULT_LAST_READ)
            self._fault_changed_at = stored.get(ATTR_FAULT_CHANGED_AT)
            # Older storage has no last_model; the baseline's model is the best seed.
            self._last_known_model = stored.get(ATTR_LAST_MODEL) or self.baseline_model
            stored_list = stored.get(ATTR_FAULT_LIST)
            if isinstance(stored_list, list):
                self._fault_list = [str(c) for c in stored_list]
            elif self._fault_recent:
                self._fault_list = [
                    str(item["code"]) for item in self._fault_recent if "code" in item
                ]

        raw_model = self._get_esphome_state("model")
        self._remember_model(raw_model)
        if self.model_override and self.model_override != MODEL_AUTO_DETECT:
            self.profile = profile_manager.get_profile(self.model_override)
        else:
            # Fall back to the last known model so a briefly offline ESP32 at
            # startup does not downgrade the profile to the generic fallback.
            self.profile = profile_manager.match_profile_by_model(
                raw_model or self._last_known_model
            )

        limits = profile_manager.get_fan_run_limits(self.profile)
        self.fan_duration = limits["default_minutes"]

        self._rebuild_trackers()
        self.async_set_updated_data(self._compute_data(allow_side_effects=False))

    def _rebuild_trackers(self) -> None:
        """Subscribe to core and profile-specific ESPHome state changes."""
        for unsub in self._unsub_trackers:
            unsub()
        self._unsub_trackers.clear()

        tracked_entities = [
            f"sensor.{self.esphome_prefix}_airflow",
            f"sensor.{self.esphome_prefix}_operating_mode",
            f"sensor.{self.esphome_prefix}_heat_demand",
            f"sensor.{self.esphome_prefix}_board_temperature",
            f"sensor.{self.esphome_prefix}_fault_history",
            f"sensor.{self.esphome_prefix}_active_faults",
            f"sensor.{self.esphome_prefix}_link_status",
            f"sensor.{self.esphome_prefix}_status_age",
            f"sensor.{self.esphome_prefix}_settings_age",
            f"sensor.{self.esphome_prefix}_fault_age",
            f"sensor.{self.esphome_prefix}_model",
            f"sensor.{self.esphome_prefix}_fan_run_status",
            f"sensor.{self.esphome_prefix}_setting_write_status",
        ]

        for spec in self.profile.get("parameters", {}).values():
            s_suffix = spec.get("esphome_sensor")
            if s_suffix:
                eid = f"sensor.{self.esphome_prefix}_{s_suffix}"
                if eid not in tracked_entities:
                    tracked_entities.append(eid)

        @callback
        def _handle_state_change(event: Event) -> None:
            self.async_set_updated_data(self._compute_data(allow_side_effects=True))

        self._unsub_trackers.append(
            async_track_state_change_event(
                self.hass, tracked_entities, _handle_state_change
            )
        )

    def _get_esphome_state_obj(self, suffix: str) -> Any:
        """Fetch HA State object for an ESPHome entity."""
        entity_id = f"sensor.{self.esphome_prefix}_{suffix}"
        return self.hass.states.get(entity_id)

    def _get_esphome_state(self, suffix: str) -> str | None:
        """Fetch raw state string of an ESPHome entity, or None if unavailable."""
        state = self._get_esphome_state_obj(suffix)
        if state is None or not isinstance(getattr(state, "state", None), str):
            return None
        if state.state.strip().lower() in _UNAVAILABLE_STATES:
            return None
        return state.state

    def _get_esphome_float(self, suffix: str) -> float | None:
        """Fetch numeric state from an ESPHome entity, returning None if unavailable."""
        raw = self._get_esphome_state(suffix)
        if raw is None:
            return None
        try:
            value = float(raw)
            return value if math.isfinite(value) else None
        except ValueError:
            return None

    def _resolve_esphome_service(self, action_suffix: str) -> str:
        """Return the exact service for this configured ESPHome device, or raise."""
        service = find_service(
            self.hass.services.has_service,
            self.esphome_prefix,
            self.esphome_service_prefix,
            action_suffix,
        )
        if service is not None:
            return service
        tried = ", ".join(
            f"esphome.{d}_{action_suffix}"
            for d in service_device_candidates(self.esphome_prefix, self.esphome_service_prefix)
        )
        raise HomeAssistantError(
            f"ESPHome service not found (tried {tried}); set the ESPHome device name "
            "as the service prefix in the integration options"
        )

    def _maybe_sync_device_registry(self, raw_model: str | None) -> None:
        """Update device registry model/manufacturer once ESPHome reports the unit model.

        The device name is intentionally left alone (see ``device_info``)."""
        if not self.entry or not raw_model or raw_model == "Unknown":
            return
        if self._device_synced_model == raw_model:
            return
        try:
            dev_reg = dr.async_get(self.hass)
            if hasattr(dev_reg, "async_get_device_by_identifier"):
                device = dev_reg.async_get_device_by_identifier((DOMAIN, self.esphome_prefix))
            else:
                device = dev_reg.async_get_device(identifiers={(DOMAIN, self.esphome_prefix)})
            if device is not None and device.model != raw_model:
                dev_reg.async_update_device(
                    device.id,
                    model=raw_model,
                    manufacturer=self.profile.get("brand", "Daikin / Goodman"),
                    sw_version=self.profile.get("name", "1.0.0"),
                )
            self._device_synced_model = raw_model
        except Exception as err:
            _LOGGER.debug("Device registry update skipped: %s", err)

    def _remember_model(self, raw_model: str | None) -> None:
        """Persist the most recent live equipment model."""
        if not raw_model or raw_model.strip().upper() in ("UNKNOWN", "UNAVAILABLE", "NONE"):
            return
        if raw_model != self._last_known_model:
            self._last_known_model = raw_model
            self._schedule_save()

    def _schedule_save(self) -> None:
        """Persist storage asynchronously without breaking synchronous mock tests."""
        async def _save() -> None:
            await self._store.async_save(self._build_storage_payload())

        coro = _save()
        try:
            self.hass.async_create_task(coro)
        except Exception:
            coro.close()

    def _build_storage_payload(self) -> dict[str, Any]:
        return {
            ATTR_BASELINE_SETTINGS: self.baseline,
            ATTR_BASELINE_SAVED_AT: self.baseline_saved_at,
            ATTR_BASELINE_REASON: self.baseline_reason,
            ATTR_BASELINE_MODEL: self.baseline_model,
            ATTR_BASELINE_PROFILE: self.baseline_profile,
            ATTR_BASELINE_PROFILE_SIGNATURE: self.baseline_profile_signature,
            ATTR_LAST_MODEL: self._last_known_model,
            ATTR_FAULT_RECENT: self._fault_recent,
            ATTR_FAULT_LIST: self._fault_list,
            ATTR_FAULT_LAST_READ: self._last_fault_read,
            ATTR_FAULT_CHANGED_AT: self._fault_changed_at,
        }

    def _profile_signature(self) -> str:
        """Identify the interpretation of settings, including register mappings."""
        params = self.profile.get("parameters", {})
        relevant = {
            key: {name: spec.get(name) for name in ("table", "id", "factor", "offset", "unit", "enum")}
            for key, spec in params.items()
        }
        return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()

    def _fresh_settings_error(self) -> str | None:
        """Explain why the current settings cannot be trusted."""
        model = self._get_esphome_state("model")
        if not model:
            return "equipment model is unavailable"
        age = self._get_esphome_float("settings_age")
        if age is None or not 0 <= age < SETTINGS_STALE_SECONDS:
            return "board settings age is missing or stale"
        status_age = self._get_esphome_float("status_age")
        link_status = self._get_esphome_state("link_status")
        if status_age is None or not 0 <= status_age < STATUS_STALE_SECONDS or link_status not in (
            "Connected", "Online (read only)", "Online"
        ):
            return "board link is disconnected or stale"
        if not self._model_matches_profile(model):
            return "equipment model does not match the selected profile"
        return None

    def _model_matches_profile(self, model: str | None) -> bool:
        prefixes = self.profile.get("model_prefixes", [])
        return bool(model and prefixes and any(model.upper().startswith(str(p).upper()) for p in prefixes))

    def _compute_data(self, allow_side_effects: bool = True) -> dict[str, Any]:
        """Compute state dictionary from underlying entities and profiles."""
        raw_model = self._get_esphome_state("model")
        self._remember_model(raw_model)
        effective_model = raw_model or self._last_known_model

        if not self.model_override or self.model_override == MODEL_AUTO_DETECT:
            matched = profile_manager.match_profile_by_model(effective_model)
            if matched.get("profile_id") != self.profile.get("profile_id"):
                old_pid = self.profile.get("profile_id")
                self.profile = matched
                if allow_side_effects:
                    self._rebuild_trackers()
                    if (
                        old_pid == DEFAULT_PROFILE
                        and self.entry is not None
                        and not self._reload_scheduled
                        and any(
                            spec.get("writeable")
                            for spec in matched.get("parameters", {}).values()
                        )
                    ):
                        self._reload_scheduled = True
                        self.hass.config_entries.async_schedule_reload(
                            self.entry.entry_id
                        )

        if allow_side_effects:
            self._maybe_sync_device_registry(raw_model)

        raw_mode = self._get_esphome_state("operating_mode")
        mode_text = self._translate_mode(raw_mode)

        airflow = self._get_esphome_float("airflow")
        demand = self._get_esphome_float("heat_demand")

        temp_obj = self._get_esphome_state_obj("board_temperature")
        temp = self._get_esphome_float("board_temperature")
        temp_unit = UnitOfTemperature.FAHRENHEIT
        if temp_obj is not None and isinstance(getattr(temp_obj, "attributes", None), dict):
            u = temp_obj.attributes.get("unit_of_measurement")
            if isinstance(u, str) and u in (UnitOfTemperature.CELSIUS, UnitOfTemperature.FAHRENHEIT):
                temp_unit = u

        # None (not "None") when the board value is unavailable: never imply "no faults".
        active_faults = self._get_esphome_state("active_faults")
        fault_history_raw = self._get_esphome_state("fault_history")
        # Always persist/announce fault changes, even during setup (e.g. a config-entry
        # reload while the board is online); otherwise the change would be swallowed.
        self._update_fault_log(fault_history_raw, persist=True)

        link_status = self._get_esphome_state("link_status") or "Unavailable"
        status_age = self._get_esphome_float("status_age")
        settings_age = self._get_esphome_float("settings_age")
        fault_age = self._get_esphome_float("fault_age")

        fan_run_status = self._get_esphome_state("fan_run_status") or "Unavailable"
        setting_write_status = self._get_esphome_state("setting_write_status") or "Unavailable"

        link_obj = self._get_esphome_state_obj("link_status")
        esphome_online = link_obj is not None and getattr(link_obj, "state", "unavailable") != "unavailable"

        is_connected = (
            link_status in ("Connected", "Online (read only)", "Online")
            and status_age is not None
            and status_age < STATUS_STALE_SECONDS
        )

        current_settings = self._snapshot_settings()
        drift = self._calculate_drift(current_settings, settings_age)

        return {
            "model": effective_model or "Unknown",
            "model_live": raw_model is not None,
            "esphome_online": esphome_online,
            "profile_id": self.profile.get("profile_id", DEFAULT_PROFILE),
            "profile_name": self.profile.get("name", "Generic Fallback"),
            "capabilities": self.profile.get("capabilities", {}),
            "operating_mode_raw": raw_mode or "Unknown",
            "operating_mode": mode_text,
            "airflow_cfm": airflow,
            "heat_demand_percent": demand,
            "board_temperature": temp,
            "board_temperature_unit": temp_unit,
            "active_faults": active_faults,
            "fault_history": self._fault_list,
            ATTR_FAULT_RECENT: self._fault_recent,
            ATTR_LAST_NEW: self._last_new_faults,
            ATTR_FAULT_CHANGED_AT: self._fault_changed_at,
            "link_status": link_status,
            "status_age": status_age,
            "settings_age": settings_age,
            "fault_age": fault_age,
            "is_connected": is_connected,
            "fan_run_status": fan_run_status,
            "setting_write_status": setting_write_status,
            "fan_duration": self.fan_duration,
            ATTR_CURRENT_SETTINGS: current_settings,
            ATTR_DRIFT_COUNT: drift["count"],
            ATTR_DRIFT_ITEMS: drift["items"],
            ATTR_DRIFT_TEXT: drift["text"],
            ATTR_DRIFT_UNREADABLE: drift["unreadable"],
            ATTR_DRIFT_MISSING: drift["missing"],
            "drift_ok": drift["ok"],
            "settings_stale": drift["stale"],
            ATTR_BASELINE_SETTINGS: self.baseline,
            ATTR_BASELINE_SAVED_AT: self.baseline_saved_at,
            ATTR_BASELINE_REASON: self.baseline_reason,
        }

    def _translate_mode(self, raw_mode: str | None) -> str:
        """Translate raw mode string or number using profile dictionary."""
        if not raw_mode:
            return "Unavailable"
        modes = self.profile.get("modes", {})
        if raw_mode in modes:
            return modes[raw_mode]
        try:
            val = str(int(float(raw_mode)))
            if val in modes:
                return modes[val]
        except ValueError:
            pass
        return raw_mode

    def _update_fault_log(self, raw_fault_str: str | None, persist: bool = True) -> None:
        """Track fault history changes and record first-seen timestamps."""
        if raw_fault_str is None:
            return

        if raw_fault_str.strip().lower() in ("none", ""):
            new_list: list[str] = []
        else:
            new_list = [c.strip() for c in raw_fault_str.split(",") if c.strip()]

        now_iso = datetime.now(timezone.utc).isoformat()
        old_list = self._fault_list
        changed = False
        seeded = False

        if self._fault_recent and new_list != old_list:
            changed = True
            n = len(new_list)
            k = n
            for i in range(n + 1):
                if new_list[i:] == old_list[: n - i]:
                    k = i
                    break

            new_entries = []
            for c in new_list[:k]:
                desc = profile_manager.lookup_fault_description(self.profile, c)
                new_entries.append({
                    "code": c,
                    "description": desc,
                    "t": now_iso,
                    "since": self._last_fault_read,
                    "note": "new",
                })

            self._last_new_faults = new_list[:k]
            self._fault_recent = new_entries + self._fault_recent[: max(0, n - k)]
            self._fault_changed_at = now_iso
        elif not self._fault_recent and new_list:
            if self._last_fault_read is not None and old_list == []:
                # Board was previously read empty, so these are genuinely new faults
                changed = True
                new_entries = [
                    {
                        "code": c,
                        "description": profile_manager.lookup_fault_description(self.profile, c),
                        "t": now_iso,
                        "since": self._last_fault_read,
                        "note": "new",
                    }
                    for c in new_list
                ]
                self._fault_recent = new_entries
                self._last_new_faults = list(new_list)
                self._fault_changed_at = now_iso
            else:
                seeded = True
                self._fault_recent = [
                    {
                        "code": c,
                        "description": profile_manager.lookup_fault_description(self.profile, c),
                        "t": None,
                        "since": None,
                        "note": "before logging",
                    }
                    for c in new_list
                ]
                self._last_new_faults = []
        elif not self._fault_recent and not new_list and self._last_fault_read is None:
            seeded = True

        self._fault_list = new_list
        self._last_fault_read = now_iso

        if persist and (changed or seeded):
            self._schedule_save()

        if persist and changed and self.hass is not None:
            try:
                self.hass.bus.async_fire(
                    EVENT_FAULT_CHANGED,
                    {
                        "esphome_prefix": self.esphome_prefix,
                        ATTR_FAULT_LIST: list(self._fault_list),
                        ATTR_LAST_NEW: list(self._last_new_faults),
                        ATTR_FAULT_RECENT: list(self._fault_recent),
                        ATTR_FAULT_CHANGED_AT: self._fault_changed_at,
                    },
                )
            except Exception as err:
                _LOGGER.debug("Failed firing fault changed event: %s", err)

    def _is_parameter_expected(
        self,
        key: str,
        spec: dict[str, Any],
        current_settings: dict[str, Any],
        in_baseline: bool = False,
    ) -> bool:
        """Return False if a parameter is optional/conditional and currently hidden."""
        cond = spec.get("condition")
        if isinstance(cond, dict):
            dep_key = cond.get("parameter")
            expected = cond.get("equals")
            if dep_key and current_settings.get(dep_key) != expected:
                return False
        if spec.get("optional"):
            # Only require optional params when live or present non-null in baseline
            return in_baseline or current_settings.get(key) is not None
        return True

    def _snapshot_settings(self) -> dict[str, Any]:
        """Capture all known profile parameters from live ESPHome entities."""
        params = self.profile.get("parameters", {})
        snapshot: dict[str, Any] = {}
        for key, spec in params.items():
            sensor_suffix = spec.get("esphome_sensor", key)
            entity_val = self._get_esphome_state(sensor_suffix)
            snapshot[key] = _norm_value(entity_val)
        return snapshot

    def _calculate_drift(
        self,
        current_settings: dict[str, Any],
        settings_age: float | None = None,
    ) -> dict[str, Any]:
        """Compare current settings with saved baseline (fail-closed if unreadable/stale)."""
        if not self.baseline:
            return {
                "ok": False,
                "unreadable": False,
                "stale": False,
                "count": 0,
                "missing": [],
                "items": [],
                "text": "No baseline saved",
            }

        freshness_error = self._fresh_settings_error()
        live_model = self._get_esphome_state("model")
        # With no live model the data is simply unavailable (stale); only call it an
        # identity mismatch when the board actually reports a different model/profile.
        identity_error = live_model is not None and bool(
            self.baseline_model != live_model
            or self.baseline_profile != self.profile.get("profile_id")
            or self.baseline_profile_signature != self._profile_signature()
        )
        stale = freshness_error is not None

        params = self.profile.get("parameters", {})
        items = []
        text_parts = []
        missing = []

        for key, base_raw in self.baseline.items():
            curr = current_settings.get(key)
            base = _norm_value(base_raw)
            spec = params.get(key, {})

            if curr is None:
                if base is not None and self._is_parameter_expected(
                    key, spec, current_settings, in_baseline=True
                ):
                    missing.append(key)
                continue

            if base is not None and curr != base:
                unit = spec.get("unit", "")
                label = spec.get("name", key)
                b_str = f"{base}{unit}"
                c_str = f"{curr}{unit}"
                items.append({"key": key, "label": label, "from": b_str, "to": c_str})
                text_parts.append(f"{label} {b_str} → {c_str}")

        unreadable = stale or identity_error or len(missing) > 0
        is_ok = len(self.baseline) > 0 and not unreadable and len(items) == 0

        if identity_error:
            text = "Baseline belongs to another model or profile; review and accept a new baseline"
        elif stale:
            text = f"Board settings unavailable: {freshness_error}"
        elif missing:
            text = f"Waiting for {len(missing)} setting(s) to become readable"
        elif text_parts:
            text = "; ".join(text_parts)
        else:
            text = "All settings match baseline"

        return {
            "ok": is_ok,
            "unreadable": unreadable,
            "stale": stale,
            "count": len(items),
            "missing": missing,
            "items": items,
            "text": text,
        }

    async def async_accept_baseline(self, reason: str = "User accepted baseline") -> tuple[bool, str]:
        """Save the current settings as the new known-good baseline."""
        freshness_error = self._fresh_settings_error()
        if freshness_error:
            return False, f"Cannot save baseline: {freshness_error}"
        if not self.profile.get("parameters"):
            return False, "Cannot save baseline: no parameters are defined for this model"
        cur = self._snapshot_settings()
        params = self.profile.get("parameters", {})
        missing_required = [
            key
            for key, spec in params.items()
            if cur.get(key) is None and self._is_parameter_expected(key, spec, cur)
        ]
        if missing_required:
            return False, f"Cannot save baseline: {len(missing_required)} required settings are unavailable"

        # Omit null optional parameters so baseline remains clean
        clean_cur = {k: v for k, v in cur.items() if v is not None}

        now_iso = datetime.now(timezone.utc).isoformat()
        self.baseline = clean_cur
        self.baseline_saved_at = now_iso
        self.baseline_reason = reason
        self.baseline_model = self._get_esphome_state("model")
        self.baseline_profile = self.profile.get("profile_id")
        self.baseline_profile_signature = self._profile_signature()

        await self._store.async_save(self._build_storage_payload())
        self.async_set_updated_data(self._compute_data(allow_side_effects=True))
        _LOGGER.info("Accepted %d settings as baseline: %s", len(clean_cur), reason)
        return True, f"Saved {len(clean_cur)} settings as baseline"

    async def async_write_setting(self, key: str, requested_value: float) -> tuple[bool, str]:
        """Serialize board writes for this config entry."""
        if self._write_lock.locked():
            return False, "Another setting write is already in progress"
        async with self._write_lock:
            return await self._async_write_setting_locked(key, requested_value)

    async def _async_write_setting_locked(self, key: str, requested_value: float) -> tuple[bool, str]:
        """Safely write an allowlisted setting to the furnace via ESPHome."""
        spec = self.profile.get("parameters", {}).get(key)
        if not spec:
            return False, f"Unknown parameter {key}"

        if not spec.get("writeable", False):
            return False, f"{spec.get('name', key)} is not in the active safe write allowlist"

        val = float(requested_value)
        if not math.isfinite(val):
            return False, "Setting value must be finite"
        min_v = float(spec.get("min", -9999.0))
        max_v = float(spec.get("max", 9999.0))
        if val < min_v or val > max_v:
            return False, f"Value {val} out of bounds [{min_v}, {max_v}]"

        step = float(spec.get("step", 1.0))
        if step > 0:
            steps_from_min = (val - min_v) / step
            if abs(steps_from_min - round(steps_from_min)) > 1e-4:
                return False, f"Value {val} is not aligned to {step}{spec.get('unit', '')} step"

        if not self.control_model_supported:
            return False, f"Setting writes are only supported on {CONTROL_VERIFIED_MODEL}"

        sensor_suffix = spec.get("esphome_sensor", key)
        current_val = _norm_value(self._get_esphome_state(sensor_suffix))
        if (
            current_val is not None
            and isinstance(current_val, (int, float))
            and round(float(current_val), 1) == round(val, 1)
        ):
            return False, f"Requested value {val} already matches current board setting"

        # Preflight: require fresh BLE link + idle furnace
        link_status = self._get_esphome_state("link_status")
        status_age = self._get_esphome_float("status_age")
        if status_age is None or not 0 <= status_age < STATUS_STALE_SECONDS or link_status not in (
            "Connected",
            "Online (read only)",
            "Online",
        ):
            return False, "Board telemetry is stale or disconnected; write refused"

        mode = self._get_esphome_state("operating_mode")
        airflow = self._get_esphome_float("airflow")
        demand = self._get_esphome_float("heat_demand")
        if mode not in ("Idle/Off", "1") or airflow is None or not 0 <= airflow <= 5.0 or demand != 0.0:
            return False, f"Write refused: furnace must be Idle with 0 CFM/demand (mode={mode}, airflow={airflow})"

        if self._fresh_settings_error():
            return False, "Board settings are stale, disconnected, or model/profile identity is unverified"

        write_status = self._get_esphome_state("setting_write_status")
        if write_status == "Disabled":
            return False, "Write refused: setting_write_control is disabled in the ESP32 firmware"
        if write_status and write_status.startswith(_WRITE_IN_PROGRESS_PREFIXES):
            return False, f"Another setting write is already in progress ({write_status})"

        factor = float(spec.get("factor", 1.0))
        offset = float(spec.get("offset", 0.0))
        raw_val = int(round((val * factor) + offset))
        table = int(spec.get("table", 82))
        param_id = int(spec.get("id", 1))

        status_obj = self._get_esphome_state_obj("setting_write_status")
        if status_obj is None or not isinstance(getattr(status_obj, "last_reported", None), datetime):
            return False, "Setting write status is unavailable; verification is required"
        before_status_reported = status_obj.last_reported
        setting_obj = self._get_esphome_state_obj(sensor_suffix)
        before_setting_reported = getattr(setting_obj, "last_reported", None)

        try:
            service_name = self._resolve_esphome_service("goodman_write_setting_raw")
        except HomeAssistantError as err:
            return False, str(err)
        sent_at = datetime.now(timezone.utc)

        try:
            await self.hass.services.async_call(
                "esphome",
                service_name,
                {"table": table, "id": param_id, "raw_value": raw_val},
                blocking=True,
            )
        except Exception as err:
            _LOGGER.error("Failed executing ESPHome setting write: %s", err)
            return False, f"ESPHome call error: {err}"

        deadline = asyncio.get_running_loop().time() + 45.0
        saw_new_status = False
        while asyncio.get_running_loop().time() < deadline:
            await asyncio.sleep(0.5)
            cur_obj = self._get_esphome_state_obj("setting_write_status")
            if cur_obj is None:
                return False, "Setting write status disappeared before verification"
            cur_state = getattr(cur_obj, "state", "")
            last_rep = getattr(cur_obj, "last_reported", None)
            if (
                not isinstance(last_rep, datetime)
                or last_rep <= before_status_reported
                or last_rep < sent_at
            ):
                continue
            saw_new_status = True
            if not _is_write_status_final(cur_state):
                continue
            if not cur_state.endswith("and verified"):
                return False, cur_state
            if not cur_state.startswith(f"{spec.get('native_name', spec.get('name', key))} updated"):
                return False, f"Write status belongs to another setting: {cur_state}"
            readback = self._get_esphome_state_obj(sensor_suffix)
            readback_at = getattr(readback, "last_reported", None)
            readback_val = _norm_value(getattr(readback, "state", None))
            if (
                isinstance(readback_at, datetime)
                and readback_at > sent_at
                and (not isinstance(before_setting_reported, datetime) or readback_at > before_setting_reported)
                and isinstance(readback_val, (int, float))
                and abs(readback_val - val) < 0.11
            ):
                return True, cur_state
            return False, "ESP32 reported success but fresh setting readback did not match"
        return False, f"Timed out waiting for ESP32 write confirmation (new status: {saw_new_status})"

    async def async_fan_start(self, percent: int, minutes: int | None = None) -> tuple[bool, str]:
        """Execute fail-closed preflight and start timed fan run via ESPHome."""
        if not self.profile.get("capabilities", {}).get("fan_run", False):
            return False, "Fan run is not supported by this equipment profile"
        if not self.control_model_supported:
            return False, f"Fan run is only supported on {CONTROL_VERIFIED_MODEL}"
        if not self._model_matches_profile(self._get_esphome_state("model")):
            return False, "Fan start refused: equipment model does not match selected profile"
        limits = profile_manager.get_fan_run_limits(self.profile)
        dur = int(minutes if minutes is not None else self.fan_duration)
        pct = int(round(percent))

        if pct < limits["min_percent"] or pct > limits["max_percent"] or pct % limits["step_percent"] != 0:
            return (
                False,
                f"Fan speed {pct}% must be {limits['min_percent']}–{limits['max_percent']}% in {limits['step_percent']}% steps",
            )
        if dur < limits["min_minutes"] or dur > limits["max_minutes"]:
            return (
                False,
                f"Fan duration {dur} min must be {limits['min_minutes']}–{limits['max_minutes']} min",
            )

        status_age = self._get_esphome_float("status_age")
        link_status = self._get_esphome_state("link_status")
        if status_age is None or not 0 <= status_age < STATUS_STALE_SECONDS or link_status not in (
            "Connected",
            "Online (read only)",
            "Online",
        ):
            return False, "Fan start refused: BLE telemetry is stale or disconnected"

        mode = self._get_esphome_state("operating_mode")
        airflow = self._get_esphome_float("airflow")
        demand = self._get_esphome_float("heat_demand")

        if (
            mode not in ("Idle/Off", "1")
            or airflow is None
            or not 0 <= airflow <= 5.0
            or demand != 0.0
        ):
            return False, f"Fan start refused: furnace not idle (mode={mode}, airflow={airflow}, demand={demand})"

        fan_status = self._get_esphome_state("fan_run_status")
        if fan_status is None:
            return False, "Fan start refused: fan-run status is unavailable (is fan_run_control enabled in the firmware?)"
        if fan_status.startswith(FAN_START_BLOCKED_PREFIXES):
            hint = (
                "; press Initialize Fan Run Storage first"
                if fan_status.startswith("Storage uninitialized")
                else ""
            )
            return False, f"Fan start refused: controller reports '{fan_status}'{hint}"
        if fan_status.startswith(FAN_RUN_ACTIVE_PREFIXES):
            return False, f"Fan start refused: a fan run is already active ('{fan_status}')"

        status_obj = self._get_esphome_state_obj("fan_run_status")
        before_reported = getattr(status_obj, "last_reported", None)
        if not isinstance(before_reported, datetime):
            return False, "Fan start refused: fan-run status has no timestamp; verification is required"

        try:
            service_name = self._resolve_esphome_service("goodman_fan_run_start")
        except HomeAssistantError as err:
            return False, str(err)
        sent_at = datetime.now(timezone.utc)
        try:
            await self.hass.services.async_call(
                "esphome",
                service_name,
                {"percent": pct, "minutes": dur},
                blocking=True,
            )
        except Exception as err:
            return False, f"Failed starting fan: {err}"

        # The ESP32 processes START asynchronously: confirm it was accepted or refused.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + FAN_START_CONFIRM_TIMEOUT
        while loop.time() < deadline:
            await asyncio.sleep(0.5)
            cur = self._get_esphome_state_obj("fan_run_status")
            if cur is None:
                return False, "Fan-run status disappeared before the start could be confirmed; check the fan"
            text = str(getattr(cur, "state", ""))
            reported = getattr(cur, "last_reported", None)
            if (
                not isinstance(reported, datetime)
                or reported <= before_reported
                or reported < sent_at
            ):
                continue
            if text.startswith(FAN_START_REFUSED_PREFIXES):
                return False, f"Fan start was not accepted: {text}"
            if text.startswith(FAN_START_ACCEPTED_PREFIXES):
                return True, f"Fan run at {pct}% for {dur} min accepted by controller ({text})"
        return (
            False,
            f"Controller did not confirm the fan start within {FAN_START_CONFIRM_TIMEOUT:.0f} s; "
            "check Fan Run Status and press Stop if unsure",
        )

    async def async_fan_stop(self) -> tuple[bool, str]:
        """Stop active fan run via ESPHome."""
        try:
            service_name = self._resolve_esphome_service("goodman_fan_run_stop")
            await self.hass.services.async_call(
                "esphome",
                service_name,
                {},
                blocking=True,
            )
            return True, "Stop command sent"
        except Exception as err:
            return False, f"Failed stopping fan: {err}"

    async def async_fan_initialize(self) -> tuple[bool, str]:
        """Initialize ESP32 fan-run recovery storage."""
        if not self.control_model_supported:
            return False, f"Fan run is only supported on {CONTROL_VERIFIED_MODEL}"
        try:
            service_name = self._resolve_esphome_service("goodman_fan_run_initialize")
            await self.hass.services.async_call(
                "esphome",
                service_name,
                {},
                blocking=True,
            )
            return True, "Fan storage initialization requested"
        except Exception as err:
            return False, f"Failed initializing fan storage: {err}"

    async def async_unload(self) -> None:
        """Unregister listeners."""
        for unsub in self._unsub_trackers:
            unsub()
        self._unsub_trackers.clear()
