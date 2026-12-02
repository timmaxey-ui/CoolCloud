#include "goodman_ble.h"
#include "esphome/core/log.h"
#include "esphome/components/api/custom_api_device.h"
#include <esp_system.h>
#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdio>

namespace esphome { namespace goodman_ble {
static const char *const TAG = "goodman_ble";
static const char *const UUIDS[] = {"1feb24b9-bb52-4cb5-8aaa-f9ae2d8d2796", "b42116fa-e34e-45c5-85d6-9392ddea1ce2",
                                   "6bfbb09a-bff0-4453-8042-1e751ad0b649", "7975f9a2-6bea-46e5-b227-929add8cec71"};
static constexpr uint32_t FAN_MARKER_KEY = 0x47464E52;

void GoodmanBLE::setup() {
  this->node_state = esp32_ble_tracker::ClientState::IDLE;
  // The BLEClient setup may re-enable itself later; keep advertisement auto-connect gated until the deadline.
  this->parent()->set_auto_connect(false);
  this->parent()->set_enabled(false);
  cooldown_released_ = false;
  reconnect_at_ = millis() + 30000;
  FanRunMarker marker{};
  const bool loaded = global_preferences != nullptr &&
      (fan_marker_pref_ = global_preferences->make_preference<FanRunMarker>(FAN_MARKER_KEY),
       fan_marker_pref_.load(&marker));
  if (loaded && valid_fan_marker(marker)) {
    fan_storage_ready_ = true;
    fan_marker_armed_ = marker.armed != 0;
    fan_percent_ = marker.percent;
    fan_minutes_ = marker.minutes;
    fan_phase_ = fan_marker_armed_ ? FanRunPhase::RECOVERY :
                 fan_run_control_enabled_ ? FanRunPhase::IDLE : FanRunPhase::DISABLED;
    text_(9, fan_marker_armed_ ? "Recovery pending" : fan_run_control_enabled_ ? "Idle" : "Disabled");
  } else if (loaded) {
    // A readable but invalid record is evidence that recovery state may exist.
    // Keep the receiver alive and let a verified mode-2 status drive STOP.
    fan_storage_ready_ = false;
    fan_marker_armed_ = true;
    fan_phase_ = FanRunPhase::RECOVERY;
    text_(9, "Recovery marker invalid; checking furnace state");
  } else {
    // Missing NVS state is never treated as proof that no run is active.
    fan_storage_ready_ = false;
    fan_marker_armed_ = false;
    fan_phase_ = fan_run_control_enabled_ ? FanRunPhase::UNINITIALIZED : FanRunPhase::DISABLED;
    text_(9, fan_run_control_enabled_ ? "Storage uninitialized; start blocked" : "Disabled");
  }
  // An armed run requires the receiver to stay on for deadline and recovery work,
  // including after a config change that removes the opt-in services.
  if (fan_marker_armed_) enabled_ = true;
  if (fan_run_control_enabled_) {
#if defined(USE_API_CUSTOM_SERVICES) && defined(USE_API_USER_DEFINED_ACTIONS)
    this->register_service(&GoodmanBLE::request_fan_start_, "goodman_fan_run_start", {"percent", "minutes"});
    this->register_service(&GoodmanBLE::request_fan_stop_, "goodman_fan_run_stop");
    this->register_service(&GoodmanBLE::request_fan_initialize_, "goodman_fan_run_initialize");
#else
    ESP_LOGW(TAG, "Fan run control configured but API custom_services is not enabled; services unavailable");
#endif
  }
  if (setting_write_control_enabled_) {
#if defined(USE_API_CUSTOM_SERVICES) && defined(USE_API_USER_DEFINED_ACTIONS)
    this->register_service(&GoodmanBLE::request_write_setting_raw_, "goodman_write_setting_raw", {"table", "id", "raw_value"});
    this->register_service(&GoodmanBLE::request_write_constant_fan_airflow_, "goodman_write_constant_fan_airflow", {"percent"});
    this->register_service(&GoodmanBLE::request_write_gas_heat_blower_off_delay_, "goodman_write_gas_heat_blower_off_delay", {"seconds"});
    this->register_service(&GoodmanBLE::request_write_gas_heat_low_stage_airflow_, "goodman_write_gas_heat_low_stage_airflow", {"percent"});
    this->register_service(&GoodmanBLE::request_write_gas_heat_high_stage_airflow_, "goodman_write_gas_heat_high_stage_airflow", {"percent"});
#else
    ESP_LOGW(TAG, "Setting write control configured but API custom_services is not enabled; services unavailable");
#endif
    setting_write_phase_ = SettingWritePhase::IDLE;
    text_(10, "Idle");
  } else {
    setting_write_phase_ = SettingWritePhase::DISABLED;
    text_(10, "Disabled");
  }
  text_(0, "Disabled"); text_(1, "Unknown"); text_(2, "Unknown"); text_(3, "Unknown");
  publish_metrics_();
}

bool GoodmanBLE::is_setting_redundant_(uint8_t table, uint8_t id, uint8_t raw_val) {
  uint8_t idx = (table == 0x51 ? 0 : (table == 0x52 ? 1 : (table == 0x54 ? 2 : 255)));
  if (idx > 2) return false;
  uint32_t last = (idx == 0 ? last_settings_system_ : (idx == 1 ? last_settings_furnace_ : last_settings_outdoor_));
  if (last == 0 || millis() - last > 3600000) return false;
  auto it = settings_raw_[idx].find(id);
  if (it != settings_raw_[idx].end()) {
    return it->second == raw_val;
  }
  return false;
}

void GoodmanBLE::clear_settings_group_(Kind kind) {
  if (kind == SETTINGS_FURNACE) {
    last_settings_furnace_ = 0;
    settings_raw_[1].clear();
    for (uint8_t i = 20; i <= 25; i++) metric_(i, NAN);
    text_(8, "Unknown");
  } else if (kind == SETTINGS_OUTDOOR) {
    last_settings_outdoor_ = 0;
    settings_raw_[2].clear();
    metric_(19, NAN);
    for (uint8_t i = 26; i <= 29; i++) metric_(i, NAN);
    text_(6, "Unknown"); text_(7, "Unknown");
  } else if (kind == SETTINGS_SYSTEM) {
    last_settings_system_ = 0;
    settings_raw_[0].clear();
    metric_(30, NAN); metric_(31, NAN); metric_(33, NAN); metric_(34, NAN);
    text_(5, "Unknown");
  }
  metric_(32, NAN);
}

void GoodmanBLE::clear_settings_() {
  last_settings_cycle_ = 0;
  last_settings_furnace_ = last_settings_outdoor_ = last_settings_system_ = 0;
  settings_cycle_valid_ = false;
  for (uint8_t i = 19; i <= 34; i++) metric_(i, NAN);
  for (uint8_t i = 5; i <= 8; i++) text_(i, "Unknown");
}

void GoodmanBLE::set_fan_phase_(FanRunPhase phase, const std::string &status) {
  fan_phase_ = phase;
  text_(9, status);
}

FanStatus GoodmanBLE::current_fan_status_() const {
  FanStatus s;
  s.valid = last_status_ != 0 && millis() - last_status_ <= 45000;
  s.model_verified = controls_allowed_for_model_();
  s.age_ms = last_status_ ? millis() - last_status_ : UINT32_MAX;
  s.mode = status_mode_code_;
  s.inputs = status_inputs_;
  s.demand_percent_x2 = status_demand_raw_;
  s.airflow_cfm = status_airflow_cfm_;
  return s;
}

bool GoodmanBLE::controls_allowed_for_model_() const {
  // Register maps and direct fan control have only been verified on this exact model.
  return verified_ && detected_model_ == "GMVC801005CNAD";
}

bool GoodmanBLE::save_fan_marker_(bool armed, uint8_t percent, uint8_t minutes) {
  FanRunMarker marker = make_fan_marker(armed, percent, minutes);
  if (!fan_marker_pref_.save(&marker)) return false;
  return global_preferences != nullptr && global_preferences->sync();
}

void GoodmanBLE::request_fan_start_(int32_t percent, int32_t minutes) {
  if (!fan_run_control_enabled_ || !enabled_ || !subscribed_ || !controls_allowed_for_model_() ||
      !fan_storage_ready_ || fan_marker_armed_ ||
      (fan_phase_ != FanRunPhase::IDLE && fan_phase_ != FanRunPhase::RUNDOWN)) {
    status_reply_(9, "Start refused: controller busy or storage unavailable"); return;
  }
  if (!valid_fan_request(percent, minutes)) {
    status_reply_(9, "Start refused: invalid speed or duration"); return;
  }
  fan_percent_ = static_cast<uint8_t>(percent);
  fan_minutes_ = static_cast<uint8_t>(minutes);
  fan_stop_requested_ = false;
  fan_stop_attempts_ = 0;
  fan_action_started_ = millis();
  set_fan_phase_(FanRunPhase::PREFLIGHT, "Checking idle state");
  next_kind_ = STATUS; next_at_ = millis();
}

void GoodmanBLE::request_fan_stop_() {
  if (!fan_run_control_enabled_) { status_reply_(9, "Stop unavailable: fan control disabled"); return; }
  if (fan_phase_ == FanRunPhase::PREFLIGHT) {
    fan_stop_requested_ = false; set_fan_phase_(FanRunPhase::IDLE, "Start cancelled before command"); return;
  }
  // A board can remain Idle for several seconds after accepting START. Do not
  // treat a Stop during that ramp as proof that START had no effect.
  if (fan_phase_ == FanRunPhase::WAIT_START_ACK || fan_phase_ == FanRunPhase::VERIFY_START) {
    fan_stop_requested_ = true;
    status_reply_(9, "Stop requested; waiting for board fan mode");
    if (fan_phase_ == FanRunPhase::VERIFY_START) { next_kind_ = STATUS; next_at_ = millis(); }
    return;
  }
  if (fan_phase_ == FanRunPhase::STOP_QUEUED || fan_phase_ == FanRunPhase::WAIT_STOP_ACK ||
      fan_phase_ == FanRunPhase::VERIFY_STOP ||
      fan_phase_ == FanRunPhase::RECOVERY) {
    status_reply_(9, "Stop/recovery already pending"); return;
  }
  if (!fan_marker_armed_ && fan_phase_ != FanRunPhase::RUNNING && fan_phase_ != FanRunPhase::RECOVERY &&
      fan_phase_ != FanRunPhase::VERIFY_START) {
    status_reply_(9, "No fan run is active"); return;
  }
  fan_stop_requested_ = true;
  fan_stop_attempts_ = 0;
  set_fan_phase_(FanRunPhase::STOP_QUEUED, "Checking current mode before stop");
  next_kind_ = STATUS; next_at_ = millis();
}

void GoodmanBLE::request_fan_initialize_() {
  if (!fan_run_control_enabled_ || !enabled_ || !subscribed_ || !controls_allowed_for_model_() ||
      fan_storage_ready_ || fan_phase_ != FanRunPhase::UNINITIALIZED) {
    text_(9, "Initialize refused: storage is already initialized or control is disabled"); return;
  }
  set_fan_phase_(FanRunPhase::INITIALIZE_PREFLIGHT, "Checking board before storage initialization");
  next_kind_ = STATUS; next_at_ = millis();
}

void GoodmanBLE::send_fan_command_(FanCommand command) {
  char frame[64];
  int len = 0;
  if (command == FanCommand::START) {
    len = snprintf(frame, sizeof(frame), "03,01,52,01,01,00,01,00,01,02,00,FA,03,00,%02X#", fan_percent_ * 2);
    set_fan_phase_(FanRunPhase::WAIT_START_ACK, "Starting; waiting for board ACK");
  } else if (command == FanCommand::STOP) {
    len = snprintf(frame, sizeof(frame), "03,01,52,01,01,00,01,00,01,03,00,00#");
    set_fan_phase_(FanRunPhase::WAIT_STOP_ACK, "Stopping; waiting for board ACK");
  }
  if (len <= 0 || static_cast<size_t>(len) >= sizeof(frame)) {
    set_fan_phase_(fan_marker_armed_ ? FanRunPhase::RECOVERY : FanRunPhase::ERROR, "Fan command encoding failed");
    return;
  }
  fan_command_ = command;
  fan_command_waiting_ = true;
  fan_action_started_ = millis();
  tx_characteristic_ = 3; tx_.assign(frame, frame + len); tx_offset_ = 0;
  rx_.clear(); busy_ = true; writing_ = true; started_at_ = millis();
  write_chunk_();
}

void GoodmanBLE::finish_fan_command_() {
  std::vector<uint8_t> response;
  bool ack = tokens(rx_.text(), response) && response.size() == 7;
  if (ack) {
    std::array<uint8_t, 7> bytes{};
    std::copy(response.begin(), response.end(), bytes.begin());
    ack = fan_command_ack(bytes);
  }
  fan_command_waiting_ = false; busy_ = false; writing_ = false; rx_.clear();
  if (!ack) {
    set_fan_phase_(fan_marker_armed_ ? FanRunPhase::RECOVERY : FanRunPhase::ERROR, "Board ACK missing or invalid; checking recovery");
    if (fan_marker_armed_) fail_link_("fan protocol ACK invalid");
    return;
  }
  const bool start = fan_command_ == FanCommand::START;
  // Count the requested duration from the accepted command, including ramp-up.
  if (start) fan_deadline_ = fan_action_started_ + uint32_t(fan_minutes_) * 60000U;
  set_fan_phase_(start ? FanRunPhase::VERIFY_START : FanRunPhase::VERIFY_STOP,
                 start && fan_stop_requested_ ? "Stop requested; waiting for board fan mode" :
                 start ? "Verifying fan mode and airflow" : "Verifying stop status");
  next_kind_ = STATUS; next_at_ = millis() + 250;
}

void GoodmanBLE::process_fan_status_(bool valid) {
  FanStatus status = current_fan_status_();
  if (!valid || !status.valid || !status.model_verified) {
    if (fan_marker_armed_ && fan_phase_ == FanRunPhase::VERIFY_START)
      text_(9, "Start verification pending; waiting for fresh status");
    else if (fan_marker_armed_) set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; waiting for fresh status");
    else if (fan_phase_ == FanRunPhase::PREFLIGHT || fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT)
      set_fan_phase_(fan_phase_, "Preflight failed: status unavailable");
    next_kind_ = STATUS; next_at_ = millis() + 2000;
    return;
  }

  if (fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT) {
    if (!fan_start_preconditions(status)) {
      set_fan_phase_(FanRunPhase::UNINITIALIZED, "Initialize refused: board not safely idle");
      return;
    }
    if (!save_fan_marker_(false, 0, 0)) {
      set_fan_phase_(FanRunPhase::UNINITIALIZED, "Initialize failed: NVS sync error"); return;
    }
    fan_storage_ready_ = true; fan_marker_armed_ = false;
    set_fan_phase_(FanRunPhase::IDLE, "Storage initialized; fan control idle");
    return;
  }

  if (fan_phase_ == FanRunPhase::PREFLIGHT) {
    if (!fan_start_preconditions(status) || !fan_storage_ready_ || fan_marker_armed_) {
      set_fan_phase_(FanRunPhase::IDLE, "Start refused: furnace is not confirmed idle"); return;
    }
    if (!save_fan_marker_(true, fan_percent_, fan_minutes_)) {
      set_fan_phase_(FanRunPhase::IDLE, "Start refused: recovery marker could not be synced"); return;
    }
    fan_marker_armed_ = true;
    send_fan_command_(FanCommand::START);
    return;
  }

  if (fan_phase_ == FanRunPhase::VERIFY_START) {
    if (status.mode == 2) {
      const bool airflow_confirmed = fan_run_confirmed(status);
      const bool airflow_invalid = status.airflow_cfm > MAX_PLAUSIBLE_AIRFLOW_CFM;
      const bool ramp_timed_out = uint32_t(millis()-fan_action_started_) >= 45000U;
      if (fan_stop_requested_ || int32_t(millis()-fan_deadline_) >= 0 ||
          airflow_invalid || (!airflow_confirmed && ramp_timed_out)) {
        fan_stop_attempts_ = 0;
        set_fan_phase_(FanRunPhase::STOP_QUEUED, "Fan mode active; stopping safely");
        next_kind_ = STATUS; next_at_ = millis();
      } else if (airflow_confirmed) {
        set_fan_phase_(FanRunPhase::RUNNING, "Running; local timer active");
      } else {
        // Mode 2 may precede physical airflow during the blower ramp. Keep
        // the marker armed and check again rather than stopping immediately.
        text_(9, "Fan mode active; waiting for blower airflow");
        next_kind_ = STATUS; next_at_ = millis() + 1000;
      }
    } else if (fan_stop_confirmed(status)) {
      // Live hardware took about 13 seconds to enter mode 2 after START ACK.
      // An early Idle/heat read cannot disprove a delayed START. Keep the
      // durable marker armed and watch for mode 2 so STOP remains possible.
      if (int32_t(millis()-fan_deadline_) >= 0) fan_stop_requested_ = true;
      text_(9, fan_stop_requested_ ? "Start unconfirmed; waiting to stop delayed fan mode" :
               "Waiting for board fan mode and airflow");
      next_kind_ = STATUS; next_at_ = millis() + 1000;
    } else {
      text_(9, "Start uncertain; waiting for recognized board mode");
      next_kind_ = STATUS; next_at_ = millis() + 2000;
    }
    return;
  }

  if (fan_phase_ == FanRunPhase::STOP_QUEUED || fan_phase_ == FanRunPhase::VERIFY_STOP ||
      fan_phase_ == FanRunPhase::RECOVERY) {
    if (status.mode == 2) {
      if (fan_stop_attempts_ >= 3) {
        fan_stop_attempts_ = 0;
        set_fan_phase_(FanRunPhase::RECOVERY, "Fan still active; retrying stop after backoff");
        next_kind_ = STATUS; next_at_ = millis() + 5000; return;
      }
      ++fan_stop_attempts_; send_fan_command_(FanCommand::STOP); return;
    }
    if (!fan_stop_confirmed(status)) {
      set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; status not trustworthy");
      next_kind_ = STATUS; next_at_ = millis() + 2000; return;
    }
    if (!save_fan_marker_(false, 0, 0)) {
      set_fan_phase_(FanRunPhase::RECOVERY, "Fan mode ended; recovery marker clear failed"); return;
    }
    fan_marker_armed_ = false;
    fan_stop_requested_ = false;
    set_fan_phase_(status.airflow_cfm > 0 ? FanRunPhase::RUNDOWN : FanRunPhase::IDLE,
                   status.airflow_cfm > 0 ? "Fan test stopped; blower rundown" : "Fan test stopped; idle");
    return;
  }

  if (fan_phase_ == FanRunPhase::RUNNING && status.mode != 2) {
    if (!fan_stop_confirmed(status)) {
      set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; operating mode is unknown");
      next_kind_ = STATUS; next_at_ = millis() + 2000;
      return;
    }
    if (!save_fan_marker_(false, 0, 0)) {
      set_fan_phase_(FanRunPhase::RECOVERY, "Furnace left fan mode; marker clear failed"); return;
    }
    fan_marker_armed_ = false;
    set_fan_phase_(status.airflow_cfm > 0 ? FanRunPhase::RUNDOWN : FanRunPhase::IDLE,
                   status.airflow_cfm > 0 ? "Fan run interrupted; blower rundown" : "Fan run ended; idle");
    return;
  }

  if (fan_phase_ == FanRunPhase::RUNDOWN && status.airflow_cfm == 0 && status.mode == 1)
    set_fan_phase_(FanRunPhase::IDLE, "Idle");
}

void GoodmanBLE::set_setting_write_phase_(SettingWritePhase phase, const std::string &status) {
  setting_write_phase_ = phase;
  text_(10, status);
  ESP_LOGI(TAG, "SETTING_WRITE phase=%d status=%s", static_cast<int>(phase), status.c_str());
}

void GoodmanBLE::request_write_setting_raw_(int32_t table, int32_t id, int32_t raw_value) {
  if (!setting_write_control_enabled_) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  const SettingWriteSpec *spec = nullptr;
  std::string err;
  if (table < 0 || table > 255 || id < 0 || id > 255) {
    status_reply_(10, "Write refused: register address is out of range");
    return;
  }
  if (!validate_setting_raw(static_cast<uint8_t>(table), static_cast<uint8_t>(id), raw_value, spec, err)) {
    status_reply_(10, "Write refused: " + err);
    return;
  }
  if (is_setting_redundant_(spec->table, spec->id, static_cast<uint8_t>(raw_value))) {
    status_reply_(10, "Write refused: requested value already matches current setting");
    return;
  }
  start_setting_write_preflight_(spec, static_cast<uint8_t>(raw_value));
}

void GoodmanBLE::request_write_constant_fan_airflow_(float percent) {
  if (!setting_write_control_enabled_) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  uint8_t target_raw = 0;
  std::string err;
  if (!validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, percent, target_raw, err)) {
    status_reply_(10, "Write refused: " + err);
    return;
  }
  if (is_setting_redundant_(0x52, 0x01, target_raw)) {
    status_reply_(10, "Write refused: requested value already matches current setting");
    return;
  }
  start_setting_write_preflight_(SettingId::CONSTANT_FAN_AIRFLOW, target_raw, "Constant Fan Airflow");
}

void GoodmanBLE::request_write_gas_heat_blower_off_delay_(float seconds) {
  if (!setting_write_control_enabled_) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  uint8_t target_raw = 0;
  std::string err;
  if (!validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, seconds, target_raw, err)) {
    status_reply_(10, "Write refused: " + err);
    return;
  }
  if (is_setting_redundant_(0x52, 0x0C, target_raw)) {
    status_reply_(10, "Write refused: requested value already matches current setting");
    return;
  }
  start_setting_write_preflight_(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, target_raw, "Gas Heat Blower Off Delay");
}

