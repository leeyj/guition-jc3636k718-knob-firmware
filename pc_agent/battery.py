"""Knob battery % as Windows sees it (Bluetooth settings), via SetupAPI property reads. Read-only, ctypes only.

The firmware sends its battery level over BLE (Battery Service 0x2A19); Windows keeps the last value on the
knob's BTHLE device node. Over USB only there is nothing to read (and USB means it is charging anyway).
The % is the firmware's estimate from the voltage curve -- rough, not a fuel gauge.

    python battery.py     # print what the agent would see
"""
import ctypes as C
from ctypes import wintypes as W

KNOB_NAME = "Desk Knob"  # firmware BT_NAME (Windows lists the BLE device under it)
LOW_PCT = 15             # notify at or below this
RESET_PCT = 20           # ... once, until it is back at or above this (charged)

setupapi = C.WinDLL("setupapi", use_last_error=True)


class GUID(C.Structure):
    _fields_ = [("Data1", W.DWORD), ("Data2", W.WORD), ("Data3", W.WORD), ("Data4", C.c_ubyte * 8)]


class DEVPROPKEY(C.Structure):
    _fields_ = [("fmtid", GUID), ("pid", W.DWORD)]


class SP_DEVINFO_DATA(C.Structure):
    _fields_ = [("cbSize", W.DWORD), ("ClassGuid", GUID), ("DevInst", W.DWORD), ("Reserved", C.c_size_t)]


def _key(guid, pid):
    a, b, c, d, e = guid.split("-")
    tail = bytes.fromhex(d + e)
    return DEVPROPKEY(GUID(int(a, 16), int(b, 16), int(c, 16), (C.c_ubyte * 8)(*tail)), pid)


KEY_NAME = _key("a45c254e-df1c-4efd-8020-67d146a850e0", 14)       # DEVPKEY_Device_FriendlyName
KEY_BATTERY = _key("104ea319-6ee2-4701-bd47-8ddbf425bbe5", 2)     # Bluetooth battery level (byte, %)
KEY_CONNECTED = _key("83da6326-97a6-4088-9453-a1923f573b29", 15)  # DEVPKEY_Device_IsConnected (bool)

DIGCF_PRESENT, DIGCF_ALLCLASSES = 0x2, 0x4
INVALID_HANDLE = C.c_void_p(-1).value

setupapi.SetupDiGetClassDevsW.argtypes = [C.c_void_p, W.LPCWSTR, W.HWND, W.DWORD]
setupapi.SetupDiGetClassDevsW.restype = C.c_void_p
setupapi.SetupDiEnumDeviceInfo.argtypes = [C.c_void_p, W.DWORD, C.POINTER(SP_DEVINFO_DATA)]
setupapi.SetupDiEnumDeviceInfo.restype = W.BOOL
setupapi.SetupDiGetDevicePropertyW.argtypes = [C.c_void_p, C.POINTER(SP_DEVINFO_DATA), C.POINTER(DEVPROPKEY),
                                               C.POINTER(W.ULONG), C.c_void_p, W.DWORD, C.POINTER(W.DWORD), W.DWORD]
setupapi.SetupDiGetDevicePropertyW.restype = W.BOOL
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [C.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.restype = W.BOOL


def _prop(hset, info, key, size=512):
    buf = (C.c_ubyte * size)()
    typ, need = W.ULONG(), W.DWORD()
    if not setupapi.SetupDiGetDevicePropertyW(hset, C.byref(info), C.byref(key), C.byref(typ),
                                              buf, size, C.byref(need), 0):
        return None
    return bytes(buf[:need.value])


def read():
    """(percent, connected) of the knob's BLE device, or None if Windows has no value (not paired / never sent)."""
    hset = setupapi.SetupDiGetClassDevsW(None, "BTHLE", None, DIGCF_PRESENT | DIGCF_ALLCLASSES)
    if not hset or hset == INVALID_HANDLE:
        return None
    try:
        i = 0
        while True:
            info = SP_DEVINFO_DATA(cbSize=C.sizeof(SP_DEVINFO_DATA))
            if not setupapi.SetupDiEnumDeviceInfo(hset, i, C.byref(info)):
                return None
            i += 1
            name = _prop(hset, info, KEY_NAME)
            if not name or name.decode("utf-16-le").rstrip("\0") != KNOB_NAME:
                continue
            bat = _prop(hset, info, KEY_BATTERY)
            if not bat:
                continue
            con = _prop(hset, info, KEY_CONNECTED)
            return bat[0], bool(con and con[0])
    finally:
        setupapi.SetupDiDestroyDeviceInfoList(hset)


class LowAlarm:
    """Fires once when the level drops to LOW_PCT; re-arms after it is back at RESET_PCT (charged)."""

    def __init__(self):
        self.armed = True

    def check(self, pct):
        if pct >= RESET_PCT:
            self.armed = True
        elif pct <= LOW_PCT and self.armed:
            self.armed = False
            return True
        return False


if __name__ == "__main__":
    print(read())
