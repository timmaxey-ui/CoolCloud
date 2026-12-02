#!/usr/bin/env python3
"""Validate equipment profiles. Usage: python3 scripts/validate_profiles.py [profile.json ...]

Runs the integration's own validate_profile() plus extra checks useful when adding equipment.
Exit status is non-zero if any profile has problems. Needs no Home Assistant installation.
"""
from __future__ import annotations

import importlib
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "custom_components" / "coolcloud_hvac"


def _validate_profile():
    pkg = types.ModuleType("coolcloud_hvac")
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules["coolcloud_hvac"] = pkg
    return importlib.import_module("coolcloud_hvac.profiles").validate_profile


def extra_checks(data: dict, name: str) -> list[str]:
    problems: list[str] = []
    params = data.get("parameters", {})
    sensors: dict[str, str] = {}
    for key, spec in params.items():
        sensor = spec.get("esphome_sensor", key)
        if sensor in sensors:
            problems.append(f"{name}.{key}: esphome_sensor '{sensor}' also used by {sensors[sensor]}")
        sensors[sensor] = key
        if spec.get("writeable") and "native_name" not in spec and "name" not in spec:
            problems.append(f"{name}.{key}: writeable parameter needs a name matching the firmware setting name")
    seen: dict[str, str] = {}
    for code in data.get("fault_codes", {}):
        if code.lower() in seen:
            problems.append(f"{name}: fault code '{code}' duplicates '{seen[code.lower()]}' (lookup is case-insensitive)")
        seen[code.lower()] = code
    for mode in data.get("modes", {}):
        if not mode.isdigit():
            problems.append(f"{name}: mode key '{mode}' must be a numeric string")
    if data.get("capabilities", {}).get("fan_run") and "fan_run" not in data:
        problems.append(f"{name}: capabilities.fan_run is true but no fan_run limits are given (defaults will apply)")
    prefixes = [p.upper() for p in data.get("model_prefixes", [])]
    if data.get("profile_id") != "_default" and not prefixes:
        problems.append(f"{name}: non-default profile needs at least one model prefix")
    return problems


def main(argv: list[str]) -> int:
    validate = _validate_profile()
    paths = [Path(a) for a in argv] or sorted((PKG_DIR / "profiles").glob("*.json"))
    failed = False
    ids: dict[str, str] = {}
    for path in paths:
        if path.name.startswith("_schema"):
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        problems = validate(data, path.name) + extra_checks(data, path.name)
        pid = data.get("profile_id", "?")
        if pid in ids:
            problems.append(f"{path.name}: profile_id '{pid}' already used by {ids[pid]}")
        ids[pid] = path.name
        status = "OK  " if not problems else "FAIL"
        print(f"{status} {path.name} ({pid})")
        for p in problems:
            print(f"     - {p}")
        failed |= bool(problems)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
