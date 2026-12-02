#pragma once

#include <array>
#include <cstdint>

namespace esphome { namespace goodman_ble {

enum class FanRunPhase : uint8_t {
  DISABLED,
  UNINITIALIZED,
  IDLE,
  INITIALIZE_PREFLIGHT,
  PREFLIGHT,
  START_TX,
  WAIT_START_ACK,
  VERIFY_START,
  RUNNING,
  STOP_QUEUED,
  STOP_TX,
  WAIT_STOP_ACK,
  VERIFY_STOP,
  RECOVERY,
  RUNDOWN,
  ERROR,
};

enum class FanCommand : uint8_t { NONE, START, STOP };

struct FanStatus {
  bool valid{false};
  bool model_verified{false};
  uint32_t age_ms{UINT32_MAX};
  uint8_t mode{0};
  std::array<uint8_t, 4> inputs{};  // W, Y, G, DH/Y2; 0=off, 1=call
  uint32_t demand_percent_x2{UINT32_MAX};
  uint32_t airflow_cfm{UINT32_MAX};
};

static constexpr uint32_t MAX_PLAUSIBLE_AIRFLOW_CFM = 5000;

inline bool valid_fan_request(int percent, int minutes) {
  return percent >= 20 && percent <= 100 && percent % 5 == 0 && minutes >= 1 && minutes <= 30;
}

struct FanRunMarker {
  uint32_t magic;
  uint8_t version;
  uint8_t armed;
  uint8_t percent;
  uint8_t minutes;
  uint32_t checksum;
};

inline uint32_t fan_marker_checksum(const FanRunMarker &m) {
  return m.magic ^ (uint32_t(m.version) << 24) ^ (uint32_t(m.armed) << 16) ^
         (uint32_t(m.percent) << 8) ^ uint32_t(m.minutes) ^ 0xA57E19C3;
}

inline bool valid_fan_marker(const FanRunMarker &m) {
  return m.magic == 0x47464E52 && m.version == 1 && m.armed <= 1 &&
         (!m.armed || valid_fan_request(m.percent, m.minutes)) && m.checksum == fan_marker_checksum(m);
}

inline FanRunMarker make_fan_marker(bool armed, uint8_t percent, uint8_t minutes) {
  FanRunMarker m{0x47464E52, 1, static_cast<uint8_t>(armed), percent, minutes, 0};
  m.checksum = fan_marker_checksum(m);
  return m;
}

inline bool fan_start_preconditions(const FanStatus &s) {
  if (!s.valid || !s.model_verified || s.age_ms > 15000 || s.mode != 1 ||
      s.demand_percent_x2 != 0 || s.airflow_cfm != 0) return false;
  for (uint8_t input : s.inputs) if (input != 0) return false;
  return true;
}

inline bool fan_run_confirmed(const FanStatus &s) {
  return s.valid && s.model_verified && s.age_ms <= 15000 && s.mode == 2 &&
         s.airflow_cfm > 0 && s.airflow_cfm <= MAX_PLAUSIBLE_AIRFLOW_CFM;
}

inline bool fan_stop_confirmed(const FanStatus &s) {
  return s.valid && s.model_verified && s.age_ms <= 15000 &&
         (s.mode == 1 || s.mode == 48 || s.mode == 49);
}

inline bool fan_command_ack(const std::array<uint8_t, 7> &v) {
  static constexpr std::array<uint8_t, 7> expected{{0x51, 0x01, 0x03, 0x01, 0x21, 0xFF, 0x00}};
  return v == expected;
}

}}  // namespace esphome::goodman_ble
