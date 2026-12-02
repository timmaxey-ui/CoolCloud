#include "fan_run.h"
#include <array>
#include <cassert>
#include <cstdint>
#include <iostream>
using namespace esphome::goodman_ble;

int main() {
  assert(valid_fan_request(20, 1));
  assert(valid_fan_request(100, 30));
  assert(!valid_fan_request(19, 1));
  assert(!valid_fan_request(21, 1));
  assert(!valid_fan_request(100, 0));
  assert(!valid_fan_request(100, 31));

  auto marker = make_fan_marker(true, 30, 1);
  assert(valid_fan_marker(marker));
  marker.percent = 31;
  assert(!valid_fan_marker(marker));
  marker = make_fan_marker(false, 0, 0);
  assert(valid_fan_marker(marker));

  FanStatus s{};
  s.valid = true; s.model_verified = true; s.age_ms = 15000;
  s.mode = 1; s.demand_percent_x2 = 0; s.airflow_cfm = 0;
  assert(fan_start_preconditions(s));
  s.age_ms++;
  assert(!fan_start_preconditions(s));
  s.age_ms = 0; s.inputs[0] = 1;
  assert(!fan_start_preconditions(s));
  s.inputs[0] = 0; s.mode = 48;
  assert(!fan_start_preconditions(s));
  s.mode = 1; s.demand_percent_x2 = 1;
  assert(!fan_start_preconditions(s));
  s.demand_percent_x2 = 0; s.airflow_cfm = 1;
  assert(!fan_start_preconditions(s));
  s.airflow_cfm = 0; s.model_verified = false;
  assert(!fan_start_preconditions(s));

  s.model_verified = true; s.mode = 2; s.airflow_cfm = 660;
  assert(fan_run_confirmed(s));
  s.airflow_cfm = 5001;
  assert(!fan_run_confirmed(s));
  s.airflow_cfm = 660;
  assert(!fan_stop_confirmed(s));
  s.mode = 1;
  assert(!fan_run_confirmed(s));
  assert(fan_stop_confirmed(s));
  s.mode = 3;
  assert(!fan_stop_confirmed(s));
  s.mode = 48;
  assert(fan_stop_confirmed(s));
  s.valid = false;
  assert(!fan_run_confirmed(s) && !fan_stop_confirmed(s));

  assert(fan_command_ack({{0x51,0x01,0x03,0x01,0x21,0xFF,0x00}}));
  assert(!fan_command_ack({{0x51,0x01,0x03,0x01,0x21,0xFF,0x01}}));
  assert(!fan_command_ack({{0x52,0x01,0x03,0x01,0x21,0xFF,0x00}}));
  std::cout << "PASS: fan-run bounds, idle interlocks, status confirmation and protocol ACK validation\n";
}
