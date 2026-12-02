#pragma once
#include <array>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <string>
#include <vector>

namespace esphome { namespace goodman_ble {
class FrameBuffer {
 public:
  static constexpr size_t CAPACITY = 4096;
  void clear() { size = 0; notifications = 0; complete = false; overflow = false; }
  void append(const uint8_t *data, size_t length) {
    ++notifications;
    if (complete || overflow) return;
    for (size_t i = 0; i < length; i++) {
      if (size == CAPACITY) { overflow = true; return; }
      bytes[size++] = static_cast<char>(data[i]);
      if (data[i] == '#') { complete = true; break; }
    }
  }
  std::string text() const { return std::string(bytes.data(), size); }
  std::array<char, CAPACITY> bytes{};
  size_t size{0};
  uint32_t notifications{0};
  bool complete{false}, overflow{false};
};

inline bool tokens(const std::string &frame, std::vector<uint8_t> &out) {
  out.clear();
  if (frame.empty() || frame.back() != '#') return false;
  size_t pos = 0;
  while (pos < frame.size() - 1) {
    size_t end = frame.find(',', pos);
    if (end == std::string::npos) end = frame.size() - 1;
    if (end <= pos || end - pos > 2) return false;
    const std::string token = frame.substr(pos, end - pos);
    for (char c : token) if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'))) return false;
    out.push_back(static_cast<uint8_t>(std::strtoul(token.c_str(), nullptr, 16)));
    pos = end + 1;
  }
  return !out.empty();
}
inline bool header(const std::vector<uint8_t> &v, uint8_t table, uint8_t op) {
  return v.size() >= 6 && v[0] == table && v[1] == 1 && v[2] == 3 && v[3] == 1 && v[4] == (op | 0x80) && v[5] == 255;
}
inline bool allowed_read(const std::string &s) {
  if (s == "03,00,03,00,16,00#") return true;
  std::vector<uint8_t> v;
  if (!tokens(s, v) || v.size() != 8) return false;
  return v[0] == 3 && v[1] == 1 && (v[2] == 0x51 || v[2] == 0x52 || v[2] == 0x54 || v[2] == 0x55) && v[3] == 1 &&
         (v[4] == 0x30 || v[4] == 0x31 || v[4] == 0x33 || v[4] == 0x34 || v[4] == 0x36) && v[5] == 0 && v[6] == 254 && v[7] == 255;
}
inline bool is_model_char(uint8_t b) {
  return (b >= 'A' && b <= 'Z') || (b >= 'a' && b <= 'z') || (b >= '0' && b <= '9') ||
         b == '-' || b == '_' || b == '*';
}
inline bool valid_model_token(const std::string &s) {
  if (s.size() < 4 || s.size() > 31) return false;
  bool has_alpha = false, has_digit = false;
  for (char c : s) {
    if (!is_model_char(static_cast<uint8_t>(c))) return false;
    if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')) has_alpha = true;
    if (c >= '0' && c <= '9') has_digit = true;
  }
  return has_alpha && has_digit;
}
inline bool model_record(const std::vector<uint8_t> &v, std::string &model_out) {
  model_out.clear();
  if (!header(v, 0x52, 0x30)) return false;
  for (size_t i = 6; i + 2 < v.size(); i++) {
    if (v[i] != 0x09 || v[i + 1] != 0x00) continue;
    if (i >= 9 && v[i - 3] == 0x08 && v[i - 2] == 0x00) {
      size_t len = v[i - 1];
      if (len >= 5 && len <= 32 && i + 2 + len <= v.size() && v[i + 2 + len - 1] == 0x00) {
        std::string cand(reinterpret_cast<const char *>(&v[i + 2]), len - 1);
        if (valid_model_token(cand)) { model_out = cand; return true; }
      }
    }
    size_t j = i + 2;
    while (j < v.size() && v[j] != 0x00 && (j - (i + 2)) < 32 && is_model_char(v[j])) j++;
    if (j < v.size() && v[j] == 0x00) {
      std::string cand(reinterpret_cast<const char *>(&v[i + 2]), j - (i + 2));
      if (valid_model_token(cand)) { model_out = cand; return true; }
    }
  }
  return false;
}
inline bool directory_outdoor_table(const std::vector<uint8_t> &v, uint8_t &outdoor_table) {
  if (v.size() < 28 || v[4] != 0x96 || (v.size() - 18) % 10 != 0) return false;
  bool saw_indoor = false, saw_54 = false, saw_55 = false;
  for (size_t i = 18; i + 9 < v.size(); i += 10) {
    if (v[i] != 0x09 || v[i + 6] != 0x01) return false;
    uint8_t node = v[i + 5];
    if (node == 0x51 || node == 0x52) saw_indoor = true;
    else if (node == 0x54) saw_54 = true;
    else if (node == 0x55) saw_55 = true;
  }
  if (!saw_indoor) return false;
  outdoor_table = saw_54 ? 0x54 : (saw_55 ? 0x55 : 0x00);
  return true;
}
inline std::string ascii(const std::vector<uint8_t> &v) {
  std::string s;
  for (auto b : v) if (b >= 32 && b <= 126) s += static_cast<char>(b);
  return s;
}
inline std::map<uint8_t, uint32_t> status_records(const std::vector<uint8_t> &v) {
  std::map<uint8_t, uint32_t> out;
  size_t i = 6;
  while (i + 2 < v.size()) {
    uint8_t id = v[i];
    if (v[i+1] != 0) return {};
    size_t width = 0;
    for (size_t w : {1u, 2u, 4u}) {
      size_t j = i + 2 + w;
      if (j == v.size() || (j + 1 < v.size() && v[j+1] == 0 && (v[j] > id || id - v[j] == 1))) { width = w; break; }
    }
    if (!width || i + 2 + width > v.size()) return {};
    uint32_t value = 0;
    for (size_t n = 0; n < width; n++) value |= uint32_t(v[i+2+n]) << (8*n);
    out[id] = value; i += 2 + width;
  }
  return i == v.size() ? out : std::map<uint8_t,uint32_t>{};
}
inline bool fault_records(const std::vector<uint8_t> &v, std::string &active, std::string &history) {
  if (!header(v, 0x52, 0x34) || v.size() != 50) return false;
  uint16_t seen = 0; active.clear(); history.clear();
  for (size_t i = 6; i < v.size(); i += 4) {
    if (v[i] < 1 || v[i] > 11 || v[i+1] != 0 || (seen & (1u << v[i]))) return false;
    seen |= 1u << v[i];
    std::string code{static_cast<char>(v[i+2]), static_cast<char>(v[i+3])};
    if (code == "FF") continue;
    if (v[i+2] < 32 || v[i+2] > 126 || v[i+3] < 32 || v[i+3] > 126) return false;
    auto &s = v[i] < 6 ? active : history;
    if (!s.empty()) s += ", ";
    s += code;
  }
  if (active.empty()) active = "None";
  if (history.empty()) history = "None";
  return seen == 0x0FFE;
}
inline std::map<uint8_t, uint8_t> setting_records(const std::vector<uint8_t> &v, uint8_t table) {
  std::map<uint8_t, uint8_t> out;
  if (!header(v, table, 0x31)) return {};
  size_t i = 6;
  while (i + 6 < v.size()) {
    uint8_t id = v[i];
    if (v[i + 1] != 0) return {};
    size_t step = 0;
    if (v[i + 2] == 3 && v[i + 3] == 1) {
      step = 7;
    } else if (i + 7 < v.size() && v[i + 2] == 4 && v[i + 3] == 0) {
      step = 8;
    } else {
      return {};
    }
    uint8_t cur = v[i + 4];
    uint8_t min_val = v[i + 5];
    uint8_t max_val = v[i + 6];
    if (cur < min_val || cur > max_val) return {};
    out[id] = cur;
    i += step;
  }
  if (i != v.size() || out.empty()) return {};
  return out;
}
}}  // namespace
