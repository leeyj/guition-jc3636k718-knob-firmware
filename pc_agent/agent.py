"""T2: radial menu driven by the desk knob (Radial mode, vendor HID) -- plus the T0 hotkey/wheel path.

  dial turn (menu closed) = open menu        dial turn (open) = move selection (clockwise = next)
  dial tap  (open)        = run selected     dial tap (closed) = nothing
  idle_close_s without input = close. Hotkey + mouse wheel work as in t0_mouse.py.
  adjust slot: tap = adjust mode -- turn clockwise = cw keys, counter-clockwise = ccw keys,
  tap / swipe / the slot's close_s without input = close.
  vertical swipe (fw 1.2.9): down = one step back (adjust -> menu, menu -> closed), up = close all.
  pinned menu (hotkey, see t0_mouse.py): turn = select, tap = run and the menu stays; in adjust mode
  tap / swipe down / side swipe = back to the menu; swipe up = unpin and close (like the hotkey).

Run:  python agent.py   (instead of t0_mouse.py -- both register the same hotkey). Ctrl+C to quit.
Log:  usage_log.csv -- dial actions are logged as 'open/dial', 'run/dial', ...
The knob only sends turn/tap events; which keys get sent is decided here (config.json) only.
"""
import ctypes as C
import os
import queue
import threading
import time

import hid_log
import i18n
import overlay
import cfgcheck
import paths
import t0_mouse
from overlay import user32

WM_APP_DIAL = 0x8002
WM_APP_KNOB = 0x8003  # knob connected / lost -> tray tip
EV_TURN, EV_TAP, EV_SWIPE, EV_SWIPE_V = 1, 2, 3, 4  # SWIPE (fw 29w): delta +1 = finger left = next set
# SWIPE_V (fw 1.2.9): delta +1 = finger up = close all, -1 = finger down = one step back
# output report: Report ID + 63 bytes. The dial does not read the content -- arrival alone means 'agent alive'
ALIVE_REPORT = [hid_log.REPORT_ID, 1] + [0] * 62
ALIVE_EVERY_S = 1.0

_orig_log = t0_mouse.log_event


