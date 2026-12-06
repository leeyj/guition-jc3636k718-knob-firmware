# Code map — for people (and AI tools) changing the firmware

Read this before changing `knob/knob.ino`. It is one ~3,500-line file; this page tells you where things are,
what must not be broken, and the traps we already fell into. Hardware facts: [hardware.md](hardware.md).
Building and sharing a .bin: [release-build.md](release-build.md).

Anchors are **function names and section banners** (`// ---------- Name ----------`), not line numbers —
line numbers drift. `grep -n "^// ----------" knob/knob.ino` lists the sections.

## 1. Files

| File | What |
|---|---|
| `knob/knob.ino` | everything at run time (one file on purpose: Arduino builds it as one unit) |
| `knob/modes.h` | mode list, tuning numbers, ring colours, vendor HID / settings protocol constants |
| `knob/partitions.csv` | flash layout (one 6 MB app, no OTA) — picked up automatically |
| `knob/st77916_init.h` | LCD register init table |
| `knob/face_cat.c/.h`, `tools/face/` | the idle cat (generated C arrays + the generator) |
| `knob/font_*.c` | fonts converted with `lv_font_conv` |
| `knob/secrets.example.h` | template for `secrets.h` (Wi-Fi only; `secrets.h` is git-ignored) |
| `lvgl_config/lv_conf.h` | LVGL settings — copied **next to** the `lvgl` library folder, not used from the repo |
| `pc_agent/` | Windows agent for Radial mode (Python), see its README |
| `tools/flash.ps1`, `tools/screenshot.py` | flashing helper, serial screenshot |

## 2. `knob.ino` sections (top to bottom)

| Section banner | Key functions | Notes |
|---|---|---|
| header comment | — | feature list and **Safety choices** — read it |
| switches | `FW_VERSION`, `KNOB_WIFI`, `KNOB_NOW_PLAYING` | both switches 0 in the repo |
| RAM log | `DLog` | every log line also goes to a 1 MB PSRAM ring; use `DLog.print*`, not `Serial` |
| Pins | `TP_INT` … `KNOB_UP/DOWN`, `BAT_USB_MV` | some tuning numbers live here, not in `modes.h` |
| Display, Screenshot | `lcd_init`, `flush_cb`, `rounder_cb`, `shot_take` | `flush_cb` swaps bytes; rounder enforces even/odd areas |
| I2C: touch and haptics | `tp_read`, `touch_read_cb`, `haptic_fx` | CST816 at 0x15, DRV2605L at 0x5A |
| Knob | `knob_timer_cb` | 3 ms esp_timer; only counts `knob_steps` (+ debug log). Debounce numbers `KNOB_*_MS` |
| Bluetooth LE HID | `bt_init`, `bt_gap_event`, `bt_drop`, `bt_drop_replaced`, `bleInUse` | one tracked link `bt_conn`; 3 slots |
| GATT table | `bt_gatt_register`, `bt_gatt_access` | HID / battery / device info registered with NimBLE **by hand** |
| Store full | `BtDevCb`, `bt_store_dump` | keeps slot bonds when the bond / CCCD store is full |
| USB HID | `hid_send`, `agent_alive`, `agent_send` | BLE is used when USB is not live and the slot host is connected |
| HTTP mode, Now playing source | `http_task`, `np_wifi_task` | only with `KNOB_WIFI 1`; tasks on core 0, stacks in PSRAM |
| (scroll) | `accel_factor`, `scroll_send` | wheel units, hi-res, acceleration, fraction carry for BLE |
| LED ring, Toy | `led_tick`, `ring_flash`, `toy_*` | |
| Screen | `apply_mode`, `mode_color` | redraws everything per mode |
| Mode list | `menu_open`, `menu_move`, `menu_gesture_cb`, `long_cb` | long press |
| BT mode | `bt_ov_open`, `bt_tap`, `bt_turn`, `bt_loop` | browse / pair / forget, 60 s pairing window |
| Timer, Pages, Double tap | `timer_*`, `page_switch`, `scr_gesture_cb`, `tap_cb`, `dtap_*` | |
| Idle face, Now playing: screen | `face_init`, `face_tick`, `cover_*` | cat on `lv_layer_top` |
| Power | `bat_poll`, `power_loop`, `deep_sleep_now`, `WAKE_PINS`, `HOLD_PINS` | dim 30 s / sleep 3 min on battery; serial commands are read here |
| UI | `ui_build` | builds all widgets once |
| Settings channel | `settings_handle`, `settings_load`, `settings_reply`, `set_check_order` | PC → knob: order / hidden / Scroll direction / colours |
| `setup()`, `loop()` | | boot order matters (see §7); `loop()` = knob branch per mode, vendor HID out reports |

