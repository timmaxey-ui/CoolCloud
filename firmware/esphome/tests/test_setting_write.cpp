#include <cassert>
#include <iostream>
#include "setting_write.h"

using namespace esphome::goodman_ble;

int main() {
  uint8_t target_raw = 0;
  std::string error;

  // 1. Constant fan airflow validation (30% - 100%, step 10%)
  assert(validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 30.0f, target_raw, error) && target_raw == 0x3C);
  assert(validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 40.0f, target_raw, error) && target_raw == 0x50);
  assert(validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 50.0f, target_raw, error) && target_raw == 0x64);
  assert(validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 100.0f, target_raw, error) && target_raw == 0xC8);

  // Invalid constant fan values
  assert(!validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 20.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 35.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::CONSTANT_FAN_AIRFLOW, 110.0f, target_raw, error));

  // 2. Gas heat blower off delay validation (30s - 180s, step 30s)
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 30.0f, target_raw, error) && target_raw == 0x1E);
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 60.0f, target_raw, error) && target_raw == 0x3C);
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 90.0f, target_raw, error) && target_raw == 0x5A);
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 120.0f, target_raw, error) && target_raw == 0x78);
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 150.0f, target_raw, error) && target_raw == 0x96);
  assert(validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 180.0f, target_raw, error) && target_raw == 0xB4);

  // Invalid blower off delay values
  assert(!validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 15.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 45.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::GAS_HEAT_BLOWER_OFF_DELAY, 210.0f, target_raw, error));

  // 3. Low-stage gas heat airflow validation (55% - 85%, step 1%)
  assert(validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 55.0f, target_raw, error) && target_raw == 0x6E);
  assert(validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 70.0f, target_raw, error) && target_raw == 0x8C);
  assert(validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 75.0f, target_raw, error) && target_raw == 0x96);
  assert(validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 85.0f, target_raw, error) && target_raw == 0xAA);

  // Invalid low-stage airflow values
  assert(!validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 50.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::GAS_HEAT_LOW_STAGE_AIRFLOW, 90.0f, target_raw, error));

  // 4. High-stage gas heat airflow validation (81% - 90%, step 1%)
  assert(validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 81.0f, target_raw, error) && target_raw == 0xA2);
  assert(validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 83.0f, target_raw, error) && target_raw == 0xA6);
  assert(validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 87.0f, target_raw, error) && target_raw == 0xAE);
  assert(validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 90.0f, target_raw, error) && target_raw == 0xB4);

  // Invalid high-stage airflow values
  assert(!validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 80.0f, target_raw, error));
  assert(!validate_setting_request(SettingId::GAS_HEAT_HIGH_STAGE_AIRFLOW, 91.0f, target_raw, error));

  // 5. Raw API is limited to the five settings exposed by the GMVC80 profile.
  const SettingWriteSpec *spec = nullptr;
  assert(validate_setting_raw(0x52, 0x01, 0x3C, spec, error) && spec->id == 0x01);
  assert(validate_setting_raw(0x52, 0x03, 200, spec, error) && spec->id == 0x03);
  assert(validate_setting_raw(0x52, 0x04, 174, spec, error) && spec->id == 0x04); // 87%
  assert(!validate_setting_raw(0x52, 0x04, 175, spec, error)); // step 2
  assert(validate_setting_raw(0x52, 0x07, 142, spec, error) && spec->id == 0x07); // 71%
  assert(validate_setting_raw(0x52, 0x0C, 120, spec, error) && spec->id == 0x0C);

  // Prohibited registers / tables
  assert(!validate_setting_raw(0x51, 0x27, 2, spec, error)); // Control Algorithm
  assert(!validate_setting_raw(0x54, 0x01, 30, spec, error)); // AC Unit Tonnage
  assert(!validate_setting_raw(0x52, 0x0B, 30, spec, error)); // Blower On Delay
  assert(!validate_setting_raw(0x52, 0x1A, 0, spec, error)); // Op 1A prohibited
  assert(!validate_setting_raw(0x50, 0x01, 0, spec, error)); // Unknown table
  assert(!validate_setting_raw(0x52, 0xFF, 0, spec, error)); // Unknown register

  // 6. Precondition validation
  FanStatus clean{};
  clean.valid = true;
  clean.model_verified = true;
  clean.age_ms = 2000;
  clean.mode = 1;
  clean.demand_percent_x2 = 0;
  clean.airflow_cfm = 0;
  clean.inputs = {0, 0, 0, 0};
  assert(setting_write_preconditions(clean));

  // Precondition failures
  FanStatus heating = clean; heating.mode = 48; assert(!setting_write_preconditions(heating));
  FanStatus w_call = clean; w_call.inputs[0] = 1; assert(!setting_write_preconditions(w_call));
  FanStatus g_call = clean; g_call.inputs[2] = 1; assert(!setting_write_preconditions(g_call));
  FanStatus airflow = clean; airflow.airflow_cfm = 660; assert(!setting_write_preconditions(airflow));
  FanStatus stale = clean; stale.age_ms = 20000; assert(!setting_write_preconditions(stale));
  FanStatus unverified = clean; unverified.model_verified = false; assert(!setting_write_preconditions(unverified));

  std::cout << "PASS: setting write bounds, step validation, raw encoding, and safety preconditions\n";
  return 0;
}
