#include "goodman_ble.h"
#include "fixtures.h"
#include <cassert>
#include <iostream>

using namespace esphome::goodman_ble;

class SettingReceiver : public GoodmanBLE {
 public:
  using GoodmanBLE::setup;
  using GoodmanBLE::loop;
  using GoodmanBLE::gattc_event_handler;
  using GoodmanBLE::request_write_constant_fan_airflow_;
  using GoodmanBLE::request_write_gas_heat_blower_off_delay_;
  using GoodmanBLE::request_write_gas_heat_low_stage_airflow_;
  using GoodmanBLE::request_write_gas_heat_high_stage_airflow_;
  using GoodmanBLE::request_write_setting_raw_;
  using GoodmanBLE::finish_setting_write_command_;
  using GoodmanBLE::process_setting_write_status_;
  using GoodmanBLE::process_setting_write_verify_;
  using GoodmanBLE::finish_read_;
  using GoodmanBLE::set_setting_write_control;
  using GoodmanBLE::setting_write_phase_;
  using GoodmanBLE::pending_setting_id_;
  using GoodmanBLE::pending_setting_spec_;
  using GoodmanBLE::pending_setting_target_raw_;
  using GoodmanBLE::setting_write_command_waiting_;
  using GoodmanBLE::metrics_;
  using GoodmanBLE::texts_;
  using GoodmanBLE::STATUS;
  using GoodmanBLE::SETTINGS_FURNACE;
  using GoodmanBLE::SETTINGS_OUTDOOR;
  using GoodmanBLE::SETTINGS_SYSTEM;
  using GoodmanBLE::kind_;
  using GoodmanBLE::next_kind_;
  using GoodmanBLE::next_at_;
  using GoodmanBLE::busy_;
  using GoodmanBLE::writing_;
  using GoodmanBLE::rx_;
  using GoodmanBLE::tx_;
  using GoodmanBLE::status_mode_code_;
  using GoodmanBLE::status_inputs_;
  using GoodmanBLE::status_demand_raw_;
  using GoodmanBLE::status_airflow_cfm_;
  using GoodmanBLE::last_status_;
  using GoodmanBLE::last_settings_furnace_;
  using GoodmanBLE::fan_phase_;
  using GoodmanBLE::enabled_;
  using GoodmanBLE::subscribed_;
  using GoodmanBLE::verified_;
  using GoodmanBLE::detected_model_;
  using GoodmanBLE::reconnect_at_;
  using GoodmanBLE::cooldown_released_;

  void ready() {
    enabled_ = subscribed_ = verified_ = true;
    detected_model_ = "GMVC801005CNAD";
    reconnect_at_ = 0;
    cooldown_released_ = true;
    parent()->set_enabled(true);
    parent()->set_auto_connect(true);
  }

  void status(uint8_t mode, uint32_t airflow, uint32_t demand = 0,
              std::array<uint8_t, 4> inputs = {{0, 0, 0, 0}}) {
    status_mode_code_ = mode;
    status_airflow_cfm_ = airflow;
    status_demand_raw_ = demand;
    status_inputs_ = inputs;
    verified_ = true;
    last_status_ = fake_millis;
  }

  void load_furnace_settings(uint8_t fan_raw = 0x3C, uint8_t off_delay_raw = 0x5A, uint8_t low_stage_raw = 0x8C) {
    // Generate valid settings_furnace frame with specified raw values
    // ID 0x01: fan_raw, ID 0x07: low_stage_raw, ID 0x0C: off_delay_raw
    char buf[256];
    snprintf(buf, sizeof(buf),
             "52,01,03,01,B1,FF,01,00,04,00,%02X,3C,C8,14,03,00,04,00,C8,B4,DC,CC,"
             "04,00,04,00,A6,A2,B4,02,07,00,04,00,%02X,6E,AA,02,0B,00,04,00,1E,05,1E,05,"
             "0C,00,04,00,%02X,1E,B4,1E,12,00,04,00,02,01,02,01,13,00,04,00,01,00,01,01,"
             "0F,00,04,00,01,00,01,01#",
             fan_raw, low_stage_raw, off_delay_raw);
    std::string s = buf;
    rx_.clear();
    rx_.append(reinterpret_cast<const uint8_t *>(s.data()), s.size());
    kind_ = SETTINGS_FURNACE;
    finish_read_(true);
  }

