/* USB desk knob firmware for the Waveshare ESP32-S3-Knob-Touch-LCD-1.8 (360x360 round LCD)
 * https://github.com/leeyj/waveshare-knob-s3-firmware  - MIT License
 *
 * What it does
 *   - USB composite device: CDC (log + 1200 bps reset for flashing) + HID Consumer Control + wheel-only mouse
 *   - Modes (modes.h): PC volume / Scroll / Timer. Long-press the screen = mode list (turn or swipe, tap to pick)
 *       PC volume: detent = volume key, tap = play/pause, speaker icon = mute
 *       Scroll:    detent = wheel notch (high-resolution wheel + acceleration), tap = vertical <-> horizontal
 *       Timer:     turn = minutes, tap = start/pause, LED ring = remaining time
 *   - Bottom LED ring (12x WS2812): dim mode colour, brighter while turning
 *   - Haptics: DRV2605L in LRA mode, per-mode effects and "end stop" bumps
 *   - Idle face: a cat that blinks and looks around (face_cat.c + eyes drawn in code)
 *   - Battery: when the PC is not holding the USB link -> dim after 30 s, deep sleep after 3 min,
 *     knob or touch wakes it. Logs how long the last battery run lasted ("bat 5h12m" on screen)
 *
 * Pins: this board revision does NOT match the public schematic / Waveshare demo pins.
 *   The values below were verified on real hardware - see README "Pins". Check your board first.
 *
 * Optional Wi-Fi (KNOB_WIFI 1, off by default): adds an "HTTP" mode - turn / tap send an HTTP POST to the URL
 *   in secrets.h (copy secrets.example.h), e.g. a Home Assistant webhook. Outgoing connections only.
 *
 * Safety choices (keep them if you fork):
 *   - No OTA, no listening ports, no Bluetooth. Firmware is flashed over USB only.
 *     Wi-Fi is compiled in only with KNOB_WIFI 1, and then only makes outgoing requests
 *   - Data from the network never produces USB input (the HTTP task only updates on-screen values)
 *   - No HID keyboard. The mouse only sends wheel / pan (x, y and buttons are always 0)
 *   - The second chip on the board (ESP32-U4WDH) is not touched
 *
 * Build: see README (arduino-cli, ESP32 core 3.x, LVGL 9.2)
 */

#define FW_VERSION "1.1.0"
#define KNOB_WIFI 0             // 1 = Wi-Fi + HTTP mode (needs secrets.h)

#include <lvgl.h>
#include <Wire.h>
#include "driver/spi_master.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_ops.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "esp_lcd_sh8601.h"
#include "st77916_init.h"
#include "USB.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "esp_rtc_time.h"
#include "driver/rtc_io.h"
#include "driver/gpio.h"
#include "USBHIDConsumerControl.h"
#include "USBHID.h"
#include <Preferences.h>
#include "modes.h"
#if KNOB_WIFI
#include <WiFi.h>
#include <HTTPClient.h>
#include "secrets.h"            // WIFI_SSID, WIFI_PASSWORD, HTTP_URL (+ optional HTTP_AUTH_HEADER / HTTP_AUTH_VALUE)
#endif

#define LCD_W 360
#define LCD_H 360
// ---- Pins (verified on hardware; they differ from the public schematic) ----
#define LCD_CLK  11             // ST77916, QSPI
#define LCD_CS   12
#define LCD_D0   13
#define LCD_D1   14
#define LCD_D2   15
#define LCD_D3   16
#define LCD_RST  17
#define LCD_BL   21             // backlight, LEDC PWM
#define TP_INT   7              // CST816 touch
#define TP_RST   8
#define I2C_SDA  9              // CST816 @0x15, DRV2605L @0x5A
#define I2C_SCL  10
// The knob is NOT a quadrature encoder: it is two direction switches.
// Each detent gives one LOW pulse on one pin only (slow detent ~45-255 ms, light brush 12-33 ms)
#define KNOB_DOWN 2             // counter-clockwise = -1
#define KNOB_UP   1             // clockwise = +1
// Bottom LED ring (the translucent band between knob and base): 12x WS2812, GRB order.
// GPIO 0 is a boot strapping pin - keep it high-impedance/high at reset
#define LED_PIN   0
#define LED_N     12

#define TP_ADDR  0x15
#define DRV_ADDR 0x5A

#define BL_LEVEL 160            // 0..255
#define KNOB_TICK_MS     3      // knob sampling period
#define KNOB_MIN_LOW_MS  40     // first detent of a turn: shorter LOW pulses are ignored (brushes)
#define KNOB_RUN_LOW_MS  6      // while already turning the same way, accept pulses this short (fast spins)
#define KNOB_RUN_GAP_MS  400    // a pulse within this time of the previous detent = "still turning"

LV_FONT_DECLARE(font_clock80);

static esp_lcd_panel_handle_t panel = NULL;
static esp_lcd_panel_io_handle_t lcd_io = NULL;   // kept for the sleep-in command
static lv_display_t *disp = NULL;
static lv_obj_t *arc, *icon, *target, *info, *mute_btn, *tlabel;
static lv_obj_t *menu = NULL, *menu_items[N_MODES];
static lv_timer_t *menu_timer = NULL;
static int menu_sel = 0;
static USBHIDConsumerControl Consumer;

// Wheel-only mouse with a Resolution Multiplier (the stock USBHIDMouse descriptor has none).
// Buttons and X/Y exist only so Windows treats it as a mouse - they are always 0.
// Feature report: 1 byte, bits 0-1 = vertical multiplier on, bits 2-3 = horizontal
static const uint8_t WHEEL_DESC[] = {
  0x05, 0x01, 0x09, 0x02, 0xA1, 0x01,                  // Generic Desktop / Mouse / Application
  0x85, HID_REPORT_ID_MOUSE,
  0x09, 0x01, 0xA1, 0x00,                              // Pointer / Physical
  0x05, 0x09, 0x19, 0x01, 0x29, 0x05, 0x15, 0x00, 0x25, 0x01, 0x95, 0x05, 0x75, 0x01, 0x81, 0x02,   // 5 buttons (unused)
  0x95, 0x01, 0x75, 0x03, 0x81, 0x03,
  0x05, 0x01, 0x09, 0x30, 0x09, 0x31, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x02, 0x81, 0x06,   // X, Y (always 0)
  0xA1, 0x02,                                          // Logical: vertical wheel
  0x09, 0x48, 0x15, 0x00, 0x25, 0x01, 0x35, 0x01, 0x45, WHEEL_HIRES, 0x75, 0x02, 0x95, 0x01, 0xB1, 0x02,   // Resolution Multiplier
  0x35, 0x00, 0x45, 0x00,
  0x09, 0x38, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,                         // Wheel
  0xC0,
  0xA1, 0x02,                                          // Logical: horizontal wheel
  0x09, 0x48, 0x15, 0x00, 0x25, 0x01, 0x35, 0x01, 0x45, WHEEL_HIRES, 0x75, 0x02, 0x95, 0x01, 0xB1, 0x02,
  0x35, 0x00, 0x45, 0x00,
  0x75, 0x04, 0x95, 0x01, 0xB1, 0x03,                  // feature padding, 4 bits
  0x05, 0x0C, 0x0A, 0x38, 0x02, 0x15, 0x81, 0x25, 0x7F, 0x75, 0x08, 0x95, 0x01, 0x81, 0x06,       // AC Pan
  0xC0,
  0xC0, 0xC0,
};

class WheelHID : public USBHIDDevice {
public:
  USBHID hid;
  volatile uint8_t feat = 0;                           // multipliers enabled by the host
  WheelHID() { static bool added = false; if (!added) { added = true; USBHID::addDevice(this, sizeof(WHEEL_DESC)); } }
  void begin() { hid.begin(); }
  bool hires(bool horizontal) { return (feat >> (horizontal ? 2 : 0)) & 3; }
  uint16_t _onGetDescriptor(uint8_t *dst) override { memcpy(dst, WHEEL_DESC, sizeof(WHEEL_DESC)); return sizeof(WHEEL_DESC); }
  uint16_t _onGetFeature(uint8_t id, uint8_t *buf, uint16_t len) override {
    if (id != HID_REPORT_ID_MOUSE || !len) return 0;
    buf[0] = feat;
    return 1;
  }
  void _onSetFeature(uint8_t id, const uint8_t *buf, uint16_t len) override {
    if (id == HID_REPORT_ID_MOUSE && len) feat = buf[len - 1];   // last byte, with or without a leading report id
  }
  bool send(int8_t wheel, int8_t pan) {
    uint8_t r[5] = {0, 0, 0, (uint8_t)wheel, (uint8_t)pan};
    return hid.SendReport(HID_REPORT_ID_MOUSE, r, sizeof r);
  }
};
static WheelHID Wheel;
static Preferences prefs;

