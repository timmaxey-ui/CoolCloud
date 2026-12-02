#pragma once
#include <initializer_list>
namespace esphome { namespace api {
class CustomAPIDevice {
 public:
  template<typename Fn> void register_service(Fn, const char *, std::initializer_list<const char *> = {}) {}
};
}}