void GoodmanBLE::request_write_gas_heat_low_stage_airflow_(float percent) {
  if (!setting_write_control_enabled_) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  uint8_t target_raw = 0;
  std::string err;
  if (!validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, percent, target_raw, err)) {
    status_reply_(10, "Write refused: " + err);
    return;
  }
  if (is_setting_redundant_(0x52, 0x07, target_raw)) {
    status_reply_(10, "Write refused: requested value already matches current setting");
    return;
  }
  start_setting_write_preflight_(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, target_raw, "Low-Stage Gas Heat Airflow");
}

void GoodmanBLE::request_write_gas_heat_high_stage_airflow_(float percent) {
  if (!setting_write_control_enabled_) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  uint8_t target_raw = 0;
  std::string err;
  if (!validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, percent, target_raw, err)) {
    status_reply_(10, "Write refused: " + err);
    return;
  }
  if (is_setting_redundant_(0x52, 0x04, target_raw)) {
    status_reply_(10, "Write refused: requested value already matches current setting");
    return;
  }
  start_setting_write_preflight_(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, target_raw, "High-Stage Gas Heat Airflow");
}

bool GoodmanBLE::setting_write_busy_() const {
  return setting_write_phase_ == SettingWritePhase::PREFLIGHT ||
         setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK ||
         setting_write_phase_ == SettingWritePhase::VERIFY_READBACK;
}

