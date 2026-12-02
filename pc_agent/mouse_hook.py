"""Mouse wheel hook for the short-lived menu: the wheel anywhere moves the selection (and is swallowed).

WheelHook(hwnd, msg, is_open): while on(), every real wheel notch is posted to hwnd as
msg(wParam = delta & 0xFFFF) and not passed on, as long as is_open() is true. Our own injected wheel
(adjust slot 'ctrl+wheelup', tagged actions.AGENT_TAG) always passes through.
"""
import ctypes as C
import threading
from ctypes import wintypes as W

import actions
from overlay import LRESULT, user32, kernel32

WH_MOUSE_LL = 14
WM_MOUSEWHEEL = 0x020A
WM_HOOK_ON, WM_HOOK_OFF, WM_QUIT = 0x8010, 0x8011, 0x0012  # thread messages for HookThread
PM_NOREMOVE = 0

HOOKPROC = C.WINFUNCTYPE(LRESULT, C.c_int, W.WPARAM, W.LPARAM)


class MSLLHOOKSTRUCT(C.Structure):
    _fields_ = [("pt", W.POINT), ("mouseData", W.DWORD), ("flags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype


_sig(user32, "SetWindowsHookExW", [C.c_int, HOOKPROC, W.HINSTANCE, W.DWORD], W.HHOOK)
_sig(user32, "UnhookWindowsHookEx", [W.HHOOK], W.BOOL)
_sig(user32, "CallNextHookEx", [W.HHOOK, C.c_int, W.WPARAM, W.LPARAM], LRESULT)
_sig(user32, "PostMessageW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32, "PostThreadMessageW", [W.DWORD, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32, "GetMessageW", [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT], W.BOOL)
_sig(user32, "PeekMessageW", [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT], W.BOOL)
_sig(user32, "TranslateMessage", [C.POINTER(W.MSG)], W.BOOL)
_sig(user32, "DispatchMessageW", [C.POINTER(W.MSG)], LRESULT)
_sig(kernel32, "GetCurrentThreadId", [], W.DWORD)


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


class WheelHook:
    """Installed only while a short-lived menu is open (on / off). The window thread owns the
    selection: the hook only hands the delta over."""

    def __init__(self, hwnd, msg, is_open):
        self._hwnd, self._msg, self._is_open = hwnd, msg, is_open
        self._proc = HOOKPROC(self._hook)
        self._thread = HookThread(self._proc)

    def on(self):
        self._thread.on()

    def off(self):
        self._thread.off()

    def stop(self):
        self._thread.stop()

    def _hook(self, code, wp, lp):
        try:
            if code == 0 and wp == WM_MOUSEWHEEL and self._is_open():
                ms = MSLLHOOKSTRUCT.from_address(lp)
                if ms.dwExtraInfo == actions.AGENT_TAG:  # our own ctrl+wheel output: let it through
                    return user32.CallNextHookEx(None, code, wp, lp)
                delta = C.c_short((ms.mouseData >> 16) & 0xFFFF).value
                # runs on the hook thread: hand the delta over, wheel_acc is the window thread's only
                user32.PostMessageW(self._hwnd, self._msg, delta & 0xFFFF, 0)
                return 1  # swallow: the app under the cursor must not scroll
        except Exception as e:
            print("[t0] hook error:", repr(e))
        return user32.CallNextHookEx(None, code, wp, lp)
