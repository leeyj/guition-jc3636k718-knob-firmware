"""The agent's files and process guard: usage_log.csv, agent.log, state.json, one instance only.

  usage_log.csv  time, event, slot label, foreground exe -- for 'do I really use it'
                 (exe name only, never window titles: they can hold file names)
  agent.log      print() output when there is no console (pythonw / exe), cut at ~1 MB
  state.json     agent-owned state (pinned menu position); config.json belongs to the editor
"""
import csv
import ctypes as C
import json
import os
import sys
import time
from ctypes import wintypes as W

import i18n
import paths
from overlay import user32, kernel32

LOG_PATH = paths.data("usage_log.csv")
STATE_PATH = paths.data("state.json")
LOG_FILE = paths.data("agent.log")
LOG_MAX = 1_000_000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype


_sig(user32, "GetForegroundWindow", [], W.HWND)
_sig(user32, "GetWindowThreadProcessId", [W.HWND, C.POINTER(W.DWORD)], W.DWORD)
_sig(user32, "MessageBoxW", [W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT], C.c_int)
_sig(kernel32, "OpenProcess", [W.DWORD, W.BOOL, W.DWORD], W.HANDLE)
_sig(kernel32, "QueryFullProcessImageNameW", [W.HANDLE, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)], W.BOOL)
_sig(kernel32, "CloseHandle", [W.HANDLE], W.BOOL)
_sig(kernel32, "CreateMutexW", [C.c_void_p, W.BOOL, W.LPCWSTR], W.HANDLE)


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
