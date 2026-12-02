import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import api, ble_client, esp32_ble_tracker, sensor, text_sensor
from esphome.const import CONF_ID

DEPENDENCIES = ["api", "ble_client"]
AUTO_LOAD = ["sensor", "text_sensor"]
ns = cg.esphome_ns.namespace("goodman_ble")
api_ns = cg.esphome_ns.namespace("api")
CustomAPIDevice = api_ns.class_("CustomAPIDevice")
GoodmanBLE = ns.class_("GoodmanBLE", cg.Component, ble_client.BLEClientNode, CustomAPIDevice)
METRICS = ["notifications", "complete_frames", "incomplete_frames", "long_success", "long_fail",
           "last_long_notifications", "last_response_bytes", "buffer_overflows", "probe_attempts",
           "airflow", "heat_demand", "board_temperature", "status_age", "fault_age", "free_heap", "mtu",
           "read_retries", "recovered_reads", "exhausted_reads",
           "ac_unit_tonnage", "gas_heat_high_stage_airflow", "gas_heat_low_stage_airflow",
           "constant_fan_airflow", "gas_heat_airflow_trim", "gas_heat_blower_on_delay",
           "gas_heat_blower_off_delay", "cooling_blower_on_delay", "cooling_blower_off_delay",
           "cooling_low_stage_multiplier", "cooling_trim_factor", "compressor_heat_lockout",
           "setpoint_satisfy_rate", "settings_age", "target_cooling_rate", "target_heating_rate"]
UNITS = {"airflow": "CFM", "heat_demand": "%", "board_temperature": "°F",
         "status_age": "s", "fault_age": "s", "settings_age": "s", "free_heap": "B", "last_response_bytes": "B",
         "ac_unit_tonnage": "ton", "gas_heat_high_stage_airflow": "%", "gas_heat_low_stage_airflow": "%",
         "constant_fan_airflow": "%", "gas_heat_airflow_trim": "%", "gas_heat_blower_on_delay": "s",
         "gas_heat_blower_off_delay": "s", "cooling_blower_on_delay": "s", "cooling_blower_off_delay": "s",
         "cooling_low_stage_multiplier": "%", "cooling_trim_factor": "%", "compressor_heat_lockout": "°F",
         "setpoint_satisfy_rate": "min", "target_cooling_rate": "°F/hr", "target_heating_rate": "°F/hr"}
TEXTS = ["link_status", "mode", "active_faults", "fault_history", "model",
         "control_algorithm", "ac_outdoor_unit_type", "cooling_airflow_profile", "gas_heat_stage_during_defrost",
         "fan_run_status", "setting_write_status"]
CONFIG_SCHEMA = cv.Schema({
    cv.GenerateID(): cv.declare_id(GoodmanBLE),
    cv.Required("tracker_id"): cv.use_id(esp32_ble_tracker.ESP32BLETracker),
    cv.Optional("probe_count", default=0): cv.int_range(min=0, max=1000),
    cv.Optional("board_code", default="000"): cv.All(cv.string_strict, cv.Length(min=3, max=8)),
    cv.Optional("expected_model", default=""): cv.string_strict,
    cv.Optional("fan_run_control", default=False): cv.boolean,
    cv.Optional("setting_write_control", default=False): cv.boolean,
    **{cv.Optional(k): sensor.sensor_schema(accuracy_decimals=2 if k == "board_temperature" else 1 if k == "heat_demand" else 0,
                                                 **({"unit_of_measurement": UNITS[k]} if k in UNITS else {})) for k in METRICS},
    **{cv.Optional(k): text_sensor.text_sensor_schema() for k in TEXTS},
}).extend(cv.COMPONENT_SCHEMA).extend(ble_client.BLE_CLIENT_SCHEMA)

async def to_code(config):
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_component(var, config)
    await ble_client.register_ble_node(var, config)
    tracker = await cg.get_variable(config["tracker_id"])
    cg.add(var.set_tracker(tracker))
    cg.add(var.set_probe_count(config["probe_count"]))
    cg.add(var.set_board_code(config["board_code"]))
    cg.add(var.set_expected_model(config["expected_model"]))
    cg.add(var.set_fan_run_control(config["fan_run_control"]))
    cg.add(var.set_setting_write_control(config["setting_write_control"]))
    for index, key in enumerate(METRICS):
        if key in config:
            value = await sensor.new_sensor(config[key])
            cg.add(var.set_sensor(index, value))
    for index, key in enumerate(TEXTS):
        if key in config:
            value = await text_sensor.new_text_sensor(config[key])
            cg.add(var.set_text_sensor(index, value))
