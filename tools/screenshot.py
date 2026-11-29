"""Grab the knob screen over USB serial and save it as a PNG (firmware 1.2.1+, serial command 's').

    python tools/screenshot.py --port COM12 -o shot.png          # round, outside transparent
    python tools/screenshot.py --port COM12 -o shot.png --square  # full 360x360 square

Needs: pip install pyserial pillow
The knob only talks while DTR is on. The port is closed with RTS raised first, because the Arduino ESP32 USB CDC
reboots into download mode on one particular DTR/RTS sequence when a port is closed carelessly.
"""
import argparse
import base64
import re
import sys
import time
import zlib

import serial
from PIL import Image, ImageDraw

BEGIN = re.compile(rb"\[shot\] begin (\d+) (\d+) rgb565le base64 crc32 ([0-9a-f]{8})")
B64_LINE = re.compile(rb"^[A-Za-z0-9+/]+=*$")


def grab(port, timeout):
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    s.dtr, s.rts = True, False
    s.open()
    try:
        if hasattr(s, "set_buffer_size"):
            s.set_buffer_size(rx_size=1 << 20)        # Windows: a small driver buffer drops lines at full speed
        time.sleep(0.3)
        s.reset_input_buffer()
        s.write(b"s")
        end, buf = time.time() + timeout, b""
        while time.time() < end and b"[shot] end" not in buf:
            buf += s.read(65536)
        m = BEGIN.search(buf)
        if not m or b"[shot] end" not in buf[m.end():]:
            sys.exit("no screenshot received (firmware 1.2.1 or later? right port?)")
        body = buf[m.end():buf.index(b"[shot] end", m.end())]
        lines = [l.strip() for l in body.split(b"\n")]
        # other log lines may interleave: keep only base64 lines
        return (int(m[1]), int(m[2]), int(m[3], 16)), b"".join(l for l in lines if B64_LINE.match(l))
    finally:
        s.rts = True; time.sleep(0.05)
        s.dtr = False; time.sleep(0.05)
        s.rts = False; time.sleep(0.05)
        s.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", required=True, help="the knob's serial port, e.g. COM12 or /dev/ttyACM0")
    ap.add_argument("-o", "--out", default="shot.png")
    ap.add_argument("--square", action="store_true", help="keep the corners (default: round mask)")
    ap.add_argument("--timeout", type=float, default=10)
    a = ap.parse_args()

    (w, h, crc), b64 = grab(a.port, a.timeout)
    raw = base64.b64decode(b64)
    if len(raw) != w * h * 2 or zlib.crc32(raw) != crc:
        sys.exit(f"broken frame: {len(raw)} bytes, crc {zlib.crc32(raw):08x} != {crc:08x} - try again")

    img = Image.new("RGB", (w, h))
    px = img.load()
    for i in range(w * h):
        v = raw[2 * i] | raw[2 * i + 1] << 8
        r, g, b = v >> 11 & 31, v >> 5 & 63, v & 31
        px[i % w, i // w] = (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)
    if not a.square:
        mask = Image.new("L", (w * 4, h * 4), 0)       # 4x then shrink = smooth edge
        ImageDraw.Draw(mask).ellipse((0, 0, w * 4 - 1, h * 4 - 1), fill=255)
        img.putalpha(mask.resize((w, h), Image.LANCZOS))
    img.save(a.out)
    print(f"saved {a.out} ({w}x{h})")


if __name__ == "__main__":
    main()
