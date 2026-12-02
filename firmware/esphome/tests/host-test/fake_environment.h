#pragma once
#include <cstdint>
#include <cstddef>
#include <string>
#include <vector>
inline uint32_t fake_millis=1000;
using esp_gatt_if_t=int;
enum esp_gattc_cb_event_t { ESP_GATTC_SEARCH_CMPL_EVT, ESP_GATTC_REG_FOR_NOTIFY_EVT, ESP_GATTC_WRITE_DESCR_EVT, ESP_GATTC_NOTIFY_EVT, ESP_GATTC_WRITE_CHAR_EVT, ESP_GATTC_CFG_MTU_EVT, ESP_GATTC_DISCONNECT_EVT, ESP_GATTC_CLOSE_EVT };
struct esp_ble_gattc_cb_param_t {
 struct {uint16_t handle=0;int status=0;} reg_for_notify,write;
 struct {uint16_t handle=0;uint8_t *value=nullptr;uint16_t value_len=0;} notify;
 struct {int status=0;uint16_t mtu=247;} cfg_mtu;
};
struct esp_gattc_char_elem_t {uint16_t char_handle=0;};
struct esp_gattc_descr_elem_t {uint16_t handle=0;};
constexpr int ESP_OK=0, ESP_GATT_OK=0, ESP_GATT_WRITE_TYPE_RSP=0, ESP_GATT_AUTH_REQ_NONE=0;
template<class... A> int esp_ble_gattc_get_char_by_uuid(A...) {return 0;}
template<class... A> int esp_ble_gattc_get_descr_by_char_handle(A...) {return 0;}
inline std::vector<std::vector<uint8_t>> fake_gatt_write_chunks;
inline int esp_ble_gattc_write_char(int, int, uint16_t, uint16_t len, uint8_t *value, int, int) {
 fake_gatt_write_chunks.emplace_back(value, value + len); return ESP_OK;
}
inline uint32_t esp_get_free_heap_size(){return 90000;}
namespace esphome {
inline uint32_t millis(){return fake_millis;}
class Component {public:virtual ~Component()=default;virtual void setup(){};virtual void loop(){};};
namespace sensor {class Sensor {public:float state=0;void publish_state(float s){state=s;}};}
namespace text_sensor {class TextSensor {public:std::string state;uint32_t publish_count=0;void publish_state(const std::string &s){state=s;++publish_count;}};}
namespace esp32_ble_tracker {
enum class ClientState {IDLE,CONNECTED,ESTABLISHED};
class ESPBTUUID {public:static ESPBTUUID from_raw(const char*){return {};};static ESPBTUUID from_uint16(uint16_t){return {};};int get_uuid(){return 0;}};
class ESP32BLETracker {public:void start_scan(){};void stop_scan(){};};
}
namespace ble_client {
class BLEClient {public:bool enabled=true,auto_connect=true;void set_enabled(bool s){enabled=s;}void set_auto_connect(bool s){auto_connect=s;}int get_conn_id(){return 0;}int get_gattc_if(){return 0;}int register_for_notify(uint16_t){return 0;}};
class BLEClientNode {public:virtual ~BLEClientNode()=default;virtual void gattc_event_handler(esp_gattc_cb_event_t,esp_gatt_if_t,esp_ble_gattc_cb_param_t*){};BLEClient* parent(){return &fake_parent;}esp32_ble_tracker::ClientState node_state=esp32_ble_tracker::ClientState::IDLE;BLEClient fake_parent;};
}
}
#define ESP_LOGI(tag,...) ((void)(tag))
#define ESP_LOGW(tag,...) ((void)(tag))
