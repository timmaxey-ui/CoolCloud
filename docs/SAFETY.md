# Safety model

See also the [disclaimer in the README](../README.md#disclaimer): this project is unofficial, unaffiliated with any
manufacturer, and used at your own risk.

This project writes to, and starts the blower of, real HVAC equipment through an unofficial Bluetooth protocol.
It is **read-only by default**. Everything below describes what the software does; none of it is a guarantee,
and none of it replaces the furnace's own safety controls (which this project does not touch).

## Layers

1. **Firmware opt-ins.** `fan_run_control` and `setting_write_control` default to `false`; with both off the ESP32 only reads.
   Both need `api.custom_services: true`. The receiver also starts *disabled* on every boot.
2. **ESP32 preconditions.** The firmware re-checks fresh furnace status (idle, plausible airflow) before any fan START or
   write, persists a recovery marker before a START, checks the board's ACK, verifies the resulting mode and airflow, and
   refuses writes whose value already matches the board (EEPROM wear).
3. **Home Assistant preflight** (`coordinator.py`). Before any write or fan start: BLE telemetry fresh (< 45 s), model
   matches the selected profile, furnace Idle/Off with 0 CFM and 0 % demand (NaN/missing values refuse), settings fresh,
   value inside profile bounds and aligned to the step, not a redundant write, no other write in flight. Fan start also
   requires the controller status to be idle (not disabled/uninitialized/active).
4. **Confirmation.** A write is successful only when the ESP32 reports `<name> updated ... and verified` *and* a fresh
   readback of that setting matches. A fan start is successful only when the controller status shows it accepted
   (`Starting`/`Running`); refusal, or no answer within 25 s, is reported as an error.
5. **Fail-closed reporting.** When the ESP32 is offline, live entities are `unavailable`; drift reports
   `Settings Stale`/`Settings Unreadable`, never `OK`; a baseline from a different model or profile is never trusted.

## Known limits (read these)

* **Firmware control scope is deliberately narrow.** Fan starts and setting writes require the exact
  `GMVC801005CNAD` model. The raw ESPHome write service accepts only the same five Table 52 settings exposed by the
  Home Assistant profile. Other models remain read-only even if a user enables the control options in ESPHome YAML.
  If you do not need writes, leave `setting_write_control: false`.
* **Fan-run timer lives on the ESP32.** A running fan is stopped by the ESP32's local timer or the Stop button/service.
  If the ESP32 loses power or Bluetooth for good mid-run, nothing stops the fan. No furnace-side self-timeout has been verified.
* **Settings are stored in the furnace board's EEPROM.** Do not drive writes from automations that can loop.
  There is no integration-side rate limit yet.
* **Drift detection covers the settings the board currently exposes.** Optional conditional parameters (such as
  `target_cooling_rate` / `target_heating_rate` when `Control Algorithm` is `Run Time`, or 24V outdoor registers when a
  communicating outdoor unit is used) read `unavailable` while hidden on the board and are automatically included in
  drift monitoring whenever present in the saved baseline.
* **One equipment model has been verified.** Profiles for anything else are unverified until someone tests them on the real unit.
* **Not tested on hardware:** Stop during a real timed run via the integration, `start_fan_run`, and setting writes through
  the integration (the firmware paths were exercised separately, before this integration existed).

## Reporting problems

Open an issue with the integration version, the profile, the `fan_run_status` / `setting_write_status` text, and the
Home Assistant log lines for `custom_components.coolcloud_hvac`.