void GoodmanBLE::start_setting_write_preflight_(SettingId id, uint8_t target_raw, const std::string &/*name*/) {
  // Do not touch the in-flight write's id when this request will be refused.
  if (setting_write_busy_()) {
    status_reply_(10, "Write refused: another setting write is in progress");
    return;
  }
  pending_setting_id_ = id;
  const SettingWriteSpec *spec = get_setting_write_spec(id);
  start_setting_write_preflight_(spec, target_raw);
}

void GoodmanBLE::start_setting_write_preflight_(const SettingWriteSpec *spec, uint8_t target_raw) {
  // Request-time refusals report through the status text only: they must not
  // change the phase, or a refused request would abort a write in flight.
  // A new write may start from IDLE or after an earlier ERROR.
  if (setting_write_busy_()) {
    status_reply_(10, "Write refused: another setting write is in progress");
    return;
  }
  if (setting_write_phase_ == SettingWritePhase::DISABLED) {
    status_reply_(10, "Write refused: setting write control is disabled");
    return;
  }
  if (!enabled_ || !subscribed_ || !controls_allowed_for_model_()) {
    status_reply_(10, "Write refused: BLE connection not ready or model unsupported for controls");
    return;
  }
  const bool fan_active = fan_marker_armed_ ||
      (fan_phase_ != FanRunPhase::IDLE && fan_phase_ != FanRunPhase::UNINITIALIZED && fan_phase_ != FanRunPhase::DISABLED);
  if (fan_active) {
    status_reply_(10, "Write refused: fan run active or recovering");
    return;
  }
  if (!spec) {
    status_reply_(10, "Internal error: unknown setting spec");
    return;
  }

  pending_setting_spec_ = spec;
  pending_setting_target_raw_ = target_raw;
  pending_setting_name_ = spec->name;
  setting_write_started_ = millis();

  FanStatus status = current_fan_status_();
  if (status.age_ms <= 3000 && setting_write_preconditions(status)) {
    send_setting_write_command_();
  } else {
    set_setting_write_phase_(SettingWritePhase::PREFLIGHT, "Checking furnace idle state before write");
    next_kind_ = STATUS;
    next_at_ = millis();
  }
}