// Current mode (NVS "knob": mode, axis_h)
static int cur_mode = 0;
static bool scroll_h = false;                 // scroll axis: false = vertical, true = horizontal
static bool usb_ok_now = false;
static volatile bool usb_suspended = false;   // USB events (cable out / PC asleep = SUSPEND)
static void usb_event_cb(void *, esp_event_base_t base, int32_t id, void *) {
  if (base != ARDUINO_USB_EVENTS) return;
  if (id == ARDUINO_USB_SUSPEND_EVENT) usb_suspended = true;
  else if (id == ARDUINO_USB_RESUME_EVENT || id == ARDUINO_USB_STARTED_EVENT) usb_suspended = false;
}

// Timer
enum TimerState { T_IDLE, T_RUN, T_PAUSE, T_DONE };
static TimerState timer_st = T_IDLE;
static int timer_set_min = 0;                  // minutes set with the knob (while stopped)
static uint32_t timer_end = 0, timer_left = 0, timer_done_t = 0;
// Idle face
static bool face_on = false;
static uint32_t last_input = 0;
static volatile bool face_wake_req = false;

// ---------- Display ----------
static bool on_trans_done(esp_lcd_panel_io_handle_t io, esp_lcd_panel_io_event_data_t *e, void *ctx) {
  lv_display_flush_ready((lv_display_t *)ctx);
  return false;
}

static void flush_cb(lv_display_t *d, const lv_area_t *a, uint8_t *px) {
  lv_draw_sw_rgb565_swap(px, lv_area_get_size(a));          // panel wants big-endian RGB565
  esp_lcd_panel_draw_bitmap(panel, a->x1, a->y1, a->x2 + 1, a->y2 + 1, px);
}

// The panel only accepts areas that start on even and end on odd coordinates
static void rounder_cb(lv_event_t *e) {
  lv_area_t *a = (lv_area_t *)lv_event_get_param(e);
  a->x1 &= ~1; a->y1 &= ~1;
  a->x2 |= 1;  a->y2 |= 1;
}

static uint32_t tick_cb(void) { return millis(); }

static void lcd_init() {
  spi_bus_config_t bus = SH8601_PANEL_BUS_QSPI_CONFIG(LCD_CLK, LCD_D0, LCD_D1, LCD_D2, LCD_D3, LCD_W * 40 * 2);
  ESP_ERROR_CHECK(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO));

  lv_init();
  lv_tick_set_cb(tick_cb);
  disp = lv_display_create(LCD_W, LCD_H);
  lv_display_set_color_format(disp, LV_COLOR_FORMAT_RGB565);

  esp_lcd_panel_io_handle_t io = NULL;
  esp_lcd_panel_io_spi_config_t io_cfg = SH8601_PANEL_IO_QSPI_CONFIG(LCD_CS, on_trans_done, disp);
  ESP_ERROR_CHECK(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &io_cfg, &io));
  lcd_io = io;

  // The ST77916 is driven through the SH8601 QSPI driver with the ST77916 init table
  sh8601_vendor_config_t vcfg = {};
  vcfg.init_cmds = lcd_init_cmds;
  vcfg.init_cmds_size = sizeof(lcd_init_cmds) / sizeof(lcd_init_cmds[0]);
  vcfg.flags.use_qspi_interface = 1;
  esp_lcd_panel_dev_config_t pcfg = {};
  pcfg.reset_gpio_num = LCD_RST;
  pcfg.rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB;
  pcfg.bits_per_pixel = 16;
  pcfg.vendor_config = &vcfg;
  ESP_ERROR_CHECK(esp_lcd_new_panel_sh8601(io, &pcfg, &panel));
  ESP_ERROR_CHECK(esp_lcd_panel_reset(panel));
  ESP_ERROR_CHECK(esp_lcd_panel_init(panel));
  ESP_ERROR_CHECK_WITHOUT_ABORT(esp_lcd_panel_disp_on_off(panel, true));

  const size_t buf_px = LCD_W * 36;
  void *b1 = heap_caps_malloc(buf_px * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  void *b2 = heap_caps_malloc(buf_px * 2, MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL);
  Serial.printf("[lcd] buf %p %p, dma free %u largest %u\n", b1, b2,
                (unsigned)heap_caps_get_free_size(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL),
                (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_DMA | MALLOC_CAP_INTERNAL));
  lv_display_set_buffers(disp, b1, b2, buf_px * 2, LV_DISPLAY_RENDER_MODE_PARTIAL);
  lv_display_set_flush_cb(disp, flush_cb);
  lv_display_add_event_cb(disp, rounder_cb, LV_EVENT_INVALIDATE_AREA, NULL);

  bool bl_ok = ledcAttach(LCD_BL, 20000, 8);
  ledcWrite(LCD_BL, BL_LEVEL);
  Serial.printf("[lcd] backlight %s\n", bl_ok ? "ok" : "FAILED");
}

// ---------- I2C: touch and haptics ----------
static bool i2c_write(uint8_t addr, uint8_t reg, uint8_t val) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(val);
  return Wire.endTransmission() == 0;
}

static bool tp_read(uint16_t *x, uint16_t *y) {
  uint8_t d[7] = {0};
  Wire.beginTransmission(TP_ADDR);
  Wire.write(0x00);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(TP_ADDR, 7) != 7) return false;
  for (int i = 0; i < 7; i++) d[i] = Wire.read();
  if (!d[2]) return false;
  *x = ((d[3] & 0x0F) << 8) | d[4];
  *y = ((d[5] & 0x0F) << 8) | d[6];
  return true;
}

// A touch that wakes the face only wakes the screen; that finger is ignored until it lifts
static bool touch_swallow = false;

static void touch_read_cb(lv_indev_t *indev, lv_indev_data_t *data) {
  uint16_t x, y;
  if (tp_read(&x, &y)) {
    if (face_on || touch_swallow) {
      if (face_on) face_wake_req = true;
      touch_swallow = true;
      data->state = LV_INDEV_STATE_RELEASED;
      return;
    }
    last_input = millis();
    data->point.x = x > LCD_W - 1 ? LCD_W - 1 : x;
    data->point.y = y > LCD_H - 1 ? LCD_H - 1 : y;
    data->state = LV_INDEV_STATE_PRESSED;
  } else {
    touch_swallow = false;
    data->state = LV_INDEV_STATE_RELEASED;
  }
}

// Haptics: DRV2605L, LRA mode, library 6 (the Waveshare demo uses ERM / library 1, which feels weak)
static bool drv_ok = false;

static void haptic_apply() {
  i2c_write(DRV_ADDR, 0x01, 0x00);                         // MODE: out of standby, internal trigger
  i2c_write(DRV_ADDR, 0x1A, 0xB6);                         // FEEDBACK: bit7 N_ERM_LRA = LRA
  i2c_write(DRV_ADDR, 0x03, 6);                            // LIBRARY 6 (LRA)
  i2c_write(DRV_ADDR, 0x04, 7);                            // one waveform: #7 Soft Bump
  i2c_write(DRV_ADDR, 0x05, 0);
}

// Play one effect (modes.h HAP_*). Skipped if closer than HAPTIC_MIN_GAP_MS unless always
static void haptic_fx(uint8_t fx, bool always = false) {
  if (!drv_ok) return;
  static uint32_t last = 0;
  uint32_t now = millis();
  if (!always && now - last < HAPTIC_MIN_GAP_MS) return;
  last = now;
  i2c_write(DRV_ADDR, 0x04, fx);                           // haptic_pulses may have changed the sequence
  i2c_write(DRV_ADDR, 0x05, 0);
  i2c_write(DRV_ADDR, 0x0C, 1);                            // GO
}

static void haptic_tick() { haptic_fx(HAP_TAP, true); }

// Same effect n times, 250 ms apart (timer done = 3)
static void haptic_pulses(int n) {
  if (!drv_ok || n < 1) return;
  if (n > 4) n = 4;                                        // 8 sequence slots (effect + pause)
  uint8_t reg = 0x04;
  for (int i = 0; i < n; i++) {
    i2c_write(DRV_ADDR, reg++, 7);
    if (i < n - 1) i2c_write(DRV_ADDR, reg++, 0x80 | 25);  // bit7 = pause, 25 x 10 ms
  }
  if (reg <= 0x0B) i2c_write(DRV_ADDR, reg, 0);
  i2c_write(DRV_ADDR, 0x0C, 1);
}

