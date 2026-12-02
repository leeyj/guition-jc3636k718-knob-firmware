"""T0: radial menu window, hotkey and mouse wheel (the dial path is added by agent.py).

  hotkey (config, e.g. Alt+`) = open the menu PINNED (12/01): it stays until the hotkey again.
      A menu the dial opened (short-lived) becomes pinned on the hotkey.
  pinned: no idle close, the real mouse wheel is NOT taken (no hook) -- the app scrolls as usual;
      wheel over the circle = move selection; drag the circle with the left button (position kept
      in state.json); the dial selects / runs, the menu stays after running.
  short-lived menu (dial): wheel anywhere = move selection (swallowed), Esc / idle_close_s = close.
  adjust slot (cw/ccw instead of keys): running it enters adjust mode -- wheel down = cw keys,
  wheel up = ccw keys; close_s without input = close (short-lived menu only).

Run:  python t0_mouse.py       (Ctrl+C in the console to quit)
Log:  usage_log.csv  (time, event, slot label, foreground exe) -- for 'do I really use it'.
"""
import csv
import ctypes as C
import json
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes as W

import actions
import cfgcheck
import draw
import i18n
import overlay
import paths
import tray
from overlay import LRESULT, user32, kernel32

LOG_PATH = paths.data("usage_log.csv")
STATE_PATH = paths.data("state.json")  # agent-owned (not config.json: the editor writes that)

WM_HOTKEY = 0x0312
WM_TIMER = 0x0113
WM_APP_REDRAW = 0x8001
WM_MOUSEWHEEL = 0x020A
WM_SETCURSOR, WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP, WM_CAPTURECHANGED = 0x20, 0x200, 0x201, 0x202, 0x215
IDC_SIZEALL = 32646
WH_MOUSE_LL = 14
MOD_NOREPEAT = 0x4000
VK_ESCAPE = 0x1B
HK_MAIN, HK_ESC = 1, 2
T_IDLE, T_FADE, T_SEND, T_WARM, T_CFG, T_ADJ, T_FLASH = 1, 2, 3, 4, 5, 6, 7
CMD_SETTINGS, CMD_RELOAD, CMD_QUIT = 10, 11, 19
CFG_POLL_MS = 1000  # config.json changed (editor saved) -> reload when the menu is closed
PM_REMOVE = 1
QS_ALLINPUT = 0x04FF
WHEEL_DELTA = 120
FADE_STEPS = (90, 170, 230, 255)
SEND_WAIT_S = 1.5
ADJ_STEP_MS = 20      # adjust mode: one key per tick, so a fast turn never blocks the window thread
ADJ_MAX_PENDING = 8  # steps queued at most -- turning stops, the app stops soon after
FLASH_MS = 160
TIMING = os.environ.get("DESK_AGENT_TIMING") == "1"  # print dial step -> SendInput delays (debug)
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

HOOKPROC = C.WINFUNCTYPE(LRESULT, C.c_int, W.WPARAM, W.LPARAM)


