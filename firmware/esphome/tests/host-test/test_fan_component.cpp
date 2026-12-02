#include "goodman_ble.h"
#include "fixtures.h"
#include <cassert>
#include <iostream>
using namespace esphome::goodman_ble;

class Receiver : public GoodmanBLE {
 public:
  using GoodmanBLE::setup;
  using GoodmanBLE::gattc_event_handler;
  using GoodmanBLE::request_fan_initialize_;
  using GoodmanBLE::request_fan_start_;
  using GoodmanBLE::request_fan_stop_;
  using GoodmanBLE::process_fan_status_;
  using GoodmanBLE::finish_fan_command_;
  using GoodmanBLE::finish_read_;
  using GoodmanBLE::SETTINGS_OUTDOOR;
  using GoodmanBLE::LONG_STATUS;
  using GoodmanBLE::STATUS;
  using GoodmanBLE::kind_;
  using GoodmanBLE::next_kind_;
  using GoodmanBLE::retry_pending_;
  using GoodmanBLE::retry_count_;
  using GoodmanBLE::consecutive_status_failures_;
  using GoodmanBLE::busy_;
  using GoodmanBLE::rx_;
  using GoodmanBLE::set_fan_run_control;
  using GoodmanBLE::set_enabled;
  using GoodmanBLE::loop;
  using GoodmanBLE::fan_phase_;
  using GoodmanBLE::fan_marker_armed_;
  using GoodmanBLE::fan_storage_ready_;
  using GoodmanBLE::fan_command_;
  using GoodmanBLE::fan_command_waiting_;
  using GoodmanBLE::fan_deadline_;
  using GoodmanBLE::fan_percent_;
  using GoodmanBLE::fan_minutes_;
  using GoodmanBLE::fan_stop_attempts_;
  using GoodmanBLE::fan_run_control_enabled_;
  using GoodmanBLE::tx_;
  using GoodmanBLE::tx_offset_;
  using GoodmanBLE::next_at_;
  using GoodmanBLE::reconnect_at_;
  using GoodmanBLE::cooldown_released_;
  using GoodmanBLE::status_mode_code_;
  using GoodmanBLE::status_inputs_;
  using GoodmanBLE::status_demand_raw_;
  using GoodmanBLE::status_airflow_cfm_;
  using GoodmanBLE::last_status_;
  using GoodmanBLE::verified_;
  using GoodmanBLE::detected_model_;
  using GoodmanBLE::enabled_;
  using GoodmanBLE::subscribed_;
  using GoodmanBLE::writing_;
  void ready() {
    enabled_ = subscribed_ = verified_ = true;
    detected_model_ = "GMVC801005CNAD";
    reconnect_at_ = 0; cooldown_released_ = true;
    parent()->set_enabled(true); parent()->set_auto_connect(true);
  }
  void status(uint8_t mode, uint32_t airflow, uint32_t demand = 0,
              std::array<uint8_t,4> inputs = {{0,0,0,0}}) {
    status_mode_code_ = mode; status_airflow_cfm_ = airflow;
    status_demand_raw_ = demand; status_inputs_ = inputs;
    verified_ = true; last_status_ = fake_millis;
  }
  void protocol_ack() {
    const std::string ack = "51,01,03,01,21,FF,00#";
    rx_.clear(); rx_.append(reinterpret_cast<const uint8_t *>(ack.data()), ack.size());
    writing_ = false; busy_ = true; finish_fan_command_();
  }
  void finish_write_chunks() {
    esp_ble_gattc_cb_param_t param{}; param.write.handle = 0;
    while (writing_) gattc_event_handler(ESP_GATTC_WRITE_CHAR_EVT, 0, &param);
  }
};

