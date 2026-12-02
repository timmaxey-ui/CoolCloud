# Adding equipment

Two layers decide what a unit can do, and both may need work for new equipment:

| Layer | Where | Knows about |
|---|---|---|
| **Firmware** | `firmware/esphome/components/goodman_ble/` | how to talk BLE, which registers (tables `0x51`, `0x52`, `0x54`) to read, which sensors exist, which registers may be written |
| **Profile** | `custom_components/coolcloud_hvac/profiles/*.json` | how to interpret and bound the values: names, units, scaling, writeable flag, mode names, fault codes |

A profile alone is enough when the unit publishes the same sensors the firmware already has (for example another model of
the same furnace family). It is **not** enough when the unit has registers the firmware does not read.

## Steps

1. **Capture the model string** shown by the *Native Goodman Model* sensor (e.g. `GMVC801005CNAD`).
2. **Copy `docs/profile-template.json`** to `custom_components/coolcloud_hvac/profiles/<FAMILY>.json` and set `profile_id`,
   `name`, `brand` and `model_prefixes`. Prefixes are matched case-insensitively, **longest prefix wins**.
3. **Describe each parameter** the firmware publishes (`esphome_sensor` is the firmware sensor key):
   * `table`, `id`: the register. Decimal here (`81` = `0x51`).
   * `factor`, `offset`: `raw = value * factor + offset` (used for writes).
   * `min`, `max`, `step`: in display units.
   * `enum`: instead of `min/max/step` for named options (keys are raw values).
   * `writeable`: leave `false` unless you have confirmed the register on the real unit. A writeable parameter must also
     have a `native_name` (or `name`) equal to the firmware setting name, and must exist in the firmware allowlist.
     The firmware currently refuses all controls outside exact model `GMVC801005CNAD`; expanding that gate requires a
     separate firmware review and hardware verification.
   * `optional` + `condition`: parameter only meaningful when another parameter has a given value.
4. **Fill `modes` and `fault_codes`** from the unit's installation manual. Do not guess: leave a code out rather than invent a meaning.
5. **Validate**: `python3 scripts/validate_profiles.py` and `python3 -I -m unittest discover -s tests`. The contract test checks
   ranges against the firmware allowlist, sensor names against the component, and the example config against the entity contract.
6. **If the firmware lacks a register**: add the sensor to `METRICS`/`TEXTS` in `firmware/esphome/components/goodman_ble/__init__.py`, parse it in
   `goodman_ble.cpp`, and (only if writes are wanted) add it to `setting_write.h` with its raw limits. Add host tests
   (`firmware/esphome/tests/`) and use sanitized captured frames as fixtures. Re-flashing is a manual, reviewed step.
7. **Test on the real unit read-only first.** Enable writes only after the readings match the unit's own display.

## What "verified" should mean for a profile

* Model string seen live, and profile auto-selected.
* Every readable parameter compared with the unit's display or app.
* Fault codes taken from the manual for that board.
* For any writeable parameter: one write on the real unit, confirmed by readback, with the evidence recorded.
