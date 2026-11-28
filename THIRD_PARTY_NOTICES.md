# Third-party notices

Everything in this repository is MIT licensed (see `LICENSE`) **except** the files below,
which keep their original licenses.

| File | Origin | License |
|---|---|---|
| `knob/esp_lcd_sh8601.c`, `knob/esp_lcd_sh8601.h` | Espressif Systems, `esp_lcd_sh8601` component (unchanged) | Apache-2.0 — `LICENSES/Apache-2.0.txt` |
| `knob/st77916_init.h` | ST77916 register init table copied from the Waveshare ESP32-S3-Knob-Touch-LCD-1.8 demo (`08_LVGL_Test/lcd_bsp.c`) | Waveshare demo code — © Waveshare, under the terms of their demo package (Waveshare's ESP32 demo packages are generally Apache-2.0; not separately confirmed for this one). If you are the rights holder and object, please open an issue. |
| `knob/font_clock80.c` | Bitmap subset (digits and `:`) of NanumGothic Bold, converted with `lv_font_conv` | SIL Open Font License 1.1 — `LICENSES/OFL-1.1-NanumGothic.txt`. The converted font is not named with any Reserved Font Name. |
| `lvgl_config/lv_conf.h` | LVGL 9.2.2 `lv_conf_template.h` with two settings changed | MIT (LVGL) |

Not included and not needed: the board's stock firmware. Nothing from it is copied here.
