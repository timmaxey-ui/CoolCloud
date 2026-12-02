"""Contract tests: equipment profiles <-> firmware component <-> example ESPHome config.

These keep three hand-maintained sources of truth from drifting apart:
  * custom_components/coolcloud_hvac/profiles/*.json   (what Home Assistant believes)
  * firmware/esphome/components/goodman_ble/            (what the ESP32 reads/writes)
  * firmware/esphome/example.yaml                       (entity names the integration reads)
"""
import ast
import json
import math
import re
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "custom_components" / "coolcloud_hvac"
FW_DIR = ROOT / "firmware" / "esphome"
FW_COMPONENT = FW_DIR / "components" / "goodman_ble"


def _load_profiles_module():
    """Import profiles.py without executing the package __init__ (which needs Home Assistant)."""
    if "coolcloud_hvac" not in sys.modules or not hasattr(sys.modules["coolcloud_hvac"], "__path__"):
        pkg = types.ModuleType("coolcloud_hvac")
        pkg.__path__ = [str(PKG_DIR)]
        sys.modules["coolcloud_hvac"] = pkg
    import importlib

    return importlib.import_module("coolcloud_hvac.profiles")


def _profiles() -> dict[str, dict]:
    out = {}
    for p in sorted((PKG_DIR / "profiles").glob("*.json")):
        if p.name.startswith("_schema"):
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        out[data["profile_id"]] = data
    return out


def _firmware_write_specs() -> dict[tuple[int, int], dict]:
    text = (FW_COMPONENT / "setting_write.h").read_text(encoding="utf-8")
    pattern = re.compile(
        r'\{0x([0-9A-Fa-f]{2}),\s*0x([0-9A-Fa-f]{2}),\s*(0x[0-9A-Fa-f]+|\d+),\s*(0x[0-9A-Fa-f]+|\d+),'
        r'\s*(0x[0-9A-Fa-f]+|\d+),\s*"([^"]+)"\}'
    )
    specs = {}
    for m in pattern.finditer(text):
        table, ident = int(m.group(1), 16), int(m.group(2), 16)
        specs[(table, ident)] = {
            "min_raw": int(m.group(3), 0),
            "max_raw": int(m.group(4), 0),
            "step_raw": int(m.group(5), 0),
            "name": m.group(6),
        }
    return specs


def _firmware_sensor_keys() -> set[str]:
    tree = ast.parse((FW_COMPONENT / "__init__.py").read_text(encoding="utf-8"))
    keys: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id in ("METRICS", "TEXTS"):
                keys.update(ast.literal_eval(node.value))
    return keys


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def _example_names() -> dict[str, str]:
    """Map goodman_ble YAML key -> configured entity name from example.yaml."""
    text = (FW_DIR / "example.yaml").read_text(encoding="utf-8")
    block = text.split("\ngoodman_ble:\n", 1)[1].split("\nswitch:", 1)[0]
    return {
        m.group(1): m.group(2).strip()
        for m in re.finditer(r"^  (\w+):\n    name: (.+)$", block, re.MULTILINE)
    }