  void load_system_settings(uint8_t algo_raw = 1, uint8_t cfs_raw = 1) {
    char buf[256];
    snprintf(buf, sizeof(buf),
             "51,01,03,01,B1,FF,1E,00,04,00,%02X,01,05,01,20,00,04,00,28,00,3C,05,"
             "27,00,04,00,%02X,01,02,01#",
             cfs_raw, algo_raw);
    std::string s = buf;
    rx_.clear();
    rx_.append(reinterpret_cast<const uint8_t *>(s.data()), s.size());
    kind_ = SETTINGS_SYSTEM;
    finish_read_(true);
  }

  void load_outdoor_settings(uint8_t ton_raw = 0x1E, uint8_t profile_raw = 4) {
    char buf[256];
    snprintf(buf, sizeof(buf),
             "54,01,03,01,B1,FF,01,00,04,00,%02X,0A,3C,01,31,00,04,00,01,00,04,01,"
             "32,00,04,00,C8,B4,DC,04,33,00,04,00,%02X,01,04,01#",
             ton_raw, profile_raw);
    std::string s = buf;
    rx_.clear();
    rx_.append(reinterpret_cast<const uint8_t *>(s.data()), s.size());
    kind_ = SETTINGS_OUTDOOR;
    finish_read_(true);
  }

  void board_ack() {
    const std::string ack = "52,01,03,01,B2,FF,00#";
    rx_.clear();
    rx_.append(reinterpret_cast<const uint8_t *>(ack.data()), ack.size());
    writing_ = false;
    busy_ = true;
    finish_setting_write_command_();
  }

  void finish_write_chunks() {
    esp_ble_gattc_cb_param_t param{};
    param.write.handle = 0;
    while (writing_) gattc_event_handler(ESP_GATTC_WRITE_CHAR_EVT, 0, &param);
  }
};

