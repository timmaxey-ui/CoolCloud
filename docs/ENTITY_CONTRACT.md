# ESPHome entity and service contract

The integration reads the ESP32 through Home Assistant's ESPHome entities. Entity IDs are built by ESPHome from the
device name plus the configured `name:`, so the names in `firmware/esphome/example.yaml` are part of the interface.
`tests/test_profile_firmware_contract.py` checks that the example config produces exactly these IDs.

With device name `my-furnace` the **entity prefix** is `my_furnace_native_goodman`.

## Required sensors (`sensor.<prefix>_<suffix>`)

| Suffix | ESPHome `name:` | Meaning |
|---|---|---|
| `operating_mode` | Native Goodman Operating Mode | Mode text/number (profile `modes` translates it) |
| `airflow` | Native Goodman Airflow | CFM |
| `heat_demand` | Native Goodman Heat Demand | % |
| `board_temperature` | Native Goodman Board Temperature | board temp (unit preserved) |
| `active_faults` | Native Goodman Active Faults | `None` or comma-separated codes |
| `fault_history` | Native Goodman Fault History | newest-first list of stored codes, or `None` |
| `link_status` | Native Goodman Link Status | `Connected` / `Online` / `Online (read only)` are treated as healthy |
| `status_age`, `settings_age`, `fault_age` | Native Goodman ... Age | seconds since last good read |
| `model` | Native Goodman Model | equipment model string, used to pick the profile |

Plus one sensor per profile parameter (`esphome_sensor`, e.g. `constant_fan_airflow`), and, with the firmware
opt-ins enabled, `fan_run_status` and `setting_write_status`.

The literal text `None` is a valid value (no faults, empty history, an enum option). `unknown`, `unavailable`
and empty are treated as missing.

## Services (`esphome.<device>_<service>`)

`<device>` is the ESPHome device name with dashes replaced by underscores.

| Service | Needs | Used by the integration |
|---|---|---|
| `goodman_fan_run_start(percent, minutes)` | `fan_run_control` | yes |
| `goodman_fan_run_stop` | `fan_run_control` | yes |
| `goodman_fan_run_initialize` | `fan_run_control` | yes |
| `goodman_write_setting_raw(table, id, raw_value)` | `setting_write_control` | yes (five allowlisted settings on exact model `GMVC801005CNAD`) |
| `goodman_write_constant_fan_airflow`, `..._gas_heat_blower_off_delay`, `..._low_stage_airflow`, `..._high_stage_airflow` | `setting_write_control` | no (convenience wrappers) |

## Status strings the integration depends on

* `fan_run_status`: prefixes `Running`, `Starting`, `Stopping`, `Fan mode active`, `Fan still active`, `Recovery pending`
  mean a run is active; `Start refused`, `Preflight failed`, `Fan command encoding failed`, `Board ACK missing` mean START
  was not accepted; `Disabled`, `Storage uninitialized`, `Recovery marker invalid` block a start.
* `setting_write_status`: a successful write ends with `<Setting name> updated ... and verified`, where the name is the
  profile's `native_name` (or `name`). The contract test checks these names against the firmware.

If you change these strings in firmware, change `const.py` and the tests together.
