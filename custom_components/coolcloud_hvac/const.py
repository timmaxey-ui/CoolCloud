"""Constants for the CoolCloud HVAC integration."""

DOMAIN = "coolcloud_hvac"

CONF_ESPHOME_PREFIX = "esphome_prefix"
CONF_ESPHOME_SERVICE_PREFIX = "esphome_service_prefix"
CONF_MODEL_OVERRIDE = "model_override"

DEFAULT_ESPHOME_PREFIX = "furnace_ble_proxy_native_goodman"
MODEL_AUTO_DETECT = "auto"
CONTROL_VERIFIED_MODEL = "GMVC801005CNAD"

# Event & Storage keys
STORAGE_KEY = f"{DOMAIN}_baseline"
STORAGE_VERSION = 1
ATTR_BASELINE_MODEL = "baseline_model"
ATTR_BASELINE_PROFILE = "baseline_profile"
ATTR_BASELINE_PROFILE_SIGNATURE = "baseline_profile_signature"
ATTR_LAST_MODEL = "last_model"

EVENT_FAULT_CHANGED = f"{DOMAIN}_fault_changed"

ATTR_BASELINE_SETTINGS = "settings"
ATTR_BASELINE_SAVED_AT = "saved_at"
ATTR_BASELINE_REASON = "reason"
ATTR_CURRENT_SETTINGS = "current_settings"
ATTR_DRIFT_COUNT = "drift_count"
ATTR_DRIFT_ITEMS = "drift_items"
ATTR_DRIFT_TEXT = "drift_text"
ATTR_DRIFT_UNREADABLE = "unreadable"
ATTR_DRIFT_MISSING = "missing"
ATTR_FAULT_RECENT = "fault_recent"
ATTR_FAULT_LIST = "fault_list"
ATTR_FAULT_LAST_READ = "last_read"
ATTR_FAULT_CHANGED_AT = "fault_changed_at"
ATTR_LAST_NEW = "last_new"

# Fan run defaults (overridable per profile)
DEFAULT_FAN_MIN_PERCENT = 20
DEFAULT_FAN_MAX_PERCENT = 100
DEFAULT_FAN_STEP_PERCENT = 5
DEFAULT_FAN_MIN_MINUTES = 1
DEFAULT_FAN_MAX_MINUTES = 30
DEFAULT_FAN_DURATION = 10

# ESP32 fan_run_status text prefixes (see firmware goodman_ble.cpp / fan_run.h)
FAN_RUN_ACTIVE_PREFIXES = (
    "Running",
    "Starting",
    "Stopping",
    "Fan mode active",
    "Fan still active",
    "Recovery pending",
)
FAN_START_BLOCKED_PREFIXES = ("Disabled", "Storage uninitialized", "Recovery marker invalid")
FAN_START_ACCEPTED_PREFIXES = ("Starting", "Running", "Fan mode active")
FAN_START_REFUSED_PREFIXES = (
    "Start refused",
    "Start cancelled",
    "Preflight failed",
    "Fan command encoding failed",
    "Board ACK missing",
)
FAN_START_CONFIRM_TIMEOUT = 25.0  # seconds to wait for the controller to accept/refuse START

# Freshness thresholds (seconds)
STATUS_STALE_SECONDS = 45.0
SETTINGS_STALE_SECONDS = 3600.0

# Default profile fallback
DEFAULT_PROFILE = "_default"
