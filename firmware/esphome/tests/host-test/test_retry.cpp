#include "goodman_ble.h"
#include "fixtures.h"
#include <cassert>
#include <cmath>
#include <iostream>
using namespace esphome::goodman_ble;
class Receiver : public GoodmanBLE {
 public:
 using GoodmanBLE::LONG_STATUS;using GoodmanBLE::STATUS;using GoodmanBLE::MODEL;using GoodmanBLE::DIRECTORY;
 using GoodmanBLE::SETTINGS_FURNACE;using GoodmanBLE::SETTINGS_OUTDOOR;using GoodmanBLE::SETTINGS_SYSTEM;
 using GoodmanBLE::kind_;using GoodmanBLE::setup;using GoodmanBLE::publish_metrics_;using GoodmanBLE::send_handshake_;
 using GoodmanBLE::tx_;using GoodmanBLE::handles_;using GoodmanBLE::outdoor_table_;using GoodmanBLE::handshake_;
 using GoodmanBLE::last_settings_furnace_;using GoodmanBLE::last_settings_outdoor_;using GoodmanBLE::last_settings_system_;
 using GoodmanBLE::consecutive_status_failures_;
 using GoodmanBLE::start_read_;using GoodmanBLE::finish_read_;using GoodmanBLE::rx_;
 using GoodmanBLE::next_at_;using GoodmanBLE::next_kind_;using GoodmanBLE::long_ok_;using GoodmanBLE::long_bad_;
 using GoodmanBLE::retries_;using GoodmanBLE::recovered_;using GoodmanBLE::exhausted_;
 using GoodmanBLE::probes_;using GoodmanBLE::busy_;using GoodmanBLE::retry_pending_;
 using GoodmanBLE::reconnect_at_;using GoodmanBLE::verified_;using GoodmanBLE::last_status_;using GoodmanBLE::retry_count_;
 void ready(){enabled_=subscribed_=verified_=true;handshake_=3;parent()->set_enabled(true);}
 void empty_failure(){writing_=false;finish_read_(false);}
 void complete(const std::string &s){rx_.append(reinterpret_cast<const uint8_t*>(s.data()),s.size());writing_=false;finish_read_(true);}
};
int main(){
 // Production default skips diagnostic probes and enters short STATUS polling after identity.
 Receiver startup; startup.set_probe_count(0); startup.ready(); startup.start_read_(Receiver::MODEL); startup.complete(identity);
 assert(startup.next_kind_==Receiver::STATUS);
 // Positive diagnostic probes always yield to STATUS; STATUS restores Online before all probes finish.
 Receiver diagnostic; diagnostic.set_probe_count(3); diagnostic.ready();
 esphome::text_sensor::TextSensor diagnostic_link; diagnostic.set_text_sensor(0,&diagnostic_link);
 diagnostic.start_read_(Receiver::LONG_STATUS); diagnostic.complete(long_status);
 assert(diagnostic.probes_==1 && diagnostic.next_kind_==Receiver::STATUS);
 diagnostic.start_read_(Receiver::STATUS); diagnostic.complete(status);
 assert(diagnostic_link.state=="Online (read only)");
 diagnostic.start_read_(Receiver::LONG_STATUS);
 for(int attempt=0;attempt<3;attempt++){diagnostic.empty_failure();if(attempt<2){fake_millis=diagnostic.next_at_;diagnostic.loop();assert(diagnostic.busy_);}}
 assert(diagnostic.next_kind_==Receiver::STATUS);
 // Boot setup disables auto-connect until the 30-second cooldown expires.
 fake_millis=0; Receiver boot; boot.setup();
 assert(boot.reconnect_at_==30000 && !boot.parent()->enabled && !boot.parent()->auto_connect);
 // Model BLEClient::setup() re-enabling itself after GoodmanBLE::setup().
 boot.parent()->set_enabled(true); boot.set_enabled(true); boot.loop();
 assert(!boot.parent()->enabled && !boot.parent()->auto_connect);
 fake_millis=29999; boot.loop(); assert(!boot.parent()->enabled && !boot.parent()->auto_connect);
 fake_millis=30000; boot.loop(); assert(boot.parent()->enabled && boot.parent()->auto_connect);
 Receiver r;r.set_probe_count(1);r.ready();r.start_read_(Receiver::LONG_STATUS);r.empty_failure();
 assert(r.long_bad_==1 && r.long_ok_==0 && r.retries_==1 && r.retry_pending_ && r.probes_==0);
 fake_millis=r.next_at_;r.loop();assert(r.busy_ && r.rx_.size==0);
 r.complete(long_status);
 assert(r.recovered_==1 && r.exhausted_==0 && r.long_bad_==1 && r.long_ok_==0 && r.probes_==1);
 // Three bad attempts must stop retrying and invalidate core state, not publish zero.
 esphome::sensor::Sensor airflow;esphome::text_sensor::TextSensor mode;
 esphome::text_sensor::TextSensor link;r.set_sensor(9,&airflow);r.set_text_sensor(0,&link);r.set_text_sensor(1,&mode);
 r.start_read_(Receiver::STATUS);
 for(int i=0;i<3;i++){
   r.empty_failure();
   if(i<2){assert(r.retry_pending_);fake_millis=r.next_at_;r.loop();assert(r.busy_);}
 }
 assert(r.exhausted_==1 && r.retries_==3 && !r.retry_pending_ && std::isnan(airflow.state) && mode.state=="Stale");assert(link.state=="Stale");
 // A new transaction starts with a clean retry budget and can publish valid data.
 r.start_read_(Receiver::STATUS);r.complete(status);assert(!std::isnan(airflow.state) && link.state=="Online (read only)");
 // Two more exhausted STATUS transactions trigger a link reset; reconnect starts a fresh streak.
 for(int transaction=0;transaction<2;transaction++){
   r.start_read_(Receiver::STATUS);
   for(int attempt=0;attempt<3;attempt++){r.empty_failure();if(attempt<2){fake_millis=r.next_at_;r.loop();assert(r.busy_);}}
 }
 assert(r.consecutive_status_failures_==2 && r.parent()->enabled);
 r.start_read_(Receiver::STATUS);
 for(int attempt=0;attempt<3;attempt++){r.empty_failure();if(attempt<2){fake_millis=r.next_at_;r.loop();assert(r.busy_);}}
 assert(!r.parent()->enabled && r.consecutive_status_failures_==0 && link.state=="Reconnecting (30s)");
 // Freshness ages and stale invalidation advance even while waiting for reconnect.
 esphome::sensor::Sensor age;r.set_sensor(12,&age);r.last_status_=1000;
 r.parent()->set_enabled(false);r.reconnect_at_=100000;fake_millis=50000;r.loop();
 assert(age.state==49 && std::isnan(airflow.state) && mode.state=="Stale");
 // Manual toggle must retain the cooldown imposed by a disconnect.
 r.set_enabled(false);r.reconnect_at_=80000;r.set_enabled(true);assert(r.reconnect_at_==80000);
 // Settings groups retain independent freshness; a failed group clears only its own values.
 fake_millis=1000; Receiver settings; settings.set_probe_count(0); settings.ready();
 esphome::sensor::Sensor furnace_setting,outdoor_setting,system_setting,settings_age;
 settings.set_sensor(22,&furnace_setting);settings.set_sensor(19,&outdoor_setting);settings.set_sensor(31,&system_setting);settings.set_sensor(32,&settings_age);
 settings.start_read_(Receiver::SETTINGS_FURNACE);settings.complete(settings_furnace);
 assert(settings.last_settings_furnace_==1000 && furnace_setting.state==30);
 settings.start_read_(Receiver::SETTINGS_OUTDOOR);settings.complete(settings_outdoor);
 assert(settings.last_settings_outdoor_==1000 && outdoor_setting.state==3);
 settings.start_read_(Receiver::SETTINGS_SYSTEM);settings.complete(settings_system);
 assert(settings.last_settings_system_==1000 && !std::isnan(settings_age.state));
fake_millis=8000;settings.publish_metrics_();assert(settings_age.state==7);
 fake_millis=2000;settings.start_read_(Receiver::SETTINGS_OUTDOOR);settings.retry_count_=2;settings.empty_failure();
 assert(settings.last_settings_outdoor_==0 && std::isnan(outdoor_setting.state));
 assert(furnace_setting.state==30 && !std::isnan(system_setting.state) && std::isnan(settings_age.state));
 // Bare # identity must never be mistaken for a usable verified model.
 r.ready();r.verified_=false;r.start_read_(Receiver::MODEL);r.complete("#");
 assert(!r.verified_ && !r.parent()->enabled && r.reconnect_at_==fake_millis+30000);
 // Non-GMVC80 models (synthetic AMVC96 example) verify and publish dynamically; expected_model prefix guard rejects mismatches.
 const std::string amana_id = "52,01,03,01,B0,FF,01,00,13,00,02,00,52,08,00,0F,09,00,41,4D,56,43,39,36,54,45,53,54,30,30,30,30,00,0A,00,0B#";
 Receiver amana; amana.set_probe_count(0); amana.ready(); amana.verified_=false;
 esphome::text_sensor::TextSensor model_txt, amana_link; amana.set_text_sensor(4,&model_txt); amana.set_text_sensor(0,&amana_link);
 amana.handshake_=0; amana.set_board_code("482#"); amana.send_handshake_();
 assert(std::string(amana.tx_.begin(), amana.tx_.end()) == "482#");
 amana.handshake_=3;
 amana.start_read_(Receiver::MODEL); amana.complete(amana_id);
 assert(amana.verified_ && model_txt.state=="AMVC96TEST0000" && amana.next_kind_==Receiver::STATUS);
 // Communicating outdoor (0x55) in DIRECTORY routes SETTINGS_OUTDOOR to 0x55 and keeps settings_age valid.
 const std::string dir_55 = "4C,13,00,20,96,00,02,04,09,0B,00,51,01,03,01,0C,0F,01,09,13,00,FF,FF,51,01,E9,0B,02,09,13,00,51,01,52,01,4F,0F,02,09,0B,00,51,01,55,01,29,0F,02#";
 amana.start_read_(Receiver::DIRECTORY); amana.complete(dir_55);
 assert(amana.outdoor_table_==0x55);
 esphome::sensor::Sensor amana_age; amana.set_sensor(32,&amana_age);
 fake_millis=5000;
 amana.start_read_(Receiver::SETTINGS_FURNACE); amana.complete(settings_furnace);
 amana.start_read_(Receiver::SETTINGS_OUTDOOR);
 assert(std::string(amana.tx_.begin(), amana.tx_.end()) == "03,01,55,01,31,00,FE,FF#");
 amana.complete("55,01,03,01,B1,FF#");
 amana.start_read_(Receiver::SETTINGS_SYSTEM); amana.complete(settings_system);
 fake_millis=9000; amana.publish_metrics_();
 assert(amana_age.state==4);
 // expected_model mismatch rejects connection cleanly.
 Receiver guarded; guarded.set_expected_model("GMVC80"); guarded.ready(); guarded.verified_=false;
 guarded.start_read_(Receiver::MODEL); guarded.complete(amana_id);
 assert(!guarded.verified_);
 // securityCharUUID 0x15 NAK reports Check 3-digit board_code (30s).
 amana.handles_[0] = 0x11;
 uint8_t nak = 0x15;
 esp_ble_gattc_cb_param_t p{}; p.notify.handle = 0x11; p.notify.value = &nak; p.notify.value_len = 1;
 amana.gattc_event_handler(ESP_GATTC_NOTIFY_EVT, 0, &p);
 assert(amana_link.state == "Check 3-digit board_code (30s)" && !amana.verified_);
 std::cout<<"PASS: real native state machine retry recovery, bounded exhaustion, freshness during reconnect, cooldown and model rejection\n";
}
