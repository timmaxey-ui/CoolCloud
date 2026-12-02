# CoolCloud HVAC for Home Assistant

Local Home Assistant integration for Goodman / Daikin / Amana equipment that speaks the
**CoolCloud** Bluetooth protocol. An ESP32 running the bundled `goodman_ble` ESPHome component
holds the Bluetooth link to the furnace; this integration turns the ESP32's data into proper
Home Assistant entities and guards for optional controls.

```
 furnace / air handler  <--BLE-->  ESP32 (goodman_ble firmware)  <--ESPHome API-->  Home Assistant
                                    read, timed fan run,                            coolcloud_hvac integration
                                    optional setting writes                         (this repo, custom_components/)
```

> **Status: experimental. Verified on exactly one unit: a Goodman GMVC801005CNAD.**
> Other models in the same family may work for reading; nothing else has been tested. See
> [Supported equipment](#supported-equipment). This talks to HVAC control boards over an unofficial
> protocol. **You use it at your own risk**; read [docs/SAFETY.md](docs/SAFETY.md) first.

## Disclaimer

* **Unofficial and unaffiliated.** This is an independent community project. It is not affiliated with, endorsed by, or
  supported by Goodman, Daikin, Amana, CoolCloud or any of their parent companies. Those names and any related marks are
  the property of their owners and are used here only to describe which equipment the project works with.
* **Interoperability work.** The Bluetooth protocol handling was developed from observation of the equipment's own behaviour
  for the purpose of interoperating with hardware the author owns. No vendor software or firmware is included.
* **Use at your own risk.** This software reads from, and can write settings to and run the blower of, real HVAC equipment
  through an unofficial interface. It is provided "as is", without warranty of any kind. You are responsible for any damage,
  loss, injury or comfort/safety consequences. Using it may affect your equipment's warranty; check yours first.
* **It does not replace the equipment's own safety controls**, which this project neither touches nor monitors, and it must
  not be relied on for freeze protection, life safety or any other critical function.
* Nothing here is professional, legal or installer advice. Have a qualified HVAC technician work on equipment problems.

## What you get

| Platform | Entities |
|---|---|
| Sensors | Operating mode, blower airflow (CFM), heat demand, board temperature, active faults, fault history (with first-seen times), settings drift, BLE link status, plus diagnostics (fan run status, setting write status, board settings) |
| Binary sensors | Settings drift alert, settings drift **unverified**, active fault alert, BLE link connected |
| Fan | Blower fan: timed direct ECM fan run (20-100 % in 5 % steps, 1-30 min) |
| Numbers | Allow-listed furnace settings (when the firmware has writes enabled) and the fan run duration |
| Buttons | Accept current settings as baseline, stop blower fan, initialize fan-run storage |
| Service | `coolcloud_hvac.start_fan_run` (entity service: percentage + duration) |
| Event | `coolcloud_hvac_fault_changed` when the board's fault history changes |

Writes and fan runs are refused unless the BLE link is fresh and the furnace is idle, and a write counts as successful only after readback matches. See [docs/SAFETY.md](docs/SAFETY.md).

## Requirements

* A supported furnace / air handler with the CoolCloud Bluetooth module, and the ability to put an
  ESP32 within Bluetooth range of it.
* A classic ESP32 board (`esp32dev`, ESP-IDF framework). Firmware compile-checked and running with ESPHome 2026.11.0.
* Home Assistant with the ESPHome integration. `hacs.json` declares 2025.1 as the minimum; **only 2026.11 has been tested**.
* **One Bluetooth owner at a time:** close the CoolCloud phone app and stop anything else connected to the furnace.

## Install

Step by step in [docs/INSTALL.md](docs/INSTALL.md): build and flash the firmware from `firmware/esphome/`,
then install `custom_components/coolcloud_hvac` (manually or as a HACS custom repository) and add the
integration from **Settings -> Devices & services**. The manual copy path has been exercised; HACS installation
from a custom repository has not yet been verified.

## Supported equipment

| Profile | Models | State |
|---|---|---|
| `GMVC80` | Goodman / Amana 80% two-stage variable-speed ComfortBridge furnace (`GMVC80`, `AMVC80`) | `GMVC801005CNAD` verified live (read, timed fan run, allow-listed writes). Other models in this family are read-only until verified. |
| `AMVC96` | Amana / Goodman / Daikin 96% two-stage variable-speed ComfortBridge furnace (`AMVC96`, `GMVC96`, `DM96VC`, `DC96VC`) with 24V or ComfortNet AC/heat pump (e.g. `ASZC16` / `GSZC16`) | **Beta (read-only)**: telemetry, 10–17 board settings, baseline drift, and 96% furnace + heat pump fault dictionary; writes and fan run disabled until verified on hardware. |
| `_default` | Any other CoolCloud indoor unit | Read-only generic fallback: live telemetry and fault codes, no settings, no fan run |

Different equipment needs a profile, and sometimes firmware work: the profile describes settings, modes
and fault codes, but the ESP32 firmware is what knows how to read each register. See
[docs/ADDING_EQUIPMENT.md](docs/ADDING_EQUIPMENT.md).

## Notifications

The integration fires events and exposes alert entities but does not create notifications itself.
Import the blueprints in `blueprints/automation/coolcloud_hvac/` (fault history changed, settings drift)
for ready-made persistent notifications.

## Development

```sh
python3 -I -m unittest discover -s tests        # integration logic + profile/firmware contract
python3 scripts/validate_profiles.py            # equipment profile checks
```

Firmware host tests: see [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

## License

MIT; see [LICENSE](LICENSE). The disclaimer above applies in addition.
