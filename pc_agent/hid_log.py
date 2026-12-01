"""T1: print Radial-mode events from the desk knob (vendor HID, usage page 0xFF00). Log only - sends no keys.

    python hid_log.py            # wait for the knob, print events, reconnect after unplug / sleep
    python hid_log.py --list     # list the knob's HID collections and exit

Report (firmware modes.h AGENT_*): 63 bytes, Report ID 6.
    byte0 kind (1 turn, 2 tap) . byte1 delta int8 . byte2 seq (wraps) . byte3 format version . rest 0
Needs `pip install hidapi` (module name `hid`).
"""
import sys
import time

import hid

VID = 0x303A
USAGE_PAGE = 0xFF00
REPORT_ID = 6
PROTO_VER = 1
KINDS = {1: "turn", 2: "tap", 3: "swipe", 4: "vswipe"}


def knob_paths():
    return [d for d in hid.enumerate(VID) if d.get("usage_page") == USAGE_PAGE]


def list_all():
    for d in hid.enumerate(VID):
        print(f"pid {d['product_id']:04x}  usage_page {d['usage_page']:04x}  usage {d['usage']:02x}  "
              f"if {d['interface_number']}  {d['product_string']!r}")


def open_knob():
    for d in knob_paths():
        h = hid.device()
        try:
            h.open_path(d["path"])
            return h
        except OSError:
            h.close()
    return None


def parse(data):
    """Return (kind, delta, seq, ver) or None. Windows hands the report with its ID first."""
    if data and data[0] == REPORT_ID and len(data) >= 5:
        data = data[1:]
    if len(data) < 4:
        return None
    kind, delta, seq, ver = data[0], data[1], data[2], data[3]
    if delta > 127:
        delta -= 256
    return kind, delta, seq, ver


def run():
    last_seq = None
    waiting_said = False
    while True:
        h = open_knob()
        if h is None:
            if not waiting_said:
                print("[hid] knob not found (vendor collection) - waiting ...", flush=True)
                waiting_said = True
            time.sleep(2)
            continue
        waiting_said = False
        print("[hid] opened", flush=True)
        try:
            while True:
                data = h.read(64, 1000)
                if not data:
                    continue
                ev = parse(data)
                stamp = time.strftime("%H:%M:%S")
                if ev is None:
                    print(f"{stamp} [hid] short report {bytes(data).hex()}", flush=True)
                    continue
                kind, delta, seq, ver = ev
                if ver != PROTO_VER:
                    print(f"{stamp} [hid] unknown format v{ver} - ignored ({bytes(data[:8]).hex()})", flush=True)
                    continue
                gap = ""
                if last_seq is not None:
                    step = (seq - last_seq) & 0xFF
                    if step == 0:
                        gap = "  (dup seq)"
                    elif step != 1:
                        gap = f"  (missed {step - 1})"
                last_seq = seq
                name = KINDS.get(kind, f"kind{kind}")
                extra = f" {delta:+d}" if kind in (1, 3, 4) else ""
                print(f"{stamp} {name}{extra}  seq {seq}{gap}", flush=True)
        except OSError as e:
            print(f"[hid] lost ({e}) - reconnecting", flush=True)
            last_seq = None
        finally:
            h.close()


if __name__ == "__main__":
    if "--list" in sys.argv:
        list_all()
    else:
        try:
            run()
        except KeyboardInterrupt:
            pass