// ---------- Knob (two direction switches) ----------
// Sampled every 3 ms; a detent counts when the pin goes back HIGH after a long enough LOW
static volatile int32_t knob_steps = 0;
static volatile uint16_t knob_log[16];        // pulse lengths for the serial log (0x4000 = UP pin, 0x8000 = ignored)
static volatile uint8_t knob_log_w = 0;

static void knob_timer_cb(void *) {
  static uint16_t low_ms[2] = {0, 0};
  static uint32_t last_ok[2] = {0, 0};
  static uint32_t pending[2] = {0, 0};          // time of an ignored short pulse - a second one soon after = fast spin
  const int pins[2] = {KNOB_DOWN, KNOB_UP};
  for (int k = 0; k < 2; k++) {
    if (digitalRead(pins[k]) == LOW) {
      if (low_ms[k] < 60000) low_ms[k] += KNOB_TICK_MS;
    } else if (low_ms[k]) {
      uint32_t now = millis();
      int n = 0;
      if (low_ms[k] >= KNOB_RUN_LOW_MS) {
        if (last_ok[k] && now - last_ok[k] < KNOB_RUN_GAP_MS) n = 1;                // still turning
        else if (pending[k] && now - pending[k] < KNOB_RUN_GAP_MS) n = 2;           // two short pulses = fast spin started
        else if (low_ms[k] >= KNOB_MIN_LOW_MS) n = 1;                               // one slow detent
        else pending[k] = now;                                                      // single brush = hold back
      }
      bool ok = n > 0;
      if (ok) { knob_steps += k ? n : -n; last_ok[k] = now; pending[k] = 0; }
      knob_log[knob_log_w & 15] = (low_ms[k] & 0x3FFF) | (k ? 0x4000 : 0) | (ok ? 0 : 0x8000);
      knob_log_w++;
      low_ms[k] = 0;
    }
  }
}

// ---------- USB HID ----------
// Nothing is sent while the PC is not holding the link (SendReport would block the UI)
static bool hid_send(uint16_t key, int times = 1) {
  if (!USB) return false;
  for (int i = 0; i < times; i++) {
    Consumer.press(key);
    Consumer.release();
  }
  return true;
}

// ---------- HTTP mode (KNOB_WIFI) ----------
// Rule: data from the network never creates USB input. This task only touches http_* values, never HID.
// Detents pile up in http_pending; the task sends one request at a time (detents turned meanwhile go in the next)
#if KNOB_WIFI
static portMUX_TYPE http_mux = portMUX_INITIALIZER_UNLOCKED;
static int32_t http_pending = 0;
static bool http_tap_req = false;
static volatile uint32_t http_seq = 0;         // +1 per finished request
static volatile int http_code = 0;             // last HTTP status (<= 0 = connection error)
static volatile int http_value = INT32_MIN;    // "value" from the last reply, if any

static bool http_post(const String &body) {
  if (WiFi.status() != WL_CONNECTED) { http_code = -1; return false; }
  HTTPClient http;
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(1500);
  if (!http.begin(HTTP_URL)) { http_code = -1; return false; }
  http.addHeader("Content-Type", "application/json");
#ifdef HTTP_AUTH_HEADER
  http.addHeader(HTTP_AUTH_HEADER, HTTP_AUTH_VALUE);
#endif
  int code = http.POST(body);
  if (code >= 200 && code < 300) {
    String r = http.getString();
    int i = r.indexOf("\"value\"");
    if (i >= 0) http_value = r.substring(r.indexOf(':', i) + 1).toInt();
  }
  http.end();
  http_code = code;
  Serial.printf("[http] %s -> %d\n", body.c_str(), code);
  return code >= 200 && code < 300;
}

static void http_task(void *) {
  for (;;) {
    int32_t d;
    bool tap;
    portENTER_CRITICAL(&http_mux);
    d = http_pending; http_pending = 0;
    tap = http_tap_req; http_tap_req = false;
    portEXIT_CRITICAL(&http_mux);
    if (tap) { http_post("{\"event\":\"tap\"}"); http_seq++; }
    if (d) {
      if (d > HTTP_DELTA_MAX) d = HTTP_DELTA_MAX;
      if (d < -HTTP_DELTA_MAX) d = -HTTP_DELTA_MAX;
      http_post("{\"event\":\"turn\",\"delta\":" + String(d) + "}");
      http_seq++;
    }
    vTaskDelay(pdMS_TO_TICKS(20));
  }
}
#endif

// Acceleration: detents within ACCEL_WINDOW_MS -> detents/s -> factor. Slow = 1x
static float accel_factor(int n) {
  static uint32_t t_ring[16];
  static uint8_t c_ring[16], w = 0;
  uint32_t now = millis();
  t_ring[w & 15] = now; c_ring[w & 15] = n; w++;
  int sum = 0;
  for (int i = 0; i < 16; i++) if (c_ring[i] && now - t_ring[i] < ACCEL_WINDOW_MS) sum += c_ring[i];
  float sps = sum * 1000.0f / ACCEL_WINDOW_MS;
  if (sps <= ACCEL_START_SPS) return 1.0f;
  if (sps >= ACCEL_FULL_SPS) return ACCEL_MAX;
  return 1.0f + (ACCEL_MAX - 1.0f) * (sps - ACCEL_START_SPS) / (ACCEL_FULL_SPS - ACCEL_START_SPS);
}

// Wheel only: x, y = 0, no buttons. Clockwise (+) = down (vertical) / right (horizontal).
// With the host's Resolution Multiplier on, one notch = WHEEL_HIRES units (keeps the fraction of the
// acceleration factor); otherwise whole notches and the fraction carries over to the next detent
static bool scroll_send(int steps) {
  if (!USB) return false;
  static float frac = 0;
  static int last_dir = 0;
  int dir = steps > 0 ? 1 : -1, n = steps * dir;
  if (dir != last_dir) { frac = 0; last_dir = dir; }
  bool hi = Wheel.hires(scroll_h);
  float units = n * accel_factor(n) * SCROLL_FINE * (scroll_h ? SCROLL_H_PER_STEP : SCROLL_V_PER_STEP) * (hi ? WHEEL_HIRES : 1) + frac;
  int u = (int)units;
  frac = units - u;
  bool ok = true;
  while (u > 0) {                                      // max 127 per report
    int c = u > 127 ? 127 : u;
    u -= c;
    int8_t v = (int8_t)(c * dir);
    ok &= scroll_h ? Wheel.send(0, v) : Wheel.send(-v, 0);   // HID wheel + = up, AC Pan + = right
  }
  return ok;
}

// ---------- Bottom LED ring (WS2812 via RMT at 10 MHz = 0.1 us ticks) ----------
// Priority: turn flash (mode colour) > timer done (blink) > timer remaining > dim mode colour
static rmt_data_t led_buf[LED_N * 24];
static bool led_ok = false;
static uint32_t led_flash_t0 = 0;
static bool led_anim = false;
static uint32_t led_cols[LED_N], led_prev[LED_N];
static bool led_prev_ok = false;

static uint32_t mode_color(int m) {
  if (MODES[m].kind == MODE_PC_VOLUME) return RING_PC_FLASH;
  if (MODES[m].kind == MODE_TIMER) return RING_TIMER_FLASH;
  if (MODES[m].kind == MODE_HTTP) return RING_HTTP_FLASH;
  return scroll_h ? RING_SCROLL_H_FLASH : RING_SCROLL_V_FLASH;
}

static uint32_t scale_rgb(uint32_t rgb, int pct) {
  if (pct <= 0) return 0;
  return ((((rgb >> 16) & 255) * pct / 100) << 16) | ((((rgb >> 8) & 255) * pct / 100) << 8) | ((rgb & 255) * pct / 100);
}

static void led_push() {
  if (!led_ok || (led_prev_ok && !memcmp(led_cols, led_prev, sizeof(led_cols)))) return;
  memcpy(led_prev, led_cols, sizeof(led_cols));
  led_prev_ok = true;
  int k = 0;
  for (int i = 0; i < LED_N; i++) {
    const uint8_t grb[3] = {(uint8_t)(led_cols[i] >> 8), (uint8_t)(led_cols[i] >> 16), (uint8_t)led_cols[i]};
    for (int c = 0; c < 3; c++)
      for (int bit = 7; bit >= 0; bit--) {
        bool one = (grb[c] >> bit) & 1;
        led_buf[k].level0 = 1; led_buf[k].duration0 = one ? 8 : 4;    // 1 = 0.8 us high, 0 = 0.4 us high
        led_buf[k].level1 = 0; led_buf[k].duration1 = one ? 4 : 8;
        k++;
      }
  }
  rmtWrite(LED_PIN, led_buf, LED_N * 24, 5);                         // ~0.35 ms, line stays low after = reset
}