void GoodmanBLE::process_setting_write_status_(bool valid) {
  if (setting_write_phase_ != SettingWritePhase::PREFLIGHT) return;
  FanStatus status = current_fan_status_();
  if (!valid || !status.valid || !status.model_verified) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Preflight failed: status read invalid");
    return;
  }
  if (!setting_write_preconditions(status)) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Write refused: furnace not safely idle");
    return;
  }
  send_setting_write_command_();
}

void GoodmanBLE::send_setting_write_command_() {
  const SettingWriteSpec *spec = pending_setting_spec_ ? pending_setting_spec_ : get_setting_write_spec(pending_setting_id_);
  if (!spec) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Internal error: unknown setting spec");
    return;
  }
  char frame[48];
  int len = snprintf(frame, sizeof(frame), "03,01,%02X,01,32,00,%02X,00,%02X#",
                     spec->table, spec->id, pending_setting_target_raw_);
  if (len <= 0 || static_cast<size_t>(len) >= sizeof(frame)) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Encoding setting write frame failed");
    return;
  }
  set_setting_write_phase_(SettingWritePhase::WAIT_WRITE_ACK, "Writing to furnace board; waiting for ACK");
  setting_write_command_waiting_ = true;
  setting_write_started_ = millis();
  tx_characteristic_ = 3;
  tx_.assign(frame, frame + len);
  tx_offset_ = 0;
  rx_.clear();
  busy_ = true;
  writing_ = true;
  started_at_ = millis();
  write_chunk_();
}

void GoodmanBLE::finish_setting_write_command_() {
  setting_write_command_waiting_ = false;
  busy_ = false;
  writing_ = false;
  rx_.clear();

  set_setting_write_phase_(SettingWritePhase::VERIFY_READBACK, "Command ACK received; verifying board readback");
  const SettingWriteSpec *spec = pending_setting_spec_ ? pending_setting_spec_ : get_setting_write_spec(pending_setting_id_);
  next_kind_ = spec ? setting_table_to_kind_(spec->table) : SETTINGS_FURNACE;
  next_at_ = millis() + 250;
}

void GoodmanBLE::process_setting_write_verify_(bool valid) {
  if (setting_write_phase_ != SettingWritePhase::VERIFY_READBACK) return;
  if (!valid) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Verification failed: could not read back settings");
    return;
  }
  const SettingWriteSpec *spec = pending_setting_spec_ ? pending_setting_spec_ : get_setting_write_spec(pending_setting_id_);
  if (!spec) {
    set_setting_write_phase_(SettingWritePhase::ERROR, "Verification failed: missing setting spec");
    return;
  }
  uint8_t idx = (spec->table == 0x51 ? 0 : (spec->table == 0x52 ? 1 : 2));
  bool match = false;
  if (settings_raw_[idx].count(spec->id)) {
    match = (settings_raw_[idx][spec->id] == pending_setting_target_raw_);
  } else {
    // Fallback to metrics if settings_raw_ entry was not mapped
    if (spec->table == 0x52 && spec->id == 0x01 && metrics_[22] && !std::isnan(metrics_[22]->state)) {
      match = (std::abs(metrics_[22]->state - (pending_setting_target_raw_ / 2.0f)) < 0.1f);
    } else if (spec->table == 0x52 && spec->id == 0x04 && metrics_[20] && !std::isnan(metrics_[20]->state)) {
      match = (std::abs(metrics_[20]->state - (pending_setting_target_raw_ / 2.0f)) < 0.1f);
    } else if (spec->table == 0x52 && spec->id == 0x07 && metrics_[21] && !std::isnan(metrics_[21]->state)) {
      match = (std::abs(metrics_[21]->state - (pending_setting_target_raw_ / 2.0f)) < 0.1f);
    } else if (spec->table == 0x52 && spec->id == 0x0C && metrics_[25] && !std::isnan(metrics_[25]->state)) {
      match = (std::abs(metrics_[25]->state - static_cast<float>(pending_setting_target_raw_)) < 0.1f);
    }
  }

  if (match) {
    std::string val_str;
    if (spec->table == 0x52 && (spec->id == 0x01 || spec->id == 0x04 || spec->id == 0x07)) {
      val_str = " to " + std::to_string(pending_setting_target_raw_ / 2) + "%";
    } else if (spec->table == 0x52 && spec->id == 0x0C) {
      val_str = " to " + std::to_string(pending_setting_target_raw_) + "s";
    }
    set_setting_write_phase_(SettingWritePhase::IDLE,
                             pending_setting_name_ + " updated" + val_str + " and verified");
  } else {
    set_setting_write_phase_(SettingWritePhase::ERROR,
                             "Readback verification mismatch for " + pending_setting_name_);
  }
}

