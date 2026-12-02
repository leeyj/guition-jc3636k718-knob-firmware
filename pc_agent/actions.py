"""Key chords via SendInput.

keys syntax: "ctrl+shift+l"  (one chord)
             "alt,h,o,i"     (comma = sequence of chords, sent one after another)
Both wVk and wScan are filled (some apps read scan codes) [assumption].
"""
import ctypes as C
import time
from ctypes import wintypes as W

user32 = C.WinDLL("user32", use_last_error=True)

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MAPVK_VK_TO_VSC = 0
AGENT_TAG = 0x4B4E4F42  # dwExtraInfo marker on our injected input ("KNOB")


class KEYBDINPUT(C.Structure):
    _fields_ = [("wVk", W.WORD), ("wScan", W.WORD), ("dwFlags", W.DWORD),
                ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class MOUSEINPUT(C.Structure):
    _fields_ = [("dx", W.LONG), ("dy", W.LONG), ("mouseData", W.DWORD),
                ("dwFlags", W.DWORD), ("time", W.DWORD), ("dwExtraInfo", C.c_size_t)]


class HARDWAREINPUT(C.Structure):
    _fields_ = [("uMsg", W.DWORD), ("wParamL", W.WORD), ("wParamH", W.WORD)]


class _INPUTUNION(C.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(C.Structure):
    _fields_ = [("type", W.DWORD), ("u", _INPUTUNION)]


assert C.sizeof(INPUT) == (40 if C.sizeof(C.c_void_p) == 8 else 28)

user32.SendInput.argtypes = [W.UINT, C.POINTER(INPUT), C.c_int]
user32.SendInput.restype = W.UINT
user32.MapVirtualKeyW.argtypes = [W.UINT, W.UINT]
user32.MapVirtualKeyW.restype = W.UINT
user32.GetAsyncKeyState.argtypes = [C.c_int]
user32.GetAsyncKeyState.restype = C.c_short

MODS = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B}
MOD_FLAGS = {0x12: 0x1, 0x11: 0x2, 0x10: 0x4, 0x5B: 0x8}  # for RegisterHotKey

NAMED = {
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "delete": 0x2E, "del": 0x2E, "insert": 0x2D, "ins": 0x2D,
    "home": 0x24, "end": 0x23, "pgup": 0x21, "pageup": 0x21, "pgdn": 0x22, "pagedown": 0x22,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "apps": 0x5D,
    "=": 0xBB, "plus": 0xBB, "-": 0xBD, "minus": 0xBD, ",": 0xBC, "comma": 0xBC,
    ".": 0xBE, "/": 0xBF, ";": 0xBA, "'": 0xDE, "[": 0xDB, "]": 0xDD, "\\": 0xDC, "`": 0xC0,
}
for _i in range(1, 25):
    NAMED[f"f{_i}"] = 0x6F + _i
# numeric keypad: a different key code from the main-row keys, and some apps only accept these
# (e.g. Paint: Ctrl + numpad +/- = brush size). '+' joins keys, so the names are spelled out.
NAMED.update({"numplus": 0x6B, "numadd": 0x6B, "numminus": 0x6D, "numsub": 0x6D,
              "numstar": 0x6A, "nummul": 0x6A, "numslash": 0x6F, "numdiv": 0x6F,
              "numdot": 0x6E, "numdec": 0x6E})
for _i in range(10):
    NAMED[f"num{_i}"] = 0x60 + _i
EXTENDED = {0x2E, 0x2D, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x5B, 0x5C, 0x5D, 0x6F}

# mouse wheel as a pseudo key: "ctrl+wheelup" = hold Ctrl, one wheel notch, release.
# Codes live outside the 0-255 VK range so they never collide with a real key.
# wheelleft/right = horizontal wheel (tilt), e.g. Excel scrolls sideways; positive = right.
WHEEL_UP, WHEEL_DOWN, WHEEL_LEFT, WHEEL_RIGHT = 0x10001, 0x10002, 0x10003, 0x10004
INPUT_MOUSE = 0
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
WHEEL = {WHEEL_UP: (MOUSEEVENTF_WHEEL, 120), WHEEL_DOWN: (MOUSEEVENTF_WHEEL, -120),
         WHEEL_LEFT: (MOUSEEVENTF_HWHEEL, -120), WHEEL_RIGHT: (MOUSEEVENTF_HWHEEL, 120)}
NAMED.update({"wheelup": WHEEL_UP, "wheeldown": WHEEL_DOWN,
              "wheelleft": WHEEL_LEFT, "wheelright": WHEEL_RIGHT})

# modifier keys a user may still be holding (Ctrl/Alt/Shift/Win, both sides)
HELD_CHECK = (0x10, 0x11, 0x12, 0x5B, 0x5C)


def _key_vk(name):
    n = name.strip().lower()
    if n in MODS:
        return MODS[n]
    if n in NAMED:
        return NAMED[n]
    if len(n) == 1 and ("a" <= n <= "z" or "0" <= n <= "9"):
        return ord(n.upper())
    raise ValueError(f"unknown key: {name!r}")


def parse_chord(chord):
    """'ctrl+shift+l' -> [0x11, 0x10, 0x4C]. '+' alone as a key is written 'plus'."""
    parts = [p for p in chord.split("+") if p.strip()]
    if not parts:
        raise ValueError(f"empty chord: {chord!r}")
    return [_key_vk(p) for p in parts]


def parse(keys):
    return [parse_chord(c) for c in keys.split(",") if c.strip()]


def hotkey_spec(chord):
    """'ctrl+alt+space' -> (mod_flags, vk) for RegisterHotKey."""
    vks = parse_chord(chord)
    mods = 0
    for vk in vks[:-1]:
        if vk not in MOD_FLAGS:
            raise ValueError(f"hotkey: only modifiers before the last key: {chord!r}")
        mods |= MOD_FLAGS[vk]
    if vks[-1] in WHEEL:
        raise ValueError(f"hotkey: the wheel cannot be a hotkey: {chord!r}")
    return mods, vks[-1]


def _wheel(code):
    """One wheel notch at the cursor (goes to the window under the cursor)."""
    flag, delta = WHEEL[code]
    i = INPUT(type=INPUT_MOUSE)
    i.u.mi = MOUSEINPUT(dx=0, dy=0, mouseData=delta & 0xFFFFFFFF, dwFlags=flag,
                        time=0, dwExtraInfo=AGENT_TAG)
    return i


def _ki(vk, up):
    flags = KEYEVENTF_KEYUP if up else 0
    if vk in EXTENDED:
        flags |= KEYEVENTF_EXTENDEDKEY
    scan = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC) & 0xFFFF
    i = INPUT(type=INPUT_KEYBOARD)
    i.u.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=AGENT_TAG)
    return i


def _send(events):
    arr = (INPUT * len(events))(*events)
    n = user32.SendInput(len(events), arr, C.sizeof(INPUT))
    if n != len(events):
        raise OSError(f"SendInput sent {n}/{len(events)} (err {C.get_last_error()})")


def send(keys, hold_s=0.0, gap_s=0.03):
    """hold_s = time keys stay down in each chord, gap_s = pause between chords."""
    for idx, chord in enumerate(parse(keys)):
        if idx:
            time.sleep(gap_s)
        # the wheel has no 'up': it fires once in the 'down' pass, while the modifiers are held
        downs = [_wheel(vk) if vk in WHEEL else _ki(vk, False) for vk in chord]
        ups = [_ki(vk, True) for vk in reversed(chord) if vk not in WHEEL]
        if hold_s > 0:
            _send(downs)
            time.sleep(hold_s)
            _send(ups)
        else:
            _send(downs + ups)


def mask_alt_menu():
    """Inject an unassigned key (vkE8) so a later lone Alt release
    does not activate the app's menu bar / ribbon key tips."""
    _send([_ki(0xE8, False), _ki(0xE8, True)])


def modifiers_held():
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in HELD_CHECK)
