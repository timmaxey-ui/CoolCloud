"""Packaging checks that run without Home Assistant (a local stand-in for part of hassfest)."""
import json
import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "custom_components" / "coolcloud_hvac"


class PackagingChecks(unittest.TestCase):
    def test_manifest(self):
        m = json.loads((PKG / "manifest.json").read_text())
        for key in ("domain", "name", "codeowners", "config_flow", "documentation", "integration_type",
                    "iot_class", "issue_tracker", "version"):
            self.assertIn(key, m, key)
        self.assertEqual(m["domain"], PKG.name)
        self.assertRegex(m["version"], r"^\d+\.\d+\.\d+$")
        self.assertEqual(m["iot_class"], "local_push")
        self.assertIn("esphome", m["after_dependencies"])
        keys = list(m)
        self.assertEqual(keys[:2], ["domain", "name"])
        self.assertEqual(keys[2:], sorted(keys[2:]), "hassfest wants manifest keys sorted after domain/name")

    def test_license_present(self):
        text = (ROOT / "LICENSE").read_text()
        self.assertTrue(text.startswith("MIT License"))
        self.assertIn("Copyright (c)", text)

    def test_hacs_json(self):
        h = json.loads((ROOT / "hacs.json").read_text())
        self.assertIn("name", h)
        self.assertTrue(
            h.get("render_readme") is True or (ROOT / "info.md").is_file(),
            "HACS needs info.md or render_readme: true to show setup information",
        )
        self.assertRegex(h["homeassistant"], r"^\d{4}\.\d+\.\d+$")

    def test_strings_match_translation(self):
        self.assertEqual(
            json.loads((PKG / "strings.json").read_text()),
            json.loads((PKG / "translations" / "en.json").read_text()),
        )

    def test_services_have_strings(self):
        services = yaml.safe_load((PKG / "services.yaml").read_text())
        strings = json.loads((PKG / "strings.json").read_text())["services"]
        for name, spec in services.items():
            self.assertIn(name, strings)
            self.assertTrue(strings[name]["name"] and strings[name]["description"])
            for field in spec.get("fields", {}):
                self.assertIn(field, strings[name]["fields"], f"{name}.{field}")

    def test_config_flow_error_keys_have_strings(self):
        src = (PKG / "config_flow.py").read_text()
        used = set(re.findall(r'errors\[[^\]]+\]\s*=\s*"(\w+)"', src))
        self.assertTrue(used)
        errors = json.loads((PKG / "strings.json").read_text())["config"]["error"]
        self.assertTrue(used <= set(errors), used - set(errors))
        for placeholder in re.findall(r"\{(\w+)\}", errors["missing_entities"]):
            self.assertIn(f'"{placeholder}"', src)

    def test_no_private_data_in_repo(self):
        mac = re.compile(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b")
        private_ip = re.compile(r"\b(?:192\.168|10\.\d+|172\.(?:1[6-9]|2\d|3[01])|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d+\.\d+\b")
        secretish = re.compile(r"eyJ[A-Za-z0-9_-]{20,}|(?i:bearer\s+[A-Za-z0-9._-]{20,})")
        skip = {".git", "__pycache__"}
        for path in ROOT.rglob("*"):
            if not path.is_file() or skip & set(path.parts) or path.suffix in {".pyc", ".bin"}:
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            rel = path.relative_to(ROOT)
            for m in mac.findall(text):
                self.assertEqual(m, "00:00:00:00:00:00", f"{rel}: MAC address {m}")
            self.assertIsNone(private_ip.search(text), f"{rel}: private IP address")
            self.assertIsNone(secretish.search(text), f"{rel}: token-like string")
            self.assertNotIn("/home/" + "tim", text, f"{rel}: local path")

    def test_blueprints_reference_defined_inputs(self):
        class Loader(yaml.SafeLoader):
            pass

        Loader.add_constructor("!input", lambda loader, node: {"__input__": loader.construct_scalar(node)})
        for path in (ROOT / "blueprints" / "automation" / "coolcloud_hvac").glob("*.yaml"):
            data = yaml.load(path.read_text(), Loader=Loader)
            defined, used = set(data["blueprint"]["input"]), set()

            def walk(x):
                if isinstance(x, dict):
                    if "__input__" in x:
                        used.add(x["__input__"])
                    else:
                        for v in x.values():
                            walk(v)
                elif isinstance(x, list):
                    for v in x:
                        walk(v)

            walk(data)
            self.assertEqual(defined, used, path.name)


if __name__ == "__main__":
    unittest.main()
