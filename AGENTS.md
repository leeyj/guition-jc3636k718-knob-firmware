# Notes for AI coding agents

Firmware for the Guition JC3636K718 knob (ESP32-S3, Arduino core 3.3.x, LVGL 9.2.2) plus a Windows PC agent
(`pc_agent/`, Python). Not the Waveshare knob — different pins.

Read first: [docs/code-map.md](docs/code-map.md) (map of `knob/knob.ino`, safety rules, traps, PC agent in §11),
[docs/hardware.md](docs/hardware.md) (pins, memory). Sharing a .bin: [docs/release-build.md](docs/release-build.md).

Do not break these without the user saying so:

- **No keyboard HID.** The device sends volume / media keys, wheel and vendor events only. Shortcuts are done by
  the PC agent (Radial mode).
- **PC input only from a hand action** (knob, tap, swipe). Network data and PC → knob reports may change what the knob
  shows, never cause input. Details: code-map.md §7.
- **No OTA, no listening ports.** Wi-Fi (off by default) only makes outgoing requests.
- **Never renumber `ModeKind`** — NVS stores the kind. A stored mode order in NVS overrides `MODES[]`.
- **Internal / DMA RAM is nearly full** because of BLE. Do not enlarge the LCD draw buffers; put big buffers in PSRAM.
  Keep BLE init before the display in `setup()`, keep `bleInUse()` and the USB CDC wait.
- Changing the HID report descriptor or the GATT table makes every paired PC re-pair — say so in the change notes.
- New vendor report kinds: code-map.md §5 lists the numbers in use and the two places that must accept them.
- Handle a new mode explicitly in the `loop()` knob branch, `tap_cb`, `apply_mode` and `mode_color` (unhandled kinds
  behave like Scroll). On a knob with a stored mode order a new mode starts hidden — see code-map.md §4.
- **Never commit personal data:** `knob/secrets.h`, `pc_agent/config.json`, logs. Never share a Wi-Fi build.

Build (needs core 3.3.x, LVGL 9.2.2 and `lvgl_config/lv_conf.h` copied **next to** the `lvgl` library folder — README →
What you need). Arduino IDE 2 brings `arduino-cli.exe` in `resources/app/lib/backend/resources/`:

    arduino-cli compile --fqbn esp32:esp32:esp32s3:CDCOnBoot=cdc,USBMode=default,UploadMode=cdc,FlashMode=qio,FlashSize=16M,PartitionScheme=custom,PSRAM=opi --output-dir knob/build knob

Flash (README → Flash) — **ask the user before every flash**, and check that the port is the knob:

- First time over the stock firmware: back up the whole stock flash first. It is the only sure way back.
- Later: `tools/flash.ps1 -Mac <knob MAC>` writes only the app. `arduino-cli upload` does not work on this board.
- `erase-flash` and a full image also delete the Bluetooth pairings and settings.

Checks after a change: build (no new warnings), the symbol check in code-map.md §7, then on a real knob:
turn / tap / long press / swipe, sleep and wake, USB and Bluetooth. Say which of these you did not do.
