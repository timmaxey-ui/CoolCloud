# Changelog

## 1.0.0 - 2026-12-02

Initial public release.

* Home Assistant integration for CoolCloud equipment through the bundled ESPHome Bluetooth component. It provides live operating data, fault history, board settings, settings drift alerts, and notification blueprints.
* Equipment profiles for `GMVC80` and read-only beta `AMVC96` families, with a generic read-only fallback for other indoor units. Only `GMVC801005CNAD` has been verified on hardware.
* The ESP32 sends the configured three-digit board code automatically on each Bluetooth connection. The code and other credentials belong in private ESPHome secrets.
* Optional direct fan runs and five furnace setting writes are restricted in both firmware and the integration to the exact verified `GMVC801005CNAD` model. Both control options are disabled by default. Other models remain read-only.
* Installation, safety, equipment profile, and development guides are included. See [README.md](README.md) and [docs/SAFETY.md](docs/SAFETY.md) before enabling controls.
