#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <unordered_map>
#include <vector>

inline bool fake_preferences_sync_ok = true;
inline bool fake_preferences_save_ok = true;
inline std::unordered_map<uint32_t, std::vector<uint8_t>> fake_preferences_store;
namespace esphome {
class ESPPreferenceObject {
 public:
  explicit ESPPreferenceObject(uint32_t key = 0) : key_(key) {}
  template<typename T> bool load(T *value) const {
    auto it = fake_preferences_store.find(key_);
    if (it == fake_preferences_store.end() || it->second.size() != sizeof(T)) return false;
    std::memcpy(value, it->second.data(), sizeof(T)); return true;
  }
  template<typename T> bool save(const T *value) const {
    if (!fake_preferences_save_ok) return false;
    auto &bytes = fake_preferences_store[key_]; bytes.resize(sizeof(T));
    std::memcpy(bytes.data(), value, sizeof(T)); return true;
  }
 private:
  uint32_t key_;
};
class ESPPreferences {
 public:
  template<typename T> ESPPreferenceObject make_preference(uint32_t key) { return ESPPreferenceObject(key); }
  bool sync() { return fake_preferences_sync_ok; }
};
inline ESPPreferences fake_preferences;
inline ESPPreferences *global_preferences = &fake_preferences;
}
