# waveshare-knob-s3-firmware

**English** | [한국어](README.ko.md)

Arduino firmware for the **Waveshare ESP32-S3-Knob-Touch-LCD-1.8** (1.8" round 360×360 LCD, rotary knob,
touch, haptics, bottom LED ring) that turns it into a USB desk knob: PC volume, mouse-wheel scrolling and a timer,
with a cat that keeps you company when idle.

<img src="docs/cat_face.png" width="240" alt="idle cat face">

> **Why this exists:** on my unit **almost every pin differs from the public schematic and the Waveshare demo**,
> so the demo shows a black screen. The pin table below was verified on real hardware.
> Board revisions vary — check yours first (see [Check your board](#check-your-board)).

## Pins (verified on hardware)

| Signal | Schematic / demo | **This board** |
|---|---|---|
| LCD QSPI CLK | 13 | **11** |
| LCD D0 / D1 / D2 / D3 | 15 / 16 / 17 / 18 | **13 / 14 / 15 / 16** |
| LCD CS | 14 | **12** |
| LCD RST | 21 | **17** |
| Backlight (PWM) | 47 | **21** |
| I2C SDA / SCL | 11 / 12 | **9 / 10** |
| Touch INT / RST (CST816, 0x15) | 9 / 10 | **7 / 8** |
| Knob | encoder A/B 8 / 7 | **GPIO 1 = clockwise, GPIO 2 = counter-clockwise** (see below) |
| Bottom LED ring | not on the schematic | **GPIO 0, 12× WS2812, GRB order** |
| Haptics | DRV2605, ERM / library 1 in the demo | **DRV2605L (0x5A), LRA mode, library 6** |

Hardware notes that cost me time:

- **LCD** is an ST77916 on QSPI. It is driven here through Espressif's `esp_lcd_sh8601` QSPI driver with the
  ST77916 init table from the Waveshare demo. Areas must start on even and end on odd pixels (rounder callback).
- **The knob is not a quadrature encoder.** It is two direction switches: each detent gives one LOW pulse on *one*
  pin only (slow detent 45–255 ms; a light brush gives 12–33 ms pulses — ignore those on the first detent).
- **GPIO 0 (LED ring) is a boot strapping pin.** The firmware holds it high in deep sleep.
- **Haptics feel much better in LRA mode, library 6** (effect 7 "Soft Bump" for detents).
- **The board does not sense VBUS:** pulling the USB cable only produces a bus SUSPEND, the stack still says "mounted".
  Treat suspended as unplugged.
- Wait for the USB CDC port (up to 4 s) before initialising the panel; a build without that wait gave a blank screen.
- There is a second chip (ESP32-U4WDH) on the board. This firmware does not touch it.
  **USB-C orientation:** the [Waveshare wiki](https://www.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8) says
  flipping the plug switches the port between the ESP32-S3 and the ESP32. **On my unit it does not:** both
  orientations (C-to-C and A-to-C cables) connect only to the ESP32-S3, and the ESP32's USB-UART never shows up.
  This firmware only needs the ESP32-S3, so that is fine. If your board *does* reach the ESP32 when flipped,
  please open an issue — I'd like to know which revision behaves which way.

## Check your board

Flash, open the serial port (115200, **DTR and RTS on**) and look for:

```
[i2c] DRV2605 ok, CST816 ok
```

`MISSING` on both means your I2C is not on SDA 9 / SCL 10 → your board is a different revision
(e.g. the one matching the public schematic). Use the schematic pins instead.

## Features

| Mode | Turn | Tap | Other |
|---|---|---|---|
| **PC volume** | volume up/down (1 key per detent) | play/pause | speaker icon = mute |
| **Scroll** | mouse wheel, high-resolution + acceleration | vertical ↔ horizontal | horizontal = AC Pan (e.g. wide sheets in Excel) |
| **Timer** | set minutes (0–60) | start / pause | LED ring shows remaining time; buzzes when done |

- Long-press the screen → mode list (turn or swipe, tap to pick). The last mode is remembered.
- Bottom LED ring glows dimly in the mode colour and brightens while you turn.
- After 5 minutes idle the cat appears (blinks, glances around). The first touch/turn only wakes the screen.
- **On battery** (PC not holding the USB link): dims after 30 s, deep sleep after 3 min, knob or touch wakes it.
  The last battery run time is shown at the bottom (`bat 5h12m`).
- Tuning numbers (detent size, acceleration, haptic effects, colours, timeouts) are all in `knob/modes.h`.

Safety choices: Wi-Fi off by default, no Bluetooth, no OTA, no listening ports, **no HID keyboard** (the mouse only
sends wheel values). It can only change volume and scroll, even if something goes wrong.

### Optional: Wi-Fi + HTTP mode (e.g. Home Assistant)

Off by default. To turn it on:

1. Copy `knob/secrets.example.h` to `knob/secrets.h` and fill in Wi-Fi and `HTTP_URL`. **`secrets.h` is git-ignored — never commit it.**
2. In `knob/knob.ino` set `#define KNOB_WIFI 1` and build.

A fourth mode **HTTP** appears. Turning sends `POST HTTP_URL` with `{"event":"turn","delta":-3}`, tapping sends
`{"event":"tap"}` (detents turned while a request is in flight are added together). If the reply is JSON with
`"value": 42`, the number is shown on screen — e.g. reply with the current light level.
Works with a Home Assistant [webhook trigger](https://www.home-assistant.io/docs/automation/trigger/#webhook-trigger).

Still outgoing-only: nothing listens on the device, and replies never turn into USB input.
On battery, Wi-Fi gives up after 20 s without a connection and retries when the PC is back.

## What you need

| | What | Notes |
|---|---|---|
| 1 | **USB-C data cable** | Charge-only cables do not show a COM port. No USB driver is needed (the ESP32-S3 has native USB) |
| 2 | **Arduino IDE 2.x** ([download](https://www.arduino.cc/en/software)) or `arduino-cli` | Tested with arduino-cli 1.5.1 |
| 3 | **ESP32 board package by Espressif, 3.3.x** | IDE: *Boards Manager* → search `esp32` → install *esp32 by Espressif Systems*. Tested 3.3.10 |
| 4 | **LVGL 9.2.2** | IDE: *Library Manager* → search `lvgl` → install **9.2.2** (not 8.x, not 9.3+) |
| 5 | **`lvgl_config/lv_conf.h`** from this repo | Copy it **next to** the `lvgl` library folder: `Documents/Arduino/libraries/lv_conf.h` |
| 6 | **esptool** | Already included with the ESP32 package: `%LOCALAPPDATA%\Arduino15\packages\esp32\tools\esptool_py\<version>\esptool.exe` (Windows). Or `pip install esptool`. Older versions are called `esptool.py` and spell commands with `_` (`read_flash`, `write_flash`) |
| 7 | Windows PowerShell | Only for `tools/flash.ps1`. On macOS/Linux use the esptool commands below |
| 8 | *(optional)* Python 3 + Pillow + Chrome | Only to redraw the cat (`tools/face/make_face.py`) |

## Build

1. Open `knob/knob.ino` in the IDE and pick **ESP32S3 Dev Module** with:
   USB CDC On Boot = **Enabled**, USB Mode = **USB-OTG (TinyUSB)**, Flash Size = **16MB**,
   Partition Scheme = **Custom**, PSRAM = **OPI PSRAM**.
2. *Sketch → Export Compiled Binary*, or with arduino-cli:

```
arduino-cli compile --fqbn esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=default,UploadMode=cdc,FlashMode=qio,FlashSize=16M,PartitionScheme=custom,PSRAM=opi --output-dir knob/build knob
```

`knob/partitions.csv` is picked up automatically (one 6 MB app, no OTA). Output: `knob/build/knob.ino.bin`,
`knob.ino.bootloader.bin`, `knob.ino.partitions.bin` (the IDE's *Export* puts them one folder deeper, in
`knob/build/esp32.esp32.esp32s3/` — use that path below, or `-Bin` for the script).

## Flash

The IDE's *Upload* button / `arduino-cli upload` does **not** work with this USB setup. Use esptool (or the script).

**1. Enter download mode:** hold **BOOT**, press **reset** (or switch power on) → a new COM port appears.
The board has a battery, so it **stays** in download mode after unplugging — switch power off and on to leave it.

Check that the port is the **ESP32-S3**, not the second ESP32 chip:

```
esptool --port COMx chip-id
```

It should say `ESP32-S3`. If it says `ESP32`, your board switches chips by plug orientation (mine does not —
see the hardware notes): unplug, flip the USB-C plug 180°, try again — and please tell me in an issue.

**2. Back up your stock firmware (recommended).** Waveshare publishes the factory firmware
([BIN file](https://files.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8/ESP32-S3-Knob-Touch-LCD-1.8-BIN.zip)),
but the build on your unit may differ from it, so a backup of your own board is the exact way back:

```
esptool --port COMx read-flash 0 0x1000000 stock_16MB.bin
```

**3. First flash over the stock firmware** — the stock partition table is different, so write all three files:

```
esptool --port COMx write-flash 0x0 knob/build/knob.ino.bootloader.bin 0x8000 knob/build/knob.ino.partitions.bin 0x10000 knob/build/knob.ino.bin
```

Then switch power off and on. (`tools\flash.ps1 -RomPort COMx -First` does the same on Windows.)

> ⚠️ Step 3 from a **stock** board has not been tested by me yet — my board already ran this layout.
> The files and addresses are the standard Arduino ESP32 ones. If it works (or not) for you, please open an issue.

**4. Later updates — no buttons needed.** The script sends a 1200-baud "touch" to the running firmware, which
reboots into download mode, then writes only the app:

```
powershell -File tools\flash.ps1 -Mac aa:bb:cc:dd:ee:ff
```

`-Mac` (from `esptool --port COMx read-mac`) makes sure the right board is written when several ESP32 boards
are plugged in (they all use the same USB ID). Without the script: download mode, then
`esptool --port COMx write-flash 0x10000 knob/build/knob.ino.bin`.

**Restore the stock firmware:** download mode, then either your backup —
`esptool --port COMx write-flash 0 stock_16MB.bin` — or the official BIN, following the wiki's
[BIN File Flashing](https://www.waveshare.com/wiki/ESP32-S3-Knob-Touch-LCD-1.8#BIN_File_Flashing) section
(take care to pick the ESP32-S3 file, not the ESP32 one).

## The cat

`tools/face/cat.html` is the drawing (SVG). `python tools/face/make_face.py` renders it with headless Chrome into
`knob/face_cat.c` (360×360 RGB565). The eyes are drawn by the firmware (`cat_eye` in `knob.ino`) so they can blink.
Make it your own cat.

## License

MIT — see `LICENSE`. A few bundled files keep their own licenses (Espressif driver: Apache-2.0, font: OFL 1.1,
Waveshare init table) — see `THIRD_PARTY_NOTICES.md`.

Not affiliated with Waveshare. Hardware revisions differ; use at your own risk.
