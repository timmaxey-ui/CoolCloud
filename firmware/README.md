# goodman_ble ESPHome component

External ESPHome component that talks the furnace's BLE protocol directly and publishes ESPHome sensors, and
(opt-in) provides a timed blower run and guarded setting writes as ESPHome API services.

The component parses the live model string from `0x52:0x30`, takes the 3-digit board
confirmation code via `board_code`, and inspects the `0x00:0x16` node directory to handle `0x54` (24V outdoor), `0x55`
(communicating ComfortNet outdoor, e.g. `ASZC16`), or furnace-only systems.

* Compile-checked with ESPHome 2026.11.0 (ESP-IDF, classic ESP32, `example.yaml` config, no warnings from this component;
  see docs/DEVELOPMENT.md). Not a generic Bluetooth proxy.
* A second setting-write request while one is in flight is refused without disturbing the write in progress, and the receive
  buffer is cleared on disconnect.
* One Bluetooth owner at a time: close the CoolCloud app before enabling the receiver.
* The receiver starts disabled on every boot; enable it with the `Native Goodman Enable` switch.
  After boot or a link loss it holds auto-connect off for a 30 s cooldown. An unknown model, a failed subscription or a bad
  handshake disconnects and waits 30 s.
* Reads use acknowledged 20-byte chunks, up to two retries after a 6 s reply deadline, a bounded 4096-byte frame buffer,
  and parse in the main loop. A failed core read publishes unknown values; faults are never replaced with `None` on a failed read.
* `probe_count` (default 0) enables long diagnostic reads; leave it at 0 in production.

## Options

| Option | Default | Effect |
|---|---|---|
| `board_code` | `"000"` | The 3-digit code on the indoor board's display. Compiled in and sent on every BLE connection; a rejected code shows `Check 3-digit board_code (30s)` in `link_status`. |
| `expected_model` | `""` | Optional case-insensitive model/prefix guard (e.g. `GMVC80` or `AMVC96`). Empty accepts any valid CoolCloud `0x52:0x30` indoor model string and publishes it to `model`. |
| `fan_run_control` | `false` | Adds `goodman_fan_run_initialize`, `goodman_fan_run_start(percent, minutes)` and `goodman_fan_run_stop`. Needs `api.custom_services: true`. Start works only on `GMVC801005CNAD`; the timer and recovery marker live on the ESP32. See [SAFETY.md](../docs/SAFETY.md). |
| `setting_write_control` | `false` | Adds `goodman_write_setting_raw(table, id, raw_value)` and four convenience services. Needs `api.custom_services: true`. Limited to `GMVC801005CNAD` and five allow-listed settings; writes need an idle furnace and are verified by readback. See [SAFETY.md](../docs/SAFETY.md). |

## Host tests

No hardware or Bluetooth needed; commands are in [tests/README.md](esphome/tests/README.md).

## Do not commit

Compiled firmware images (they embed credentials), `secrets.yaml`, the 3-digit board code, and the real furnace MAC address.