## 3. Where code runs

- **`loop()`** (Arduino task): all LVGL calls, all HID sending, vendor HID output reports (USB and BLE), NVS writes.
- **`knob_timer_cb`** (esp_timer task, every 3 ms): reads the two switch pins, adds to `knob_steps`. Nothing else.
- **NimBLE host task**: `bt_gap_event`, `bt_gatt_access`, the `BLEServerCallbacks`. They set flags / copy bytes; `loop()` acts.
- **`http_task` / `np_wifi_task`** (Wi-Fi builds only): network → on-screen values only.

Keep LVGL out of the other contexts.

## 4. NVS (namespace `knob`)

| Key | Type | What |
|---|---|---|
| `mode` | u8 | current mode **kind** (not list index) — that is why kinds are never renumbered |
| `order` | bytes | visible mode kinds in order, from the PC agent (missing kind = hidden). **Wins over `MODES[]`** |
| `axis_h`, `accel`, `scr_media` | bool | Scroll: horizontal axis, accel (off = fine), Media page |
| `rev_v`, `rev_h`, `col_v`, `col_h` | bool / u32 | Scroll direction and colours (settings channel) |
| `bt0`, `bt1`, `bt2`, `bt_sel` | bytes / u8 | BLE slot host addresses, selected slot |
| `b_on`, `b_t0`, `b_tl`, `b_run`, `bcurve`, `bc_i` | | battery run log and discharge curve |

There is no serial command to clear NVS. To reset the stored order without the agent: erase the flash
(`esptool erase-flash`) and flash again — this also forgets the Bluetooth pairings.

## 5. Vendor HID protocol (Radial + settings)

Report ID 6, 63 bytes, usage page 0xFF00, same on USB and BLE. Constants in `modes.h` (`AGENT_EV_*`, `SET_*`).

Knob → PC (input): `byte0 kind · byte1 delta (int8) · byte2 seq · byte3 format version`

| kind | Event | delta |
|---|---|---|
| 1 | turn | ± detents, clockwise + |
| 2 | tap | 0 |
| 3 | horizontal swipe | +1 finger moved left, −1 right |
| 4 | vertical swipe | +1 up, −1 down |
| 5 | settings reply | (only after a settings read / write) |

PC → knob (output): `byte0 1` = "agent alive" (kept for `AGENT_ALIVE_MS`, 3 s), `2` = read settings, `3` = write
settings (magic `KS`, format version, checksum — `settings_handle` checks every field and keeps the old values on
any error). Output reports can **never** carry keys or actions. Kinds 4 / 5 in the knob→PC direction were once
planned for cover data; they are not received.

Changing the report **size** changes the HID descriptor → every PC must remove and re-pair the knob. Adding a
new kind number does not.

## 6. Adding a mode — full checklist

1. `modes.h`: new `ModeKind` value (next free number, never renumber), `MODES[]` entry (ASCII name — Montserrat),
   ring colours.
2. `knob.ino`: `mode_color`, `apply_mode` (icon, label, which buttons show), `tap_cb`, the knob branch in `loop()`,
   `led_tick`.
3. **Fall-through traps:** a kind not handled in the `loop()` knob branch ends in the final `else` → `scroll_send`;
   a kind not handled in `tap_cb` ends in the Scroll double-tap logic. Handle the new kind explicitly in both.
4. The mode list fits 6 items at normal spacing, 7 packed (`menu_open`). An 8th needs layout work.
5. `pc_agent/hid_log.py` `MODE_NAMES`, or the agent's Knob window shows "Mode N".
6. New gesture callback? Start it with `lv_indev_wait_release(lv_indev_active())` (§8).
7. Check: build with **both** switch settings, the symbol check (§7), turn / tap / long press / swipe, sleep and wake,
   USB and BLE.