static void led_fill(uint32_t rgb) { for (int i = 0; i < LED_N; i++) led_cols[i] = rgb; }

static void led_flash() { led_flash_t0 = millis(); led_anim = true; }

static uint32_t timer_left_ms() {
  if (timer_st == T_RUN) { uint32_t n = millis(); return (int32_t)(timer_end - n) > 0 ? timer_end - n : 0; }
  if (timer_st == T_PAUSE) return timer_left;
  if (timer_st == T_IDLE) return (uint32_t)timer_set_min * 60000UL;
  return 0;
}

static void led_tick() {
  static uint32_t last = 0;
  uint32_t now = millis();
  if (now - last < 10) return;
  last = now;
  bool timer_mode = !menu && MODES[cur_mode].kind == MODE_TIMER;
  if (led_anim && now - led_flash_t0 >= LED_FADE_MS) led_anim = false;
  if (led_anim && !timer_mode) {                                     // turn flash (timer mode shows remaining LEDs instead)
    float f = 1.0f - (float)(now - led_flash_t0) / LED_FADE_MS;      // ease-out
    led_fill(scale_rgb(mode_color(menu ? menu_sel : cur_mode), LED_DIM_PCT + (int)((LED_FLASH_PCT - LED_DIM_PCT) * f * f)));
  } else if (timer_st == T_DONE) {                                   // timer done: blink
    led_fill((now / 400) % 2 ? scale_rgb(RING_TIMER_FLASH, LED_FLASH_PCT) : 0);
  } else if (timer_st == T_RUN || timer_st == T_PAUSE || (timer_mode && timer_set_min > 0)) {
    uint32_t left = timer_left_ms();                                 // remaining LEDs (one = 5 min, rounded up)
    int lit = (int)((left + TIMER_LED_MIN * 60000UL - 1) / (TIMER_LED_MIN * 60000UL));
    int pct = timer_st == T_RUN ? TIMER_LED_PCT : TIMER_LED_PCT / 2;
    for (int i = 0; i < LED_N; i++) led_cols[i] = i < lit ? scale_rgb(RING_TIMER_FLASH, pct) : 0;
  } else {
    led_fill(scale_rgb(mode_color(menu ? menu_sel : cur_mode), LED_DIM_PCT));
  }
  led_push();
}

// ---------- Screen ----------
// The ring is a "sent" cue, not a value: the half you turned towards lights up and fades
static void ring_fade_cb(void *o, int32_t v) {
  lv_obj_set_style_arc_opa((lv_obj_t *)o, (lv_opa_t)v, LV_PART_INDICATOR);
}

static void ring_flash(int dir) {        // +1 clockwise (right half), -1 counter-clockwise (left half), 0 whole ring
  // arc is rotated 135 deg: 0 = bottom left, 135 = top, 270 = bottom right
  if (dir > 0)      lv_arc_set_angles(arc, 135, 270);
  else if (dir < 0) lv_arc_set_angles(arc, 0, 135);
  else              lv_arc_set_angles(arc, 0, 270);
  lv_anim_t a;
  lv_anim_init(&a);
  lv_anim_set_var(&a, arc);
  lv_anim_set_exec_cb(&a, ring_fade_cb);
  lv_anim_set_values(&a, LV_OPA_COVER, LV_OPA_TRANSP);
  lv_anim_set_duration(&a, 450);
  lv_anim_set_path_cb(&a, lv_anim_path_ease_out);
  lv_anim_delete(arc, ring_fade_cb);
  lv_anim_start(&a);
  led_flash();                               // bottom LED ring flashes too
}

// Show the current mode: name at the top, centre icon, ring colours, mute button
static void apply_mode() {
  ModeKind kind = MODES[cur_mode].kind;
  bool pc = kind == MODE_PC_VOLUME, timer = kind == MODE_TIMER, net = kind == MODE_HTTP;
  uint32_t mc = pc ? RING_PC_MAIN  : timer ? RING_TIMER_MAIN  : net ? RING_HTTP_MAIN  : scroll_h ? RING_SCROLL_H_MAIN  : RING_SCROLL_V_MAIN;
  uint32_t fc = pc ? RING_PC_FLASH : timer ? RING_TIMER_FLASH : net ? RING_HTTP_FLASH : scroll_h ? RING_SCROLL_H_FLASH : RING_SCROLL_V_FLASH;
  lv_obj_set_style_arc_color(arc, lv_color_hex(mc), LV_PART_MAIN);
  lv_obj_set_style_arc_color(arc, lv_color_hex(fc), LV_PART_INDICATOR);

  const char *axis = scroll_h ? LV_SYMBOL_LEFT LV_SYMBOL_RIGHT : LV_SYMBOL_UP LV_SYMBOL_DOWN;
  bool live;                                  // white = will be sent, grey = cannot send
  if (net) {
#if KNOB_WIFI
    bool wifi = WiFi.status() == WL_CONNECTED;
    int code = http_code, v = http_value;
    live = wifi && code >= 0 && !(code > 0 && (code < 200 || code >= 300));
    if (!wifi)                        lv_label_set_text_fmt(target, "%s (Wi-Fi off)", MODES[cur_mode].name);
    else if (code < 0)                lv_label_set_text_fmt(target, "%s (no server)", MODES[cur_mode].name);
    else if (code && (code < 200 || code >= 300)) lv_label_set_text_fmt(target, "%s (HTTP %d)", MODES[cur_mode].name, code);
    else if (v != INT32_MIN)          lv_label_set_text_fmt(target, "%s  %d", MODES[cur_mode].name, v);
    else                              lv_label_set_text(target, MODES[cur_mode].name);
#else
    live = false;
#endif
  } else if (timer) {
    live = true;
    lv_label_set_text_fmt(target, "%s%s", MODES[cur_mode].name,
                          timer_st == T_PAUSE ? " (paused)" : timer_st == T_DONE ? " (done)" : "");
  } else {
    live = usb_ok_now;
    if (pc) lv_label_set_text_fmt(target, "%s%s", MODES[cur_mode].name, usb_ok_now ? "" : " (USB off)");
    else    lv_label_set_text_fmt(target, "%s %s%s", MODES[cur_mode].name, axis, usb_ok_now ? "" : " (USB off)");
  }
  lv_obj_set_style_text_color(target, live ? lv_color_white() : lv_color_hex(0x5a5a5a), 0);

  // Timer mode shows the remaining time instead of an icon (timer_show refreshes it)
  if (timer) { lv_obj_add_flag(icon, LV_OBJ_FLAG_HIDDEN); lv_obj_remove_flag(tlabel, LV_OBJ_FLAG_HIDDEN); }
  else       { lv_obj_remove_flag(icon, LV_OBJ_FLAG_HIDDEN); lv_obj_add_flag(tlabel, LV_OBJ_FLAG_HIDDEN); }
  lv_label_set_text(icon, pc ? LV_SYMBOL_VOLUME_MAX : net ? LV_SYMBOL_WIFI : axis);
  lv_obj_set_style_text_color(icon, lv_color_hex(pc ? 0xFFFFFF : fc), 0);
  lv_obj_update_layout(icon);
  lv_obj_set_style_transform_pivot_x(icon, lv_obj_get_width(icon) / 2, 0);
  lv_obj_set_style_transform_pivot_y(icon, lv_obj_get_height(icon) / 2, 0);

  if (pc) lv_obj_remove_flag(mute_btn, LV_OBJ_FLAG_HIDDEN);
  else    lv_obj_add_flag(mute_btn, LV_OBJ_FLAG_HIDDEN);
}

// Timer remaining mm:ss (dim when paused)
static void timer_show() {
  uint32_t left = timer_left_ms();
  uint32_t sec = (left + 999) / 1000;
  lv_label_set_text_fmt(tlabel, "%02u:%02u", (unsigned)(sec / 60), (unsigned)(sec % 60));
  lv_obj_set_style_text_color(tlabel, timer_st == T_PAUSE ? lv_color_hex(0x6a6a6a)
                              : timer_st == T_DONE ? lv_color_hex(RING_TIMER_FLASH) : lv_color_white(), 0);
}

// A tap first stops a finished (ringing) timer. Returns true if it did - that tap does nothing else
static bool tap_clears_alert() {
  if (timer_st == T_DONE) {
    timer_st = T_IDLE;
    apply_mode();
    timer_show();
    Serial.println("[timer] done -> stop");
    return true;
  }
  return false;
}

static void save_mode() {
  prefs.putUChar("mode", (uint8_t)cur_mode);
  prefs.putBool("axis_h", scroll_h);
}