void GoodmanBLE::set_enabled(bool enabled) {
  if (enabled_ == enabled) return;
  if (!enabled && fan_marker_armed_) {
    ESP_LOGW(TAG, "Native receiver disable refused while fan-run recovery marker is armed");
    text_(9, "Disable refused: fan run/recovery active");
    return;
  }
  enabled_ = enabled;
  retry_pending_ = false; retry_count_ = 0;
  if (enabled) {
    // Preserve the furnace cooldown after an intentional disconnect, too.
    security_rejected_ = false;
    probes_ = 0;
    consecutive_status_failures_ = 0;
    cooldown_released_ = false;
    last_status_ = 0; last_fault_ = 0; last_long_ = 0;
    clear_settings_();
    text_(0, int32_t(millis()-reconnect_at_) < 0 ? "Reconnecting (30s)" : "Discovering");
    text_(1, "Unknown"); text_(2, "Unknown");
  } else {
    cooldown_released_ = false;
    this->parent()->set_auto_connect(false);
    this->parent()->set_enabled(false);
    busy_ = false; writing_ = false; verified_ = false; subscribed_ = false;
    text_(0, "Disabled"); text_(1, "Unknown"); text_(2, "Unknown");
    metric_(9, NAN); metric_(10, NAN); metric_(11, NAN);
    clear_settings_();
  }
}

void GoodmanBLE::fail_link_(const char *reason) {
  ESP_LOGW(TAG, "Read-only link reset: %s", reason);
  subscribed_ = false; verified_ = false; busy_ = false; writing_ = false; register_pending_ = false;
  fan_command_waiting_ = false; fan_command_ = FanCommand::NONE;
  fan_stop_requested_ = false;
  retry_pending_ = false; retry_count_ = 0;
  subscriptions_ = 0; handshake_ = 0; setup_started_ = 0; next_kind_ = DIRECTORY; rx_.clear();
  reconnect_at_ = millis() + 30000;
  consecutive_status_failures_ = 0;
  cooldown_released_ = false;
  this->parent()->set_auto_connect(false);
  this->parent()->set_enabled(false);
  if (tracker_) tracker_->start_scan();
  text_(0, !enabled_ ? "Disabled" : (security_rejected_ ? "Check 3-digit board_code (30s)" : "Reconnecting (30s)"));
  text_(1, "Unknown"); text_(2, "Unknown");
  metric_(9, NAN); metric_(10, NAN); metric_(11, NAN);
  if (fan_marker_armed_) set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; reconnecting");
}

void GoodmanBLE::gattc_event_handler(esp_gattc_cb_event_t event, esp_gatt_if_t interface,
                                     esp_ble_gattc_cb_param_t *param) {
  switch (event) {
    case ESP_GATTC_SEARCH_CMPL_EVT: {
      if (!enabled_) return;
      this->node_state = esp32_ble_tracker::ClientState::CONNECTED;
      setup_started_ = millis(); next_kind_ = DIRECTORY; handshake_ = 0; verified_ = false;
      security_rejected_ = false; outdoor_table_ = 0x54;
      for (size_t i = 0; i < 4; i++) {
        esp_gattc_char_elem_t c{}; uint16_t count = 1;
        auto uuid = esp32_ble_tracker::ESPBTUUID::from_raw(UUIDS[i]).get_uuid();
        if (esp_ble_gattc_get_char_by_uuid(interface, this->parent()->get_conn_id(), 1, 0xFFFF, uuid, &c, &count) != ESP_GATT_OK || count != 1) {
          fail_link_("missing characteristic"); return;
        }
        esp_gattc_descr_elem_t d{}; count = 1;
        auto cccd = esp32_ble_tracker::ESPBTUUID::from_uint16(0x2902).get_uuid();
        if (esp_ble_gattc_get_descr_by_char_handle(interface, this->parent()->get_conn_id(), c.char_handle, cccd, &d, &count) != ESP_GATT_OK || count != 1) {
          fail_link_("missing CCCD"); return;
        }
        handles_[i] = c.char_handle; descriptors_[i] = d.handle;
      }
      subscriptions_ = 0; register_pending_ = true;
      next_at_ = millis() + 50; text_(0, "Subscribing");
      break;
    }
    case ESP_GATTC_REG_FOR_NOTIFY_EVT:
      if (subscriptions_ < 4 && param->reg_for_notify.handle == handles_[subscriptions_] && param->reg_for_notify.status != ESP_GATT_OK)
        fail_link_("notify registration failed");
      break;
    case ESP_GATTC_WRITE_DESCR_EVT:
      if (subscriptions_ < 4 && param->write.handle == descriptors_[subscriptions_]) {
        if (param->write.status != ESP_GATT_OK) { fail_link_("CCCD write failed"); break; }
        ++subscriptions_;
        if (subscriptions_ == 4) {
          // Handles are frozen; no later operation walks the released GATT cache.
          this->node_state = esp32_ble_tracker::ClientState::ESTABLISHED;
          subscribed_ = true; handshake_ = 0; next_at_ = millis() + 500;
          if (tracker_) tracker_->stop_scan();
          text_(0, "Handshake");
          ESP_LOGI(TAG, "All four subscriptions ready; scanning stopped");
        } else { register_pending_ = true; next_at_ = millis() + 50; }
      }
      break;
    case ESP_GATTC_NOTIFY_EVT:
      for (size_t i = 0; i < 4; i++) if (param->notify.handle == handles_[i]) {
        ++received_[i];
        if (i == 0 && param->notify.value != nullptr) {
          for (uint16_t k = 0; k < param->notify.value_len; k++) {
            const uint8_t b = param->notify.value[k];
            if (b == 0x15 || b == 0x07) {
              security_rejected_ = true;
              fail_link_(b == 0x07 ? "board reset 3-digit security code" : "board rejected 3-digit board_code");
              return;
            }
          }
        }
        // Handshake ACK channels are counted, never mixed into DATA framing.
        if (i == 3 && busy_) rx_.append(param->notify.value, param->notify.value_len);
        break;
      }
      break;
    case ESP_GATTC_WRITE_CHAR_EVT:
      if (!writing_ || param->write.handle != handles_[tx_characteristic_]) break;
      if (param->write.status != ESP_GATT_OK) { fail_link_("characteristic write rejected"); break; }
      if (tx_offset_ < tx_.size()) write_chunk_();
      else {
        writing_ = false;
        if (tx_characteristic_ != 3) { ++handshake_; next_at_ = millis() + 500; }
      }
      break;
    case ESP_GATTC_CFG_MTU_EVT:
      if (param->cfg_mtu.status == ESP_GATT_OK) metric_(15, param->cfg_mtu.mtu);
      break;
    case ESP_GATTC_DISCONNECT_EVT:
      subscribed_ = false; verified_ = false; busy_ = false; writing_ = false;
      fan_command_waiting_ = false; fan_command_ = FanCommand::NONE;
      retry_pending_ = false; retry_count_ = 0;
      register_pending_ = false; setup_started_ = 0; next_kind_ = DIRECTORY; handshake_ = 0; rx_.clear();
      reconnect_at_ = millis() + 30000;
      cooldown_released_ = false;
      last_status_ = 0; status_mode_code_ = 0;
      status_inputs_ = {{0xFF,0xFF,0xFF,0xFF}};
      status_demand_raw_ = status_airflow_cfm_ = UINT32_MAX;
      this->parent()->set_auto_connect(false);
      this->parent()->set_enabled(false);
      text_(0, enabled_ ? "Disconnected" : "Disabled");
      text_(1, "Unknown"); text_(2, "Unknown");
      metric_(9, NAN); metric_(10, NAN); metric_(11, NAN);
      if (fan_marker_armed_) set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; BLE disconnected");
      if (setting_write_phase_ != SettingWritePhase::DISABLED && setting_write_phase_ != SettingWritePhase::IDLE) {
        set_setting_write_phase_(SettingWritePhase::ERROR, "Setting write aborted: BLE disconnected");
      }
      setting_write_command_waiting_ = false;
      break;
    case ESP_GATTC_CLOSE_EVT:
      this->parent()->set_auto_connect(false);
      this->parent()->set_enabled(false);
      if (enabled_ && tracker_) tracker_->start_scan();
      if (fan_marker_armed_) set_fan_phase_(FanRunPhase::RECOVERY, "Recovery pending; BLE closed");
      if (setting_write_phase_ != SettingWritePhase::DISABLED && setting_write_phase_ != SettingWritePhase::IDLE) {
        set_setting_write_phase_(SettingWritePhase::ERROR, "Setting write aborted: BLE closed");
      }
      setting_write_command_waiting_ = false;
      break;
    default: break;
  }
}