int main() {
  fake_millis = 1000;
  SettingReceiver r;
  esphome::text_sensor::TextSensor write_status_sensor;
  esphome::sensor::Sensor fan_sensor, off_delay_sensor, low_stage_sensor;

  r.set_text_sensor(10, &write_status_sensor);
  r.set_sensor(22, &fan_sensor);
  r.set_sensor(25, &off_delay_sensor);
  r.set_sensor(21, &low_stage_sensor);

  r.set_setting_write_control(true);
  r.setup();
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "Idle");

  // 1. Validation rejection
  r.request_write_constant_fan_airflow_(25.0f);
  assert(write_status_sensor.state.find("Write refused") != std::string::npos);

  r.request_write_gas_heat_blower_off_delay_(45.0f);
  assert(write_status_sensor.state.find("Write refused") != std::string::npos);

  r.request_write_gas_heat_low_stage_airflow_(90.0f);
  assert(write_status_sensor.state.find("Write refused") != std::string::npos);

  // 1b. BLE not ready: refused through the status text, phase stays IDLE;
  //     a second identical refusal forces a state transition so HA last_reported advances.
  r.request_write_setting_raw_(0x52, 0x01, 0x50);
  assert(write_status_sensor.state == "Write refused: BLE connection not ready or model unsupported for controls");
  const uint32_t before_repeat = write_status_sensor.publish_count;
  r.request_write_setting_raw_(0x52, 0x01, 0x50);
  assert(write_status_sensor.publish_count == before_repeat + 2);
  assert(write_status_sensor.state == "Write refused: BLE connection not ready or model unsupported for controls");
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);

  // 2. Ready the connection and load baseline settings (30% fan, 90s delay, 70% low stage)
  r.ready();
  r.detected_model_ = "AMVC96TEST0000";
  r.request_write_setting_raw_(0x52, 0x01, 0x50);
  assert(write_status_sensor.state == "Write refused: BLE connection not ready or model unsupported for controls");
  r.detected_model_ = "GMVC801005CNAD";
  r.load_furnace_settings(0x3C, 0x5A, 0x8C);
  assert(fan_sensor.state == 30.0f);
  assert(off_delay_sensor.state == 90.0f);
  assert(low_stage_sensor.state == 70.0f);

  // 3. Rejection when requested value already matches current setting
  r.request_write_constant_fan_airflow_(30.0f);
  assert(write_status_sensor.state == "Write refused: requested value already matches current setting");

  r.request_write_gas_heat_blower_off_delay_(90.0f);
  assert(write_status_sensor.state == "Write refused: requested value already matches current setting");

  r.request_write_gas_heat_low_stage_airflow_(70.0f);
  assert(write_status_sensor.state == "Write refused: requested value already matches current setting");

  // 4. Precondition rejection: heating mode active (mode 48)
  r.status(48, 1278, 100);
  r.request_write_constant_fan_airflow_(40.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::PREFLIGHT);
  r.process_setting_write_status_(true);
  assert(r.setting_write_phase_ == SettingWritePhase::ERROR);
  assert(write_status_sensor.state == "Write refused: furnace not safely idle");

  // 5. Successful Constant Fan Airflow write: 30% -> 40% (0x3C -> 0x50),
  //    started straight from the ERROR left by step 4 (no reset or reboot)
  assert(r.setting_write_phase_ == SettingWritePhase::ERROR);
  r.status(1, 0, 0, {{0, 0, 0, 0}});  // Idle/Off, 0 CFM, 0 demand, all inputs 0
  r.request_write_constant_fan_airflow_(40.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  std::string tx_str(r.tx_.begin(), r.tx_.end());
  assert(tx_str == "03,01,52,01,32,00,01,00,50#");

  r.finish_write_chunks();
  r.board_ack();
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);
  assert(r.next_kind_ == SettingReceiver::SETTINGS_FURNACE);

  // Board readback returns 0x50 (40%)
  r.load_furnace_settings(0x50, 0x5A, 0x8C);
  assert(fan_sensor.state == 40.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "Constant Fan Airflow updated to 40% and verified");

  // 6. Successful Gas Heat Blower Off Delay write: 90s -> 120s (0x5A -> 0x78)
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_gas_heat_blower_off_delay_(120.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  std::string tx_off_delay(r.tx_.begin(), r.tx_.end());
  assert(tx_off_delay == "03,01,52,01,32,00,0C,00,78#");

  r.finish_write_chunks();
  r.board_ack();
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);

  // Board readback returns 0x78 (120s)
  r.load_furnace_settings(0x50, 0x78, 0x8C);
  assert(off_delay_sensor.state == 120.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "Gas Heat Blower Off Delay updated to 120s and verified");

  // 7. Successful Low-Stage Gas Heat Airflow write: 70% -> 65% (0x8C -> 0x82)
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_gas_heat_low_stage_airflow_(65.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  std::string tx_low_stage(r.tx_.begin(), r.tx_.end());
  assert(tx_low_stage == "03,01,52,01,32,00,07,00,82#");

  r.finish_write_chunks();
  r.board_ack();
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);

  // Board readback returns 0x82 (65%)
  r.load_furnace_settings(0x50, 0x78, 0x82);
  assert(low_stage_sensor.state == 65.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "Low-Stage Gas Heat Airflow updated to 65% and verified");

  // 8. Readback mismatch detection
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_constant_fan_airflow_(50.0f);  // target 0x64
  r.finish_write_chunks();
  r.board_ack();
  // Board replies with old value 0x50 instead of 0x64
  r.load_furnace_settings(0x50, 0x78, 0x82);
  assert(r.setting_write_phase_ == SettingWritePhase::ERROR);
  assert(write_status_sensor.state == "Readback verification mismatch for Constant Fan Airflow");

  // 9. Timeout detection on missing ACK, started from the step 8 ERROR
  assert(r.setting_write_phase_ == SettingWritePhase::ERROR);
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_gas_heat_blower_off_delay_(150.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  r.finish_write_chunks();
  fake_millis += 7000;
  r.loop();
  assert(r.setting_write_phase_ == SettingWritePhase::ERROR);
  assert(write_status_sensor.state == "Board ACK timeout on setting write");
  assert(!r.busy_ && !r.setting_write_command_waiting_);

  // 10. Successful High-Stage Gas Heat Airflow write: 87% (target raw 0xAE),
  //     started from the step 9 ERROR
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_gas_heat_high_stage_airflow_(87.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  std::string tx_high_stage(r.tx_.begin(), r.tx_.end());
  assert(tx_high_stage == "03,01,52,01,32,00,04,00,AE#");
  r.finish_write_chunks();
  r.board_ack();
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);
  // Board readback returns raw 0xAE (87%)
  char buf_high[256];
  snprintf(buf_high, sizeof(buf_high),
           "52,01,03,01,B1,FF,01,00,04,00,50,3C,C8,14,03,00,04,00,C8,B4,DC,CC,"
           "04,00,04,00,AE,A2,B4,02,07,00,04,00,82,6E,AA,02,0B,00,04,00,1E,05,1E,05,"
           "0C,00,04,00,78,1E,B4,1E,12,00,04,00,02,01,02,01,13,00,04,00,01,00,01,01,"
           "0F,00,04,00,01,00,01,01#");
  std::string s_high = buf_high;
  r.rx_.clear();
  r.rx_.append(reinterpret_cast<const uint8_t *>(s_high.data()), s_high.size());
  r.kind_ = SettingReceiver::SETTINGS_FURNACE;
  r.finish_read_(true);
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "High-Stage Gas Heat Airflow updated to 87% and verified");

  // 10b. A second request while one is in flight is refused without touching
  //      the first write (phase, target, id and spec), which then completes.
  r.status(1, 0, 0, {{0, 0, 0, 0}});
  r.request_write_constant_fan_airflow_(60.0f);  // target 0x78
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  const auto *spec_in_flight = r.pending_setting_spec_;
  const auto id_in_flight = r.pending_setting_id_;
  r.request_write_gas_heat_low_stage_airflow_(60.0f);
  assert(write_status_sensor.state == "Write refused: another setting write is in progress");
  r.request_write_setting_raw_(0x52, 0x01, 0x64);
  assert(write_status_sensor.state == "Write refused: another setting write is in progress");
  assert(r.setting_write_phase_ == SettingWritePhase::WAIT_WRITE_ACK);
  assert(r.pending_setting_target_raw_ == 0x78);
  assert(r.pending_setting_spec_ == spec_in_flight);
  assert(r.pending_setting_id_ == id_in_flight);
  r.finish_write_chunks();
  r.board_ack();
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);
  r.request_write_gas_heat_blower_off_delay_(60.0f);
  assert(r.setting_write_phase_ == SettingWritePhase::VERIFY_READBACK);
  r.load_furnace_settings(0x78, 0x78, 0x82);
  assert(r.setting_write_phase_ == SettingWritePhase::IDLE);
  assert(write_status_sensor.state == "Constant Fan Airflow updated to 60% and verified");

  // Raw service cannot reach the formerly exposed system/outdoor settings.
  r.request_write_setting_raw_(0x51, 0x27, 2);
  assert(write_status_sensor.state == "Write refused: Setting is not in verified allowlist");
  r.request_write_setting_raw_(0x54, 0x01, 35);
  assert(write_status_sensor.state == "Write refused: Setting is not in verified allowlist");
  r.request_write_setting_raw_(0x152, 0x01, 0x50);
  assert(write_status_sensor.state == "Write refused: register address is out of range");

  std::cout << "PASS: native setting write state machine, bounds checking, precondition safety, frame encoding, readback verification, mismatch detection, and ACK timeout, recovery after ERROR, busy refusal\n";
  return 0;
}
