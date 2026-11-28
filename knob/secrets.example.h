// Copy to secrets.h (git-ignored - never commit it) and set KNOB_WIFI 1 in knob.ino.
#pragma once
#define WIFI_SSID      "your-ssid"
#define WIFI_PASSWORD  "your-password"
// POST target. Body: {"event":"turn","delta":-3} or {"event":"tap"}. Optional reply {"value": 42} is shown on screen.
// Example: Home Assistant webhook trigger -> "http://homeassistant.local:8123/api/webhook/knob-xyz"
#define HTTP_URL       "http://192.0.2.10:8080/knob"
// Optional auth header, e.g. a bearer token
// #define HTTP_AUTH_HEADER "Authorization"
// #define HTTP_AUTH_VALUE  "Bearer your-token"