class MSLLHOOKSTRUCT(C.Structure):
    _fields_ = [("pt", W.POINT), ("mouseData", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype


_sig(user32, "RegisterHotKey", [W.HWND, C.c_int, W.UINT, W.UINT], W.BOOL)
_sig(user32, "UnregisterHotKey", [W.HWND, C.c_int], W.BOOL)
_sig(user32, "SetWindowsHookExW", [C.c_int, HOOKPROC, W.HINSTANCE, W.DWORD], W.HHOOK)
_sig(user32, "UnhookWindowsHookEx", [W.HHOOK], W.BOOL)
_sig(user32, "CallNextHookEx", [W.HHOOK, C.c_int, W.WPARAM, W.LPARAM], LRESULT)
_sig(user32, "PostMessageW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32, "PostThreadMessageW", [W.DWORD, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32, "GetMessageW", [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT], W.BOOL)
_sig(user32, "SetTimer", [W.HWND, C.c_size_t, W.UINT, C.c_void_p], C.c_size_t)
_sig(user32, "KillTimer", [W.HWND, C.c_size_t], W.BOOL)
_sig(user32, "MsgWaitForMultipleObjects", [W.DWORD, C.c_void_p, W.BOOL, W.DWORD, W.DWORD], W.DWORD)
_sig(user32, "PeekMessageW", [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT], W.BOOL)
_sig(user32, "TranslateMessage", [C.POINTER(W.MSG)], W.BOOL)
_sig(user32, "DispatchMessageW", [C.POINTER(W.MSG)], LRESULT)
_sig(user32, "GetForegroundWindow", [], W.HWND)
_sig(user32, "GetWindowThreadProcessId", [W.HWND, C.POINTER(W.DWORD)], W.DWORD)
_sig(kernel32, "OpenProcess", [W.DWORD, W.BOOL, W.DWORD], W.HANDLE)
_sig(kernel32, "QueryFullProcessImageNameW", [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL)
_sig(kernel32, "CloseHandle", [W.HANDLE], W.BOOL)
_sig(kernel32, "GetCurrentThreadId", [], W.DWORD)
_sig(user32, "SetCapture", [W.HWND], W.HWND)
_sig(user32, "ReleaseCapture", [], W.BOOL)
_sig(user32, "GetMessageExtraInfo", [], C.c_ssize_t)
_sig(user32, "LoadCursorW", [W.HINSTANCE, C.c_void_p], W.HANDLE)
_sig(user32, "SetCursor", [W.HANDLE], W.HANDLE)

WM_HOOK_ON, WM_HOOK_OFF, WM_QUIT = 0x8010, 0x8011, 0x0012  # thread messages for HookThread
PM_NOREMOVE = 0


class HookThread:
    """The mouse LL hook lives on its own thread with its own message loop.

    Why: Windows calls an LL hook on the thread that installed it and waits for the answer.
    If that were the window thread, our own SendInput of a mouse wheel (adjust slot
    'ctrl+wheelup') would wait for the hook while the hook waits for the window thread ->
    every injected wheel stalled until LowLevelHooksTimeout (~300 ms, measured 12/01), and
    repeated timeouts make Windows drop the hook silently. Here the hook always answers.
    on() / off() only post messages; install and removal happen on this thread.
    """

    def __init__(self, proc):
        self._proc = proc  # HOOKPROC kept alive by the caller too
        self._hook = None
        self._ready = threading.Event()
        self.tid = 0
        threading.Thread(target=self._run, name="mouse-hook", daemon=True).start()
        self._ready.wait(2)

    def _run(self):
        msg = W.MSG()
        user32.PeekMessageW(C.byref(msg), None, 0, 0, PM_NOREMOVE)  # create this thread's queue
        self.tid = kernel32.GetCurrentThreadId()
        self._ready.set()
        while user32.GetMessageW(C.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOOK_ON:
                if not self._hook:
                    self._hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._proc,
                                                          kernel32.GetModuleHandleW(None), 0)
                    if not self._hook:
                        print("[t0] mouse hook failed:", C.get_last_error(), flush=True)
            elif msg.message == WM_HOOK_OFF:
                self._unhook()
            else:
                user32.TranslateMessage(C.byref(msg))
                user32.DispatchMessageW(C.byref(msg))
        self._unhook()

    def _unhook(self):
        if self._hook:
            user32.UnhookWindowsHookEx(self._hook)
            self._hook = None

    def on(self):
        user32.PostThreadMessageW(self.tid, WM_HOOK_ON, 0, 0)

    def off(self):
        user32.PostThreadMessageW(self.tid, WM_HOOK_OFF, 0, 0)

    def stop(self):
        user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


def foreground_exe():
    """exe name only (no window title: titles can hold file names)."""
    pid = W.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), C.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return "?"
    try:
        buf = C.create_unicode_buffer(520)
        n = W.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, C.byref(n)):
            return os.path.basename(buf.value)
        return "?"
    finally:
        kernel32.CloseHandle(h)


def open_settings():
    """Settings window in its own process (it keeps one instance itself)."""
    try:
        subprocess.Popen(paths.settings_command(), cwd=paths.DATA_DIR)
    except OSError as e:
        print("[t0] settings window failed:", e)


LOG_FILE = paths.data("agent.log")
LOG_MAX = 1_000_000


def log_to_file_if_no_console():
    """pythonw has no console: send print() to agent.log (cut when it grows past ~1 MB)."""
    if sys.stdout is not None:
        return
    try:
        if os.path.exists(LOG_FILE) and os.path.getsize(LOG_FILE) > LOG_MAX:
            os.replace(LOG_FILE, LOG_FILE + ".old")
        f = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    except OSError:
        return
    sys.stdout = sys.stderr = f
    print(f"---- start {time.strftime('%Y-%m-%d %H:%M:%S')} ----")


_sig(kernel32, "CreateMutexW", [C.c_void_p, W.BOOL, W.LPCWSTR], W.HANDLE)
_sig(user32, "MessageBoxW", [W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT], C.c_int)
_instance_mutex = None


def ensure_single_instance():
    """agent.py and t0_mouse.py grab the same hotkey: only one may run."""
    global _instance_mutex
    _instance_mutex = kernel32.CreateMutexW(None, False, r"Local\desk_agent")
    if C.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        print("[t0] already running")
        i18n.use(i18n.from_config_file())
        user32.MessageBoxW(None, i18n.t("app.already_running"), "Desk agent", 0x40)
        raise SystemExit(1)


def _mtime():
    try:
        return os.stat(cfgcheck.CONFIG_PATH).st_mtime_ns
    except OSError:
        return None


def load_state():
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            st = json.load(f)
        return st if isinstance(st, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f)
        os.replace(tmp, STATE_PATH)
    except OSError as e:
        print("[t0] state.json not saved:", e)


def log_event(event, label=""):
    exe = foreground_exe()
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    print(f"[t0] {ts} {event:8s} {label} ({exe})")
    new = not os.path.exists(LOG_PATH)
    try:
        with open(LOG_PATH, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(["time", "event", "label", "exe"])
            w.writerow([ts, event, label, exe])
    except OSError as e:
        print("[t0] log write failed:", e)


class T0:
    def __init__(self, cfg):
        self.set_idx = 0  # which set the menu shows (switched by the dial swipe); not saved
        self._apply(cfgcheck.check(cfg))
        self.cfg_mtime = _mtime()

        # before the window: its proc already runs inside CreateWindowEx
        self.pinned = False  # opened / switched by the hotkey: stays until the hotkey again
        self.scale = 1.0     # DPI scale of the monitor the menu is on
        self.drag = None     # (cursor x, y, window x, y) at button down while dragging the pinned menu
        self.state = load_state()
        self.ov = overlay.Overlay(self._on_message)
        self.open = False
        self.sel = 0
        self.wheel_acc = 0
        self.last_input = 0.0
        self.diameter = self.base_px
        self.frames = {}  # (diameter, sel) -> Image
        self.warm_queue = []
        self.fade_i = 0
        self.pending = None  # (keys, timing, deadline) while waiting for modifiers release
        self.adjust = None   # adjust slot while in adjust mode (menu stays open, steps send its keys)
        self.adj_acc = 0     # steps not sent yet: + = cw, - = ccw
        self.adj_flash = 0
        self._hook_proc = HOOKPROC(self._mouse_hook)
        self.hook = HookThread(self._hook_proc)  # installed only while the menu is open

        if not self._register_main():
            raise SystemExit(f"hotkey {self.hotkey} is taken by another program "
                             f"(err {C.get_last_error()}) -- change 'hotkey' in config.json")
        user32.SetTimer(self.ov.hwnd, T_CFG, CFG_POLL_MS, None)
        self.quit = False
        self.tray = tray.Tray(self.tray_tip(), self.tray_items, self.tray_command, CMD_SETTINGS)

    # ---- tray ----
    def tray_tip(self):
        return f"Desk agent - {self.set_name}"

    def tray_items(self):
        t = i18n.t
        return [(0, t("tray.set", name=self.set_name)), (0, t("tray.hotkey", key=self.hotkey)), None,
                (CMD_SETTINGS, t("tray.settings")), (CMD_RELOAD, t("tray.reload")), None,
                (CMD_QUIT, t("tray.quit"))]

    def tray_command(self, cmd):
        if cmd == CMD_SETTINGS:
            open_settings()
        elif cmd == CMD_RELOAD:
            self.cfg_mtime = None  # force: next check reads the file
            self._check_reload()
        elif cmd == CMD_QUIT:
            self.quit = True

    # ---- config ----
    def _apply(self, st):
        self.cfg = st.cfg
        i18n.use(st.language)
        self.hotkey, self.hk_mods, self.hk_vk = st.hotkey, st.hk_mods, st.hk_vk
        self.idle_s, self.base_px = st.idle_s, st.base_px
        cur = getattr(self, "set_name", None)  # keep the same set across a reload, found by name
        self.sets = st.sets
        names = [n for n, _ in self.sets]
        self.set_idx = names.index(cur) if cur in names else 0
        self.set_name, self.slots = self.sets[self.set_idx]

    def switch_set(self, d):
        """d = +1 next / -1 previous (wraps). Caller redraws."""
        self.set_idx = (self.set_idx + d) % len(self.sets)
        self.set_name, self.slots = self.sets[self.set_idx]
        self.sel = 0
        self.frames.clear()
        self.warm_queue = []
        self.tray.set_tip(self.tray_tip())

    def _register_main(self):
        return user32.RegisterHotKey(self.ov.hwnd, HK_MAIN, self.hk_mods | MOD_NOREPEAT, self.hk_vk)

    def _check_reload(self):
        m = _mtime()
        busy = self.open and not (self.pinned and self.adjust is None and self.drag is None)
        if m == self.cfg_mtime or busy or self.pending is not None:
            return  # unchanged, or busy: try again next tick
        self.cfg_mtime = m
        try:
            st = cfgcheck.check(cfgcheck.load())
        except (cfgcheck.ConfigError, OSError) as e:
            print("[t0] config.json not reloaded (keeping old settings):", e)
            return
        old = (self.hotkey, self.hk_mods, self.hk_vk)
        self._apply(st)
        if (self.hk_mods, self.hk_vk) != old[1:]:
            user32.UnregisterHotKey(self.ov.hwnd, HK_MAIN)
            if not self._register_main():
                print(f"[t0] hotkey {self.hotkey} is taken -- keeping {old[0]}")
                self.hotkey, self.hk_mods, self.hk_vk = old
                self._register_main()
        self.frames.clear()
        self.warm_queue = []  # slot indexes of the old config
        self.tray.set_tip(self.tray_tip())
        if self.open:  # pinned menu: show the new config in place
            self.sel = min(self.sel, len(self.slots) - 1)
            self._resize(int(round(self.base_px * self.scale)))
        print(f"[t0] config reloaded. hotkey={self.hotkey}  set={self.set_name} ({len(self.slots)} slots)")

    # ---- frames ----
    def frame(self, sel):
        key = (self.diameter, sel)
        img = self.frames.get(key)
        if img is None:
            img = draw.render(self.set_name, self.slots, sel, self.diameter)
            self.frames[key] = img
        return img

    def show_frame(self, img):
        self.ov.set_image(img, alpha=255 if self.fade_i >= len(FADE_STEPS) else FADE_STEPS[self.fade_i])

    def adjust_frame(self):
        key = ("adj", self.diameter, self.sel, self.adj_flash)
        img = self.frames.get(key)
        if img is None:
            img = draw.render_adjust(self.set_name, self.adjust, self.diameter, self.adj_flash)
            self.frames[key] = img
        return img

    # ---- open / close ----
    def open_menu(self, pinned=False):
        pos = self._saved_pin_pos() if pinned else None
        if pos is None:
            pt, work, self.scale = overlay.cursor_monitor()
            self.diameter = int(round(self.base_px * self.scale))
            pos = overlay.place_near(pt, work, self.diameter, int(24 * self.scale))
        self.sel = 0
        self.wheel_acc = 0
        self.ov.set_image(self.frame(self.sel), pos, alpha=FADE_STEPS[0])
        self.ov.show()
        self.open = True
        self.last_input = time.monotonic()
        self.fade_i = 0
        user32.SetTimer(self.ov.hwnd, T_FADE, 16, None)
        user32.SetTimer(self.ov.hwnd, T_IDLE, 200, None)
        self.warm_queue = [i for i in range(len(self.slots)) if (self.diameter, i) not in self.frames]
        if self.warm_queue:
            user32.SetTimer(self.ov.hwnd, T_WARM, 10, None)
        if pinned:
            self.pin()
        else:
            user32.RegisterHotKey(self.ov.hwnd, HK_ESC, MOD_NOREPEAT, VK_ESCAPE)
            self.hook.on()
            log_event("open")

    def pin(self):
        """Open menu -> pinned: no idle close, real wheel left to the apps, Esc not taken, draggable."""
        if self.pinned or not self.open:
            return
        self.pinned = True
        self.hook.off()
        user32.UnregisterHotKey(self.ov.hwnd, HK_ESC)  # pinned for long: the apps need their Esc
        self.wheel_acc = 0
        self.ov.set_clickable(True)
        log_event("pin")

    def _saved_pin_pos(self):
        """Top-left for the pinned menu from state.json, or None (never saved / that monitor is gone).
        Saved as the circle's center so a DPI change keeps the spot."""
        c = self.state.get("pin_center")
        if not (isinstance(c, list) and len(c) == 2 and all(isinstance(v, int) for v in c)):
            return None
        m = overlay.monitor_at(W.POINT(*c), nearest=False)
        if m is None:
            return None
        work, self.scale = m
        self.diameter = int(round(self.base_px * self.scale))
        return self._clamp(c[0] - self.diameter // 2, c[1] - self.diameter // 2, work)

    def _clamp(self, x, y, work):
        d = self.diameter
        return (max(work.left, min(x, work.right - d)), max(work.top, min(y, work.bottom - d)))

    def _current_frame(self):
        return self.adjust_frame() if self.adjust is not None else self.frame(self.sel)

    def _resize(self, diameter):
        """New diameter (DPI / size change) keeping the circle's center."""
        x, y = self.ov.pos
        cx, cy = x + self.diameter // 2, y + self.diameter // 2
        self.diameter = diameter
        work, _ = overlay.monitor_at(W.POINT(cx, cy))
        self.ov.set_image(self._current_frame(), self._clamp(cx - diameter // 2, cy - diameter // 2, work))

    # ---- drag (pinned only; the window gets mouse input only while pinned) ----
    def _drag_start(self):
        pt = overlay.cursor_pos()
        x, y = self.ov.pos
        self.drag = (pt.x, pt.y, x, y)
        user32.SetCapture(self.ov.hwnd)

    def _drag_move(self):
        if self.drag is None:
            return
        pt = overlay.cursor_pos()
        sx, sy, wx, wy = self.drag
        self.ov.move(wx + pt.x - sx, wy + pt.y - sy)

    def _drag_end(self):
        if self.drag is None:
            return
        self.drag = None
        x, y = self.ov.pos
        cx, cy = x + self.diameter // 2, y + self.diameter // 2
        work, scale = overlay.monitor_at(W.POINT(cx, cy))
        if scale != self.scale:  # dropped on a monitor with another DPI: redraw at its size
            self.scale = scale
            self._resize(int(round(self.base_px * scale)))
        else:
            self.ov.move(*self._clamp(x, y, work))
        x, y = self.ov.pos
        self.state["pin_center"] = [x + self.diameter // 2, y + self.diameter // 2]
        save_state(self.state)

    def close_menu(self, event, label=""):
        if not self.open:
            return
        self.open = False
        if self.pinned:
            self.pinned = False
            if self.drag is not None:
                self.drag = None
                user32.ReleaseCapture()
            self.ov.set_clickable(False)
        if self.adjust is not None:
            if self.adj_acc:
                print(f"[t0] adjust closed with {self.adj_acc} steps unsent")
            self.adjust, self.adj_acc, self.adj_flash = None, 0, 0
        self.hook.off()
        user32.UnregisterHotKey(self.ov.hwnd, HK_ESC)
        for t in (T_IDLE, T_FADE, T_WARM, T_ADJ, T_FLASH):
            user32.KillTimer(self.ov.hwnd, t)
        self.ov.hide()
        log_event(event, label)

    def run_selected(self):
        slot = self.slots[self.sel]
        if "cw" in slot:
            self.enter_adjust(slot)
            return
        if self.pinned:
            log_event("run", slot["label"])  # pinned: the menu stays
        else:
            self.close_menu("run", slot["label"])
        # user is still holding the hotkey modifiers; wait until released,
        # otherwise the app would get e.g. Ctrl+Alt+Z instead of Ctrl+Z
        self.pending = (slot["keys"], slot["timing"], time.monotonic() + SEND_WAIT_S)
        user32.SetTimer(self.ov.hwnd, T_SEND, 15, None)

    def _try_send(self):
        keys, (hold_s, gap_s), deadline = self.pending
        if actions.modifiers_held():
            if time.monotonic() > deadline:
                print("[t0] modifiers still held -- not sent:", keys)
                self.pending = None
                user32.KillTimer(self.ov.hwnd, T_SEND)
            return
        self.pending = None
        user32.KillTimer(self.ov.hwnd, T_SEND)
        try:
            actions.send(keys, hold_s, gap_s)
        except OSError as e:
            print("[t0] send failed:", e)

    # ---- adjust mode ----
    def enter_adjust(self, slot):
        self.adjust, self.adj_acc, self.adj_flash = slot, 0, 0
        self.last_input = time.monotonic()
        self.show_frame(self.adjust_frame())
        log_event("adjust", slot["label"])

    def leave_adjust(self):
        """Adjust mode -> back to the menu, same slot selected. Steps still queued are dropped."""
        label = self.adjust["label"]
        if self.adj_acc:
            print(f"[t0] adjust left with {self.adj_acc} steps unsent")
        self.adjust, self.adj_acc, self.adj_flash = None, 0, 0
        for t in (T_ADJ, T_FLASH):
            user32.KillTimer(self.ov.hwnd, t)
        self.last_input = time.monotonic()
        self.show_frame(self.frame(self.sel))
        log_event("back", label)

    def adjust_step(self, delta):
        """delta > 0 = clockwise = cw keys. Sent from a timer, one step per tick."""
        if self.adjust is None or not delta:
            return
        if self.adj_acc * delta < 0:  # direction changed: drop the steps still queued the other way
            self.adj_acc = 0
        self.adj_acc = max(-ADJ_MAX_PENDING, min(ADJ_MAX_PENDING, self.adj_acc + delta))
        self.last_input = time.monotonic()
        flash = 1 if delta > 0 else -1
        if flash != self.adj_flash:
            self.adj_flash = flash
            self.show_frame(self.adjust_frame())
        user32.SetTimer(self.ov.hwnd, T_FLASH, FLASH_MS, None)  # restarts while turning
        self._adj_tick()
        if self.adj_acc:
            user32.SetTimer(self.ov.hwnd, T_ADJ, ADJ_STEP_MS, None)

    def _adj_tick(self):
        if self.adjust is None or not self.adj_acc:
            user32.KillTimer(self.ov.hwnd, T_ADJ)
            return
        if actions.modifiers_held():  # hotkey path: user may still hold e.g. Alt -> wait, keep the steps
            return
        sign = 1 if self.adj_acc > 0 else -1
        self.adj_acc -= sign
        hold_s, gap_s = self.adjust["timing"]
        try:
            actions.send(self.adjust["cw" if sign > 0 else "ccw"], hold_s, gap_s)
            if TIMING and getattr(self, "_ev_t", None):
                print(f"[timing] sent {sign:+d}  recv->sent {(time.perf_counter() - self._ev_t) * 1000:5.1f} ms"
                      f"  pending {self.adj_acc}", flush=True)
        except OSError as e:
            print("[t0] send failed:", e)
            self.adj_acc = 0
        if not self.adj_acc:
            user32.KillTimer(self.ov.hwnd, T_ADJ)

    # ---- input ----
    def _mouse_hook(self, code, wp, lp):
        try:
            if code == 0 and wp == WM_MOUSEWHEEL and self.open:
                ms = MSLLHOOKSTRUCT.from_address(lp)
                if ms.dwExtraInfo == actions.AGENT_TAG:  # our own ctrl+wheel output: let it through
                    return user32.CallNextHookEx(None, code, wp, lp)
                delta = C.c_short((ms.mouseData >> 16) & 0xFFFF).value
                # runs on the hook thread: hand the delta over, wheel_acc is the window thread's only
                user32.PostMessageW(self.ov.hwnd, WM_APP_REDRAW, delta & 0xFFFF, 0)
                return 1  # swallow: the app under the cursor must not scroll
        except Exception as e:
            print("[t0] hook error:", repr(e))
        return user32.CallNextHookEx(None, code, wp, lp)

    def _apply_wheel(self):
        steps = int(self.wheel_acc / WHEEL_DELTA)  # toward zero
        if not steps:
            return
        self.wheel_acc -= steps * WHEEL_DELTA
        if self.adjust is not None:
            self.adjust_step(-steps)  # wheel down = clockwise = cw
            return
        # wheel down (negative) = clockwise = next slot
        self.sel = (self.sel - steps) % len(self.slots)
        self.last_input = time.monotonic()
        self.show_frame(self.frame(self.sel))

    def _on_message(self, hwnd, msg, wp, lp):
        if msg == WM_HOTKEY:
            actions.mask_alt_menu()
            if wp == HK_MAIN:  # closed -> open pinned; short-lived (dial) -> pinned; pinned -> close
                if self.pinned:
                    self.close_menu("unpin", self.adjust["label"] if self.adjust is not None else "")
                elif self.open:
                    self.pin()
                elif self.pending is None:
                    self.open_menu(pinned=True)
            elif wp == HK_ESC:
                self.close_menu("cancel")
            return 0
        if msg == WM_APP_REDRAW:
            if self.open:
                self.wheel_acc += C.c_short(wp & 0xFFFF).value
                self._apply_wheel()
            return 0
        if self.pinned:  # mouse input reaches the window only while pinned (not click-through)
            if msg == WM_SETCURSOR:
                user32.SetCursor(user32.LoadCursorW(None, C.c_void_p(IDC_SIZEALL)))
                return 1
            if msg == WM_LBUTTONDOWN:
                self._drag_start()
                return 0
            if msg == WM_MOUSEMOVE:
                self._drag_move()
                return 0
            if msg == WM_LBUTTONUP:
                user32.ReleaseCapture()  # -> WM_CAPTURECHANGED ends the drag
                self._drag_end()
                return 0
            if msg == WM_CAPTURECHANGED:
                self._drag_end()
                return 0
            if msg == WM_MOUSEWHEEL:  # wheel over the circle = move selection / adjust
                if user32.GetMessageExtraInfo() != actions.AGENT_TAG:  # not our own ctrl+wheel output
                    self.wheel_acc += C.c_short((wp >> 16) & 0xFFFF).value
                    self._apply_wheel()
                return 0
        if msg == WM_TIMER:
            if wp == T_FADE:
                self.fade_i += 1
                if self.fade_i >= len(FADE_STEPS):
                    user32.KillTimer(hwnd, T_FADE)
                    self.ov.present(255)
                else:
                    self.ov.present(FADE_STEPS[self.fade_i])
            elif wp == T_IDLE:
                limit = self.adjust["close_s"] if self.adjust is not None else self.idle_s
                if self.open and not self.pinned and time.monotonic() - self.last_input > limit:
                    self.close_menu("timeout", self.adjust["label"] if self.adjust is not None else "")
            elif wp == T_SEND:
                if self.pending:
                    self._try_send()
            elif wp == T_ADJ:
                self._adj_tick()
            elif wp == T_FLASH:
                user32.KillTimer(hwnd, T_FLASH)
                if self.adjust is not None and self.adj_flash:
                    self.adj_flash = 0
                    self.show_frame(self.adjust_frame())
            elif wp == T_CFG:
                self._check_reload()
            elif wp == T_WARM:
                if self.warm_queue:
                    self.frame(self.warm_queue.pop(0))
                if not self.warm_queue:
                    user32.KillTimer(hwnd, T_WARM)
            return 0
        return None

    # ---- loop ----
    def run(self):
        print(f"[t0] ready. hotkey={self.hotkey}  set={self.set_name} "
              f"({len(self.slots)} slots)  Ctrl+C to quit")
        msg = W.MSG()
        try:
            while not self.quit:
                # wake at least every 200 ms so Ctrl+C (KeyboardInterrupt) gets through
                user32.MsgWaitForMultipleObjects(0, None, False, 200, QS_ALLINPUT)
                while user32.PeekMessageW(C.byref(msg), None, 0, 0, PM_REMOVE):
                    user32.TranslateMessage(C.byref(msg))
                    user32.DispatchMessageW(C.byref(msg))
        except KeyboardInterrupt:
            pass
        finally:
            print("[t0] quit")
            self.tray.destroy()
            self.close_menu("quit") if self.open else None
            self.hook.stop()
            user32.KillTimer(self.ov.hwnd, T_CFG)
            user32.UnregisterHotKey(self.ov.hwnd, HK_MAIN)
            self.ov.destroy()


def main():
    log_to_file_if_no_console()
    ensure_single_instance()
    overlay.enable_dpi_awareness()
    try:
        cfg = cfgcheck.load()
        t = T0(cfg)
    except cfgcheck.ConfigError as e:
        raise SystemExit(f"config.json: {e}")
    t.run()


if __name__ == "__main__":
    main()
