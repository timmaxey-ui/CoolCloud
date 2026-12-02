"""Unit tests for CoolCloud HVAC profile manager, coordinator logic, and safety guards."""
import asyncio
from datetime import datetime, timedelta, timezone
from enum import Enum
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

# Stub homeassistant modules so unit tests can run standalone without full HAOS environment
ha = types.ModuleType("homeassistant")
ha.__path__ = []
sys.modules["homeassistant"] = ha

for sub in [
    "core",
    "config_entries",
    "const",
    "exceptions",
    "helpers",
    "helpers.device_registry",
    "helpers.entity",
    "helpers.entity_platform",
    "helpers.event",
    "helpers.selector",
    "helpers.storage",
    "helpers.update_coordinator",
    "data_entry_flow",
    "components",
    "components.sensor",
    "components.binary_sensor",
    "components.fan",
    "components.number",
    "components.button",
]:
    m = MagicMock()
    m.__path__ = []
    sys.modules[f"homeassistant.{sub}"] = m
    setattr(ha, sub.split(".")[0], m)


class Platform(str, Enum):
    SENSOR = "sensor"
    BINARY_SENSOR = "binary_sensor"
    FAN = "fan"
    NUMBER = "number"
    BUTTON = "button"


class UnitOfTemperature(str, Enum):
    CELSIUS = "°C"
    FAHRENHEIT = "°F"


class DummyCoordinator:
    __class_getitem__ = classmethod(lambda cls, item: cls)

    def __init__(self, hass, logger, name, update_interval=None):
        self.hass = hass
        self.logger = logger
        self.name = name
        self.data = {}

    def async_set_updated_data(self, data):
        self.data = data


class DummyStore:
    def __init__(self, hass, version, key):
        self.saved_data = None

    async def async_load(self):
        return self.saved_data

    async def async_save(self, data):
        self.saved_data = data


class HomeAssistantError(Exception):
    pass


sys.modules["homeassistant.const"].Platform = Platform
sys.modules["homeassistant.const"].UnitOfTemperature = UnitOfTemperature
sys.modules["homeassistant.helpers.update_coordinator"].DataUpdateCoordinator = DummyCoordinator
sys.modules["homeassistant.helpers.update_coordinator"].UpdateFailed = Exception
sys.modules["homeassistant.helpers.storage"].Store = DummyStore
sys.modules["homeassistant.exceptions"].HomeAssistantError = HomeAssistantError
sys.modules["homeassistant.helpers.event"].async_track_state_change_event = MagicMock(return_value=lambda: None)
sys.modules["homeassistant.core"].callback = lambda f: f

class CoordinatorEntity:
    __class_getitem__ = classmethod(lambda cls, item: cls)

    def __init__(self, coordinator):
        self.coordinator = coordinator

    @property
    def available(self):
        return getattr(self.coordinator, "last_update_success", True)


sys.modules["homeassistant.helpers.update_coordinator"].CoordinatorEntity = CoordinatorEntity
for _mod, _cls in (
    ("sensor", "SensorEntity"),
    ("binary_sensor", "BinarySensorEntity"),
    ("fan", "FanEntity"),
    ("number", "NumberEntity"),
    ("button", "ButtonEntity"),
):
    setattr(sys.modules[f"homeassistant.components.{_mod}"], _cls, type(_cls, (), {}))
class _ConfigFlow:
    def __init_subclass__(cls, domain=None, **kwargs):
        super().__init_subclass__(**kwargs)

    async def async_set_unique_id(self, unique_id):
        self.unique_id = unique_id

    def _abort_if_unique_id_configured(self):
        return None

    def async_show_form(self, **kwargs):
        return {"type": "form", **kwargs}

    def async_create_entry(self, **kwargs):
        return {"type": "create_entry", **kwargs}


sys.modules["homeassistant.config_entries"].ConfigFlow = _ConfigFlow
sys.modules["homeassistant.config_entries"].OptionsFlow = type("OptionsFlow", (), {})
try:
    import voluptuous  # noqa: F401
except ImportError:
    sys.modules["voluptuous"] = MagicMock()

BASE_DIR = Path(__file__).resolve().parent.parent
if (BASE_DIR.parent / "coolcloud_hvac").is_dir():  # tests/ inside the integration package
    sys.path.insert(0, str(BASE_DIR.parent))
elif (BASE_DIR / "custom_components" / "coolcloud_hvac").is_dir():  # repo-root tests/
    sys.path.insert(0, str(BASE_DIR / "custom_components"))
else:
    sys.path.insert(0, str(BASE_DIR / "integrations"))

from coolcloud_hvac.coordinator import CoolCloudCoordinator, _norm_value
from coolcloud_hvac.profiles import PROFILES_DIR, ProfileManager, validate_profile
from coolcloud_hvac import binary_sensor as bs_platform
from coolcloud_hvac import config_flow as config_flow_module
from coolcloud_hvac import button as button_platform
from coolcloud_hvac import fan as fan_platform
from coolcloud_hvac import number as number_platform
from coolcloud_hvac import sensor as sensor_platform


def _make_state(val, attrs=None, last_reported=None):
    st = MagicMock()
    st.state = str(val)
    st.attributes = attrs or {}
    st.last_reported = last_reported or datetime.now(timezone.utc)
    return st


