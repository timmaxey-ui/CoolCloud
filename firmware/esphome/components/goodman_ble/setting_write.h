#pragma once

#include <cmath>
#include <cstdint>
#include <string>
#include "fan_run.h"

namespace esphome { namespace goodman_ble {

enum class SettingWritePhase : uint8_t {
  DISABLED,
  IDLE,
  PREFLIGHT,
  WAIT_WRITE_ACK,
  VERIFY_READBACK,
  ERROR,
};

enum class SettingId : uint8_t {
  NONE = 0x00,
  CONSTANT_FAN_AIRFLOW = 0x01,       // 52:01, 30-100%, step 10%, raw = percent * 2 (0x3C..0xC8)
  GAS_HEAT_HIGH_STAGE_AIRFLOW = 0x04,// 52:04, 81-90%, step 1%, raw = percent * 2 (0xA2..0xB4)
  GAS_HEAT_LOW_STAGE_AIRFLOW = 0x07, // 52:07, 55-85%, step 1%, raw = percent * 2 (0x6E..0xAA)
  GAS_HEAT_BLOWER_OFF_DELAY = 0x0C,  // 52:0C, 30-180 s, step 30 s, raw = seconds (0x1E..0xB4)
};

struct SettingWriteSpec {
  uint8_t table;
  uint8_t id;
  uint8_t min_raw;
  uint8_t max_raw;
  uint8_t step_raw;
  const char *name;
};

inline const SettingWriteSpec *find_setting_write_spec(uint8_t table, uint8_t id) {
  static constexpr SettingWriteSpec SPECS[] = {
    // Only settings exposed as writeable by the GMVC80 Home Assistant profile.
    {0x52, 0x01, 0x3C, 0xC8, 0x14, "Constant Fan Airflow"},
    {0x52, 0x03, 0xB4, 0xDC, 0x04, "Gas Heat Airflow Trim"},
    {0x52, 0x04, 0xA2, 0xB4, 0x02, "High-Stage Gas Heat Airflow"},
    {0x52, 0x07, 0x6E, 0xAA, 0x02, "Low-Stage Gas Heat Airflow"},
    {0x52, 0x0C, 0x1E, 0xB4, 0x1E, "Gas Heat Blower Off Delay"},
  };
  for (const auto &spec : SPECS) {
    if (spec.table == table && spec.id == id) return &spec;
  }
  return nullptr;
}

inline const SettingWriteSpec *get_setting_write_spec(SettingId id) {
  switch (id) {
    case SettingId::CONSTANT_FAN_AIRFLOW: return find_setting_write_spec(0x52, 0x01);
    case SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW: return find_setting_write_spec(0x52, 0x04);
    case SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW: return find_setting_write_spec(0x52, 0x07);
    case SettingId::GAS_HEAT_BLOWER_OFF_DELAY: return find_setting_write_spec(0x52, 0x0C);
    default: return nullptr;
  }
}

inline bool validate_setting_raw(uint8_t table, uint8_t id, int raw_val, const SettingWriteSpec *&out_spec, std::string &error) {
  out_spec = find_setting_write_spec(table, id);
  if (!out_spec) {
    error = "Setting is not in verified allowlist";
    return false;
  }
  if (raw_val < out_spec->min_raw || raw_val > out_spec->max_raw) {
    error = "Value outside board limits";
    return false;
  }
  if ((raw_val - out_spec->min_raw) % out_spec->step_raw != 0) {
    error = "Value not aligned to board step";
    return false;
  }
  return true;
}

inline bool validate_setting_request(SettingId id, float value, uint8_t &target_raw, std::string &error) {
  const SettingWriteSpec *spec = get_setting_write_spec(id);
  if (!spec) {
    error = "Invalid or unmapped setting ID";
    return false;
  }

  int raw_int = 0;
  switch (id) {
    case SettingId::CONSTANT_FAN_AIRFLOW: {
      int p = static_cast<int>(std::round(value));
      if (p < 30 || p > 100 || (p % 10 != 0)) {
        error = "Constant fan airflow must be 30% to 100% in 10% steps";
        return false;
      }
      raw_int = p * 2;
      break;
    }
    case SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW: {
      int p = static_cast<int>(std::round(value));
      if (p < 81 || p > 90) {
        error = "High-stage airflow must be 81% to 90% in 1% steps";
        return false;
      }
      raw_int = p * 2;
      break;
    }
    case SettingId::GAS_HEAT_BLOWER_OFF_DELAY: {
      int s = static_cast<int>(std::round(value));
      if (s < 30 || s > 180 || (s % 30 != 0)) {
        error = "Blower off delay must be 30 to 180 seconds in 30 s steps";
        return false;
      }
      raw_int = s;
      break;
    }
    case SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW: {
      int p = static_cast<int>(std::round(value));
      if (p < 55 || p > 85) {
        error = "Low-stage airflow must be 55% to 85% in 1% steps";
        return false;
      }
      raw_int = p * 2;
      break;
    }
    default:
      error = "Unsupported setting";
      return false;
  }

  if (raw_int < spec->min_raw || raw_int > spec->max_raw) {
    error = "Value outside board limits";
    return false;
  }
  if ((raw_int - spec->min_raw) % spec->step_raw != 0) {
    error = "Value not aligned to board step";
    return false;
  }

  target_raw = static_cast<uint8_t>(raw_int);
  return true;
}

inline bool setting_write_preconditions(const FanStatus &s) {
  return fan_start_preconditions(s);
}

}}  // namespace esphome::goodman_ble