int main() {
  fake_preferences_store.clear();
  fake_preferences_sync_ok = true; fake_preferences_save_ok = true;
  fake_millis = 1000;

  // Missing persistent state fails closed. Initialization requires a fresh,
  // verified non-fan state and a successful preferences sync.
  Receiver cold; cold.set_fan_run_control(true); cold.setup();
  assert(cold.fan_phase_ == FanRunPhase::UNINITIALIZED && !cold.fan_storage_ready_);
  cold.ready();
  cold.detected_model_ = "AMVC96TEST0000";
  cold.request_fan_initialize_();
  assert(cold.fan_phase_ == FanRunPhase::UNINITIALIZED);
  cold.detected_model_ = "GMVC801005CNAD";
  cold.request_fan_initialize_();
  assert(cold.fan_phase_ == FanRunPhase::INITIALIZE_PREFLIGHT);
  cold.status(48, 660); cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::UNINITIALIZED && !cold.fan_storage_ready_);
  cold.request_fan_initialize_(); cold.status(1, 660); cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::UNINITIALIZED && !cold.fan_storage_ready_);
  cold.request_fan_initialize_(); cold.status(1, 0);
  fake_preferences_sync_ok = false; cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::UNINITIALIZED && !cold.fan_storage_ready_);
  fake_preferences_sync_ok = true; cold.request_fan_initialize_(); cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::IDLE && cold.fan_storage_ready_);

  cold.detected_model_ = "AMVC96TEST0000";
  cold.request_fan_start_(30, 1);
  assert(cold.fan_phase_ == FanRunPhase::IDLE && !cold.fan_marker_armed_);
  cold.detected_model_ = "GMVC801005CNAD";

  // Sync failure while arming prevents any START bytes. A successful durable
  // arm precedes the single START frame and its first acknowledged 20-byte chunk.
  fake_gatt_write_chunks.clear();
  cold.request_fan_start_(30, 1); cold.status(1, 0);
  fake_preferences_sync_ok = false; cold.process_fan_status_(true);
  assert(!cold.fan_marker_armed_ && !cold.fan_command_waiting_);
  fake_preferences_sync_ok = true; cold.request_fan_start_(30, 1); cold.status(1, 0);
  cold.process_fan_status_(true);
  assert(cold.fan_marker_armed_ && cold.fan_command_ == FanCommand::START);
  assert(cold.fan_phase_ == FanRunPhase::WAIT_START_ACK && cold.tx_offset_ == 20);
  assert(std::string(cold.tx_.begin(), cold.tx_.end()) ==
         "03,01,52,01,01,00,01,00,01,02,00,FA,03,00,3C#");
  cold.finish_write_chunks();
  assert(fake_gatt_write_chunks.size() == 3);
  assert(fake_gatt_write_chunks[0].size() == 20 && fake_gatt_write_chunks[1].size() == 20 &&
         fake_gatt_write_chunks[2].size() == 5);
  cold.protocol_ack();
  assert(cold.fan_phase_ == FanRunPhase::VERIFY_START);
  cold.status(2, 660); cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::RUNNING && cold.fan_deadline_ == fake_millis + 60000);

  // The deadline is checked before the normal scheduled-poll wait.
  cold.next_at_ = cold.fan_deadline_ + 10000;
  fake_millis = cold.fan_deadline_;
  cold.loop();
  assert(cold.fan_phase_ == FanRunPhase::STOP_QUEUED && cold.next_at_ == fake_millis);

  // STOP is only sent when a fresh status still reports mode 2; known non-2
  // status clears the marker and reports blower rundown without claiming zero CFM.
  fake_gatt_write_chunks.clear();
  cold.status(2, 660); cold.process_fan_status_(true);
  assert(cold.fan_command_ == FanCommand::STOP && cold.fan_phase_ == FanRunPhase::WAIT_STOP_ACK);
  assert(std::string(cold.tx_.begin(), cold.tx_.end()) == "03,01,52,01,01,00,01,00,01,03,00,00#");
  const uint8_t stop_attempts = cold.fan_stop_attempts_;
  cold.request_fan_stop_();
  assert(cold.fan_phase_ == FanRunPhase::WAIT_STOP_ACK && cold.fan_stop_attempts_ == stop_attempts);
  cold.finish_write_chunks();
  assert(fake_gatt_write_chunks.size() == 2 && fake_gatt_write_chunks[0].size() == 20 &&
         fake_gatt_write_chunks[1].size() == 16);
  cold.protocol_ack(); assert(cold.fan_phase_ == FanRunPhase::VERIFY_STOP);
  cold.status(1, 500); cold.process_fan_status_(true);
  assert(!cold.fan_marker_armed_ && cold.fan_phase_ == FanRunPhase::RUNDOWN);
  cold.status(1, 0); cold.process_fan_status_(true);
  assert(cold.fan_phase_ == FanRunPhase::IDLE);

  // Reboot with an armed marker enters recovery and never resumes START.
  auto marker = make_fan_marker(true, 30, 1);
  fake_preferences_store[0x47464E52] = std::vector<uint8_t>(sizeof(marker));
  std::memcpy(fake_preferences_store[0x47464E52].data(), &marker, sizeof(marker));
  Receiver rebooted; rebooted.set_fan_run_control(true); rebooted.setup(); rebooted.ready();
  assert(rebooted.fan_phase_ == FanRunPhase::RECOVERY && rebooted.fan_marker_armed_);
  rebooted.status(2, 660); rebooted.process_fan_status_(true);
  assert(rebooted.fan_command_ == FanCommand::STOP && rebooted.fan_marker_armed_);
  rebooted.status(48, 1200, 100); rebooted.process_fan_status_(true);
  assert(rebooted.fan_command_ == FanCommand::STOP && rebooted.fan_marker_armed_);

  // Removing the opt-in flag does not strand an armed run: startup keeps the
  // receiver enabled for recovery but does not re-enable the public write API.
  Receiver rollback; rollback.set_fan_run_control(false); rollback.setup();
  assert(!rollback.fan_run_control_enabled_ && rollback.fan_phase_ == FanRunPhase::RECOVERY);
  assert(rollback.enabled_);
  rollback.set_enabled(false);
  assert(rollback.enabled_);
  rollback.ready();
  rollback.status(2, 660); rollback.process_fan_status_(true);
  assert(rollback.fan_command_ == FanCommand::STOP && rollback.fan_marker_armed_);

  marker.checksum ^= 0x1;
  std::memcpy(fake_preferences_store[0x47464E52].data(), &marker, sizeof(marker));
  Receiver corrupt; corrupt.set_fan_run_control(false); corrupt.setup(); corrupt.ready();
  assert(corrupt.fan_phase_ == FanRunPhase::RECOVERY && corrupt.fan_marker_armed_ && corrupt.enabled_);
  corrupt.status(1, 0); corrupt.process_fan_status_(true);
  assert(!corrupt.fan_marker_armed_ && corrupt.fan_phase_ == FanRunPhase::IDLE);

  auto call_marker = make_fan_marker(true, 30, 1);
  std::memcpy(fake_preferences_store[0x47464E52].data(), &call_marker, sizeof(call_marker));
  Receiver call_arrival; call_arrival.set_fan_run_control(false); call_arrival.setup(); call_arrival.ready();
  call_arrival.status(48, 1200, 100); call_arrival.process_fan_status_(true);
  assert(!call_arrival.fan_marker_armed_ && call_arrival.fan_command_ == FanCommand::NONE);

  std::memcpy(fake_preferences_store[0x47464E52].data(), &call_marker, sizeof(call_marker));
  Receiver unknown_mode; unknown_mode.set_fan_run_control(false); unknown_mode.setup(); unknown_mode.ready();
  unknown_mode.status(3, 1000); unknown_mode.process_fan_status_(true);
  assert(unknown_mode.fan_marker_armed_ && unknown_mode.fan_phase_ == FanRunPhase::RECOVERY &&
         unknown_mode.fan_command_ == FanCommand::NONE);
  unknown_mode.fan_phase_ = FanRunPhase::RUNNING;
  unknown_mode.status(3, 1000); unknown_mode.process_fan_status_(true);
  assert(unknown_mode.fan_marker_armed_ && unknown_mode.fan_phase_ == FanRunPhase::RECOVERY);
  unknown_mode.status(48, 1200, 100); unknown_mode.process_fan_status_(true);
  assert(!unknown_mode.fan_marker_armed_ && unknown_mode.fan_phase_ == FanRunPhase::RUNDOWN);

  // The live board stayed Idle for about 13 seconds after START ACK, then
  // entered mode 2. Early Idle and one failed read must not clear the marker.
  auto idle_marker_before_ramp = make_fan_marker(false, 0, 0);
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker_before_ramp,
              sizeof(idle_marker_before_ramp));
  Receiver delayed_start; delayed_start.set_fan_run_control(true); delayed_start.setup();
  delayed_start.ready(); delayed_start.request_fan_start_(30, 1);
  delayed_start.status(1, 0); delayed_start.process_fan_status_(true);
  assert(delayed_start.fan_marker_armed_ && delayed_start.fan_phase_ == FanRunPhase::WAIT_START_ACK);
  delayed_start.protocol_ack();
  const uint32_t start_deadline = delayed_start.fan_deadline_;
  delayed_start.status(1, 0); delayed_start.process_fan_status_(true);
  assert(delayed_start.fan_marker_armed_ && delayed_start.fan_phase_ == FanRunPhase::VERIFY_START);
  delayed_start.process_fan_status_(false);
  assert(delayed_start.fan_marker_armed_ && delayed_start.fan_phase_ == FanRunPhase::VERIFY_START);
  fake_millis += 13000;
  delayed_start.status(2, 0); delayed_start.process_fan_status_(true);
  assert(delayed_start.fan_marker_armed_ && delayed_start.fan_phase_ == FanRunPhase::VERIFY_START);
  fake_millis += 5000;
  delayed_start.status(2, 660); delayed_start.process_fan_status_(true);
  assert(delayed_start.fan_marker_armed_ && delayed_start.fan_phase_ == FanRunPhase::RUNNING);
  assert(delayed_start.fan_deadline_ == start_deadline);

  // Stop during ramp waits for mode 2 rather than treating an early Idle
  // read as a completed stop. When mode 2 arrives it sends STOP, not START.
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker_before_ramp,
              sizeof(idle_marker_before_ramp));
  Receiver stop_during_ramp; stop_during_ramp.set_fan_run_control(true); stop_during_ramp.setup();
  stop_during_ramp.ready(); stop_during_ramp.request_fan_start_(30, 1);
  stop_during_ramp.status(1, 0); stop_during_ramp.process_fan_status_(true);
  stop_during_ramp.protocol_ack(); stop_during_ramp.request_fan_stop_();
  assert(stop_during_ramp.fan_phase_ == FanRunPhase::VERIFY_START);
  stop_during_ramp.status(1, 0); stop_during_ramp.process_fan_status_(true);
  assert(stop_during_ramp.fan_marker_armed_ && stop_during_ramp.fan_phase_ == FanRunPhase::VERIFY_START);
  fake_millis += 13000;
  stop_during_ramp.status(2, 660); stop_during_ramp.process_fan_status_(true);
  assert(stop_during_ramp.fan_marker_armed_ && stop_during_ramp.fan_phase_ == FanRunPhase::STOP_QUEUED);
  stop_during_ramp.status(2, 660); stop_during_ramp.process_fan_status_(true);
  assert(stop_during_ramp.fan_command_ == FanCommand::STOP &&
         stop_during_ramp.fan_phase_ == FanRunPhase::WAIT_STOP_ACK);

  // Stop during the START ACK wait also leaves the marker armed and waits
  // for a fresh mode-2 read before sending STOP.
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker_before_ramp,
              sizeof(idle_marker_before_ramp));
  Receiver stop_before_ack; stop_before_ack.set_fan_run_control(true); stop_before_ack.setup();
  stop_before_ack.ready(); stop_before_ack.request_fan_start_(30, 1);
  stop_before_ack.status(1, 0); stop_before_ack.process_fan_status_(true);
  stop_before_ack.request_fan_stop_();
  assert(stop_before_ack.fan_marker_armed_ && stop_before_ack.fan_phase_ == FanRunPhase::WAIT_START_ACK);
  stop_before_ack.protocol_ack();
  assert(stop_before_ack.fan_marker_armed_ && stop_before_ack.fan_phase_ == FanRunPhase::VERIFY_START);
  stop_before_ack.status(1, 0); stop_before_ack.process_fan_status_(true);
  assert(stop_before_ack.fan_marker_armed_ && stop_before_ack.fan_phase_ == FanRunPhase::VERIFY_START);
  fake_millis += 13000;
  stop_before_ack.status(2, 660); stop_before_ack.process_fan_status_(true);
  assert(stop_before_ack.fan_phase_ == FanRunPhase::STOP_QUEUED);

  // If the requested duration expires before mode 2 appears, retain the
  // marker and stop the first delayed mode-2 status instead of starting a timer.
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker_before_ramp,
              sizeof(idle_marker_before_ramp));
  Receiver expired_ramp; expired_ramp.set_fan_run_control(true); expired_ramp.setup();
  expired_ramp.ready(); expired_ramp.request_fan_start_(30, 1);
  expired_ramp.status(1, 0); expired_ramp.process_fan_status_(true);
  expired_ramp.protocol_ack();
  fake_millis = expired_ramp.fan_deadline_;
  expired_ramp.status(1, 0); expired_ramp.process_fan_status_(true);
  assert(expired_ramp.fan_marker_armed_ && expired_ramp.fan_phase_ == FanRunPhase::VERIFY_START);
  expired_ramp.status(2, 660); expired_ramp.process_fan_status_(true);
  assert(expired_ramp.fan_marker_armed_ && expired_ramp.fan_phase_ == FanRunPhase::STOP_QUEUED);

  // Mode 2 with zero airflow is given a bounded ramp window. If airflow
  // never arrives within 45 seconds of START, queue STOP and keep the marker.
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker_before_ramp,
              sizeof(idle_marker_before_ramp));
  Receiver no_airflow; no_airflow.set_fan_run_control(true); no_airflow.setup();
  no_airflow.ready(); no_airflow.request_fan_start_(30, 1);
  no_airflow.status(1, 0); no_airflow.process_fan_status_(true);
  no_airflow.protocol_ack();
  fake_millis = no_airflow.fan_deadline_ - 15000U;
  no_airflow.status(2, 0); no_airflow.process_fan_status_(true);
  assert(no_airflow.fan_marker_armed_ && no_airflow.fan_phase_ == FanRunPhase::STOP_QUEUED);

  fake_preferences_store[0x47464E52] = std::vector<uint8_t>(sizeof(FanRunMarker));
  auto idle_marker = make_fan_marker(false, 0, 0);
  std::memcpy(fake_preferences_store[0x47464E52].data(), &idle_marker, sizeof(idle_marker));
  fake_millis = UINT32_MAX - 30000U;
  Receiver wrap_timer; wrap_timer.set_fan_run_control(true); wrap_timer.setup(); wrap_timer.ready();
  wrap_timer.request_fan_start_(30, 1); wrap_timer.status(1, 0); wrap_timer.process_fan_status_(true);
  wrap_timer.protocol_ack(); wrap_timer.status(2, 660); wrap_timer.process_fan_status_(true);
  assert(wrap_timer.fan_phase_ == FanRunPhase::RUNNING &&
         wrap_timer.fan_deadline_ == uint32_t(fake_millis + 60000U));
  wrap_timer.next_at_ = wrap_timer.fan_deadline_ + 5000U;
  fake_millis = wrap_timer.fan_deadline_; wrap_timer.loop();
  assert(wrap_timer.fan_phase_ == FanRunPhase::STOP_QUEUED);

  Receiver priority; priority.set_fan_run_control(true); priority.ready();
  priority.fan_storage_ready_ = true; priority.fan_phase_ = FanRunPhase::IDLE; priority.status(1, 0);
  priority.kind_ = Receiver::SETTINGS_OUTDOOR; priority.busy_ = true; priority.rx_.clear();
  priority.rx_.append(reinterpret_cast<const uint8_t *>(settings_outdoor.data()), settings_outdoor.size());
  priority.request_fan_start_(30, 1);
  priority.finish_read_(true);
  assert(priority.fan_phase_ == FanRunPhase::PREFLIGHT && priority.next_kind_ == Receiver::STATUS);

  Receiver preempt_retry; preempt_retry.set_fan_run_control(true); preempt_retry.ready();
  preempt_retry.fan_storage_ready_ = true; preempt_retry.fan_phase_ = FanRunPhase::PREFLIGHT;
  preempt_retry.kind_ = Receiver::LONG_STATUS; preempt_retry.busy_ = true;
  preempt_retry.finish_read_(false);
  assert(preempt_retry.next_kind_ == Receiver::STATUS && !preempt_retry.retry_pending_ &&
         preempt_retry.retry_count_ == 0);

  Receiver retry_status; retry_status.set_fan_run_control(true); retry_status.ready();
  retry_status.fan_phase_ = FanRunPhase::PREFLIGHT; retry_status.next_kind_ = Receiver::STATUS;
  retry_status.retry_pending_ = true; retry_status.retry_count_ = 1; retry_status.next_at_ = fake_millis;
  retry_status.loop();
  assert(retry_status.busy_ && retry_status.kind_ == Receiver::STATUS &&
         retry_status.retry_count_ == 1 && !retry_status.retry_pending_);

  Receiver escalation; escalation.set_fan_run_control(true); escalation.ready();
  escalation.fan_phase_ = FanRunPhase::PREFLIGHT; escalation.next_kind_ = Receiver::STATUS;
  for (int transaction = 0; transaction < 3; ++transaction) {
    escalation.loop(); assert(escalation.busy_ && escalation.kind_ == Receiver::STATUS);
    for (int attempt = 0; attempt < 3; ++attempt) {
      escalation.finish_read_(false);
      if (attempt == 2 && transaction < 2)
        assert(escalation.next_at_ == uint32_t(fake_millis + 2000));
      if (attempt < 2) {
        fake_millis = escalation.next_at_;
        escalation.loop(); assert(escalation.busy_ && escalation.kind_ == Receiver::STATUS);
      }
    }
    if (transaction < 2) {
      assert(escalation.consecutive_status_failures_ == transaction + 1);
      fake_millis = escalation.next_at_;
    }
  }
  assert(!escalation.parent()->enabled && escalation.consecutive_status_failures_ == 0);

  std::cout << "PASS: native fan-run persistence, preflight, chunked command framing, ACK, timer, stop verification, rundown and reboot recovery\n";
}
