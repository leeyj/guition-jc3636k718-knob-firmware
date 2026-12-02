"""Notification-area (tray) icon + menu, Win32 via ctypes. Runs on the agent's window thread.

Own hidden window (not the overlay): the overlay is WS_EX_NOACTIVATE, and a popup menu
needs a window that can become foreground or it will not close on an outside click.
"""
import ctypes as C
import os
from ctypes import wintypes as W

from overlay import LRESULT, WNDPROC, WNDCLASSEXW, user32, kernel32

import paths

ICON_PATH = paths.res("agent.ico")

shell32 = C.WinDLL("shell32", use_last_error=True)

WM_APP_TRAY = 0x8000 + 0x40
WM_COMMAND = 0x0111
WM_CONTEXTMENU = 0x007B
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_NULL = 0x0000
NIN_SELECT = 0x0400
NIN_KEYSELECT = 0x0401
NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETVERSION = 0, 1, 2, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO, NIF_SHOWTIP = 0x1, 0x2, 0x4, 0x10, 0x80
NIIF_WARNING = 0x2
NOTIFYICON_VERSION_4 = 4
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50
IDI_APPLICATION = 32512
MF_STRING, MF_SEPARATOR, MF_GRAYED = 0x0, 0x800, 0x1
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x2, 0x100, 0x80
TPM_BOTTOMALIGN = 0x20


class GUID(C.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD), ("Data4", C.c_ubyte * 8)]


class NOTIFYICONDATAW(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT), ("uFlags", W.UINT),
                ("uCallbackMessage", W.UINT), ("hIcon", W.HICON), ("szTip", W.WCHAR * 128),
                ("dwState", W.DWORD), ("dwStateMask", W.DWORD), ("szInfo", W.WCHAR * 256),
                ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64), ("dwInfoFlags", W.DWORD),
                ("guidItem", GUID), ("hBalloonIcon", W.HICON)]


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype


