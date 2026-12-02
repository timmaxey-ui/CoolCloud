# Installation

## 1. Firmware (ESP32)

1. Copy `firmware/esphome/` to a private ESPHome build directory (keep it out of version control).
2. Edit `example.yaml` and create `secrets.yaml`:
   * `ble_client.mac_address`: the Bluetooth address of your furnace's CoolCloud module (a BLE scanner app will show it, e.g. `AMVC96..._1000` or `GMVC80..._1000`).
   * `furnace_board_code`: the 3-digit code on the indoor control board's display (visible through the blower
     compartment sight glass while Bluetooth is pairing). The ESP32 sends it on every connection. If the board rejects it,
     **BLE Link Status** shows `Check 3-digit board_code (30s)`; fix `secrets.yaml` and reflash.
   * Provide `wifi_ssid`, `wifi_password`, `furnace_api_key` and `furnace_ota_password` in `secrets.yaml`.
   * Optional: `expected_model` (e.g. `AMVC96`) restricts the ESP32 to one model or prefix.
   * **Leave every entity `name:` as written**; the integration looks entities up by name
     (see [ENTITY_CONTRACT.md](ENTITY_CONTRACT.md)).
3. Decide on the opt-in features (both default to `false`):
   * `fan_run_control: true` - timed blower runs. Needs `api.custom_services: true`.
   * `setting_write_control: true` - writes five allowlisted furnace settings. Needs `api.custom_services: true`.
     Both controls are restricted to the exact `GMVC801005CNAD` model in the firmware. Other models remain read-only
     even if these options are enabled. Read [SAFETY.md](SAFETY.md) before enabling either control.
4. Compile and flash with ESPHome. The receiver **starts disabled on every boot**: turn on the
   `Native Goodman Enable` switch in Home Assistant once the CoolCloud app is closed. After boot or a link loss it
   waits a 30 second cooldown before connecting.
5. If you enabled `fan_run_control`, press **Initialize Fan Run Storage** once the integration is installed.

## 2. Integration

Manual: copy `custom_components/coolcloud_hvac/` into your Home Assistant `config/custom_components/`
directory and restart Home Assistant.

HACS (untested; available after this GitHub repository is public): in HACS, open the three-dot menu and select
**Custom repositories**. Add `https://github.com/timmaxey-ui/CoolCloud` as type **Integration**, then open
**CoolCloud HVAC** in HACS and select **Download**. Restart Home Assistant after the download. HACS installs the
Home Assistant integration; the ESP32 firmware from step 1 is still required.

Then **Settings -> Devices & services -> Add integration -> CoolCloud HVAC**:

* **ESPHome entity prefix**: the part of the sensor entity IDs before the suffix, for example
  `furnace_ble_proxy_native_goodman` for `sensor.furnace_ble_proxy_native_goodman_airflow`. The dropdown lists what was found.
* **Service device name** (optional): the ESPHome device name with dashes as underscores, e.g. `furnace_ble_proxy`
  (services look like `esphome.furnace_ble_proxy_goodman_fan_run_start`). Normally derived automatically; set it
  only if the flow reports a wrong or missing name.
* **Equipment profile**: leave on *auto-detect*.

The flow refuses to continue if the required entities are missing and tells you which.

## 3. First run

1. Wait for **BLE Link Status** to show `Online (read only)` (or `Connected`).
2. Check the **Board Settings** sensor says all settings are readable.
3. When the settings are what you consider known-good, press **Accept Current Settings as Baseline**. Until you do,
   Settings Drift reads `No Baseline Saved`. After any firmware/profile change that alters how settings are
   interpreted, or a different model, you must accept a new baseline.
