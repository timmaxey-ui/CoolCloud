#pragma once
#include "esphome/core/component.h"
#include "esphome/core/preferences.h"
#include "esphome/components/api/custom_api_device.h"
#include "esphome/components/ble_client/ble_client.h"
#include "esphome/components/sensor/sensor.h"
#include "esphome/components/text_sensor/text_sensor.h"
#include "protocol.h"
#include "fan_run.h"
#include "setting_write.h"

namespace esphome { namespace goodman_ble {
class GoodmanBLE : public Component, public ble_client::BLEClientNode, public api::CustomAPIDevice {
 public:
  static constexpr size_t NUM_METRICS = 40;
  static constexpr size_t NUM_TEXTS = 16;
  void setup() override;
  void loop() override;
  void gattc_event_handler(esp_gattc_cb_event_t event, esp_gatt_if_t interface, esp_ble_gattc_cb_param_t *param) override;
  void set_tracker(esp32_ble_tracker::ESP32BLETracker *tracker) { tracker_ = tracker; }
  void set_sensor(uint8_t n, sensor::Sensor *s) { if (n < metrics_.size()) metrics_[n] = s; }
  void set_text_sensor(uint8_t n, text_sensor::TextSensor *s) { if (n < texts_.size()) texts_[n] = s; }
  void set_probe_count(uint32_t n) { probe_target_ = n; }
  void set_board_code(const std::string &code) {
    board_code_ = code;
    while (!board_code_.empty() && (board_code_.back() == '#' || board_code_.back() == ' ')) board_code_.pop_back();
    if (board_code_.empty()) board_code_ = "000";
  }
  void set_expected_model(const std::string &model) { expected_model_ = model; }
  void set_fan_run_control(bool enabled) { fan_run_control_enabled_ = enabled; }
  void set_setting_write_control(bool enabled) { setting_write_control_enabled_ = enabled; }
  void set_enabled(bool enabled);
  bool is_enabled() const { return enabled_; }
  void request_fan_start_(int32_t percent, int32_t minutes);
  void request_fan_stop_();
  void request_fan_initialize_();
  void request_write_constant_fan_airflow_(float percent);
  void request_write_gas_heat_blower_off_delay_(float seconds);
  void request_write_gas_heat_low_stage_airflow_(float percent);
  void request_write_gas_heat_high_stage_airflow_(float percent);
  void request_write_setting_raw_(int32_t table, int32_t id, int32_t raw_value);
 protected:
  enum Kind { DIRECTORY, MODEL, LONG_STATUS, STATUS, FAULTS, TEMPERATURE, SETTINGS_FURNACE, SETTINGS_OUTDOOR, SETTINGS_SYSTEM };
  static Kind setting_table_to_kind_(uint8_t table) {
    if (table == 0x51) return SETTINGS_SYSTEM;
    if (table == 0x54) return SETTINGS_OUTDOOR;
    return SETTINGS_FURNACE;
  }
  void metric_(uint8_t n, float v) { if (n < metrics_.size() && metrics_[n]) metrics_[n]->publish_state(v); }
  void text_(uint8_t n, const std::string &v) { if (n < texts_.size() && texts_[n]) texts_[n]->publish_state(v); }
  void status_reply_(uint8_t n, const std::string &v) {
    if (n < texts_.size() && texts_[n]) {
      if (texts_[n]->state == v) texts_[n]->publish_state("Checking...");
      texts_[n]->publish_state(v);
    }
  }
  void fail_link_(const char *reason);
  void send_handshake_();
  void start_read_(Kind kind, bool retry = false);
  void write_chunk_();
  void finish_read_(bool transport_complete);
  void publish_metrics_();
  void clear_settings_();
  void clear_settings_group_(Kind kind);
  bool decode_(Kind kind, const std::string &frame);
  FanStatus current_fan_status_() const;
  bool controls_allowed_for_model_() const;
  bool save_fan_marker_(bool armed, uint8_t percent, uint8_t minutes);
  void send_fan_command_(FanCommand command);
  void finish_fan_command_();
  void process_fan_status_(bool valid);
  void set_fan_phase_(FanRunPhase phase, const std::string &status);
  void set_setting_write_phase_(SettingWritePhase phase, const std::string &status);
  bool setting_write_busy_() const;
  void start_setting_write_preflight_(const SettingWriteSpec *spec, uint8_t target_raw);
  void start_setting_write_preflight_(SettingId id, uint8_t target_raw, const std::string &name);
  bool is_setting_redundant_(uint8_t table, uint8_t id, uint8_t raw_val);
  void send_setting_write_command_();
  void finish_setting_write_command_();
  void process_setting_write_status_(bool valid);
  void process_setting_write_verify_(bool valid);
  esp32_ble_tracker::ESP32BLETracker *tracker_{nullptr};
  std::array<sensor::Sensor *, NUM_METRICS> metrics_{};
  std::array<text_sensor::TextSensor *, NUM_TEXTS> texts_{};
  std::array<uint16_t,4> handles_{}, descriptors_{};
  std::array<uint32_t,4> received_{};
  FrameBuffer rx_;
  std::vector<uint8_t> tx_;
  size_t tx_offset_{0};
  uint8_t tx_characteristic_{3}, subscriptions_{0}, handshake_{0}, retry_count_{0};
  bool retry_pending_{false}, settings_cycle_valid_{true};
  Kind kind_{DIRECTORY}, next_kind_{DIRECTORY};
  bool enabled_{false}, subscribed_{false}, writing_{false}, busy_{false}, verified_{false}, register_pending_{false}, cooldown_released_{false};
  uint32_t next_at_{0}, started_at_{0}, setup_started_{0}, reconnect_at_{0}, last_status_{0}, last_fault_{0}, last_long_{0}, last_metrics_{0};
  uint32_t last_settings_cycle_{0}, last_settings_furnace_{0}, last_settings_outdoor_{0}, last_settings_system_{0};
  uint8_t status_mode_code_{0};
  std::array<uint8_t,4> status_inputs_{{0xFF,0xFF,0xFF,0xFF}};
  uint32_t status_demand_raw_{UINT32_MAX}, status_airflow_cfm_{UINT32_MAX};
  uint8_t consecutive_status_failures_{0};
  FanRunPhase fan_phase_{FanRunPhase::DISABLED};
  FanCommand fan_command_{FanCommand::NONE};
  ESPPreferenceObject fan_marker_pref_;
  uint32_t fan_deadline_{0}, fan_action_started_{0};
  uint8_t fan_percent_{0}, fan_minutes_{0}, fan_stop_attempts_{0};
  bool fan_run_control_enabled_{false}, fan_storage_ready_{false}, fan_marker_armed_{false};
  bool fan_command_waiting_{false}, fan_stop_requested_{false};
  SettingWritePhase setting_write_phase_{SettingWritePhase::DISABLED};
  SettingId pending_setting_id_{SettingId::NONE};
  const SettingWriteSpec *pending_setting_spec_{nullptr};
  uint8_t pending_setting_target_raw_{0};
  uint32_t setting_write_started_{0};
  bool setting_write_control_enabled_{false};
  bool setting_write_command_waiting_{false};
  bool security_rejected_{false};
  bool logged_comm_outdoor_{false};
  uint8_t outdoor_table_{0x54};
  std::string board_code_{"000"};
  std::string expected_model_{};
  std::string detected_model_{};
  std::string pending_setting_name_;
  std::map<uint8_t, uint8_t> settings_raw_[3];
  uint32_t retries_{0}, recovered_{0}, exhausted_{0};
  uint32_t probe_target_{100}, probes_{0}, complete_{0}, incomplete_{0}, long_ok_{0}, long_bad_{0}, overflows_{0};
};
}}
