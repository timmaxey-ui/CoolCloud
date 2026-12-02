#include "protocol.h"
#include "fixtures.h"
#include <cassert>
#include <iostream>
using namespace esphome::goodman_ble;

int main() {
  FrameBuffer frame;
  frame.append(reinterpret_cast<const uint8_t *>(long_status.data()), 18);
  for (size_t i=18; i<long_status.size(); i+=36)
    frame.append(reinterpret_cast<const uint8_t *>(long_status.data()+i), std::min<size_t>(36,long_status.size()-i));
  assert(frame.complete && !frame.overflow && frame.size==648 && frame.notifications==19);
  std::vector<uint8_t> v;
  assert(tokens(frame.text(),v) && header(v,0x51,0x33) && !status_records(v).empty());
  assert(!header(v,0x52,0x33));
  frame.clear();
  frame.append(reinterpret_cast<const uint8_t *>(long_status.data()),594);
  assert(!frame.complete && frame.size==594);
  frame.clear();  // retry must never concatenate partial responses
  frame.append(reinterpret_cast<const uint8_t *>(long_status.data()),648);
  assert(frame.complete && frame.notifications==1 && frame.size==648);
  frame.clear();
  std::string excess(5000,'A');
  frame.append(reinterpret_cast<const uint8_t *>(excess.data()),excess.size());
  assert(frame.overflow && frame.size==FrameBuffer::CAPACITY);
  frame.clear();
  std::string boundary(FrameBuffer::CAPACITY-1,'A');boundary+='#';
  frame.append(reinterpret_cast<const uint8_t *>(boundary.data()),boundary.size());
  assert(frame.complete && !frame.overflow);
  for (const std::string bad : {"#","bad#","52,01,GG#","52,01,100#","52,01","52,,01#"}) assert(!tokens(bad,v));
  std::string parsed_model;
  assert(tokens(identity,v) && header(v,0x52,0x30) && model_record(v, parsed_model) && parsed_model=="GMVC801005CNAD");
  // Verify synthetic AMVC96 model parsing and malformed model rejection.
  const std::string amana_identity = "52,01,03,01,B0,FF,01,00,13,00,02,00,52,08,00,0F,09,00,41,4D,56,43,39,36,54,45,53,54,30,30,30,30,00,0A,00,0B#";
  assert(tokens(amana_identity,v) && model_record(v, parsed_model) && parsed_model=="AMVC96TEST0000");
  const std::string bad_identity = "52,01,03,01,B0,FF,01,00,13,00,08,00,03,09,00,41,42,00#";
  assert(tokens(bad_identity,v) && !model_record(v, parsed_model));
  // Verify 00:16 node directory parsing for 0x54 (24V), 0x55 (ComfortNet), and furnace-only (0x00)
  uint8_t out_tbl = 0xFF;
  const std::string dir_54 = "4C,13,00,20,96,00,02,04,09,0B,00,51,01,03,01,0C,0F,01,09,13,00,FF,FF,51,01,E9,0B,02,09,13,00,51,01,52,01,4F,0F,02,09,0A,00,51,01,54,01,29,0F,02#";
  const std::string dir_55 = "4C,13,00,20,96,00,02,04,09,0B,00,51,01,03,01,0C,0F,01,09,13,00,FF,FF,51,01,E9,0B,02,09,13,00,51,01,52,01,4F,0F,02,09,0B,00,51,01,55,01,29,0F,02#";
  const std::string dir_none = "4C,13,00,20,96,00,02,04,09,0B,00,51,01,03,01,0C,0F,01,09,13,00,FF,FF,51,01,E9,0B,02,09,13,00,51,01,52,01,4F,0F,02#";
  assert(tokens(dir_54, v) && directory_outdoor_table(v, out_tbl) && out_tbl == 0x54);
  assert(tokens(dir_55, v) && directory_outdoor_table(v, out_tbl) && out_tbl == 0x55);
  assert(tokens(dir_none, v) && directory_outdoor_table(v, out_tbl) && out_tbl == 0x00);
  assert(tokens(status,v) && header(v,0x52,0x33));
  auto s=status_records(v);
  assert(s.count(2) && s.count(5) && s.count(8) && s.count(11) && s.count(14) && s.count(47) && s.count(74));
  std::string active,history;
  assert(tokens(faults,v) && fault_records(v,active,history));
  v[6]=0;assert(!fault_records(v,active,history));
  assert(tokens(faults,v));v.pop_back();assert(!fault_records(v,active,history));

  assert(tokens(settings_system, v) && header(v, 0x51, 0x31));
  auto sys_set = setting_records(v, 0x51);
  assert(sys_set[0x27] == 1 && sys_set[0x1E] == 5 && sys_set[0x20] == 40);

  assert(tokens(settings_furnace, v) && header(v, 0x52, 0x31));
  auto fur_set = setting_records(v, 0x52);
  assert(fur_set[0x01] == 60 && fur_set[0x03] == 200 && fur_set[0x04] == 166 && fur_set[0x07] == 140 && fur_set[0x0B] == 30 && fur_set[0x0C] == 90);

  assert(tokens(settings_outdoor, v) && header(v, 0x54, 0x31));
  auto out_set = setting_records(v, 0x54);
  assert(out_set[0x01] == 30 && out_set[0x31] == 1 && out_set[0x33] == 5 && out_set[0x34] == 5 && out_set[0x35] == 60 && out_set[0x36] == 130);

  // Damaged or partial setting replies must be rejected completely
  auto bad_v = v; bad_v.pop_back(); assert(setting_records(bad_v, 0x54).empty()); // truncated
  bad_v = v; bad_v[10] = 200; assert(setting_records(bad_v, 0x54).empty()); // cur > max out of bounds
  bad_v = v; bad_v[8] = 99; assert(setting_records(bad_v, 0x54).empty()); // invalid type marker
  assert(allowed_read("03,00,03,00,16,00#"));
  for (const auto table : {"51","52","54","55"}) for (const auto op : {"30","31","33","34","36"})
    assert(allowed_read(std::string("03,01,")+table+",01,"+op+",00,FE,FF#"));
  for (const std::string denied : {"03,01,52,01,32,00,01,00,3C#", "03,01,52,01,01,00,01,00,01,03,00,00#",
                                  "03,01,52,01,1A,00,FE,FF#", "03,01,99,01,33,00,FE,FF#", "03,01,52,01,33,00,01,00#"})
    assert(!allowed_read(denied));
  std::cout << "PASS: native framing, truncation/reset, buffer bounds, response context, status/fault/model parsing and read-only guard\n";
}
