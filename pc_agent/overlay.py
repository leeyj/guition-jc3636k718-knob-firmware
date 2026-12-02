"""Non-activating, click-through, per-pixel-alpha topmost window (Win32 via ctypes).

The window never takes focus (WS_EX_NOACTIVATE + SW_SHOWNOACTIVATE), so keys
sent afterwards still go to the app the user was working in.
"""
import ctypes as C
from ctypes import wintypes as W

from PIL import Image, ImageChops

user32 = C.WinDLL("user32", use_last_error=True)
gdi32 = C.WinDLL("gdi32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
shcore = C.WinDLL("shcore")

LRESULT = C.c_ssize_t
WNDPROC = C.WINFUNCTYPE(LRESULT, W.HWND, W.UINT, W.WPARAM, W.LPARAM)

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = W.HWND(-1)
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE, SWP_SHOWWINDOW = 0x1, 0x2, 0x10, 0x40
ULW_ALPHA = 0x2
AC_SRC_OVER, AC_SRC_ALPHA = 0, 1
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3
MONITOR_DEFAULTTONULL, MONITOR_DEFAULTTONEAREST = 0, 2
GWL_EXSTYLE = -20
SWP_NOZORDER, SWP_FRAMECHANGED = 0x4, 0x20
MDT_EFFECTIVE_DPI = 0


class WNDCLASSEXW(C.Structure):
    _fields_ = [("cbSize", W.UINT), ("style", W.UINT), ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", C.c_int), ("cbWndExtra", C.c_int), ("hInstance", W.HINSTANCE),
                ("hIcon", W.HICON), ("hCursor", W.HANDLE), ("hbrBackground", W.HBRUSH),
                ("lpszMenuName", W.LPCWSTR), ("lpszClassName", W.LPCWSTR), ("hIconSm", W.HICON)]


class BLENDFUNCTION(C.Structure):
    _fields_ = [("BlendOp", C.c_ubyte), ("BlendFlags", C.c_ubyte),
                ("SourceConstantAlpha", C.c_ubyte), ("AlphaFormat", C.c_ubyte)]


class BITMAPINFOHEADER(C.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG),
                ("biPlanes", W.WORD), ("biBitCount", W.WORD), ("biCompression", W.DWORD),
                ("biSizeImage", W.DWORD), ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG),
                ("biClrUsed", W.DWORD), ("biClrImportant", W.DWORD)]


class MONITORINFO(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("rcMonitor", W.RECT), ("rcWork", W.RECT), ("dwFlags", W.DWORD)]


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype
    return f


_sig(user32, "SetProcessDpiAwarenessContext", [W.HANDLE], W.BOOL)
_sig(user32, "RegisterClassExW", [C.POINTER(WNDCLASSEXW)], W.ATOM)
_sig(user32, "CreateWindowExW", [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int,
                                 C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID], W.HWND)
