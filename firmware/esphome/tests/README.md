# Host validation

These tests use sanitized saved furnace replies. No Bluetooth or furnace writes.
Run from `firmware/esphome/`:

```sh
g++ -std=c++17 -Wall -Wextra -Werror -I components/goodman_ble -I tests tests/test_protocol.cpp -o /tmp/goodman-protocol-test
/tmp/goodman-protocol-test
g++ -std=c++17 -Wall -Wextra -Werror -Wno-unused-parameter -I tests/host-test -I components/goodman_ble -I tests components/goodman_ble/goodman_ble.cpp tests/host-test/test_retry.cpp -o /tmp/goodman-retry-test
/tmp/goodman-retry-test
g++ -std=c++17 -Wall -Wextra -Werror -I components/goodman_ble -I tests tests/test_fan_run.cpp -o /tmp/goodman-fan-helper-test
/tmp/goodman-fan-helper-test
g++ -std=c++17 -Wall -Wextra -Werror -Wno-unused-parameter -DUSE_API_CUSTOM_SERVICES -DUSE_API_USER_DEFINED_ACTIONS -I tests/host-test -I components/goodman_ble -I tests components/goodman_ble/goodman_ble.cpp tests/host-test/test_fan_component.cpp -o /tmp/goodman-fan-component-test
/tmp/goodman-fan-component-test
g++ -std=c++17 -Wall -Wextra -Werror -I components/goodman_ble -I tests tests/test_setting_write.cpp -o /tmp/goodman-setting-write-test
/tmp/goodman-setting-write-test
g++ -std=c++17 -Wall -Wextra -Werror -Wno-unused-parameter -DUSE_API_CUSTOM_SERVICES -DUSE_API_USER_DEFINED_ACTIONS -I tests/host-test -I components/goodman_ble -I tests components/goodman_ble/goodman_ble.cpp tests/host-test/test_setting_component.cpp -o /tmp/goodman-setting-component-test
/tmp/goodman-setting-component-test
```

The host tests cover parsing, retries, cooldown, fan-run recovery and stop verification, and setting-write guards.
They use simulated BLE and preferences; they do not send commands to hardware.
