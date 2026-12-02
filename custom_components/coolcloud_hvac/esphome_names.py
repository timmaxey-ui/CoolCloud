"""Map this integration's ESPHome entity prefix to ESPHome service names.

ESPHome registers services as ``<device_name>_<service>`` (dashes become underscores),
e.g. device ``furnace-ble-proxy`` + service ``goodman_fan_run_start`` ->
``esphome.furnace_ble_proxy_goodman_fan_run_start``. Entity IDs add the component's
entity-name prefix on top (``sensor.furnace_ble_proxy_native_goodman_airflow``), so the
entity prefix is ``furnace_ble_proxy_native_goodman``.
"""
from __future__ import annotations

from collections.abc import Callable

ENTITY_NAME_SUFFIX = "_native_goodman"
DEVICE_SUFFIX = "_goodman"


def service_device_candidates(esphome_prefix: str, service_prefix: str | None = None) -> list[str]:
    """Return ESPHome device-name candidates derived only from this entry's own config."""
    candidates: list[str] = []

    def _add(name: str) -> None:
        name = name.strip().strip("_")
        if name and name not in candidates:
            candidates.append(name)

    override = (service_prefix or "").strip()
    if override:
        _add(override)
        if override.endswith(DEVICE_SUFFIX):
            _add(override[: -len(DEVICE_SUFFIX)])
    else:
        if esphome_prefix.endswith(ENTITY_NAME_SUFFIX):
            _add(esphome_prefix[: -len(ENTITY_NAME_SUFFIX)])
        _add(esphome_prefix)
    return candidates


def find_service(
    has_service: Callable[[str, str], bool],
    esphome_prefix: str,
    service_prefix: str | None,
    action: str,
) -> str | None:
    """Return the exact existing ESPHome service for ``action``, or None.

    Only names derived from this entry's own prefix/override are tried; another
    device's services are never substituted.
    """
    for device in service_device_candidates(esphome_prefix, service_prefix):
        service = f"{device}_{action}"
        if has_service("esphome", service):
            return service
    return None