## 7. Safety rules

Keep these if you fork — they are why the device is safe to leave plugged into a work PC.

1. **PC input only from a hand action.** `hid_send` / `scroll_send` / `agent_send` are called only from the knob
   branch of `loop()`, `tap_cb`, and swipe handlers. Network data and PC output reports only change the screen or the
   settings listed in §5.
2. **No keyboard HID.** The mouse sends wheel / pan only (X, Y, buttons always 0). Shortcuts belong in the PC agent.
3. **Modes are defined in the firmware only.** Nothing downloads a mode list or actions.
4. **No listening ports, no OTA.** Only outgoing connections, and only in `KNOB_WIFI 1` builds.
5. **No personal data in source.** Wi-Fi settings go in `secrets.h` (git-ignored).

Symbol check after a build (`xtensa-esp-elf-nm` from the ESP32 package tools, `-C` demangles):

```
xtensa-esp-elf-nm -C knob/build/knob.ino.elf | findstr /i "USBHIDKeyboard ArduinoOTA WebServer mdns httpd WiFiServer esp_bluedroid"
```

must print nothing. `nimble` and `USBHIDVendor` are expected. With `KNOB_WIFI 0`, `WiFi` and `HTTPClient`
must not appear either.

## 8. Traps we fell into

| Symptom | Cause / fix |
|---|---|
| Black screen after boot | the wait for USB CDC at the top of `setup()` (4 s, 0.6 s after a hand wake) was removed — keep it |
| BLE on → reboot (StoreProhibited) in `setCallbacks` | core 3.3.x frees BLE memory at boot unless `bleInUse()` returns true — keep the override |
| BLE start fails (`ctrl status 0`) | internal RAM fragmented → BLE must start **before** the display and Wi-Fi in `setup()` |
| USB serial dies once BLE is on | internal RAM exhausted → LVGL pool in PSRAM (`lv_conf.h`), draw buffers 24 lines, task stacks in PSRAM |
| BLE wheel does nothing / assert | the library's `BLEHIDDevice` drops a second report with the same UUID → the GATT table is registered directly with NimBLE (`bt_gatt_register`). Changing it = every host re-pairs |
| Slow BLE reconnect after sleep | do not assume event order: `onAuthenticationComplete` can arrive **before** `onConnect` |
| Pairing window held by another paired PC (fixed 1.4.1) | NimBLE accepts several links, the firmware tracks one (`bt_conn`). Handle numbers are reused within seconds → compare handle **and** `bt_conn`; clear on the GAP disconnect event; retry a refused terminate (`bt_drop`, `bt_drop_replaced`) |
| A PC's pairing lost when a 3rd host pairs (fixed 1.2.10) | bond store 3 bonds / 8 CCCDs (prebuilt core, fixed); each PC subscribes 4–5 → `BtDevCb` deletes non-slot bonds first. Serial `k` shows the store |
| Swipe to another page, release → that page's tap action fires too | LVGL 9 still sends `SHORT_CLICKED` after a gesture → `lv_indev_wait_release(lv_indev_active())` first in every gesture callback |
| Mode changes after reboot when a mode was inserted mid-list | old versions stored the list index; now the kind is stored — never renumber kinds |
| COM port disappears after closing a serial monitor; screen frozen, knob and touch dead, only a ROM port left | the port was closed with DTR on / RTS off → the chip reset into ROM download mode. Recover: `esptool --port <ROM port> --before no-reset --after watchdog-reset read-mac`. Open the serial port with DTR and RTS both on |
| `arduino-cli upload` / IDE Upload fails | the port changes during the 1200 bps reset → use esptool or `tools/flash.ps1` |
| A random odd symptom (screen garbage, BLE refusing, crash) | check internal / DMA lowest free first (serial `m`) — on ESP32-S3 boards we have seen a few dozen free bytes of DMA RAM break the display |

Logs: serial `l` dumps the RAM log (also covers time on battery / BLE — plug in within ~3 min of the problem).
Boot log `[crash]` = summary of the last core dump (`addr2line -e knob/build/knob.ino.elf <addr>`).
Serial commands: [README → Serial commands](../README.md#serial-commands).