void GoodmanBLE::write_chunk_() {
  const size_t n = std::min<size_t>(20, tx_.size() - tx_offset_);
  auto error = esp_ble_gattc_write_char(this->parent()->get_gattc_if(), this->parent()->get_conn_id(),
      handles_[tx_characteristic_], n, tx_.data() + tx_offset_, ESP_GATT_WRITE_TYPE_RSP, ESP_GATT_AUTH_REQ_NONE);
  if (error != ESP_OK) { fail_link_("write submission failed"); return; }
  tx_offset_ += n;
}

void GoodmanBLE::send_handshake_() {
  tx_characteristic_ = handshake_;
  if (handshake_ == 0) {
    tx_.assign(board_code_.begin(), board_code_.end());
    tx_.push_back('#');
  } else if (handshake_ == 1) tx_ = {0x52,0x30,0x30,0x04};
  else tx_ = {'2','.','3','.','0'};
  tx_offset_ = 0; writing_ = true; started_at_ = millis();
  write_chunk_();
}

void GoodmanBLE::start_read_(Kind kind, bool retry) {
  if (!retry) retry_count_ = 0;
  const char *request = nullptr;
  switch (kind) {
    case DIRECTORY: request = "03,00,03,00,16,00#"; break;
    case MODEL: request = "03,01,52,01,30,00,FE,FF#"; break;
    case LONG_STATUS: request = "03,01,51,01,33,00,FE,FF#"; break;
    case STATUS: request = "03,01,52,01,33,00,FE,FF#"; break;
    case FAULTS: request = "03,01,52,01,34,00,FE,FF#"; break;
    case TEMPERATURE: request = "03,01,52,01,36,00,FE,FF#"; break;
    case SETTINGS_FURNACE: request = "03,01,52,01,31,00,FE,FF#"; break;
    case SETTINGS_OUTDOOR:
      request = (outdoor_table_ == 0x55) ? "03,01,55,01,31,00,FE,FF#" : "03,01,54,01,31,00,FE,FF#";
      break;
    case SETTINGS_SYSTEM: request = "03,01,51,01,31,00,FE,FF#"; break;
  }
  if (!request || !allowed_read(request)) { fail_link_("read-only guard rejected request"); return; }
  if (kind != DIRECTORY && kind != MODEL && !verified_) { fail_link_("model not verified"); return; }
  kind_ = kind; rx_.clear(); busy_ = true; writing_ = true;
  tx_characteristic_ = 3; tx_.assign(request, request + std::char_traits<char>::length(request)); tx_offset_ = 0;
  started_at_ = millis(); write_chunk_();
}

bool GoodmanBLE::decode_(Kind kind, const std::string &frame) {
  if (kind == DIRECTORY) {
    if (frame.size() < 60 || frame.find(',') == std::string::npos) return false;
    std::vector<uint8_t> dv;
    uint8_t det_outdoor = 0x54;
    if (tokens(frame, dv) && directory_outdoor_table(dv, det_outdoor)) {
      outdoor_table_ = det_outdoor;
      ESP_LOGI(TAG, "Node directory parsed; outdoor_table=0x%02X", unsigned(outdoor_table_));
    }
    return true;
  }
  std::vector<uint8_t> v;
  if (!tokens(frame, v)) return false;
  if (kind == MODEL) {
    std::string parsed_model;
    if (!model_record(v, parsed_model)) return false;
    if (!expected_model_.empty()) {
      if (parsed_model.size() < expected_model_.size()) return false;
      for (size_t i = 0; i < expected_model_.size(); i++) {
        if (std::toupper(static_cast<unsigned char>(parsed_model[i])) !=
            std::toupper(static_cast<unsigned char>(expected_model_[i]))) return false;
      }
    }
    verified_ = true; detected_model_ = parsed_model; text_(4, parsed_model); return true;
  }
  if (kind == LONG_STATUS) return header(v, 0x51, 0x33) && frame.size() == 648 && !status_records(v).empty();
  if (kind == STATUS) {
    if (!header(v, 0x52, 0x33)) return false;
    auto values = status_records(v);
    for (uint8_t key : {2,5,8,11,14,47,74}) if (!values.count(key)) return false;
    std::string mode;
    switch (values[2]) {
      case 1: mode="Idle/Off"; break;
      case 2: mode="Constant Fan"; break;
      case 48: mode="1st Stage Gas Heat"; break;
      case 49: mode="2nd Stage Gas Heat"; break;
      default: mode="Code " + std::to_string(values[2]);
    }
    status_mode_code_ = static_cast<uint8_t>(values[2]);
    status_inputs_ = {{static_cast<uint8_t>(values[5]), static_cast<uint8_t>(values[8]),
                       static_cast<uint8_t>(values[11]), static_cast<uint8_t>(values[14])}};
    status_demand_raw_ = values[47]; status_airflow_cfm_ = values[74];
    text_(1, mode); metric_(9, values[74]); metric_(10, values[47]/2.0f);
    last_status_ = millis(); return true;
  }
  if (kind == FAULTS) {
    std::string active, history;
    if (!fault_records(v, active, history)) return false;
    text_(2, active); text_(3, history); last_fault_ = millis(); return true;
  }
  if (kind == TEMPERATURE) {
    if (!header(v, 0x52, 0x36) || (v.size()-6)%4 != 0) return false;
    for (size_t i=6; i+3<v.size(); i+=4) if (v[i]==6 && v[i+1]==0) {
      uint16_t raw=v[i+2] | (uint16_t(v[i+3])<<8);
      metric_(11, raw==65535 ? NAN : raw/100.0f); return true;
    }
  }
  if (kind == SETTINGS_FURNACE) {
    auto m = setting_records(v, 0x52);
    if (m.empty()) return false;
    settings_raw_[1] = m;
    if (m.count(0x01)) metric_(22, m[0x01] / 2.0f);
    if (m.count(0x03)) metric_(23, (int(m[0x03]) - 200) / 2.0f);
    if (m.count(0x04)) metric_(20, m[0x04] / 2.0f);
    if (m.count(0x07)) metric_(21, m[0x07] / 2.0f);
    if (m.count(0x0B)) metric_(24, m[0x0B]);
    if (m.count(0x0C)) metric_(25, m[0x0C]);
    if (m.count(0x12)) text_(8, m[0x12] == 1 ? "1st Stage" : m[0x12] == 2 ? "2nd Stage" : "Unknown");
    return true;
  }
  if (kind == SETTINGS_OUTDOOR) {
    if (outdoor_table_ == 0x55) {
      if (!header(v, 0x55, 0x31)) return false;
      if (!logged_comm_outdoor_) {
        logged_comm_outdoor_ = true;
        ESP_LOGI(TAG, "Communicating outdoor (0x55) settings (%u bytes): %s", unsigned(frame.size()), frame.c_str());
      }
      auto m = setting_records(v, 0x55);
      settings_raw_[2] = m;
      if (m.count(0x01)) metric_(19, m[0x01] / 10.0f);
      return true;
    }
    auto m = setting_records(v, 0x54);
    if (m.empty()) return false;
    settings_raw_[2] = m;
    if (m.count(0x01)) metric_(19, m[0x01] / 10.0f);
    if (m.count(0x31)) {
      static const char *const types[] = {"Off", "Single-Stage AC", "Two-Stage AC", "Single-Stage HP", "Two-Stage HP"};
      text_(6, m[0x31] <= 4 ? types[m[0x31]] : "Unknown");
    }
    if (m.count(0x32)) metric_(29, (int(m[0x32]) - 200) / 2.0f);
    if (m.count(0x33)) {
      static const char *const profiles[] = {"Unknown", "A", "B", "C", "D", "5 (unnamed)"};
      text_(7, m[0x33] <= 5 ? profiles[m[0x33]] : "Unknown");
    }
    if (m.count(0x34)) metric_(26, m[0x34]);
    if (m.count(0x35)) metric_(27, m[0x35]);
    if (m.count(0x36)) metric_(28, m[0x36] / 2.0f);
    return true;
  }
  if (kind == SETTINGS_SYSTEM) {
    auto m = setting_records(v, 0x51);
    if (m.empty()) return false;
    settings_raw_[0] = m;
    if (m.count(0x1E)) {
      uint8_t raw = m[0x1E];
      if (raw >= 1 && raw <= 5) metric_(31, (raw + 1) * 5.0f);
      else if (raw == 6 && m.count(0x21) && m[0x21] >= 1 && m[0x21] <= 240)
        metric_(31, m[0x21]);
      else metric_(31, NAN); // Custom value unavailable or invalid
    }
    if (m.count(0x20)) metric_(30, m[0x20]);
    if (m.count(0x27)) text_(5, m[0x27] == 1 ? "Run Time" : m[0x27] == 2 ? "Rate of Change" : "Unknown");
    metric_(33, m.count(0x28) ? float(m[0x28]) : NAN);
    metric_(34, m.count(0x29) ? float(m[0x29]) : NAN);
    return true;
  }
  return false;
}