_sig(user32, "DestroyWindow", [W.HWND], W.BOOL)
_sig(user32, "DefWindowProcW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], LRESULT)
_sig(user32, "ShowWindow", [W.HWND, C.c_int], W.BOOL)
_sig(user32, "SetWindowPos", [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT], W.BOOL)
_sig(user32, "UpdateLayeredWindow", [W.HWND, W.HDC, C.POINTER(W.POINT), C.POINTER(W.SIZE), W.HDC,
                                     C.POINTER(W.POINT), W.COLORREF, C.POINTER(BLENDFUNCTION),
                                     W.DWORD], W.BOOL)
_sig(user32, "GetDC", [W.HWND], W.HDC)
_sig(user32, "ReleaseDC", [W.HWND, W.HDC], C.c_int)
_sig(user32, "GetCursorPos", [C.POINTER(W.POINT)], W.BOOL)
_sig(user32, "MonitorFromPoint", [W.POINT, W.DWORD], W.HMONITOR)
_sig(user32, "GetWindowLongPtrW", [W.HWND, C.c_int], C.c_ssize_t)
_sig(user32, "SetWindowLongPtrW", [W.HWND, C.c_int, C.c_ssize_t], C.c_ssize_t)
_sig(user32, "GetMonitorInfoW", [W.HMONITOR, C.POINTER(MONITORINFO)], W.BOOL)
_sig(shcore, "GetDpiForMonitor", [W.HMONITOR, C.c_int, C.POINTER(W.UINT), C.POINTER(W.UINT)], C.c_long)
_sig(gdi32, "CreateCompatibleDC", [W.HDC], W.HDC)
_sig(gdi32, "DeleteDC", [W.HDC], W.BOOL)
_sig(gdi32, "CreateDIBSection", [W.HDC, C.c_void_p, W.UINT, C.POINTER(C.c_void_p), W.HANDLE, W.DWORD],
     W.HBITMAP)
_sig(gdi32, "SelectObject", [W.HDC, W.HGDIOBJ], W.HGDIOBJ)
_sig(gdi32, "DeleteObject", [W.HGDIOBJ], W.BOOL)
_sig(kernel32, "GetModuleHandleW", [W.LPCWSTR], W.HMODULE)


def enable_dpi_awareness():
    # PER_MONITOR_AWARE_V2 = -4; must run before any window is created
    user32.SetProcessDpiAwarenessContext(W.HANDLE(-4))


def cursor_pos():
    pt = W.POINT()
    user32.GetCursorPos(C.byref(pt))
    return pt


def monitor_at(pt, nearest=True):
    """-> (work RECT, scale) for the monitor holding pt (physical pixels), or None when
    nearest=False and pt is on no monitor (e.g. a saved position on an unplugged screen)."""
    hmon = user32.MonitorFromPoint(pt, MONITOR_DEFAULTTONEAREST if nearest else MONITOR_DEFAULTTONULL)
    if not hmon:
        return None
    mi = MONITORINFO(cbSize=C.sizeof(MONITORINFO))
    user32.GetMonitorInfoW(hmon, C.byref(mi))
    dx, dy = W.UINT(96), W.UINT(96)
    shcore.GetDpiForMonitor(hmon, MDT_EFFECTIVE_DPI, C.byref(dx), C.byref(dy))
    return mi.rcWork, dx.value / 96.0


def cursor_monitor():
    """-> (cursor POINT, work RECT, scale) in physical pixels for the cursor's monitor."""
    pt = cursor_pos()
    work, scale = monitor_at(pt)
    return pt, work, scale


def place_near(pt, work, size, offset):
    """Below-right of the cursor; flip / clamp to stay inside the work area."""
    x, y = pt.x + offset, pt.y + offset
    if x + size > work.right:
        x = pt.x - offset - size
    if y + size > work.bottom:
        y = pt.y - offset - size
    x = max(work.left, min(x, work.right - size))
    y = max(work.top, min(y, work.bottom - size))
    return x, y


def to_premultiplied_bgra(img):
    img = img.convert("RGBA")
    r, g, b, a = img.split()
    r, g, b = (ImageChops.multiply(ch, a) for ch in (r, g, b))
    return Image.merge("RGBA", (b, g, r, a)).tobytes()


class Overlay:
    CLASS = "DeskAgentOverlay"

    def __init__(self, on_message=None):
        """on_message(hwnd, msg, wparam, lparam) -> int | None (None = default handling)."""
        self._on_message = on_message
        self._proc = WNDPROC(self._wndproc)  # keep a reference
        hinst = kernel32.GetModuleHandleW(None)
        wc = WNDCLASSEXW(cbSize=C.sizeof(WNDCLASSEXW), lpfnWndProc=self._proc,
                         hInstance=hinst, lpszClassName=self.CLASS)
        if not user32.RegisterClassExW(C.byref(wc)):
            raise C.WinError(C.get_last_error())
        ex = WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TRANSPARENT
        self.hwnd = user32.CreateWindowExW(ex, self.CLASS, "desk_agent", WS_POPUP,
                                           0, 0, 1, 1, None, None, hinst, None)
        if not self.hwnd:
            raise C.WinError(C.get_last_error())
        self._mem_dc = None
        self._bmp = None
        self._old = None
        self._size = (0, 0)
        self._pos = (0, 0)
        self.visible = False

    def _wndproc(self, hwnd, msg, wp, lp):
        if msg == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        if self._on_message:
            try:
                r = self._on_message(hwnd, msg, wp, lp)
            except Exception as e:  # never let an exception escape into Win32
                print("[overlay] handler error:", repr(e))
                r = None
            if r is not None:
                return r
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def _free_bitmap(self):
        if self._mem_dc:
            gdi32.SelectObject(self._mem_dc, self._old)
            gdi32.DeleteObject(self._bmp)
            gdi32.DeleteDC(self._mem_dc)
        self._mem_dc = self._bmp = self._old = None

    def set_image(self, img, pos=None, alpha=255):
        """Upload a new RGBA image (and optionally move) then present."""
        w, h = img.size
        data = to_premultiplied_bgra(img)
        screen = user32.GetDC(None)
        try:
            bmi = BITMAPINFOHEADER(biSize=C.sizeof(BITMAPINFOHEADER), biWidth=w, biHeight=-h,
                                   biPlanes=1, biBitCount=32, biCompression=0)
            bits = C.c_void_p()
            hbmp = gdi32.CreateDIBSection(screen, C.byref(bmi), 0, C.byref(bits), None, 0)
            if not hbmp:
                raise C.WinError(C.get_last_error())
            C.memmove(bits, data, len(data))
            self._free_bitmap()
            self._mem_dc = gdi32.CreateCompatibleDC(screen)
            self._bmp = hbmp
            self._old = gdi32.SelectObject(self._mem_dc, hbmp)
        finally:
            user32.ReleaseDC(None, screen)
        self._size = (w, h)
        if pos is not None:
            self._pos = pos
        self.present(alpha)

    def present(self, alpha=255):
        if not self._mem_dc:
            return
        screen = user32.GetDC(None)
        try:
            dst = W.POINT(*self._pos)
            size = W.SIZE(*self._size)
            src = W.POINT(0, 0)
            blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, int(alpha))), AC_SRC_ALPHA)
            if not user32.UpdateLayeredWindow(self.hwnd, screen, C.byref(dst), C.byref(size),
                                              self._mem_dc, C.byref(src), 0, C.byref(blend), ULW_ALPHA):
                print("[overlay] UpdateLayeredWindow failed:", C.get_last_error())
        finally:
            user32.ReleaseDC(None, screen)

    @property
    def pos(self):
        return self._pos

    @property
    def size(self):
        return self._size

    def move(self, x, y, alpha=255):
        self._pos = (int(x), int(y))
        self.present(alpha)

    def set_clickable(self, on):
        """on = the window gets mouse input (pinned menu: drag, wheel); off = clicks fall through.
        Still WS_EX_NOACTIVATE + MA_NOACTIVATE: a click never takes focus from the app."""
        ex = user32.GetWindowLongPtrW(self.hwnd, GWL_EXSTYLE)
        ex = (ex & ~WS_EX_TRANSPARENT) if on else (ex | WS_EX_TRANSPARENT)
        user32.SetWindowLongPtrW(self.hwnd, GWL_EXSTYLE, ex)
        user32.SetWindowPos(self.hwnd, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER
                            | SWP_NOACTIVATE | SWP_FRAMECHANGED)

    def show(self):
        user32.SetWindowPos(self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)
        self.visible = True

    def hide(self):
        user32.ShowWindow(self.hwnd, SW_HIDE)
        self.visible = False

    def destroy(self):
        self._free_bitmap()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
            self.hwnd = None
