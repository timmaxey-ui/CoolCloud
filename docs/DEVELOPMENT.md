# Development

## Layout

```
custom_components/coolcloud_hvac/   the integration (ships to users)
firmware/esphome/                   ESPHome component, example config, C++ host tests
blueprints/automation/coolcloud_hvac/   notification blueprints
tests/                              Python tests (stubbed Home Assistant; no HA install needed)
scripts/validate_profiles.py        profile checks
docs/                               user and contributor docs
```

## Tests

```sh
python3 -I -m unittest discover -s tests
python3 scripts/validate_profiles.py
```

The Python tests stub Home Assistant, so they cannot catch problems in how Home Assistant itself loads the integration.
Treat a passing run as necessary, not sufficient: after changes, load the integration in a real Home Assistant, and when
touching write/fan paths, check the live ESPHome service names (a stubbed test once locked in a wrong service name).

Firmware host test commands are in [firmware/esphome/tests/README.md](../firmware/esphome/tests/README.md).

## Firmware compile-check (no flashing)

Proves the component and example config build; it does not exercise hardware.

```sh
python3 -m venv ~/venvs/esphome && ~/venvs/esphome/bin/pip install esphome==2026.11.0
mkdir check && cp -r firmware/esphome/components firmware/esphome/example.yaml check/ && cd check
# throwaway secrets: nothing is flashed, so none of this protects anything
printf 'wifi_ssid: "dummy"\nwifi_password: "dummy-password"\nfurnace_api_key: "%s"\nfurnace_ota_password: "dummy"\nfurnace_board_code: "000"\n' "$(openssl rand -base64 32)" > secrets.yaml
PLATFORMIO_CORE_DIR=$PWD/.platformio ~/venvs/esphome/bin/esphome compile example.yaml   # never run `upload` here
```

Use a random API key (ESPHome rejects all zeros) and never flash a binary built with dummy secrets.

## Conventions

* Anything that gates a write or fan start fails closed: missing, stale, NaN or unknown data refuses.
* `"None"` is a legitimate ESPHome text value; only `unknown`, `unavailable` and empty mean missing.
* Keep `const.py` status prefixes, `docs/ENTITY_CONTRACT.md` and the firmware strings in step.
* Entity IDs derive from the config-entry title (device name); do not rename devices in code.
* Never commit secrets, firmware binaries, or real device addresses.

## Release checklist

1. Tests and `validate_profiles.py` pass; CI (hassfest + HACS validation) green.
2. Bump `version` in `manifest.json`; update `CHANGELOG.md`.
3. If setting/entity naming changed, say so in the changelog (users must update dashboards or accept a new baseline).
4. Tag the release.