void GoodmanBLE::finish_read_(bool transport_complete) {
  const bool valid = transport_complete && !rx_.overflow && decode_(kind_, rx_.text());
  const bool fan_status_action_pending = (fan_run_control_enabled_ || fan_marker_armed_) &&
      (fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT || fan_phase_ == FanRunPhase::PREFLIGHT ||
       fan_phase_ == FanRunPhase::VERIFY_START || fan_phase_ == FanRunPhase::STOP_QUEUED ||
       fan_phase_ == FanRunPhase::VERIFY_STOP || fan_phase_ == FanRunPhase::RECOVERY);
  if (rx_.overflow) ++overflows_;
  if (valid) ++complete_; else ++incomplete_;
  ESP_LOGI(TAG, "NATIVE_RESULT kind=%d bytes=%u notifications=%u complete=%d valid=%d elapsed_ms=%u",
      int(kind_), unsigned(rx_.size), unsigned(rx_.notifications), int(transport_complete), int(valid), unsigned(millis()-started_at_));
  metric_(6, rx_.size);
  busy_ = false; writing_ = false;
  if (kind_ == LONG_STATUS && retry_count_ == 0) {
    metric_(5, rx_.notifications);
    if (valid) ++long_ok_; else ++long_bad_;
  }
  // A failed attempt never updates data or silently becomes a successful read.
  // Retry the same read at most twice, clearing the partial frame in start_read_.
  if (kind_ >= LONG_STATUS && !valid && retry_count_ < 2 &&
      (kind_ == STATUS || !fan_status_action_pending)) {
    ++retry_count_; ++retries_; retry_pending_ = true; next_kind_ = kind_;
    next_at_ = millis() + retry_count_ * 1000;
    publish_metrics_(); return;
  }
  if (kind_ >= LONG_STATUS && retry_count_) {
    if (valid) ++recovered_; else ++exhausted_;
  }
  if (kind_ == DIRECTORY || kind_ == MODEL) {
    if (!valid) { publish_metrics_(); fail_link_("handshake/model reply invalid"); return; }
    next_kind_ = kind_ == DIRECTORY ? MODEL : (probe_target_ ? LONG_STATUS : STATUS);
    text_(0, kind_ == DIRECTORY ? "Verifying model" : "Probing (read only)");
    next_at_ = millis()+500;
  } else if (kind_ == LONG_STATUS) {
    if (valid) {
      last_long_ = millis();
      if (probes_ < probe_target_) ++probes_;
    }
    // Long diagnostics never postpone operating-status polling, including on failed reads.
    next_kind_ = STATUS;
    next_at_ = millis() + (valid ? 2000 : 250);
  } else if (kind_ == STATUS) {
    if (!valid) {
      text_(0,"Stale"); text_(1,"Stale"); metric_(9,NAN); metric_(10,NAN);
      if (++consecutive_status_failures_ >= 3) {
        publish_metrics_();
        fail_link_("three consecutive STATUS transactions failed");
        return;
      }
    } else {
      consecutive_status_failures_ = 0;
      text_(0,"Online (read only)");
    }
    next_kind_=FAULTS; next_at_=millis()+250;
  } else if (kind_ == FAULTS) {
    if (!valid) text_(2,"Unknown (read failed)");
    next_kind_=TEMPERATURE; next_at_=millis()+250;
  } else if (kind_ == TEMPERATURE) {
    if (!valid) metric_(11,NAN);
    const uint32_t settings_interval = settings_cycle_valid_ ? 1800000 : 60000;
    if (last_settings_cycle_ == 0 || millis() - last_settings_cycle_ >= settings_interval) {
      settings_cycle_valid_ = true;
      next_kind_ = SETTINGS_FURNACE; next_at_ = millis() + 250;
    } else {
      next_kind_ = probe_target_ > 0 && (probes_ < probe_target_ || millis()-last_long_>=60000) ? LONG_STATUS : STATUS;
      next_at_=millis()+(probes_<probe_target_ ? 1000 : 10000);
    }
  } else if (kind_ == SETTINGS_FURNACE) {
    settings_cycle_valid_ = valid;
    if (valid) last_settings_furnace_ = millis(); else clear_settings_group_(SETTINGS_FURNACE);
    next_kind_ = (outdoor_table_ == 0x00) ? SETTINGS_SYSTEM : SETTINGS_OUTDOOR;
    next_at_ = millis() + 250;
  } else if (kind_ == SETTINGS_OUTDOOR) {
    settings_cycle_valid_ = settings_cycle_valid_ && valid;
    if (valid) last_settings_outdoor_ = millis(); else clear_settings_group_(SETTINGS_OUTDOOR);
    next_kind_ = SETTINGS_SYSTEM; next_at_ = millis() + 250;
  } else if (kind_ == SETTINGS_SYSTEM) {
    settings_cycle_valid_ = settings_cycle_valid_ && valid;
    if (valid) last_settings_system_ = millis(); else clear_settings_group_(SETTINGS_SYSTEM);
    last_settings_cycle_ = millis();
    next_kind_ = probe_target_ > 0 && (probes_ < probe_target_ || millis()-last_long_>=60000) ? LONG_STATUS : STATUS;
    next_at_=millis()+(probes_<probe_target_ ? 1000 : 10000);
  } else {
    next_kind_ = probe_target_ > 0 && (probes_ < probe_target_ || millis()-last_long_>=60000) ? LONG_STATUS : STATUS;
    next_at_=millis()+(probes_<probe_target_ ? 1000 : 10000);
  }
  if (kind_ == STATUS && (fan_run_control_enabled_ || fan_marker_armed_) &&
      (fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT || fan_phase_ == FanRunPhase::PREFLIGHT ||
       fan_phase_ == FanRunPhase::VERIFY_START || fan_phase_ == FanRunPhase::STOP_QUEUED ||
       fan_phase_ == FanRunPhase::VERIFY_STOP || fan_phase_ == FanRunPhase::RECOVERY ||
       fan_phase_ == FanRunPhase::RUNNING || fan_phase_ == FanRunPhase::RUNDOWN)) {
    process_fan_status_(valid);
  }
  if (setting_write_control_enabled_) {
    if (kind_ == STATUS && setting_write_phase_ == SettingWritePhase::PREFLIGHT) {
      process_setting_write_status_(valid);
    } else if (setting_write_phase_ == SettingWritePhase::VERIFY_READBACK &&
               kind_ == (pending_setting_spec_ ? setting_table_to_kind_(pending_setting_spec_->table) : SETTINGS_FURNACE)) {
      process_setting_write_verify_(valid);
    }
  }
  // Do not let a user START/STOP request wait through the rest of a telemetry
  // cycle if another read was already in flight when the API callback arrived.
  if (fan_status_action_pending) {
    switch (fan_phase_) {
      case FanRunPhase::INITIALIZE_PREFLIGHT:
      case FanRunPhase::PREFLIGHT:
      case FanRunPhase::VERIFY_START:
      case FanRunPhase::STOP_QUEUED:
      case FanRunPhase::VERIFY_STOP:
      case FanRunPhase::RECOVERY:
        next_kind_ = STATUS;
        // Keep the recovery backoff selected by process_fan_status_ after an
        // exhausted invalid STATUS transaction; preempt only telemetry waits.
        if (kind_ != STATUS || valid)
          next_at_ = millis() + (fan_phase_ == FanRunPhase::VERIFY_START ? 1000 : 100);
        break;
      default: break;
    }
  } else if (setting_write_control_enabled_) {
    if (setting_write_phase_ == SettingWritePhase::PREFLIGHT) {
      next_kind_ = STATUS;
      next_at_ = millis() + 50;
    } else if (setting_write_phase_ == SettingWritePhase::VERIFY_READBACK) {
      next_kind_ = pending_setting_spec_ ? setting_table_to_kind_(pending_setting_spec_->table) : SETTINGS_FURNACE;
      next_at_ = millis() + 50;
    }
  }
  publish_metrics_();
}