class Agent(t0_mouse.T0):
    def __init__(self, cfg):
        self.knob = False  # set before super(): the tray tip reads it
        super().__init__(cfg)
        self.src = "key"  # who opened the current menu: 'key' (hotkey/wheel) or 'dial'
        self.events = queue.Queue()
        t0_mouse.log_event = self._log
        threading.Thread(target=self._hid_thread, daemon=True).start()

    def _log(self, event, label=""):
        _orig_log(event + ("/dial" if self.src == "dial" else ""), label)

    # ---- dial (reader thread: only queues + wakes the window thread) ----
    def _hid_thread(self):
        said_wait = False
        while True:
            h = hid_log.open_knob()
            if h is None:
                if not said_wait:
                    print("[agent] knob not found - waiting (USB or Bluetooth; Radial mode needs no setup)", flush=True)
                    said_wait = True
                time.sleep(2)
                continue
            said_wait = False
            print("[agent] knob connected", flush=True)
            self._set_knob(True)
            last_seq = None
            last_beat = 0.0
            try:
                while True:
                    now = time.monotonic()
                    if now - last_beat >= ALIVE_EVERY_S:  # 'agent alive' -> dial name line white (fw 29v)
                        last_beat = now
                        h.write(ALIVE_REPORT)
                    data = h.read(64, 250)
                    if not data:
                        continue
                    ev = hid_log.parse(data)
                    if ev is None or ev[3] != hid_log.PROTO_VER:
                        continue
                    kind, delta, seq, _ = ev
                    if seq == last_seq:
                        continue
                    last_seq = seq
                    self.events.put((kind, delta, time.perf_counter()))
                    user32.PostMessageW(self.ov.hwnd, WM_APP_DIAL, 0, 0)
            except OSError as e:
                print(f"[agent] knob lost ({e}) - reconnecting", flush=True)
            finally:
                h.close()
                self._set_knob(False)

    def _set_knob(self, on):  # reader thread -> window thread
        self.knob = on
        user32.PostMessageW(self.ov.hwnd, WM_APP_KNOB, 0, 0)

    def tray_tip(self):
        return super().tray_tip() + " · " + i18n.t("tray.tip_dial_on" if self.knob else "tray.tip_dial_off")

    def tray_items(self):
        items = super().tray_items()
        items.insert(2, (0, i18n.t("tray.dial_on" if self.knob else "tray.dial_off")))
        return items

    def _dial(self, kind, delta):
        if self.pending is not None:  # keys still being sent
            return
        self.src = "dial"
        if self.pinned and kind == EV_SWIPE_V and delta == 1:  # swipe up = close all, pin included
            self.close_menu("unpin", self.adjust["label"] if self.adjust is not None else "")
            return
        if self.pinned and self.adjust is not None and kind in (EV_TAP, EV_SWIPE, EV_SWIPE_V):
            self.leave_adjust()  # pinned: leaving adjust goes back to the menu, never closes it
            return
        if kind == EV_SWIPE_V and delta in (1, -1):
            if not self.open or self.pinned:
                return  # closed: nothing to go back from; pinned: swipe down does not close (up does, above)
            if self.adjust is not None and delta < 0:
                self.leave_adjust()
            else:
                self.close_menu("close", self.adjust["label"] if self.adjust is not None else "")
            return
        if self.adjust is not None:
            if kind == EV_TURN:
                self.adjust_step(delta)
            elif kind in (EV_TAP, EV_SWIPE):
                self.close_menu("done", self.adjust["label"])
            return
        if kind == EV_TURN:
            if not self.open:
                self.open_menu()  # first turn only opens; selection starts at slot 0
                return
            self.sel = (self.sel + delta) % len(self.slots)
            self.last_input = time.monotonic()
            self.show_frame(self.frame(self.sel))
        elif kind == EV_SWIPE and delta in (1, -1):
            if len(self.sets) < 2:
                return
            self.switch_set(delta)
            self._log("set", self.set_name)
            if not self.open:
                self.open_menu()  # show which set is now active; idle close as usual
            else:
                self.last_input = time.monotonic()
                self.show_frame(self.frame(self.sel))
        elif kind == EV_TAP and self.open:
            self.run_selected()

    def _on_message(self, hwnd, msg, wp, lp):
        if msg == WM_APP_KNOB:
            self.tray.set_tip(self.tray_tip())
            return 0
        if msg == WM_APP_DIAL:
            while True:
                try:
                    kind, delta, t_recv = self.events.get_nowait()
                except queue.Empty:
                    break
                if t0_mouse.TIMING:  # DESK_AGENT_TIMING=1: where does a dial step wait?
                    now = time.perf_counter()
                    gap = (t_recv - self._t_prev) * 1000 if getattr(self, "_t_prev", None) else 0
                    self._t_prev = t_recv
                    print(f"[timing] ev {kind} {delta:+d}  hid gap {gap:6.1f} ms  recv->dispatch "
                          f"{(now - t_recv) * 1000:5.1f} ms", flush=True)
                self._ev_t = t_recv
                self._dial(kind, delta)
            return 0
        if msg == t0_mouse.WM_HOTKEY and wp == t0_mouse.HK_MAIN:
            self.src = "key"
        return super()._on_message(hwnd, msg, wp, lp)


def main():
    t0_mouse.log_to_file_if_no_console()
    t0_mouse.ensure_single_instance()
    paths.ensure_config()
    overlay.enable_dpi_awareness()
    try:
        a = Agent(cfgcheck.load())
    except cfgcheck.ConfigError as e:
        raise SystemExit(f"config.json: {e}")
    a.run()


if __name__ == "__main__":
    main()