_sig(shell32, "Shell_NotifyIconW", [W.DWORD, C.POINTER(NOTIFYICONDATAW)], W.BOOL)
_sig(user32, "RegisterWindowMessageW", [W.LPCWSTR], W.UINT)
_sig(user32, "LoadImageW", [W.HINSTANCE, W.LPCWSTR, W.UINT, C.c_int, C.c_int, W.UINT], W.HANDLE)
_sig(user32, "LoadIconW", [W.HINSTANCE, C.c_void_p], W.HICON)
_sig(user32, "DestroyIcon", [W.HICON], W.BOOL)
_sig(user32, "GetSystemMetrics", [C.c_int], C.c_int)
_sig(user32, "CreatePopupMenu", [], W.HMENU)
_sig(user32, "AppendMenuW", [W.HMENU, W.UINT, C.c_size_t, W.LPCWSTR], W.BOOL)
_sig(user32, "SetMenuDefaultItem", [W.HMENU, W.UINT, W.UINT], W.BOOL)
_sig(user32, "TrackPopupMenuEx", [W.HMENU, W.UINT, C.c_int, C.c_int, W.HWND, C.c_void_p], C.c_int)
_sig(user32, "DestroyMenu", [W.HMENU], W.BOOL)
_sig(user32, "SetForegroundWindow", [W.HWND], W.BOOL)
_sig(user32, "PostMessageW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], W.BOOL)
_sig(user32, "GetCursorPos", [C.POINTER(W.POINT)], W.BOOL)


class Tray:
    """items() -> list of (cmd_id, text) | None (separator); cmd_id 0 = grayed info line.
    on_command(cmd_id) is called on the window thread. default_cmd = left click."""
    CLASS = "DeskAgentTray"

    def __init__(self, tip, items, on_command, default_cmd):
        self._items, self._on_command, self._default = items, on_command, default_cmd
        # set before CreateWindowEx: the window proc already runs during creation (WM_NCCREATE)
        self._taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._proc = WNDPROC(self._wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=self._proc,
                         hInstance=hinst, lpszClassName=self.CLASS)
        if not user32.RegisterClassExW(C.byref(wc)):
            raise C.WinError(C.get_last_error())
        self.hwnd = user32.CreateWindowExW(0, self.CLASS, "desk_agent tray", 0x80000000,  # WS_POPUP, hidden
                                           0, 0, 0, 0, None, None, hinst, None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        cx, cy = user32.GetSystemMetrics(SM_CXSMICON), user32.GetSystemMetrics(SM_CYSMICON)
        self._own_icon = user32.LoadImageW(None, ICON_PATH, IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        self.hicon = self._own_icon or user32.LoadIconW(None, C.c_void_p(IDI_APPLICATION))
        self.tip = tip
        self._add()

    def _nid(self, flags):
        nid = NOTIFYICONDATAW(cbSize=C.sizeof(NOTIFYICONDATAW), hWnd=self.hwnd, uID=1, uFlags=flags,
                              uCallbackMessage=WM_APP_TRAY, hIcon=self.hicon)
        nid.szTip = self.tip[:127]
        return nid

    def _add(self):
        nid = self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP)
        if not shell32.Shell_NotifyIconW(NIM_ADD, C.byref(nid)):
            print("[tray] add failed (taskbar not ready?) - will retry when it starts")
            return
        nid.uVersion = NOTIFYICON_VERSION_4
        shell32.Shell_NotifyIconW(NIM_SETVERSION, C.byref(nid))

    def set_tip(self, tip):
        if tip == self.tip:
            return
        self.tip = tip
        nid = self._nid(NIF_TIP | NIF_SHOWTIP)
        shell32.Shell_NotifyIconW(NIM_MODIFY, C.byref(nid))

    def notify(self, title, text):
        """One Windows notification (balloon / toast) from the tray icon."""
        nid = self._nid(NIF_INFO | NIF_TIP | NIF_SHOWTIP)
        nid.szInfoTitle = title[:63]
        nid.szInfo = text[:255]
        nid.dwInfoFlags = NIIF_WARNING
        if not shell32.Shell_NotifyIconW(NIM_MODIFY, C.byref(nid)):
            print("[tray] notify failed")

    def _menu(self):
        m = user32.CreatePopupMenu()
        for it in self._items():
            if it is None:
                user32.AppendMenuW(m, MF_SEPARATOR, 0, None)
            else:
                cmd, text = it
                user32.AppendMenuW(m, MF_STRING | (MF_GRAYED if cmd == 0 else 0), cmd, text)
        user32.SetMenuDefaultItem(m, self._default, 0)
        pt = W.POINT()
        user32.GetCursorPos(C.byref(pt))
        user32.SetForegroundWindow(self.hwnd)  # else the menu stays open after clicking elsewhere
        cmd = user32.TrackPopupMenuEx(m, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY | TPM_BOTTOMALIGN,
                                      pt.x, pt.y, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(m)
        if cmd:
            self._on_command(cmd)

    def _wndproc(self, hwnd, msg, wp, lp):
        try:
            if msg == WM_APP_TRAY:
                ev = lp & 0xFFFF  # NOTIFYICON_VERSION_4: LOWORD(lParam) = event
                if ev == WM_CONTEXTMENU:
                    self._menu()
                elif ev in (NIN_SELECT, NIN_KEYSELECT):  # left click / Enter (not WM_LBUTTONUP: comes too)
                    self._on_command(self._default)
                return 0
            if msg == self._taskbar_created:  # Explorer restarted: icon is gone, add again
                self._add()
                return 0
        except Exception as e:  # never let an exception escape into Win32
            print("[tray] error:", repr(e))
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def destroy(self):
        if self.hwnd:
            nid = self._nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, C.byref(nid))
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self._own_icon:
            user32.DestroyIcon(self._own_icon)
            self._own_icon = None