void GoodmanBLE::publish_metrics_() {
  metric_(0,received_[3]); metric_(1,complete_); metric_(2,incomplete_);
  metric_(3,long_ok_); metric_(4,long_bad_); metric_(7,overflows_); metric_(8,probes_);
  metric_(12,last_status_ ? (millis()-last_status_)/1000.0f : NAN);
  metric_(13,last_fault_ ? (millis()-last_fault_)/1000.0f : NAN);
  metric_(14,esp_get_free_heap_size());
  metric_(16,retries_); metric_(17,recovered_); metric_(18,exhausted_);
  const bool outdoor_needed = outdoor_table_ != 0x00;
  if (last_settings_furnace_ && last_settings_system_ && (!outdoor_needed || last_settings_outdoor_)) {
    const uint32_t oldest_age = outdoor_needed
        ? std::max({millis()-last_settings_furnace_, millis()-last_settings_outdoor_, millis()-last_settings_system_})
        : std::max(millis()-last_settings_furnace_, millis()-last_settings_system_);
    metric_(32, oldest_age / 1000.0f);
  } else metric_(32, NAN);
}

void GoodmanBLE::loop() {
  const uint32_t now=millis();
  // Freshness advances even during reconnect, idle periods and failed reads.
  if (now-last_metrics_>=1000) {
    last_metrics_=now; publish_metrics_();
    if (enabled_ && last_status_ && now-last_status_>45000) { metric_(9,NAN); metric_(10,NAN); text_(1,"Stale"); }
    if (enabled_ && last_fault_ && now-last_fault_>45000) text_(2,"Unknown (stale)");
    if (enabled_ && last_settings_furnace_ && now-last_settings_furnace_>3600000) clear_settings_group_(SETTINGS_FURNACE);
    if (enabled_ && last_settings_outdoor_ && now-last_settings_outdoor_>3600000) clear_settings_group_(SETTINGS_OUTDOOR);
    if (enabled_ && last_settings_system_ && now-last_settings_system_>3600000) clear_settings_group_(SETTINGS_SYSTEM);
  }
  if (!enabled_) {
    this->parent()->set_auto_connect(false);
    if (this->parent()->enabled) this->parent()->set_enabled(false);
    cooldown_released_ = false;
    return;
  }
  if (int32_t(now-reconnect_at_) < 0) {
    // Keep this gate closed even if BLEClient::setup() re-enabled the parent later in boot.
    this->parent()->set_auto_connect(false);
    if (this->parent()->enabled) this->parent()->set_enabled(false);
    return;
  }
  if (!cooldown_released_ || !this->parent()->enabled) {
    this->parent()->set_auto_connect(true);
    if (!this->parent()->enabled) this->parent()->set_enabled(true);
    cooldown_released_ = true;
    if (tracker_) tracker_->start_scan();
    text_(0,"Discovering");
  }
  if (register_pending_ && int32_t(now-next_at_)>=0) {
    register_pending_=false;
    if (this->parent()->register_for_notify(handles_[subscriptions_]) != ESP_OK) fail_link_("register submission failed");
  }
  if (!subscribed_ && setup_started_ && now-setup_started_>15000) { fail_link_("subscription setup timeout"); return; }
  if (writing_ && now-started_at_>5000) { fail_link_("write acknowledgement timeout"); return; }
  if (fan_command_waiting_) {
    if (rx_.overflow || (!writing_ && rx_.complete)) finish_fan_command_();
    else if (!writing_ && now-fan_action_started_>6000) {
      fan_command_waiting_ = false;
      set_fan_phase_(fan_marker_armed_ ? FanRunPhase::RECOVERY : FanRunPhase::ERROR, "Board ACK timeout; checking recovery");
      if (fan_marker_armed_) fail_link_("fan command protocol ACK timeout");
    }
    return;
  }
  if (setting_write_command_waiting_) {
    if (rx_.overflow || (!writing_ && rx_.complete)) finish_setting_write_command_();
    else if (!writing_ && now-setting_write_started_>6000) {
      setting_write_command_waiting_ = false;
      busy_ = false;
      rx_.clear();
      set_setting_write_phase_(SettingWritePhase::ERROR, "Board ACK timeout on setting write");
    }
    return;
  }
  if (busy_) {
    if (rx_.overflow || (!writing_ && rx_.complete)) finish_read_(rx_.complete);
    else if (now-started_at_>6000) finish_read_(false);
    return;
  }
  if (fan_run_control_enabled_ && fan_phase_ == FanRunPhase::RUNNING && int32_t(now-fan_deadline_) >= 0) {
    fan_stop_attempts_ = 0;
    set_fan_phase_(FanRunPhase::STOP_QUEUED, "Timer expired; checking mode before stop");
    next_at_ = now;
  }
  if (!subscribed_ || writing_ || int32_t(now-next_at_)<0) return;
  if ((fan_run_control_enabled_ || fan_marker_armed_) && (fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT ||
      fan_phase_ == FanRunPhase::PREFLIGHT || fan_phase_ == FanRunPhase::VERIFY_START ||
      fan_phase_ == FanRunPhase::STOP_QUEUED || fan_phase_ == FanRunPhase::VERIFY_STOP ||
      fan_phase_ == FanRunPhase::RECOVERY)) {
    const bool retry = retry_pending_ && next_kind_ == STATUS;
    retry_pending_ = false;
    if (!retry) retry_count_ = 0;
    next_kind_ = STATUS;
    start_read_(STATUS, retry);
    return;
  }
  if (setting_write_control_enabled_ &&
      (setting_write_phase_ == SettingWritePhase::PREFLIGHT ||
       setting_write_phase_ == SettingWritePhase::VERIFY_READBACK)) {
    const bool retry = retry_pending_;
    retry_pending_ = false;
    if (!retry) retry_count_ = 0;
    start_read_(next_kind_, retry);
    return;
  }
  if (handshake_<3) send_handshake_();
  else {
    const bool retry = retry_pending_; retry_pending_ = false;
    start_read_(next_kind_, retry);
  }
}
}}