// ---------- Mode list (long press) ----------
static void menu_render() {
  for (int i = 0; i < N_MODES; i++) {
    bool s = i == menu_sel;
    lv_obj_set_style_text_color(menu_items[i], s ? lv_color_white() : lv_color_hex(0x5a5a5a), 0);
    lv_obj_set_style_bg_opa(menu_items[i], s ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
  }
}

static void menu_close(bool apply) {
  if (!menu) return;
  if (menu_timer) { lv_timer_delete(menu_timer); menu_timer = NULL; }
  lv_obj_delete_async(menu);                 // may be called from the menu's own event
  menu = NULL;
  if (apply && menu_sel != cur_mode) {
    cur_mode = menu_sel;
    save_mode();
  }
  apply_mode();
  Serial.printf("[mode] %s -> %s\n", apply ? "pick" : "timeout", MODES[cur_mode].name);
}

static void menu_timeout_cb(lv_timer_t *t) {
  menu_timer = NULL;                         // repeat count 1 -> LVGL deletes it after this
  menu_close(false);
}

// Move the highlight (knob and swipe). Tap confirms
static void menu_move(int delta) {
  int s = menu_sel + delta;
  int was = menu_sel;
  menu_sel = s < 0 ? 0 : s >= N_MODES ? N_MODES - 1 : s;
  menu_render();
  if (menu_timer) lv_timer_reset(menu_timer);
  if (menu_sel == was && delta) haptic_fx(HAP_END, true);   // past the first/last item = end-stop bump
  else haptic_fx(HAP_MENU);
  Serial.printf("[mode] select %s\n", MODES[menu_sel].name);
}

// Swipe up = next item, swipe down = previous item
static void menu_gesture_cb(lv_event_t *e) {
  lv_dir_t d = lv_indev_get_gesture_dir(lv_indev_active());
  if (d == LV_DIR_TOP) menu_move(1);
  else if (d == LV_DIR_BOTTOM) menu_move(-1);
}

static void menu_tap_cb(lv_event_t *e) {     // tap outside the items = confirm the highlighted one
  haptic_tick();
  menu_close(true);
}

static void menu_item_cb(lv_event_t *e) {    // tap an item = pick it directly
  menu_sel = (int)(intptr_t)lv_event_get_user_data(e);
  haptic_tick();
  menu_close(true);
}

static void menu_open() {
  if (menu) return;
  menu = lv_obj_create(lv_screen_active());
  lv_obj_remove_style_all(menu);
  lv_obj_set_size(menu, LCD_W, LCD_H);
  lv_obj_set_style_bg_color(menu, lv_color_black(), 0);
  lv_obj_set_style_bg_opa(menu, LV_OPA_COVER, 0);
  lv_obj_add_flag(menu, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_add_event_cb(menu, menu_tap_cb, LV_EVENT_SHORT_CLICKED, NULL);
  lv_obj_add_event_cb(menu, menu_gesture_cb, LV_EVENT_GESTURE, NULL);

  lv_obj_t *t = lv_label_create(menu);
  lv_obj_set_style_text_color(t, lv_color_hex(0x5a5a5a), 0);
  lv_label_set_text(t, "MODE");
  lv_obj_align(t, LV_ALIGN_CENTER, 0, -128);

  for (int i = 0; i < N_MODES; i++) {
    lv_obj_t *l = lv_label_create(menu);
    lv_obj_set_style_text_font(l, &lv_font_montserrat_24, 0);
    lv_obj_set_style_bg_color(l, lv_color_hex(0x262626), 0);
    lv_obj_set_style_radius(l, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_pad_hor(l, 22, 0);
    lv_obj_set_style_pad_ver(l, 8, 0);
    lv_label_set_text(l, MODES[i].name);
    lv_obj_align(l, LV_ALIGN_CENTER, 0, (int32_t)((i * 2 - (N_MODES - 1)) * 26));   // 52 px apart
    lv_obj_add_flag(l, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_ext_click_area(l, 5);            // finger-sized, without overlapping neighbours
    lv_obj_add_event_cb(l, menu_item_cb, LV_EVENT_SHORT_CLICKED, (void *)(intptr_t)i);
    menu_items[i] = l;
  }

  lv_obj_t *h = lv_label_create(menu);
  lv_obj_set_style_text_color(h, lv_color_hex(0x3a3a3a), 0);
  lv_label_set_text(h, "turn / swipe  -  tap");
  lv_obj_align(h, LV_ALIGN_CENTER, 0, 128);

  menu_sel = cur_mode;
  menu_render();
  menu_timer = lv_timer_create(menu_timeout_cb, MODE_MENU_IDLE_MS, NULL);
  lv_timer_set_repeat_count(menu_timer, 1);
  // Ignore the finger that opened the list until it lifts - otherwise lifting it picks the item underneath
  touch_swallow = true;
  haptic_tick();
  Serial.println("[mode] menu open");
}

static void long_cb(lv_event_t *e) { menu_open(); }

// ---------- Timer ----------
static void timer_tap() {                    // start / pause / resume
  uint32_t now = millis();
  if (timer_st == T_IDLE && timer_set_min > 0) { timer_end = now + (uint32_t)timer_set_min * 60000UL; timer_st = T_RUN; }
  else if (timer_st == T_RUN)                  { timer_left = timer_left_ms(); timer_st = T_PAUSE; }
  else if (timer_st == T_PAUSE && timer_left)  { timer_end = now + timer_left; timer_st = T_RUN; }
  Serial.printf("[timer] tap -> %d (set %d min)\n", (int)timer_st, timer_set_min);
  apply_mode();
  timer_show();
}

static void timer_turn(int delta) {          // set minutes only while stopped (ignored while running)
  if (timer_st == T_RUN) return;
  int cur = timer_st == T_PAUSE ? (int)((timer_left + 59999) / 60000) : timer_set_min;
  int m = cur + delta;
  m = m < 0 ? 0 : m > TIMER_MAX_MIN ? TIMER_MAX_MIN : m;
  if (m == cur && delta) haptic_fx(HAP_END, true);       // past 0 / 60 min = end-stop bump
  else haptic_fx(HAP_VOLUME);
  timer_set_min = m;
  if (timer_st == T_PAUSE) {
    if (m == 0) timer_st = T_IDLE;           // turned all the way down = cancel
    else timer_left = (uint32_t)m * 60000UL;
  }
  apply_mode();
  timer_show();
}

static void timer_loop() {                   // detect end, auto stop after TIMER_RING_MS, refresh seconds
  uint32_t now = millis();
  if (timer_st == T_RUN && (int32_t)(timer_end - now) <= 0) {
    timer_st = T_DONE;
    timer_done_t = now;
    haptic_pulses(3);
    apply_mode();
    Serial.println("[timer] done");
  } else if (timer_st == T_DONE && now - timer_done_t >= TIMER_RING_MS) {
    timer_st = T_IDLE;
    apply_mode();
    Serial.println("[timer] done -> auto stop");
  }
  static uint32_t last = 0;
  if (now - last >= 250 && MODES[cur_mode].kind == MODE_TIMER) { last = now; timer_show(); }
}

// Screen tap (SHORT_CLICKED - not sent after a long press)
static void tap_cb(lv_event_t *e) {
  if (tap_clears_alert()) { haptic_tick(); return; }
  if (MODES[cur_mode].kind == MODE_TIMER) {
    timer_tap();
  } else if (MODES[cur_mode].kind == MODE_PC_VOLUME) {
    bool ok = hid_send(CONSUMER_CONTROL_PLAY_PAUSE);
    Serial.printf("[hid] play/pause %s\n", ok ? "sent" : "no usb");
  } else if (MODES[cur_mode].kind == MODE_HTTP) {
#if KNOB_WIFI
    portENTER_CRITICAL(&http_mux);
    http_tap_req = true;                     // sent by http_task
    portEXIT_CRITICAL(&http_mux);
#endif
  } else {
    scroll_h = !scroll_h;
    save_mode();
    apply_mode();
    Serial.printf("[mode] scroll axis %s\n", scroll_h ? "H" : "V");
  }
  haptic_tick();
  ring_flash(0);
}

static void mute_cb(lv_event_t *e) {
  lv_event_stop_bubbling(e);                 // do not also trigger the screen tap (play/pause)
  if (tap_clears_alert()) { haptic_tick(); return; }
  bool ok = hid_send(CONSUMER_CONTROL_MUTE);
  haptic_tick();
  ring_flash(0);
  Serial.printf("[hid] mute %s\n", ok ? "sent" : "no usb");
}

// ---------- Idle face: the cat ----------
// Head, ears, whiskers, nose and mouth = face_cat.c (360x360 RGB565, made by tools/face/make_face.py
// from tools/face/cat.html). The eyes are drawn here so they can blink and look around.
// The drawing was designed on a 466 px canvas, hence FACE_K.
#include "face_cat.h"
#define FACE_FRAME_MS 80
#define FACE_K       (360.0f / 466.0f)
#define CAT_EYE_LX   (183 * FACE_K)
#define CAT_EYE_RX   (283 * FACE_K)
#define CAT_EYE_Y    (222 * FACE_K)
#define CAT_EYE_W    (16 * FACE_K)              // ellipse radius x
#define CAT_EYE_H    (21 * FACE_K)              // ellipse radius y
#define CAT_LOOK_PX  5                          // sideways glance (stays inside the head)
#define CAT_EYE_RGB  0xFFF4DC
static uint16_t *face_buf;
static lv_obj_t *face_cv;
static uint32_t face_sig = 0;

static inline void px_blend(int x, int y, uint32_t rgb, float a) {
  if (a <= 0.004f || x < 0 || y < 0 || x >= LCD_W || y >= LCD_H) return;
  if (a > 1) a = 1;
  uint16_t &d = face_buf[y * LCD_W + x];
  int dr = (d >> 11) << 3, dg = ((d >> 5) & 63) << 2, db = (d & 31) << 3;
  int r = (rgb >> 16) & 255, g = (rgb >> 8) & 255, b = rgb & 255;
  d = lv_color_to_u16(lv_color_make(dr + (int)((r - dr) * a), dg + (int)((g - dg) * a), db + (int)((b - db) * a)));
}

static void face_init() {
  face_buf = (uint16_t *)heap_caps_malloc(LCD_W * LCD_H * 2, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
  if (!face_buf) { Serial.println("[face] no psram"); return; }
  memset(face_buf, 0, LCD_W * LCD_H * 2);
  face_cv = lv_canvas_create(lv_layer_top());                     // covers the mode list too
  lv_canvas_set_buffer(face_cv, face_buf, LCD_W, LCD_H, LV_COLOR_FORMAT_RGB565);
  lv_obj_center(face_cv);
  lv_obj_add_flag(face_cv, LV_OBJ_FLAG_HIDDEN);
}

static void face_show(bool on) {
  if (!face_buf || on == face_on) return;
  face_on = on;
  face_sig = 0;
  if (on) {
    if (menu) menu_close(false);
    lv_obj_remove_flag(face_cv, LV_OBJ_FLAG_HIDDEN);
  } else {
    lv_obj_add_flag(face_cv, LV_OBJ_FLAG_HIDDEN);
  }
  Serial.printf("[face] %s\n", on ? "on" : "off");
}

// Eyelid line: nothing above this y is drawn (the head shows through). cover 0 = open, 1 = shut
static float cat_lid(float cx, float cy, float cover) {
  return cy - CAT_EYE_H + 2 * CAT_EYE_H * cover;
}

static void cat_disc(float cx, float cy, float r, uint32_t rgb, float opa, float ecy, float lid) {
  for (int y = (int)(cy - r - 1); y <= (int)(cy + r + 1); y++)
    for (int x = (int)(cx - r - 1); x <= (int)(cx + r + 1); x++) {
      float px = x + 0.5f, py = y + 0.5f;
      if (py < lid) continue;
      float e = r - hypotf(px - cx, py - cy);
      px_blend(x, y, rgb, opa * fminf(fmaxf(e + 0.5f, 0), 1));
    }
}

// One cat eye: ellipse + soft glow + two highlights
static void cat_eye(float cx, float cy, float cover, uint32_t rgb) {
  const float G = 0.6f;                                        // glow width (fraction of the radius)
  float lid = cat_lid(cx, cy, cover);
  for (int y = (int)(cy - CAT_EYE_H * (1 + G)) - 1; y <= (int)(cy + CAT_EYE_H * (1 + G)) + 1; y++)
    for (int x = (int)(cx - CAT_EYE_W * (1 + G)) - 1; x <= (int)(cx + CAT_EYE_W * (1 + G)) + 1; x++) {
      float px = x + 0.5f, py = y + 0.5f;
      if (py < lid) continue;
      float dx = (px - cx) / CAT_EYE_W, dy = (py - cy) / CAT_EYE_H, d = sqrtf(dx * dx + dy * dy);
      float edge = (1 - d) * CAT_EYE_W;                        // ~px to the edge
      float a = fminf(fmaxf(edge + 0.5f, 0), 1);
      if (d > 1 && d < 1 + G) { float g = 1 - (d - 1) / G; a = fmaxf(a, 0.28f * g * g); }
      px_blend(x, y, rgb, a);
    }
  cat_disc(cx + 5 * FACE_K, cy - 8 * FACE_K, 5.5f * FACE_K, 0xFFFFFF, 1.0f, cy, lid);
  cat_disc(cx - 5 * FACE_K, cy + 7 * FACE_K, 2.4f * FACE_K + 0.4f, 0xFFFFFF, 0.7f, cy, lid);
}

static void face_tick() {
  if (!face_on) return;
  static uint32_t last = 0, blink_at = 0, blink_until = 0, look_next = 0;
  static float look = 0, look_to = 0;
  const int blink_len = 150;
  uint32_t t = millis();
  if (t - last < FACE_FRAME_MS) return;
  last = t;
  if (t > blink_at) { blink_until = t + blink_len; blink_at = t + 3400 + esp_random() % 2600; }
  float blink = t < blink_until ? sinf(PI * (1.0f - (float)(blink_until - t) / blink_len)) : 0;
  if (t > look_next) {                                        // glance sideways now and then
    uint32_t r = esp_random() % 100;
    look_to = r < 55 ? 0 : (r < 78 ? -CAT_LOOK_PX : CAT_LOOK_PX);
    look_next = t + 2500 + esp_random() % 4000;
  }
  look += (look_to - look) * 0.25f;

  int lk = (int)lroundf(look);
  uint32_t sig = ((uint32_t)(lk + 16) << 20) ^ ((uint32_t)lroundf(blink * 40) << 25) ^ 0x80000000u;
  if (sig == face_sig) return;                               // redraw only when something changed
  face_sig = sig;

  memcpy(face_buf, face_cat_base, sizeof(face_cat_base));
  cat_eye(CAT_EYE_LX + lk, CAT_EYE_Y, blink, CAT_EYE_RGB);
  cat_eye(CAT_EYE_RX + lk, CAT_EYE_Y, blink, CAT_EYE_RGB);
  lv_obj_invalidate(face_cv);
}

// ---------- Power: dim, deep sleep, battery run time ----------
// Wake pins: knob 1, 2 and touch INT 7 - all idle high, low when turned/touched (ext1 ANY_LOW)
static const gpio_num_t WAKE_PINS[] = {(gpio_num_t)KNOB_UP, (gpio_num_t)KNOB_DOWN, (gpio_num_t)TP_INT};
// Pins held during deep sleep: LED data 0 = high (strapping pin, so never held low; a steady level is not
// data for WS2812), backlight 21 = low (off), touch RST 8 = high (touch must stay alive to wake us via INT)
static const struct { int pin; int level; } HOLD_PINS[] = {{LED_PIN, 1}, {LCD_BL, 0}, {TP_RST, 1}};

// Battery run log (NVS "knob": b_on = on battery, b_t0 = start, b_tl = last seen alive; RTC seconds survive deep sleep)
static char batt_note[24] = "";
static uint64_t rtc_s() { return esp_rtc_get_time_us() / 1000000ULL; }

static void batlog_touch() {
  if (prefs.getBool("b_on", false)) prefs.putULong64("b_tl", rtc_s());
}

static void batlog_boot() {
  esp_reset_reason_t r = esp_reset_reason();
  if ((r == ESP_RST_POWERON || r == ESP_RST_BROWNOUT) && prefs.getBool("b_on", false)) {
    // Power was lost during a battery run = battery ran flat. Run time = until the last log entry
    // (may read up to BATLOG_WAKE_MIN short)
    uint64_t t0 = prefs.getULong64("b_t0", 0), tl = prefs.getULong64("b_tl", 0);
    uint32_t min = tl > t0 ? (uint32_t)((tl - t0) / 60) : 0;
    prefs.putUInt("b_run", min);
    prefs.putBool("b_on", false);
    Serial.printf("[batt] last battery run %lu min (reset %d)\n", (unsigned long)min, (int)r);
  }
  uint32_t m = prefs.getUInt("b_run", 0);
  if (m) snprintf(batt_note, sizeof batt_note, "  bat %luh%02lum", (unsigned long)(m / 60), (unsigned long)(m % 60));
}

static void sleep_arm_and_go() {
  uint64_t mask = 0;
  for (gpio_num_t p : WAKE_PINS) {
    mask |= 1ULL << p;
    rtc_gpio_pullup_en(p);
    rtc_gpio_pulldown_dis(p);
  }
  esp_sleep_pd_config(ESP_PD_DOMAIN_RTC_PERIPH, ESP_PD_OPTION_ON);   // keep RTC pull-ups
  esp_sleep_enable_ext1_wakeup(mask, ESP_EXT1_WAKEUP_ANY_LOW);
  esp_sleep_enable_timer_wakeup((uint64_t)BATLOG_WAKE_MIN * 60ULL * 1000000ULL);
  gpio_deep_sleep_hold_en();
  esp_deep_sleep_start();
}

// Timer wake while asleep: log only and go straight back to sleep (no screen, no USB; pin holds stay)
static void sleep_timer_wake_path() {
  prefs.begin("knob", false);
  batlog_touch();
  prefs.end();
  sleep_arm_and_go();
}

static bool wake_pin_low() {
  for (gpio_num_t p : WAKE_PINS) if (digitalRead(p) == LOW) return true;
  return false;
}

static void deep_sleep_now() {
  Serial.printf("[sleep] deep sleep (idle %lus, usb %d)\n", (unsigned long)((millis() - last_input) / 1000), (int)usb_ok_now);
  Serial.flush();
  batlog_touch();
  ledcWrite(LCD_BL, 0);
  if (lcd_io) {
    esp_lcd_panel_io_tx_param(lcd_io, (0x02 << 24) | (0x28 << 8), NULL, 0);   // display off
    esp_lcd_panel_io_tx_param(lcd_io, (0x02 << 24) | (0x10 << 8), NULL, 0);   // sleep in
  }
  led_fill(0); led_prev_ok = false; led_push(); delay(2);
  if (drv_ok) i2c_write(DRV_ADDR, 0x01, 0x40);                                 // DRV2605 standby
#if KNOB_WIFI
  WiFi.disconnect(true, false);
  WiFi.mode(WIFI_OFF);
#endif
  if (led_ok) rmtDeinit(LED_PIN);
  ledcDetach(LCD_BL);
  for (auto &h : HOLD_PINS) {
    pinMode(h.pin, OUTPUT);
    digitalWrite(h.pin, h.level);
    gpio_hold_en((gpio_num_t)h.pin);
  }
  sleep_arm_and_go();
}

// Called from loop: when the PC is not holding the link -> dim, then deep sleep; log battery time
static void power_loop() {
  uint32_t now = millis();
  bool batt = !usb_ok_now && now > USB_GRACE_MS;   // "battery side" = PC not enumerating us
  uint32_t idle = now - last_input;

  // battery run start / end, "alive" entry every minute
  static bool b_on = prefs.getBool("b_on", false);
  static uint32_t b_last = 0;
  if (batt && !b_on) {
    b_on = true;
    prefs.putULong64("b_t0", rtc_s()); prefs.putULong64("b_tl", rtc_s()); prefs.putBool("b_on", true);
    b_last = now;
    Serial.println("[batt] PC not mounted -> battery run start");
  } else if (!batt && b_on && usb_ok_now) {
    b_on = false;
    prefs.putBool("b_on", false);
    Serial.println("[batt] PC mounted -> battery run cleared");
  }
  if (b_on && now - b_last >= 60000) { b_last = now; batlog_touch(); }

  // dim
  static bool dimmed = false;
  bool want_dim = batt && idle >= DIM_IDLE_MS;
  if (want_dim != dimmed) {
    dimmed = want_dim;
    ledcWrite(LCD_BL, dimmed ? BL_DIM_LEVEL : BL_LEVEL);
    Serial.printf("[sleep] %s\n", dimmed ? "dim" : "bright");
  }

#if KNOB_WIFI
  // Wi-Fi: on battery, give up after WIFI_GIVEUP_MS without a connection (stop searching when away); retry when the PC is back
  static uint32_t wifi_ok_t = 0;
  static bool wifi_off = false;
  if (WiFi.status() == WL_CONNECTED) wifi_ok_t = now;
  if (batt && !wifi_off && now - wifi_ok_t > WIFI_GIVEUP_MS && now > WIFI_GIVEUP_MS) {
    wifi_off = true;
    WiFi.disconnect(true, false);
    WiFi.mode(WIFI_OFF);
    Serial.println("[wifi] give up (battery) -> off");
  } else if (wifi_off && usb_ok_now) {
    wifi_off = false;
    wifi_ok_t = now;
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    Serial.println("[wifi] PC mounted -> retry");
  }
#endif

  // deep sleep (not while the timer runs or rings; if a wake pin is already low, try again later)
  bool force = false;
  while (Serial.available()) if (Serial.read() == 'z') force = true;   // test: send 'z' over serial = sleep now
  if (force || (batt && idle >= SLEEP_IDLE_MS && timer_st != T_RUN && timer_st != T_DONE)) {
    if (!wake_pin_low()) deep_sleep_now();
  }
}

// ---------- UI ----------
static void ui_build() {
  lv_obj_t *scr = lv_screen_active();
  lv_obj_set_style_bg_color(scr, lv_color_black(), 0);
  lv_obj_set_style_bg_opa(scr, LV_OPA_COVER, 0);
  lv_obj_add_event_cb(scr, tap_cb, LV_EVENT_SHORT_CLICKED, NULL);
  lv_obj_add_event_cb(scr, long_cb, LV_EVENT_LONG_PRESSED, NULL);

  arc = lv_arc_create(scr);
  lv_obj_set_size(arc, 330, 330);
  lv_obj_center(arc);
  lv_arc_set_rotation(arc, 135);
  lv_arc_set_bg_angles(arc, 0, 270);
  lv_arc_set_mode(arc, LV_ARC_MODE_NORMAL);
  lv_obj_remove_style(arc, NULL, LV_PART_KNOB);
  lv_obj_remove_flag(arc, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_set_style_arc_width(arc, 10, LV_PART_MAIN);
  lv_obj_set_style_arc_width(arc, 10, LV_PART_INDICATOR);
  lv_obj_set_style_arc_color(arc, lv_color_hex(0x222222), LV_PART_MAIN);
  lv_obj_set_style_arc_color(arc, lv_color_white(), LV_PART_INDICATOR);
  lv_obj_set_style_arc_opa(arc, LV_OPA_TRANSP, LV_PART_INDICATOR);

  // Current mode name - always visible, so you never turn the wrong thing
  target = lv_label_create(scr);
  lv_obj_set_style_text_font(target, &lv_font_montserrat_24, 0);
  lv_obj_align(target, LV_ALIGN_CENTER, 0, -70);

  icon = lv_label_create(scr);
  lv_obj_set_style_text_font(icon, &lv_font_montserrat_24, 0);
  lv_obj_set_style_text_color(icon, lv_color_white(), 0);
  lv_obj_set_style_transform_scale(icon, 512, 0);        // 2x
  lv_label_set_text(icon, LV_SYMBOL_VOLUME_MAX);
  lv_obj_align(icon, LV_ALIGN_CENTER, 0, 0);
  lv_obj_update_layout(icon);
  lv_obj_set_style_transform_pivot_x(icon, lv_obj_get_width(icon) / 2, 0);
  lv_obj_set_style_transform_pivot_y(icon, lv_obj_get_height(icon) / 2, 0);

  // Mute: speaker icon at the bottom (finger-sized hit area)
  mute_btn = lv_obj_create(scr);
  lv_obj_remove_style_all(mute_btn);
  lv_obj_set_size(mute_btn, 90, 70);
  lv_obj_align(mute_btn, LV_ALIGN_CENTER, 0, 95);
  lv_obj_add_flag(mute_btn, LV_OBJ_FLAG_CLICKABLE);
  lv_obj_add_event_cb(mute_btn, mute_cb, LV_EVENT_SHORT_CLICKED, NULL);
  lv_obj_add_event_cb(mute_btn, long_cb, LV_EVENT_LONG_PRESSED, NULL);
  lv_obj_t *mi = lv_label_create(mute_btn);
  lv_obj_set_style_text_font(mi, &lv_font_montserrat_24, 0);
  lv_obj_set_style_text_color(mi, lv_color_hex(0x8a8a8a), 0);
  lv_label_set_text(mi, LV_SYMBOL_MUTE);
  lv_obj_center(mi);

  // Version + last battery run time
  info = lv_label_create(scr);
  lv_obj_set_style_text_color(info, lv_color_hex(0x3a3a3a), 0);
  lv_obj_align(info, LV_ALIGN_CENTER, 0, 140);
  lv_label_set_text_fmt(info, FW_VERSION "%s", batt_note);

  // Timer remaining time (timer mode only) - large digit font (digits and ':' only)
  tlabel = lv_label_create(scr);
  lv_obj_set_style_text_font(tlabel, &font_clock80, 0);
  lv_obj_set_style_text_color(tlabel, lv_color_white(), 0);
  lv_obj_align(tlabel, LV_ALIGN_CENTER, 0, 5);
  lv_obj_add_flag(tlabel, LV_OBJ_FLAG_HIDDEN);
  lv_label_set_text(tlabel, "00:00");

  apply_mode();
}

void setup() {
  esp_sleep_wakeup_cause_t wake = esp_sleep_get_wakeup_cause();
  if (wake == ESP_SLEEP_WAKEUP_TIMER) sleep_timer_wake_path();   // back to sleep with pin holds intact (never returns)
  for (auto &h : HOLD_PINS) gpio_hold_dis((gpio_num_t)h.pin);
  bool woke_by_hand = wake == ESP_SLEEP_WAKEUP_EXT1;
  prefs.begin("knob", false);
  cur_mode = prefs.getUChar("mode", 0);
  if (cur_mode >= N_MODES) cur_mode = 0;
  scroll_h = prefs.getBool("axis_h", false);

  Consumer.begin();
  Wheel.begin();
  USB.onEvent(usb_event_cb);
  USB.productName("Desk Knob");
  USB.begin();
  Serial.begin(115200);
  // Wait a little for the CDC port (boot log). Do NOT remove: a build without this wait gave a blank
  // screen (backlight and flush were fine; cause unknown - probably the panel init ran too early).
  // After a hand wake from deep sleep wait only 0.6 s so waking feels quick. Blank screen? Check this first.
  for (uint32_t t0 = millis(); !Serial && millis() - t0 < (woke_by_hand ? 600 : 4000); ) delay(10);
  delay(100);
  Serial.printf("\n[knob] fw %s  wake %d\n", FW_VERSION, (int)wake);
  batlog_boot();
  if (woke_by_hand) touch_swallow = true;        // the waking finger only wakes

  // touch reset
  pinMode(TP_RST, OUTPUT);
  digitalWrite(TP_RST, LOW);  delay(10);
  digitalWrite(TP_RST, HIGH); delay(50);
  pinMode(TP_INT, INPUT_PULLUP);

  Wire.begin(I2C_SDA, I2C_SCL, 100000);
  Wire.beginTransmission(DRV_ADDR);
  drv_ok = Wire.endTransmission() == 0;
  Wire.beginTransmission(TP_ADDR);
  bool tp_ok = Wire.endTransmission() == 0;
  Serial.printf("[i2c] DRV2605 %s, CST816 %s\n", drv_ok ? "ok" : "MISSING", tp_ok ? "ok" : "MISSING");
  if (!drv_ok && !tp_ok) Serial.println("[i2c] nothing on SDA 9 / SCL 10 - your board revision may use other pins (see README)");
  if (drv_ok) haptic_apply();

  lcd_init();
  lv_indev_t *tp = lv_indev_create();
  lv_indev_set_type(tp, LV_INDEV_TYPE_POINTER);
  lv_indev_set_read_cb(tp, touch_read_cb);
  lv_indev_set_long_press_time(tp, MODE_LONG_PRESS_MS);
  ui_build();
  face_init();
  last_input = millis();
  Serial.println("[boot] ui ok");

  pinMode(KNOB_DOWN, INPUT_PULLUP);
  pinMode(KNOB_UP, INPUT_PULLUP);
  esp_timer_create_args_t ta = {};
  ta.callback = knob_timer_cb;
  ta.name = "knob";
  esp_timer_handle_t th;
  esp_timer_create(&ta, &th);
  esp_timer_start_periodic(th, KNOB_TICK_MS * 1000);

  led_ok = rmtInit(LED_PIN, RMT_TX_MODE, RMT_MEM_NUM_BLOCKS_1, 10000000);
  Serial.printf("[led] rmt %s\n", led_ok ? "ok" : "FAILED");

#if KNOB_WIFI
  WiFi.mode(WIFI_STA);
  WiFi.setHostname("knob");
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  xTaskCreatePinnedToCore(http_task, "http", 6144, NULL, 1, NULL, 0);   // outgoing HTTP only, nothing listens
#endif
}

void loop() {
  static uint8_t log_r = 0;
  while (log_r != knob_log_w) {
    uint16_t e = knob_log[log_r & 15]; log_r++;
    Serial.printf("[knob] pin %d low %ums%s\n", (e & 0x4000) ? KNOB_UP : KNOB_DOWN, e & 0x3FFF, (e & 0x8000) ? " (ignored)" : "");
  }

  // knob -> mode list / volume keys / wheel / timer
  static int32_t used_steps = 0;
  int32_t ks = knob_steps;
  int32_t steps = ks - used_steps;
  if (steps != 0 && face_on) {                 // on the face, the first turn only wakes the screen
    used_steps = ks;
    face_show(false);
    last_input = millis();
  } else if (steps != 0) {
    used_steps = ks;
    last_input = millis();
    int n = steps > 0 ? steps : -steps;
    if (n > 10) n = 10;                        // cap a burst at 10 detents
    int dir = steps > 0 ? 1 : -1;
    if (menu) {
      menu_move(dir * n);
    } else if (MODES[cur_mode].kind == MODE_TIMER) {
      timer_turn(dir * n);                     // LEDs show remaining time instead of a flash
      Serial.printf("[knob] %+ld timer %d min\n", (long)steps, timer_set_min);
    } else {
      bool ok = true;
      ModeKind kind = MODES[cur_mode].kind;
      if (kind == MODE_PC_VOLUME)
        ok = hid_send(dir > 0 ? CONSUMER_CONTROL_VOLUME_INCREMENT : CONSUMER_CONTROL_VOLUME_DECREMENT, n * VOL_KEYS_PER_STEP);
      else if (kind == MODE_HTTP) {
#if KNOB_WIFI
        portENTER_CRITICAL(&http_mux);
        http_pending += dir * n * HTTP_DELTA_PER_STEP;   // sent by http_task
        portEXIT_CRITICAL(&http_mux);
#endif
      } else
        ok = scroll_send(dir * n);
      ring_flash(dir);
      haptic_fx(kind == MODE_SCROLL ? HAP_SCROLL : HAP_VOLUME);
      Serial.printf("[knob] %+ld %s %s\n", (long)steps,
                    kind == MODE_PC_VOLUME ? "vol" : kind == MODE_HTTP ? "http" : scroll_h ? "panH" : "wheelV",
                    ok ? "sent" : "no usb");
    }
  }

#if KNOB_WIFI
  // HTTP result -> mode label; Wi-Fi state -> info line (once a second)
  static uint32_t seen_http = 0;
  if (http_seq != seen_http) { seen_http = http_seq; apply_mode(); }
  static uint32_t last_wifi = 0;
  static wl_status_t last_st = WL_IDLE_STATUS;
  if (millis() - last_wifi > 1000) {
    last_wifi = millis();
    wl_status_t st = WiFi.status();
    if (st != last_st) {
      last_st = st;
      apply_mode();
      if (st == WL_CONNECTED) {
        lv_label_set_text_fmt(info, FW_VERSION "  %s%s", WiFi.localIP().toString().c_str(), batt_note);
        Serial.printf("[wifi] %s rssi %d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
      } else {
        lv_label_set_text_fmt(info, FW_VERSION "  Wi-Fi %s%s", WiFi.getMode() == WIFI_OFF ? "off" : "...", batt_note);
        Serial.printf("[wifi] status %d\n", (int)st);
      }
    }
  }
#endif

  // high-resolution wheel: did the host enable the Resolution Multiplier? (Windows does on enumeration)
  static int last_feat = -1;
  if (Wheel.feat != last_feat) { last_feat = Wheel.feat; Serial.printf("[wheel] hires feature 0x%02x (V %d, H %d)\n", last_feat, Wheel.hires(false), Wheel.hires(true)); }

  // USB link state (grey labels while the PC is off / asleep)
  // This board does not sense VBUS: pulling the cable leaves "mounted" set and only a bus SUSPEND arrives,
  // so suspended counts as not mounted
  static int8_t last_usb = -1;
  bool usb_ok = (bool)USB && !usb_suspended;
  if (usb_ok != last_usb) {
    last_usb = usb_ok;
    usb_ok_now = usb_ok;
    apply_mode();
    Serial.printf("[usb] %s\n", usb_ok ? "mounted" : "not mounted");
  }

  // idle face after FACE_IDLE_MS; a touch only wakes the screen
  if (face_wake_req) { face_wake_req = false; face_show(false); last_input = millis(); }
  if (!face_on && millis() - last_input >= FACE_IDLE_MS) face_show(true);

  power_loop();
  timer_loop();
  face_tick();
  led_tick();
  lv_timer_handler();
  delay(2);
}