class TestCoolCloudProfilesAndLogic(unittest.TestCase):
    """Test suite for CoolCloud profiles and coordinator drift/fault/safety logic."""

    def setUp(self):
        self.pm = ProfileManager()
        self.mock_hass = MagicMock()
        self.mock_hass.services.async_call = AsyncMock()
        self.mock_hass.services.async_services = MagicMock(return_value={"esphome": {}})
        self.mock_hass.states.get = MagicMock(return_value=None)
        self.mock_hass.bus.async_fire = MagicMock()
        self.mock_hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())

        self.coordinator = CoolCloudCoordinator(
            self.mock_hass,
            esphome_prefix="test_furnace",
            model_override="GMVC80",
        )
        self.coordinator.profile = self.pm.get_profile("GMVC80")

    def test_all_profiles_valid_schema(self):
        """Every JSON file in profiles/ passes structural validation."""
        files = list(PROFILES_DIR.glob("*.json"))
        self.assertGreaterEqual(len(files), 2)
        for p in files:
            data = json.loads(p.read_text(encoding="utf-8"))
            self.assertEqual(validate_profile(data, p.name), [])

    def test_load_profiles_and_gmvc80_accuracy(self):
        """Verify GMVC80 parameter IDs, steps, bounds, and IO-G2018D fault codes."""
        gmvc = self.pm.get_profile("GMVC80")
        params = gmvc["parameters"]
        self.assertEqual(params["compressor_heat_lockout_f"]["id"], 32)
        self.assertEqual(params["compressor_heat_lockout_f"]["min"], 0.0)
        self.assertEqual(params["compressor_heat_lockout_f"]["max"], 60.0)
        self.assertEqual(params["gas_heat_airflow_trim_percent"]["step"], 2.0)
        self.assertEqual(params["cooling_trim_factor_percent"]["step"], 2.0)
        self.assertEqual(params["setpoint_satisfy_rate_minutes"]["factor"], 0.2)
        self.assertEqual(params["setpoint_satisfy_rate_minutes"]["max"], 30.0)
        self.assertTrue(params["target_cooling_rate"]["optional"])
        self.assertTrue(params["target_heating_rate"]["optional"])

        # Verified GMVC80 fault codes from IO-G2018D
        self.assertIn("Ignition Lockout", gmvc["fault_codes"]["E0"])
        self.assertIn("Low-Stage Pressure Switch Closed", gmvc["fault_codes"]["E1"])
        self.assertIn("Weak Flame", gmvc["fault_codes"]["E6"])
        self.assertIn("Horsepower Mismatch", gmvc["fault_codes"]["b2"])
        self.assertIn("Undervoltage", gmvc["fault_codes"]["bF"])
        self.assertIn("Shared Data", gmvc["fault_codes"]["d0"])
        self.assertIn("Auxiliary Limit", self.pm.lookup_fault_description(gmvc, "Ed"))

    def test_model_matching_longest_prefix_first(self):
        """Longest matching model prefix wins over shorter prefixes."""
        self.pm._profiles["SHORT"] = {"profile_id": "SHORT", "model_prefixes": ["GMV"]}
        self.pm._profiles["EXACT"] = {"profile_id": "EXACT", "model_prefixes": ["GMVC8010"]}
        try:
            self.assertEqual(self.pm.match_profile_by_model("GMVC801005CNAD")["profile_id"], "EXACT")
            self.assertEqual(self.pm.match_profile_by_model("GMVC80TEST0000")["profile_id"], "GMVC80")
            self.assertEqual(self.pm.match_profile_by_model("UNKNOWN_MODEL")["profile_id"], "_default")
            self.assertEqual(self.pm.match_profile_by_model("Unknown")["profile_id"], "_default")
            self.assertEqual(self.pm.match_profile_by_model(None)["profile_id"], "_default")
        finally:
            self.pm._profiles.pop("SHORT", None)
            self.pm._profiles.pop("EXACT", None)

    def test_mode_translation(self):
        """Test translation of raw numbers into human-readable modes."""
        self.assertEqual(self.coordinator._translate_mode("1"), "Idle/Off")
        self.assertEqual(self.coordinator._translate_mode("2"), "Constant Fan")
        self.assertEqual(self.coordinator._translate_mode("48"), "1st Stage Gas Heat")
        self.assertEqual(self.coordinator._translate_mode("48.0"), "1st Stage Gas Heat")
        self.assertEqual(self.coordinator._translate_mode("49"), "2nd Stage Gas Heat")
        self.assertEqual(self.coordinator._translate_mode("999"), "999")

    def test_fault_log_tracking_and_restart_recovery(self):
        """Test fault tracking, storage reconstruction on restart, and event firing."""
        self.coordinator._update_fault_log("b3, b3, E5", persist=True)
        self.assertEqual(self.coordinator._fault_list, ["b3", "b3", "E5"])
        self.assertEqual(len(self.coordinator._fault_recent), 3)
        self.assertEqual(self.coordinator._last_new_faults, [])

        # New code E2 pushed to front
        self.coordinator._update_fault_log("E2, b3, b3, E5", persist=True)
        self.assertEqual(self.coordinator._fault_list, ["E2", "b3", "b3", "E5"])
        self.assertEqual(self.coordinator._last_new_faults, ["E2"])
        self.assertEqual(self.coordinator._fault_recent[0]["code"], "E2")
        self.assertEqual(self.coordinator._fault_recent[0]["note"], "new")
        self.mock_hass.bus.async_fire.assert_called()

        # Simulate HA restart loading stored fault_recent without losing _fault_list
        saved_payload = self.coordinator._build_storage_payload()
        restarted = CoolCloudCoordinator(self.mock_hass, esphome_prefix="test_furnace", model_override="GMVC80")
        restarted._store.saved_data = saved_payload
        loop = asyncio.new_event_loop()
        loop.run_until_complete(restarted.async_setup())
        self.assertEqual(restarted._fault_list, ["E2", "b3", "b3", "E5"])

        # Fault arriving while HA was restarting should still be detected
        restarted._update_fault_log("E6, E2, b3, b3", persist=True)
        self.assertEqual(restarted._last_new_faults, ["E6"])
        self.assertEqual(restarted._fault_recent[0]["code"], "E6")
        loop.close()

    def test_drift_calculation_optional_and_fail_closed(self):
        """Optional nulls don't poison drift_ok; missing required/stale fails closed."""
        self.coordinator.baseline = {
            "control_algorithm": "Run Time",
            "constant_fan_airflow_percent": 30.0,
            "gas_heat_blower_off_delay_seconds": 90.0,
            "target_cooling_rate": None,  # legacy null from optional parameter
            "target_heating_rate": None,
        }
        self.coordinator.baseline_model = "GMVC801005CNAD"
        self.coordinator.baseline_profile = "GMVC80"
        self.coordinator.baseline_profile_signature = self.coordinator._profile_signature()
        self.mock_hass.states.get = lambda eid: {
            "sensor.test_furnace_model": _make_state("GMVC801005CNAD"),
            "sensor.test_furnace_link_status": _make_state("Online (read only)"),
            "sensor.test_furnace_status_age": _make_state("1"),
            "sensor.test_furnace_settings_age": _make_state("60"),
        }.get(eid)

        cur_matching = {
            "control_algorithm": "Run Time",
            "constant_fan_airflow_percent": 30.0,
            "gas_heat_blower_off_delay_seconds": 90.0,
            "target_cooling_rate": None,
            "target_heating_rate": None,
        }
        res1 = self.coordinator._calculate_drift(cur_matching, settings_age=60.0)
        self.assertTrue(res1["ok"])
        self.assertFalse(res1["unreadable"])
        self.assertEqual(res1["count"], 0)

        # Drift on blower off delay (90 -> 120)
        cur_drifted = dict(cur_matching, gas_heat_blower_off_delay_seconds=120.0)
        res2 = self.coordinator._calculate_drift(cur_drifted, settings_age=60.0)
        self.assertFalse(res2["ok"])
        self.assertEqual(res2["count"], 1)
        self.assertIn("90.0s → 120.0s", res2["text"])

        # Required parameter missing -> fail closed (unreadable = True, ok = False)
        cur_missing = dict(cur_matching, constant_fan_airflow_percent=None)
        res3 = self.coordinator._calculate_drift(cur_missing, settings_age=60.0)
        self.assertFalse(res3["ok"])
        self.assertTrue(res3["unreadable"])
        self.assertIn("constant_fan_airflow_percent", res3["missing"])

        # Stale settings_age sensor -> fail closed
        self.mock_hass.states.get = MagicMock(
            side_effect=lambda eid: _make_state("4000") if eid.endswith("_settings_age") else None
        )
        res4 = self.coordinator._calculate_drift(cur_matching, settings_age=4000.0)
        self.assertFalse(res4["ok"])
        self.assertTrue(res4["unreadable"])
        self.assertTrue(res4["stale"])

    def test_write_safety_guards_and_dynamic_service_resolution(self):
        """Verify step alignment, fail-closed preflight, and custom ESPHome service resolution."""
        loop = asyncio.new_event_loop()
        self.mock_hass.services.async_services = MagicMock(
            return_value={
                "esphome": {
                    "my_basement_furnace_goodman_write_setting_raw": {},
                    "my_basement_furnace_goodman_fan_run_start": {},
                }
            }
        )
        coord = CoolCloudCoordinator(
            self.mock_hass,
            esphome_prefix="my_basement_furnace_native_goodman",
            model_override="GMVC80",
        )
        coord.profile = self.pm.get_profile("GMVC80")

        # 1. Un-allowlisted write
        ok, msg = loop.run_until_complete(coord.async_write_setting("ac_unit_tonnage", 3.0))
        self.assertFalse(ok)
        self.assertIn("not in the active safe write allowlist", msg)

        # 2. Value out of bounds
        ok, msg = loop.run_until_complete(coord.async_write_setting("constant_fan_airflow_percent", 20.0))
        self.assertFalse(ok)
        self.assertIn("out of bounds", msg)

        # 3. Step misalignment (gas_heat_airflow_trim_percent has step 2.0%)
        ok, msg = loop.run_until_complete(coord.async_write_setting("gas_heat_airflow_trim_percent", 1.0))
        self.assertFalse(ok)
        self.assertIn("step", msg)

        # Helper to mock healthy idle state
        def healthy_states(suffix_map):
            def _get(eid):
                for sfx, val in suffix_map.items():
                    if eid == f"sensor.my_basement_furnace_native_goodman_{sfx}":
                        return _make_state(val)
                if eid == "sensor.my_basement_furnace_native_goodman_model":
                    return _make_state("GMVC801005CNAD")
                return None
            return _get

        # 4. Redundant write refusal
        self.mock_hass.states.get = healthy_states({
            "constant_fan_airflow": "30.0",
            "link_status": "Online (read only)",
            "status_age": "1.0",
            "operating_mode": "Idle/Off",
            "airflow": "0.0",
            "heat_demand": "0.0",
        })
        ok, msg = loop.run_until_complete(coord.async_write_setting("constant_fan_airflow_percent", 30.0))
        self.assertFalse(ok)
        self.assertIn("already matches", msg)

        # 5. Stale status refusal
        self.mock_hass.states.get = healthy_states({
            "constant_fan_airflow": "30.0",
            "link_status": "Online (read only)",
            "status_age": "99.0",
            "operating_mode": "Idle/Off",
            "airflow": "0.0",
            "heat_demand": "0.0",
        })
        ok, msg = loop.run_until_complete(coord.async_write_setting("constant_fan_airflow_percent", 40.0))
        self.assertFalse(ok)
        self.assertIn("stale", msg)

        # 6. Unavailable airflow -> fail closed
        self.mock_hass.states.get = healthy_states({
            "constant_fan_airflow": "30.0",
            "link_status": "Online (read only)",
            "status_age": "1.0",
            "operating_mode": "Idle/Off",
            "heat_demand": "0.0",
        })
        ok, msg = loop.run_until_complete(coord.async_write_setting("constant_fan_airflow_percent", 40.0))
        self.assertFalse(ok)
        self.assertIn("Idle", msg)

        # 7. Missing write-status proof refuses the call
        self.mock_hass.states.get = healthy_states({
            "gas_heat_airflow_trim": "0.0",
            "model": "GMVC801005CNAD",
            "settings_age": "60",
            "link_status": "Online (read only)",
            "status_age": "1.0",
            "operating_mode": "Idle/Off",
            "airflow": "0.0",
            "heat_demand": "0.0",
        })
        ok, msg = loop.run_until_complete(coord.async_write_setting("gas_heat_airflow_trim_percent", -2.0))
        self.assertFalse(ok)
        self.assertIn("verification is required", msg)
        loop.close()

    def test_fan_start_fail_closed_and_step_validation(self):
        """Fan start rejects non-5% steps and unavailable telemetry."""
        loop = asyncio.new_event_loop()
        self.mock_hass.states.get = lambda eid: _make_state("GMVC801005CNAD") if eid.endswith("_model") else None
        ok, msg = loop.run_until_complete(self.coordinator.async_fan_start(33, 10))
        self.assertFalse(ok)
        self.assertIn("5% steps", msg)

        # Unavailable airflow must refuse
        self.mock_hass.states.get = MagicMock(
            side_effect=lambda eid: (
                _make_state("Online (read only)") if eid.endswith("_link_status")
                else _make_state("GMVC801005CNAD") if eid.endswith("_model")
                else _make_state("1.0") if eid.endswith("_status_age")
                else _make_state("Idle/Off") if eid.endswith("_operating_mode")
                else None
            )
        )
        ok, msg = loop.run_until_complete(self.coordinator.async_fan_start(30, 10))
        self.assertFalse(ok)
        self.assertIn("not idle", msg)
        loop.close()

    def test_auto_detect_boot_race_reload_and_celsius_unit(self):
        """Booting before ESPHome connects transitions _default -> GMVC80 and schedules reload."""
        entry = MagicMock()
        entry.entry_id = "entry_123"
        entry.title = "CoolCloud HVAC"
        coord = CoolCloudCoordinator(
            self.mock_hass,
            esphome_prefix="test_furnace",
            model_override="auto",
            entry=entry,
        )
        loop = asyncio.new_event_loop()
        loop.run_until_complete(coord.async_setup())
        self.assertEqual(coord.profile["profile_id"], "_default")

        # Now ESPHome publishes GMVC80 model & Celsius temp
        def late_states(eid):
            if eid == "sensor.test_furnace_model":
                return _make_state("GMVC801005CNAD")
            if eid == "sensor.test_furnace_board_temperature":
                return _make_state("22.4", attrs={"unit_of_measurement": "°C"})
            return None

        self.mock_hass.states.get = late_states
        data = coord._compute_data(allow_side_effects=True)
        self.assertEqual(coord.profile["profile_id"], "GMVC80")
        self.assertEqual(data["board_temperature_unit"], "°C")
        self.assertAlmostEqual(data["board_temperature"], 22.4)
        self.mock_hass.config_entries.async_schedule_reload.assert_called_once_with("entry_123")
        loop.close()

    def test_norm_value(self):
        """Test value normalization helper."""
        self.assertIsNone(_norm_value(None))
        self.assertIsNone(_norm_value("unknown"))
        self.assertIsNone(_norm_value("unavailable"))
        self.assertEqual(_norm_value("42.0"), 42.0)
        self.assertEqual(_norm_value("42.04"), 42.0)
        self.assertEqual(_norm_value("Profile A"), "Profile A")

    def test_exact_service_binding_rejects_other_equipment(self):
        """A service for another furnace must not be used as a fallback."""
        self.mock_hass.services.async_services.return_value = {
            "esphome": {"other_furnace_goodman_fan_run_start": {}}
        }
        self.mock_hass.services.has_service.return_value = False
        with self.assertRaises(HomeAssistantError):
            self.coordinator._resolve_esphome_service("goodman_fan_run_start")
        self.mock_hass.services.has_service.assert_called_with(
            "esphome", "test_furnace_goodman_fan_run_start"
        )

    def test_write_requires_matching_fresh_readback(self):
        """Service return alone is insufficient; fresh matching status and value are required."""
        prefix = "test_furnace"
        now = datetime.now(timezone.utc)
        states = {
            f"sensor.{prefix}_model": _make_state("GMVC801005CNAD"),
            f"sensor.{prefix}_link_status": _make_state("Online (read only)"),
            f"sensor.{prefix}_status_age": _make_state("1"),
            f"sensor.{prefix}_settings_age": _make_state("60"),
            f"sensor.{prefix}_operating_mode": _make_state("Idle/Off"),
            f"sensor.{prefix}_airflow": _make_state("0"),
            f"sensor.{prefix}_heat_demand": _make_state("0"),
            f"sensor.{prefix}_gas_heat_airflow_trim": _make_state("0", last_reported=now - timedelta(seconds=10)),
            f"sensor.{prefix}_setting_write_status": _make_state("Idle", last_reported=now - timedelta(seconds=10)),
        }
        self.mock_hass.states.get = states.get
        self.mock_hass.services.has_service.return_value = True

        async def simulate_write(*args, **kwargs):
            future = datetime.now(timezone.utc) + timedelta(seconds=1)
            states[f"sensor.{prefix}_setting_write_status"] = _make_state(
                "Gas Heat Airflow Trim updated and verified", last_reported=future
            )
            states[f"sensor.{prefix}_gas_heat_airflow_trim"] = _make_state("-2", last_reported=future)

        self.mock_hass.services.async_call.side_effect = simulate_write
        with patch("coolcloud_hvac.coordinator.asyncio.sleep", new_callable=AsyncMock):
            ok, msg = asyncio.run(self.coordinator.async_write_setting("gas_heat_airflow_trim_percent", -2.0))
        self.assertTrue(ok, msg)
        self.mock_hass.services.async_call.assert_called_with(
            "esphome", "test_furnace_goodman_write_setting_raw",
            {"table": 82, "id": 3, "raw_value": 196}, blocking=True,
        )

    def test_baseline_identity_and_freshness_required(self):
        """An old model baseline or missing settings age cannot be trusted."""
        self.coordinator.baseline = {"constant_fan_airflow_percent": 30.0}
        self.coordinator.baseline_model = "GMVC801005CNAD"
        self.coordinator.baseline_profile = "GMVC80"
        self.coordinator.baseline_profile_signature = self.coordinator._profile_signature()
        states = {
            "sensor.test_furnace_model": _make_state("GMVC801005CNAD"),
            "sensor.test_furnace_link_status": _make_state("Online (read only)"),
            "sensor.test_furnace_status_age": _make_state("1"),
        }
        self.mock_hass.states.get = states.get
        result = self.coordinator._calculate_drift({"constant_fan_airflow_percent": 30.0})
        self.assertFalse(result["ok"])
        self.assertTrue(result["stale"])
        states["sensor.test_furnace_settings_age"] = _make_state("60")
        states["sensor.test_furnace_model"] = _make_state("AMVC80TEST0000")
        result = self.coordinator._calculate_drift({"constant_fan_airflow_percent": 30.0})
        self.assertFalse(result["ok"])
        self.assertTrue(result["unreadable"])
        self.assertIn("another model", result["text"])

    def test_nonfinite_telemetry_refuses_fan_start(self):
        """NaN airflow must not pass the idle preflight."""
        states = {
            "sensor.test_furnace_model": _make_state("GMVC801005CNAD"),
            "sensor.test_furnace_link_status": _make_state("Online (read only)"),
            "sensor.test_furnace_status_age": _make_state("1"),
            "sensor.test_furnace_operating_mode": _make_state("Idle/Off"),
            "sensor.test_furnace_airflow": _make_state("nan"),
            "sensor.test_furnace_heat_demand": _make_state("0"),
        }
        self.mock_hass.states.get = states.get
        ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
        self.assertFalse(ok)
        self.assertIn("not idle", msg)

    # ---- regression tests for profile and coordinator fixes --------------------------

    LIVE_SERVICES = {
        "furnace_ble_proxy_goodman_fan_run_start",
        "furnace_ble_proxy_goodman_fan_run_stop",
        "furnace_ble_proxy_goodman_fan_run_initialize",
        "furnace_ble_proxy_goodman_write_setting_raw",
    }

    def _coord_with_services(self, services, prefix="furnace_ble_proxy_native_goodman", override=None):
        self.mock_hass.services.has_service = lambda domain, name: domain == "esphome" and name in services
        return CoolCloudCoordinator(
            self.mock_hass, esphome_prefix=prefix, esphome_service_prefix=override
        )

    def test_service_names_match_live_esphome_registry(self):
        """Names must be <device>_goodman_<action> exactly as ESPHome registers them."""
        for override in (None, "furnace_ble_proxy", "furnace_ble_proxy_goodman"):
            coord = self._coord_with_services(self.LIVE_SERVICES, override=override)
            for action in ("fan_run_start", "fan_run_stop", "fan_run_initialize", "write_setting_raw"):
                self.assertEqual(
                    coord._resolve_esphome_service(f"goodman_{action}"),
                    f"furnace_ble_proxy_goodman_{action}",
                    f"override={override!r}",
                )

    def test_service_resolution_never_borrows_other_devices(self):
        """Another furnace's services are never used, even if they are the only ones present."""
        others = {"other_furnace_goodman_fan_run_start", "furnace_ble_proxy_goodman_goodman_fan_run_start"}
        for override in (None, "furnace_ble_proxy"):
            coord = self._coord_with_services(others, override=override)
            with self.assertRaises(HomeAssistantError) as ctx:
                coord._resolve_esphome_service("goodman_fan_run_start")
            self.assertIn("furnace_ble_proxy_goodman_fan_run_start", str(ctx.exception))
        # Entity prefix that is itself the device name (no native_goodman suffix)
        coord = self._coord_with_services({"basement_goodman_fan_run_stop"}, prefix="basement")
        self.assertEqual(coord._resolve_esphome_service("goodman_fan_run_stop"), "basement_goodman_fan_run_stop")

    def test_fault_change_seen_during_setup_is_persisted_and_announced(self):
        """A fault that arrives across a config-entry reload must not be swallowed."""
        prefix = "f"
        states = {
            f"sensor.{prefix}_model": _make_state("GMVC801005CNAD"),
            f"sensor.{prefix}_fault_history": _make_state("E2, b3, b3, E5"),
        }
        self.mock_hass.states.get = states.get
        self.mock_hass.async_create_task = MagicMock(side_effect=lambda coro: coro.close())
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix=prefix, model_override="GMVC80")
        coord._store.saved_data = {
            "fault_recent": [{"code": c, "note": "x"} for c in ("b3", "b3", "E5")],
            "fault_list": ["b3", "b3", "E5"],
            "last_read": "2026-11-22T00:00:00+00:00",
        }
        asyncio.run(coord.async_setup())
        self.assertEqual(coord._last_new_faults, ["E2"])
        self.mock_hass.bus.async_fire.assert_called_once()
        event_data = self.mock_hass.bus.async_fire.call_args[0][1]
        self.assertEqual(event_data["last_new"], ["E2"])
        self.mock_hass.async_create_task.assert_called()  # storage save scheduled

    def test_unavailable_model_keeps_profile_and_does_not_reload(self):
        """ESP32 reboot/API drop must not downgrade the profile, claim an identity mismatch, or reload."""
        prefix = "f"
        states = {f"sensor.{prefix}_model": _make_state("GMVC801005CNAD")}
        self.mock_hass.states.get = states.get
        entry = MagicMock()
        entry.entry_id = "e1"
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix=prefix, model_override="auto", entry=entry)
        asyncio.run(coord.async_setup())
        coord.baseline = {"constant_fan_airflow_percent": 40.0}
        coord.baseline_model = "GMVC801005CNAD"
        coord.baseline_profile = "GMVC80"
        coord.baseline_profile_signature = coord._profile_signature()

        states[f"sensor.{prefix}_model"] = _make_state("unavailable")
        data = coord._compute_data(True)
        self.assertEqual(data["profile_id"], "GMVC80")
        self.assertEqual(data["model"], "GMVC801005CNAD")
        self.assertFalse(data["model_live"])
        self.assertTrue(data["settings_stale"])
        self.assertNotIn("another model", data["drift_text"])
        self.assertIn("unavailable", data["drift_text"])

        states[f"sensor.{prefix}_model"] = _make_state("GMVC801005CNAD")
        coord._compute_data(True)
        self.mock_hass.config_entries.async_schedule_reload.assert_not_called()

    def test_startup_offline_uses_last_known_model_from_storage(self):
        """After an HA restart with the ESP32 still offline, the stored model selects the profile."""
        for stored in ({"last_model": "GMVC801005CNAD"}, {"settings": {}, "baseline_model": "GMVC801005CNAD"}):
            self.mock_hass.states.get = lambda eid: None
            coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix="f", model_override="auto", entry=MagicMock())
            coord._store.saved_data = dict(stored)
            asyncio.run(coord.async_setup())
            self.assertEqual(coord.profile["profile_id"], "GMVC80", stored)
        # A live model that differs overrides the stored one and is remembered
        self.mock_hass.states.get = {"sensor.f_model": _make_state("AMVC80TEST0000")}.get
        coord._compute_data(True)
        self.assertEqual(coord._last_known_model, "AMVC80TEST0000")
        self.assertEqual(coord._build_storage_payload()["last_model"], "AMVC80TEST0000")

    def test_offline_data_is_not_fail_open(self):
        """Offline ESPHome yields unknown faults and esphome_online False, never 'None'."""
        self.mock_hass.states.get = lambda eid: None
        data = self.coordinator._compute_data(allow_side_effects=False)
        self.assertIsNone(data["active_faults"])
        self.assertFalse(data["esphome_online"])
        self.mock_hass.states.get = lambda eid: (
            _make_state("unavailable") if eid.endswith("_link_status") else None
        )
        self.assertFalse(self.coordinator._compute_data(allow_side_effects=False)["esphome_online"])
        self.mock_hass.states.get = lambda eid: (
            _make_state("Online (read only)") if eid.endswith("_link_status") else None
        )
        self.assertTrue(self.coordinator._compute_data(allow_side_effects=False)["esphome_online"])

    def test_literal_none_text_is_a_value_not_unavailable(self):
        """ESPHome text 'None' (no faults / empty history / enum 'None') must not read as unavailable."""
        prefix = "f"
        states = {
            f"sensor.{prefix}_model": _make_state("GMVC801005CNAD"),
            f"sensor.{prefix}_link_status": _make_state("Online (read only)"),
            f"sensor.{prefix}_active_faults": _make_state("None"),
            f"sensor.{prefix}_fault_history": _make_state("None"),
            f"sensor.{prefix}_ac_outdoor_unit_type": _make_state("None"),
        }
        self.mock_hass.states.get = states.get
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix=prefix, model_override="GMVC80")
        coord.profile = self.pm.get_profile("GMVC80")
        data = coord._compute_data(allow_side_effects=False)
        self.assertEqual(data["active_faults"], "None")
        self.assertEqual(data["current_settings"]["ac_outdoor_unit_type"], "None")
        self.assertEqual(_norm_value("None"), "None")
        # truly missing values are still unavailable
        for bad in ("unknown", "unavailable", ""):
            states[f"sensor.{prefix}_active_faults"] = _make_state(bad)
            self.assertIsNone(coord._compute_data(allow_side_effects=False)["active_faults"], bad)

    def test_fault_history_cleared_on_board_is_detected(self):
        """A board history that becomes 'None' after faults must clear the log and announce it."""
        prefix = "f"
        states = {f"sensor.{prefix}_fault_history": _make_state("E2, b3")}
        self.mock_hass.states.get = states.get
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix=prefix, model_override="GMVC80")
        coord.profile = self.pm.get_profile("GMVC80")
        coord._compute_data(allow_side_effects=True)
        self.assertEqual(coord._fault_list, ["E2", "b3"])
        self.mock_hass.bus.async_fire.reset_mock()
        states[f"sensor.{prefix}_fault_history"] = _make_state("None")
        coord._compute_data(allow_side_effects=True)
        self.assertEqual(coord._fault_list, [])
        self.mock_hass.bus.async_fire.assert_called_once()

    @staticmethod
    def _fake_coord(**data):
        import types as _t
        base = {"esphome_online": True, "active_faults": "None", "saved_at": None}
        base.update(data)
        return _t.SimpleNamespace(
            data=base, last_update_success=True, esphome_prefix="p", fan_duration=10,
            profile=ProfileManager().get_profile("GMVC80"), device_info=None,
            control_model_supported=True,
        )

    def test_unverified_model_cannot_use_controls(self):
        """A matching family profile cannot authorize controls on another model."""
        self.mock_hass.states.get = {
            "sensor.test_furnace_model": _make_state("AMVC80TEST0000"),
        }.get
        ok, msg = asyncio.run(self.coordinator.async_write_setting("constant_fan_airflow_percent", 40.0))
        self.assertFalse(ok)
        self.assertIn("only supported", msg)
        ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
        self.assertFalse(ok)
        self.assertIn("only supported", msg)
        ok, msg = asyncio.run(self.coordinator.async_fan_initialize())
        self.assertFalse(ok)
        self.assertIn("only supported", msg)
        unsupported = self._fake_coord()
        unsupported.control_model_supported = False
        self.assertFalse(fan_platform.CoolCloudBlowerFan(unsupported).available)
        self.assertFalse(button_platform.CoolCloudInitializeFanStorageButton(unsupported).available)
        self.assertFalse(
            number_platform.CoolCloudSettingNumber(
                unsupported,
                "constant_fan_airflow_percent",
                unsupported.profile["parameters"]["constant_fan_airflow_percent"],
            ).available
        )

    def test_entity_availability_when_esphome_offline(self):
        """Live-data entities go unavailable offline; persisted/local ones and Stop stay available."""
        offline = self._fake_coord(esphome_online=False, active_faults=None)
        live_needed = [
            sensor_platform.CoolCloudModeSensor(offline),
            sensor_platform.CoolCloudAirflowSensor(offline),
            sensor_platform.CoolCloudActiveFaultsSensor(offline),
            bs_platform.CoolCloudFaultAlertBinarySensor(offline),
            fan_platform.CoolCloudBlowerFan(offline),
            number_platform.CoolCloudSettingNumber(
                offline, "constant_fan_airflow_percent",
                offline.profile["parameters"]["constant_fan_airflow_percent"],
            ),
        ]
        for ent in live_needed:
            self.assertFalse(ent.available, type(ent).__name__)
        stays = [
            sensor_platform.CoolCloudFaultHistorySensor(offline),
            sensor_platform.CoolCloudDriftSensor(offline),
            sensor_platform.CoolCloudLinkStatusSensor(offline),
            bs_platform.CoolCloudLinkBinarySensor(offline),
            bs_platform.CoolCloudDriftAlertBinarySensor(offline),
            bs_platform.CoolCloudDriftUnverifiedBinarySensor(offline),
            number_platform.CoolCloudFanDurationNumber(offline),
            button_platform.CoolCloudEmergencyStopButton(offline),
            button_platform.CoolCloudAcceptBaselineButton(offline),
        ]
        for ent in stays:
            self.assertTrue(ent.available, type(ent).__name__)

    def test_fault_alert_requires_known_fault_state(self):
        online_unknown = self._fake_coord(active_faults=None)
        self.assertFalse(bs_platform.CoolCloudFaultAlertBinarySensor(online_unknown).available)
        self.assertFalse(sensor_platform.CoolCloudActiveFaultsSensor(online_unknown).available)
        ok = bs_platform.CoolCloudFaultAlertBinarySensor(self._fake_coord(active_faults="None"))
        self.assertTrue(ok.available)
        self.assertFalse(ok.is_on)
        self.assertTrue(bs_platform.CoolCloudFaultAlertBinarySensor(self._fake_coord(active_faults="E5")).is_on)

    def test_drift_unverified_distinct_from_drift_alert(self):
        stale = self._fake_coord(
            saved_at="2026-11-22T00:00:00+00:00", unreadable=True, drift_count=2
        )
        self.assertTrue(bs_platform.CoolCloudDriftUnverifiedBinarySensor(stale).is_on)
        self.assertFalse(bs_platform.CoolCloudDriftAlertBinarySensor(stale).is_on)
        verified = self._fake_coord(
            saved_at="2026-11-22T00:00:00+00:00", unreadable=False, drift_count=2
        )
        self.assertFalse(bs_platform.CoolCloudDriftUnverifiedBinarySensor(verified).is_on)
        self.assertTrue(bs_platform.CoolCloudDriftAlertBinarySensor(verified).is_on)
        no_baseline = self._fake_coord(unreadable=True)
        self.assertFalse(bs_platform.CoolCloudDriftUnverifiedBinarySensor(no_baseline).is_on)

    def test_fan_is_on_only_for_timed_run_not_constant_fan(self):
        constant = self._fake_coord(
            fan_run_status="Idle", operating_mode_raw="2", operating_mode="Constant Fan", airflow_cfm=600.0
        )
        fan = fan_platform.CoolCloudBlowerFan(constant)
        self.assertFalse(fan.is_on)
        self.assertTrue(fan.extra_state_attributes["constant_fan_active"])
        for status in ("Running; local timer active", "Starting; waiting for board ACK",
                       "Stopping; waiting for board ACK", "Recovery pending; reconnecting",
                       "Fan still active; retrying stop after backoff"):
            self.assertTrue(
                fan_platform.CoolCloudBlowerFan(self._fake_coord(fan_run_status=status)).is_on, status
            )
        for status in ("Idle", "Disabled", "Start refused: furnace is not confirmed idle", "No fan run is active"):
            self.assertFalse(
                fan_platform.CoolCloudBlowerFan(self._fake_coord(fan_run_status=status)).is_on, status
            )

    # ---- packaging pass: fan-start verification, stable naming, config flow ------------

    def _fan_start_env(self, status="Idle"):
        prefix = "test_furnace"
        now = datetime.now(timezone.utc)
        self.fan_states = {
            f"sensor.{prefix}_model": _make_state("GMVC801005CNAD"),
            f"sensor.{prefix}_link_status": _make_state("Online (read only)"),
            f"sensor.{prefix}_status_age": _make_state("1"),
            f"sensor.{prefix}_operating_mode": _make_state("Idle/Off"),
            f"sensor.{prefix}_airflow": _make_state("0"),
            f"sensor.{prefix}_heat_demand": _make_state("0"),
        }
        if status is not None:
            self.fan_states[f"sensor.{prefix}_fan_run_status"] = _make_state(
                status, last_reported=now - timedelta(seconds=30)
            )
        self.mock_hass.states.get = self.fan_states.get
        self.mock_hass.services.has_service.return_value = True
        self.mock_hass.services.async_call = AsyncMock()
        return prefix

    def _set_fan_status(self, prefix, text):
        self.fan_states[f"sensor.{prefix}_fan_run_status"] = _make_state(
            text, last_reported=datetime.now(timezone.utc) + timedelta(seconds=2)
        )

    def test_fan_start_confirmed_when_controller_accepts(self):
        prefix = self._fan_start_env()
        steps = iter(["Starting; waiting for board ACK"])

        async def call(*a, **k):
            self._set_fan_status(prefix, "Checking idle state")

        async def fake_sleep(_):
            nxt = next(steps, None)
            if nxt:
                self._set_fan_status(prefix, nxt)

        self.mock_hass.services.async_call.side_effect = call
        with patch("coolcloud_hvac.coordinator.asyncio.sleep", side_effect=fake_sleep):
            ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
        self.assertTrue(ok, msg)
        self.assertIn("accepted", msg)
        self.mock_hass.services.async_call.assert_called_once_with(
            "esphome", "test_furnace_goodman_fan_run_start", {"percent": 30, "minutes": 10}, blocking=True
        )

    def test_fan_start_refusal_is_reported_not_swallowed(self):
        prefix = self._fan_start_env()

        async def call(*a, **k):
            self._set_fan_status(prefix, "Start refused: furnace is not confirmed idle")

        self.mock_hass.services.async_call.side_effect = call
        with patch("coolcloud_hvac.coordinator.asyncio.sleep", new_callable=AsyncMock):
            ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
        self.assertFalse(ok)
        self.assertIn("not accepted", msg)
        self.assertIn("not confirmed idle", msg)

    def test_fan_start_unconfirmed_times_out_loudly(self):
        self._fan_start_env()
        with patch("coolcloud_hvac.coordinator.asyncio.sleep", new_callable=AsyncMock), patch(
            "coolcloud_hvac.coordinator.FAN_START_CONFIRM_TIMEOUT", 0.05
        ):
            ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
        self.assertFalse(ok)
        self.assertIn("did not confirm", msg)
        self.assertIn("Stop", msg)

    def test_fan_start_preflight_on_controller_status(self):
        cases = {
            "Storage uninitialized; start blocked": "Initialize Fan Run Storage",
            "Disabled": "Disabled",
            "Running; local timer active": "already active",
            "Recovery pending; reconnecting": "already active",
            None: "unavailable",
        }
        for status, expected in cases.items():
            self._fan_start_env(status)
            ok, msg = asyncio.run(self.coordinator.async_fan_start(30, 10))
            self.assertFalse(ok, status)
            self.assertIn(expected, msg, status)
            self.mock_hass.services.async_call.assert_not_called()

    def test_device_name_is_fixed_to_entry_title(self):
        """Entity IDs derive from the device name; it must not depend on model-detection timing."""
        entry = MagicMock()
        entry.title = "CoolCloud HVAC (furnace_ble_proxy_native_goodman)"
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix="p", model_override="GMVC80", entry=entry)
        coord.profile = self.pm.get_profile("GMVC80")
        with patch("coolcloud_hvac.coordinator.DeviceInfo", side_effect=lambda **kw: kw):
            coord.data = {"model": "Unknown"}
            before = coord.device_info
            coord.data = {"model": "GMVC801005CNAD"}
            after = coord.device_info
        self.assertEqual(before["name"], after["name"])
        self.assertEqual(after["name"], entry.title)
        self.assertEqual(after["model"], "GMVC801005CNAD")

    def _run_flow(self, user_input, states, services=()):
        self.mock_hass.states.get = states.get
        self.mock_hass.states.async_all = MagicMock(
            return_value=[MagicMock(entity_id=e) for e in states]
        )
        self.mock_hass.services.has_service = lambda d, n: d == "esphome" and n in services
        flow = config_flow_module.CoolCloudConfigFlow()
        flow.hass = self.mock_hass
        return asyncio.run(flow.async_step_user(user_input))

    def _flow_states(self, prefix="my_furnace_native_goodman", skip=()):
        return {
            f"sensor.{prefix}_{sfx}": _make_state("GMVC801005CNAD" if sfx == "model" else "1")
            for sfx in config_flow_module.CORE_ENTITY_SUFFIXES
            if sfx not in skip
        }

    def test_config_flow_creates_entry_when_entities_present(self):
        res = self._run_flow(
            {"esphome_prefix": "sensor.my_furnace_native_goodman", "model_override": "auto"},
            self._flow_states(),
        )
        self.assertEqual(res["type"], "create_entry")
        self.assertEqual(res["data"]["esphome_prefix"], "my_furnace_native_goodman")
        self.assertEqual(res["title"], "CoolCloud HVAC (GMVC801005CNAD)")

    def test_config_flow_reports_missing_and_absent_entities(self):
        res = self._run_flow(
            {"esphome_prefix": "my_furnace_native_goodman", "model_override": "auto"},
            self._flow_states(skip=("link_status", "airflow")),
        )
        self.assertEqual(res["errors"], {"base": "missing_entities"})
        self.assertIn("my_furnace_native_goodman_link_status", res["description_placeholders"]["missing"])
        res = self._run_flow({"esphome_prefix": "nope", "model_override": "auto"}, self._flow_states())
        self.assertEqual(res["errors"], {"base": "esphome_not_found"})

    def test_config_flow_validates_service_prefix_override(self):
        states = self._flow_states()
        user = {
            "esphome_prefix": "my_furnace_native_goodman",
            "esphome_service_prefix": "wrong_name",
            "model_override": "auto",
        }
        res = self._run_flow(user, states, services={"my_furnace_goodman_fan_run_stop"})
        self.assertEqual(res["errors"], {"esphome_service_prefix": "service_prefix_not_found"})
        user["esphome_service_prefix"] = "my_furnace"
        res = self._run_flow(user, states, services={"my_furnace_goodman_fan_run_stop"})
        self.assertEqual(res["type"], "create_entry")
        self.assertEqual(res["data"]["esphome_service_prefix"], "my_furnace")

    def test_amvc96_profile_matching_faults_and_comfortnet_optional_outdoor(self):
        """Synthetic AMVC96 + ASZC16 states support optional outdoor settings."""
        matched = self.pm.match_profile_by_model("AMVC96TEST0000")
        self.assertEqual(matched["profile_id"], "AMVC96")
        self.assertFalse(matched["capabilities"]["fan_run"])
        self.assertTrue(all(not s.get("writeable") for s in matched["parameters"].values()))
        # Indoor + ASZC16 outdoor fault codes
        self.assertIn("Ignition Lockout", self.pm.lookup_fault_description(matched, "E0"))
        self.assertIn("Low-Pressure Switch Lockout", self.pm.lookup_fault_description(matched, "L1"))
        self.assertIn("Short-Cycling", self.pm.lookup_fault_description(matched, "o3"))

        # Simulate ComfortNet (0x55) outdoor wiring where 0x54 24V outdoor sensors are unavailable
        prefix = "amana_furnace_native_goodman"
        states = {
            f"sensor.{prefix}_model": _make_state("AMVC96TEST0000"),
            f"sensor.{prefix}_link_status": _make_state("Online (read only)"),
            f"sensor.{prefix}_status_age": _make_state("1.0"),
            f"sensor.{prefix}_settings_age": _make_state("30.0"),
            f"sensor.{prefix}_control_algorithm": _make_state("Run Time"),
            f"sensor.{prefix}_setpoint_satisfy_rate": _make_state("30"),
            f"sensor.{prefix}_compressor_heat_lockout": _make_state("35"),
            f"sensor.{prefix}_constant_fan_airflow": _make_state("30"),
            f"sensor.{prefix}_gas_heat_airflow_trim": _make_state("0"),
            f"sensor.{prefix}_gas_heat_high_stage_airflow": _make_state("85"),
            f"sensor.{prefix}_gas_heat_low_stage_airflow": _make_state("70"),
            f"sensor.{prefix}_gas_heat_blower_on_delay": _make_state("30"),
            f"sensor.{prefix}_gas_heat_blower_off_delay": _make_state("120"),
            f"sensor.{prefix}_gas_heat_stage_during_defrost": _make_state("2nd Stage"),
        }
        self.mock_hass.states.get = states.get
        coord = CoolCloudCoordinator(self.mock_hass, esphome_prefix=prefix, model_override="auto")
        asyncio.run(coord.async_setup())
        self.assertEqual(coord.profile["profile_id"], "AMVC96")
        ok, msg = asyncio.run(coord.async_accept_baseline("Initial AMVC96 baseline"))
        self.assertTrue(ok, msg)
        self.assertEqual(len(coord.baseline), 10)
        self.assertTrue(coord.data["drift_ok"])

        # If 24V outdoor settings WERE saved in baseline, losing one later fails closed
        states[f"sensor.{prefix}_ac_unit_tonnage"] = _make_state("4.0")
        ok, _ = asyncio.run(coord.async_accept_baseline("24V outdoor baseline"))
        self.assertTrue(ok)
        self.assertEqual(coord.baseline["ac_unit_tonnage"], 4.0)
        del states[f"sensor.{prefix}_ac_unit_tonnage"]
        data = coord._compute_data(allow_side_effects=False)
        self.assertFalse(data["drift_ok"])
        self.assertIn("ac_unit_tonnage", data["missing"])

    def test_disabled_firmware_opt_ins_mark_controls_unavailable(self):
        """Read-only firmware builds (status == 'Disabled') keep fan and write sliders unavailable."""
        ro = self._fake_coord(fan_run_status="Disabled", setting_write_status="Disabled")
        self.assertFalse(fan_platform.CoolCloudBlowerFan(ro).available)
        self.assertFalse(button_platform.CoolCloudInitializeFanStorageButton(ro).available)
        self.assertFalse(
            number_platform.CoolCloudSettingNumber(
                ro,
                "constant_fan_airflow_percent",
                ro.profile["parameters"]["constant_fan_airflow_percent"],
            ).available
        )


if __name__ == "__main__":
    unittest.main()
