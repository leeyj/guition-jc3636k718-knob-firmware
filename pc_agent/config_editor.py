"""Settings window for config.json (WebView2 via pywebview, UI = editor/*.html|js|css).

Run:  python config_editor.py      (needs: pip install pywebview)
The running agent picks up a saved config.json within about a second (no restart).
The UI is plain HTML/JS so it can be reused as-is when the agent moves to Rust.
"""
import base64
import ctypes as C
import io
import json
import os
import sys
import types
from ctypes import wintypes as W

import paths

if paths.FROZEN and "ssl" not in sys.modules:
    # The exe ships without ssl/OpenSSL (about 6 MB; this program has no network use). pywebview imports
    # ssl at module level but touches it only for its own HTTPS server, which we never start.
    sys.modules["ssl"] = types.ModuleType("ssl")

import webview  # noqa: E402  (after the ssl stand-in)

import cfgcheck
import draw
import i18n

UI = paths.res("editor", "index.html")

user32 = C.WinDLL("user32", use_last_error=True)
kernel32 = C.WinDLL("kernel32", use_last_error=True)
user32.MessageBoxW.argtypes = [W.HWND, W.LPCWSTR, W.LPCWSTR, W.UINT]
user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
user32.FindWindowW.restype = W.HWND
user32.SetForegroundWindow.argtypes = [W.HWND]
user32.ShowWindow.argtypes = [W.HWND, C.c_int]
kernel32.CreateMutexW.argtypes = [C.c_void_p, W.BOOL, W.LPCWSTR]
kernel32.CreateMutexW.restype = W.HANDLE
ERROR_ALREADY_EXISTS = 183
MB_YESNO, MB_ICONWARNING, IDYES = 0x4, 0x30, 6
SW_RESTORE = 9


def _mtime():
    try:
        return os.stat(cfgcheck.CONFIG_PATH).st_mtime_ns
    except OSError:
        return None


def _ask(text):
    return user32.MessageBoxW(None, text, i18n.t("editor.title"), MB_YESNO | MB_ICONWARNING) == IDYES


class Api:
    def __init__(self):
        self.dirty = False
        self.loaded_mtime = None
        self._win = None  # set after the window exists ('_' = not exposed to JS)
        with open(paths.res("editor", "glyphs.json"), encoding="utf-8") as f:
            self.glyphs = json.load(f)["codes"]

    def get(self):
        try:
            cfg = cfgcheck.load()
            err = ""
            try:
                cfgcheck.check(cfg)
            except cfgcheck.ConfigError as e:
                err = str(e)
        except (cfgcheck.ConfigError, OSError) as e:
            return {"ok": False, "error": str(e), **self.strings(i18n.from_config_file())}
        self.loaded_mtime = _mtime()
        lang = self.strings(cfg.get("language", i18n.AUTO) if isinstance(cfg, dict) else i18n.AUTO)
        return {"ok": True, "cfg": cfg, "error": err, "glyphs": self.glyphs, **lang,
                "path": cfgcheck.CONFIG_PATH, "slots_max": cfgcheck.SLOTS_MAX,
                "ms_max": cfgcheck.KEY_MS_MAX,
                "defaults": {"hold_ms": cfgcheck.DEFAULT_HOLD_MS, "gap_ms": cfgcheck.DEFAULT_GAP_MS}}

    def strings(self, setting):
        """UI text for a 'language' setting (the settings window re-labels itself when it changes)."""
        code = i18n.use(setting)
        if self._win is not None:
            self._win.set_title(i18n.t("editor.title"))
        return {"lang": code, "strings": i18n.strings_for(code), "languages": i18n.available(),
                "windows_lang": i18n.windows_language()}

    def check(self, cfg):
        try:
            cfgcheck.check(cfg)
            return ""
        except cfgcheck.ConfigError as e:
            return str(e)

    def check_keys(self, keys):
        try:
            if not cfgcheck.actions.parse(keys):
                return "keys is empty"
            return ""
        except ValueError as e:
            return str(e)

    def check_hotkey(self, chord):
        try:
            mods, _ = cfgcheck.actions.hotkey_spec(chord)
            return "" if mods else "needs ctrl / alt / shift / win"
        except ValueError as e:
            return str(e)

    def save(self, cfg):
        if self.loaded_mtime is not None and _mtime() != self.loaded_mtime:
            if not _ask(i18n.t("editor.ask_overwrite")):
                return {"ok": False, "error": i18n.t("editor.not_saved_external")}
        try:
            cfgcheck.save(cfg)
        except (cfgcheck.ConfigError, OSError) as e:
            return {"ok": False, "error": str(e)}
        self.loaded_mtime = _mtime()
        self.dirty = False
        return {"ok": True}

    def set_dirty(self, dirty):
        self.dirty = bool(dirty)

    def preview(self, cfg, set_index, sel):
        """PNG data URL of the radial menu for one set (same drawing as the agent)."""
        try:
            cfgcheck.check(cfg)
            st = cfg["sets"][int(set_index)]
            slots = st["slots"]
            img = draw.render(st["name"], slots, max(0, min(int(sel), len(slots) - 1)), 320)
        except (cfgcheck.ConfigError, IndexError, KeyError, ValueError, TypeError) as e:
            return {"ok": False, "error": str(e)}
        buf = io.BytesIO()
        img.save(buf, "PNG")
        return {"ok": True, "url": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()}


def _focus_existing():
    # the open window may use another language than this process (changed but not saved): try every title
    for code, _ in i18n.available():
        hwnd = user32.FindWindowW(None, i18n.strings_for(code)["editor.title"])
        if hwnd:
            user32.ShowWindow(hwnd, SW_RESTORE)
            user32.SetForegroundWindow(hwnd)
            return


def main():
    mutex = kernel32.CreateMutexW(None, False, "Local\\desk_agent_config_editor")
    if C.get_last_error() == ERROR_ALREADY_EXISTS:
        _focus_existing()
        return
    paths.ensure_config()
    i18n.use(i18n.from_config_file())
    api = Api()
    win = webview.create_window(i18n.t("editor.title"), UI, js_api=api, width=1240, height=820,
                                min_size=(980, 640), background_color="#1c1c1e")
    api._win = win

    def on_closing():
        if api.dirty and not _ask(i18n.t("editor.ask_close")):
            return False
        return True

    win.events.closing += on_closing
    webview.start(gui="edgechromium", private_mode=True)
    del mutex


if __name__ == "__main__":
    main()
