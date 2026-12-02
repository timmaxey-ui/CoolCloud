"""Profile manager for CoolCloud HVAC integration."""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any

from .const import (
    DEFAULT_FAN_DURATION,
    DEFAULT_FAN_MAX_MINUTES,
    DEFAULT_FAN_MAX_PERCENT,
    DEFAULT_FAN_MIN_MINUTES,
    DEFAULT_FAN_MIN_PERCENT,
    DEFAULT_FAN_STEP_PERCENT,
    DEFAULT_PROFILE,
)

_LOGGER = logging.getLogger(__name__)

PROFILES_DIR = Path(__file__).parent / "profiles"


def validate_profile(data: dict[str, Any], source_name: str = "") -> list[str]:
    """Return a list of schema/integrity warnings for a profile dictionary."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return [f"{source_name}: profile root must be an object"]
    if not data.get("profile_id"):
        errors.append(f"{source_name}: missing profile_id")
    if not isinstance(data.get("model_prefixes", []), list):
        errors.append(f"{source_name}: model_prefixes must be a list")
    if not isinstance(data.get("modes", {}), dict):
        errors.append(f"{source_name}: modes must be an object")
    if not isinstance(data.get("fault_codes", {}), dict):
        errors.append(f"{source_name}: fault_codes must be an object")

    params = data.get("parameters", {})
    if not isinstance(params, dict):
        errors.append(f"{source_name}: parameters must be an object")
    else:
        seen_registers: set[tuple[int, int]] = set()
        for key, spec in params.items():
            if not isinstance(spec, dict):
                errors.append(f"{source_name}.{key}: parameter spec must be an object")
                continue
            for field in ("min", "max", "step", "factor", "offset"):
                if field in spec:
                    try:
                        if not math.isfinite(float(spec[field])):
                            raise ValueError("nonfinite")
                    except (TypeError, ValueError):
                        errors.append(f"{source_name}.{key}: {field} must be finite numeric")
            try:
                if "min" in spec and "max" in spec and float(spec["min"]) > float(spec["max"]):
                    errors.append(f"{source_name}.{key}: min > max")
                if "step" in spec and float(spec["step"]) <= 0:
                    errors.append(f"{source_name}.{key}: step must be > 0")
                if "factor" in spec and float(spec["factor"]) == 0:
                    errors.append(f"{source_name}.{key}: factor must be nonzero")
            except (TypeError, ValueError):
                pass
            if "table" in spec and "id" in spec:
                try:
                    register = (int(spec["table"]), int(spec["id"]))
                    if not all(0 <= n <= 255 for n in register):
                        errors.append(f"{source_name}.{key}: register bytes out of range")
                    if register in seen_registers:
                        errors.append(f"{source_name}.{key}: duplicate register {register}")
                    seen_registers.add(register)
                except (TypeError, ValueError):
                    errors.append(f"{source_name}.{key}: invalid register")
            condition = spec.get("condition")
            if condition is not None and (not isinstance(condition, dict) or condition.get("parameter") not in params):
                errors.append(f"{source_name}.{key}: invalid condition")
            if spec.get("writeable") and "enum" not in spec:
                for req in ("table", "id", "min", "max", "step", "factor", "esphome_sensor"):
                    if req not in spec:
                        errors.append(f"{source_name}.{key}: writeable numeric missing '{req}'")
    return errors


class ProfileManager:
    """Manages loading and matching equipment profiles."""

    def __init__(self) -> None:
        """Initialize profile manager."""
        self._profiles: dict[str, dict[str, Any]] = {}
        self._load_profiles()

    def _load_profiles(self) -> None:
        """Load all JSON profiles from the profiles directory."""
        if not PROFILES_DIR.exists():
            _LOGGER.warning("Profiles directory not found at %s", PROFILES_DIR)
            return

        for p in sorted(PROFILES_DIR.glob("*.json")):
            if p.name.startswith("_schema"):
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                issues = validate_profile(data, p.name)
                for issue in issues:
                    _LOGGER.error("Profile rejected: %s", issue)
                if issues:
                    continue
                pid = data.get("profile_id", p.stem)
                self._profiles[pid] = data
            except Exception as err:
                _LOGGER.error("Failed loading profile %s: %s", p.name, err)

    @property
    def available_profiles(self) -> dict[str, str]:
        """Return dict of {profile_id: display_name} for config flow dropdown."""
        res: dict[str, str] = {}
        for pid in sorted(self._profiles):
            if pid == DEFAULT_PROFILE:
                continue
            res[pid] = self._profiles[pid].get("name", pid)
        res[DEFAULT_PROFILE] = "Generic / Fallback"
        return res

    def get_profile(self, profile_id: str) -> dict[str, Any]:
        """Get profile by explicit ID."""
        return self._profiles.get(profile_id) or self._profiles.get(DEFAULT_PROFILE, {})

    def match_profile_by_model(self, model_str: str | None) -> dict[str, Any]:
        """Match profile by longest model string prefix, falling back to default."""
        if not model_str:
            return self.get_profile(DEFAULT_PROFILE)

        clean_model = model_str.strip().upper()
        if not clean_model or clean_model in ("UNKNOWN", "UNAVAILABLE", "NONE"):
            return self.get_profile(DEFAULT_PROFILE)

        candidates: list[tuple[int, str, dict[str, Any]]] = []
        for pid, data in self._profiles.items():
            if pid == DEFAULT_PROFILE:
                continue
            for prefix in data.get("model_prefixes", []):
                clean_prefix = str(prefix).strip().upper()
                if clean_prefix and clean_model.startswith(clean_prefix):
                    candidates.append((len(clean_prefix), pid, data))

        if candidates:
            candidates.sort(key=lambda item: (-item[0], item[1]))
            return candidates[0][2]

        _LOGGER.info("No explicit profile match for model '%s'; using fallback", model_str)
        return self.get_profile(DEFAULT_PROFILE)

    @staticmethod
    def lookup_fault_description(profile: dict[str, Any], code: str) -> str:
        """Look up fault code description with case-insensitive fallback."""
        codes = profile.get("fault_codes", {})
        if code in codes:
            return codes[code]
        code_upper = code.upper()
        for k, desc in codes.items():
            if k.upper() == code_upper:
                return desc
        return "Unknown fault"

    @staticmethod
    def get_fan_run_limits(profile: dict[str, Any]) -> dict[str, int]:
        """Return fan-run speed and duration constraints for a profile."""
        cfg = profile.get("fan_run", {})
        return {
            "min_percent": int(cfg.get("min_percent", DEFAULT_FAN_MIN_PERCENT)),
            "max_percent": int(cfg.get("max_percent", DEFAULT_FAN_MAX_PERCENT)),
            "step_percent": int(cfg.get("step_percent", DEFAULT_FAN_STEP_PERCENT)),
            "min_minutes": int(cfg.get("min_minutes", DEFAULT_FAN_MIN_MINUTES)),
            "max_minutes": int(cfg.get("max_minutes", DEFAULT_FAN_MAX_MINUTES)),
            "default_minutes": int(cfg.get("default_minutes", DEFAULT_FAN_DURATION)),
        }


# Singleton instance
profile_manager = ProfileManager()
