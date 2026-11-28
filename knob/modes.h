/* Knob modes and tuning numbers.
 *
 * Modes live only in the firmware (nothing is downloaded at run time), so the
 * device can never be told over a network to send other USB input.
 *
 * Adding a mode: append to ModeKind and MODES[] (append only - the selected
 * mode is stored in NVS by index), give it ring colours below, then handle it in
 * knob.ino: mode_color, apply_mode, tap_cb, the knob branch in loop(), led_tick.
 */
#pragma once
#include <stdint.h>
#ifndef KNOB_WIFI
#define KNOB_WIFI 0             // set in knob.ino
#endif

enum ModeKind : uint8_t {
  MODE_PC_VOLUME = 0,   // turn = volume keys (1 key per detent, 2% on Windows), tap = play/pause, speaker icon = mute
  MODE_SCROLL    = 1,   // turn = mouse wheel (vertical or horizontal), tap = switch axis
  MODE_TIMER     = 2,   // turn = set minutes (while stopped), tap = start/pause. LED ring = remaining time
  MODE_HTTP      = 3,   // KNOB_WIFI only: turn / tap = HTTP POST to HTTP_URL (secrets.h). No USB input is sent
};

struct ModeDef {
  const char *name;     // shown at the top and in the mode list (Montserrat font -> ASCII)
  ModeKind kind;
};

// List order = order in the long-press mode list
static const ModeDef MODES[] = {
  {"PC volume", MODE_PC_VOLUME},
  {"Scroll",    MODE_SCROLL},
  {"Timer",     MODE_TIMER},
#if KNOB_WIFI
  {"HTTP",      MODE_HTTP},
#endif
};
static const int N_MODES = sizeof(MODES) / sizeof(MODES[0]);

// Volume: key presses per detent
#define VOL_KEYS_PER_STEP   1

// Scroll: wheel notches per detent. Clockwise = down (vertical) / right (horizontal)
#define SCROLL_V_PER_STEP   1
#define SCROLL_H_PER_STEP   1

// High-resolution wheel: when the host enables the Resolution Multiplier, one notch = WHEEL_HIRES units.
// A slow single detent is still exactly one notch; the extra resolution is only used for the fractional
// part of the acceleration factor. Set SCROLL_FINE below 1 for finer steps (0.5 = half a notch; app dependent).
#define WHEEL_HIRES         8
#define SCROLL_FINE         1.0f
// Acceleration (scroll only): speed = detents within ACCEL_WINDOW_MS. 1x up to ACCEL_START_SPS
// detents/s, ACCEL_MAX at ACCEL_FULL_SPS, linear in between
#define ACCEL_WINDOW_MS     250
#define ACCEL_START_SPS     8
#define ACCEL_FULL_SPS      24
#define ACCEL_MAX           4.0f

// Haptics (DRV2605L, LRA library 6 effect numbers):
//   1 Strong Click, 4 Sharp Click, 7 Soft Bump, 24/25/26 Sharp Tick 100/80/60%
// Ticks closer than HAPTIC_MIN_GAP_MS are skipped when spinning fast (end stops and taps always play)
#define HAP_SCROLL          26          // light tick
#define HAP_VOLUME          7           // Soft Bump
#define HAP_END             1           // "end stop" - timer 0/60 min, first/last item in the mode list
#define HAP_MENU            4           // mode list click
#define HAP_TAP             7
#define HAPTIC_MIN_GAP_MS   45

// Screen ring colours: MAIN = always-on background ring, FLASH = brief highlight when turning
#define RING_PC_MAIN        0x222222
#define RING_PC_FLASH       0xFFFFFF
#define RING_SCROLL_V_MAIN  0x0E3532    // dark teal
#define RING_SCROLL_V_FLASH 0x3FBFB2
#define RING_SCROLL_H_MAIN  0x3A2A0C    // dark amber
#define RING_SCROLL_H_FLASH 0xD9A23A
#define RING_TIMER_MAIN     0x2A1A3C    // dark purple
#define RING_TIMER_FLASH    0xB48CF0    // lavender (also the LED colour for remaining time)
#define RING_HTTP_MAIN      0x141E3A    // dark navy
#define RING_HTTP_FLASH     0x6F8FE8

// HTTP mode (KNOB_WIFI 1): detents are summed while a request is in flight and sent together.
// Body: {"event":"turn","delta":-3} or {"event":"tap"}. If the reply JSON has "value": <int>, it is shown
#define HTTP_DELTA_PER_STEP 1
#define HTTP_DELTA_MAX      50          // clamp per request
#define HTTP_TIMEOUT_MS     2000
#define WIFI_GIVEUP_MS      (20UL * 1000)   // on battery: give up Wi-Fi after this long without a connection

// Timer: 1 detent = 1 minute, max 60, one LED = 5 minutes.
// When done: 3 buzzes + blinking LEDs; tap or TIMER_RING_MS stops it
#define TIMER_MAX_MIN       60
#define TIMER_LED_MIN       5
#define TIMER_RING_MS       60000
#define TIMER_LED_PCT       22          // LED brightness while running (half when paused)

// Idle face (the cat): shown after this long without input. The first touch/turn only wakes the screen
#define FACE_IDLE_MS        (5UL * 60 * 1000)

// Bottom LED ring (12x WS2812): colour = the mode FLASH colour, brightness in %.
// Dim at rest, brighter while turning/tapping, then fades back
#define LED_DIM_PCT         6
#define LED_FLASH_PCT       45
#define LED_FADE_MS         450        // same length as the on-screen ring flash

// Mode list: long-press time, auto-close time
#define MODE_LONG_PRESS_MS  600
#define MODE_MENU_IDLE_MS   5000

// Power: only while the PC is NOT enumerating us (cable out, PC off or asleep - the board cannot tell
// which). While the PC holds the USB link the screen stays on. Wake = knob or touch -> reboot
#define DIM_IDLE_MS         (30UL * 1000)        // idle -> dim the backlight
#define SLEEP_IDLE_MS       (3UL * 60 * 1000)    // idle -> deep sleep (not while the timer runs or rings)
#define BL_DIM_LEVEL        20                   // 0..255 (normal BL_LEVEL is 160)
#define USB_GRACE_MS        5000                 // after boot, give the PC this long to enumerate us
#define BATLOG_WAKE_MIN     30                   // while asleep, wake this often just to log "still alive" (battery run time)