class ProfileFirmwareContract(unittest.TestCase):
    def test_all_profiles_pass_validation(self):
        validate = _load_profiles_module().validate_profile
        for pid, data in _profiles().items():
            self.assertEqual(validate(data, pid), [], pid)

    def test_writeable_parameters_are_in_firmware_allowlist(self):
        specs = _firmware_write_specs()
        self.assertGreaterEqual(len(specs), 5, "failed to parse firmware allowlist")
        for pid, data in _profiles().items():
            for key, p in data.get("parameters", {}).items():
                if not p.get("writeable"):
                    continue
                reg = (int(p["table"]), int(p["id"]))
                self.assertIn(reg, specs, f"{pid}.{key} is writeable in the profile but refused by firmware")

    def test_profile_ranges_match_firmware_raw_ranges(self):
        specs = _firmware_write_specs()
        for pid, data in _profiles().items():
            for key, p in data.get("parameters", {}).items():
                if "table" not in p or "id" not in p:
                    continue
                spec = specs.get((int(p["table"]), int(p["id"])))
                if spec is None:
                    continue  # read-only in firmware; nothing to compare
                if "enum" in p:
                    keys = sorted(int(k) for k in p["enum"])
                    self.assertEqual((keys[0], keys[-1]), (spec["min_raw"], spec["max_raw"]), f"{pid}.{key}")
                    continue
                factor, offset = float(p.get("factor", 1.0)), float(p.get("offset", 0.0))
                lo = round(float(p["min"]) * factor + offset)
                hi = round(float(p["max"]) * factor + offset)
                step = abs(float(p["step"]) * factor)
                self.assertEqual((lo, hi), (spec["min_raw"], spec["max_raw"]), f"{pid}.{key} raw range")
                # The profile step (in raw units) must be a whole multiple of the firmware's raw step.
                self.assertAlmostEqual(step, round(step), places=6, msg=f"{pid}.{key} step not whole raw units")
                self.assertEqual(round(step) % spec["step_raw"], 0, f"{pid}.{key} step {step} vs firmware {spec['step_raw']}")

    def test_write_status_name_matches_firmware_name(self):
        """Write verification matches '<name> updated ... and verified'; names must agree."""
        specs = _firmware_write_specs()
        for pid, data in _profiles().items():
            for key, p in data.get("parameters", {}).items():
                if not p.get("writeable"):
                    continue
                spec = specs[(int(p["table"]), int(p["id"]))]
                self.assertEqual(p.get("native_name", p["name"]), spec["name"], f"{pid}.{key}")

    # Optional parameters the profile describes but the current firmware does not publish as sensors.
    # They always read as unavailable; drift detection cannot cover them. Update docs/ADDING_EQUIPMENT.md
    # if this set changes.
    KNOWN_UNPUBLISHED: set[tuple[str, str]] = set()

    def test_profile_sensors_exist_in_firmware(self):
        keys = _firmware_sensor_keys()
        missing = set()
        for pid, data in _profiles().items():
            for key, p in data.get("parameters", {}).items():
                if p.get("esphome_sensor", key) not in keys:
                    missing.add((pid, key))
                    self.assertTrue(p.get("optional"), f"{pid}.{key}: required parameter has no firmware sensor")
        self.assertEqual(missing, self.KNOWN_UNPUBLISHED)

    def test_example_yaml_produces_the_entity_ids_the_integration_reads(self):
        names = _example_names()
        # YAML key -> entity-id suffix the integration reads (coordinator._rebuild_trackers)
        required = {
            "mode": "operating_mode", "airflow": "airflow", "heat_demand": "heat_demand",
            "board_temperature": "board_temperature", "fault_history": "fault_history",
            "active_faults": "active_faults", "link_status": "link_status", "status_age": "status_age",
            "settings_age": "settings_age", "fault_age": "fault_age", "model": "model",
        }
        for yaml_key, suffix in required.items():
            self.assertIn(yaml_key, names, f"example.yaml lacks {yaml_key}")
            self.assertEqual(_slug(names[yaml_key]), f"native_goodman_{suffix}", yaml_key)
        for pid, data in _profiles().items():
            for key, p in data.get("parameters", {}).items():
                sensor = p.get("esphome_sensor", key)
                if sensor in names:  # optional rate sensors may be absent from the example
                    self.assertEqual(_slug(names[sensor]), f"native_goodman_{sensor}", sensor)

    def test_fan_and_write_status_sensors_are_documented_in_firmware(self):
        # fan_run_status / setting_write_status are text sensors the integration reads when the
        # firmware opt-ins are enabled; they must exist in the component schema.
        keys = _firmware_sensor_keys()
        self.assertIn("fan_run_status", keys)
        self.assertIn("setting_write_status", keys)

    def test_firmware_write_allowlist_matches_profiles(self):
        """Raw ESPHome writes must not exceed the settings exposed by the profile."""
        specs = _firmware_write_specs()
        writeable = {
            (int(p["table"]), int(p["id"]))
            for data in _profiles().values()
            for p in data.get("parameters", {}).values()
            if p.get("writeable")
        }
        self.assertEqual(set(specs), writeable)


if __name__ == "__main__":
    unittest.main()
