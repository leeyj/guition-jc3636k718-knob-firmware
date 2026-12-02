"""Desk agent: radial menu driven by the desk knob (Radial mode, vendor HID), the hotkey and the wheel.

This file puts the parts together: config (load / reload), tray, auto switch (autoswitch.py), the
window's messages and the message loop.
  menu.py       the menu: open / pin / select / run / adjust / sets; hotkey + wheel behaviour
  dial.py       the knob: reader thread, events -> menu (behaviour of turn / tap / swipes)
  mouse_hook.py wheel hook for the short-lived menu
  applog.py     usage_log.csv, agent.log, state.json, one instance only

Run:  python agent.py   (or t0_mouse.py = without the dial -- both register the same hotkey). Ctrl+C to quit.
Log:  usage_log.csv -- dial actions are logged as 'open/dial', 'run/dial', ...
The knob only sends turn/tap events; which keys get sent is decided here (config.json) only.
Self test: python selftest.py (before / after changing the menu logic).
"""
import ctypes as C
import os
import subprocess
from ctypes import wintypes as W

import actions
import applog
import autoswitch
import battery
import cfgcheck
import i18n
import menu
import overlay
import paths
import tray
from overlay import LRESULT, user32

WM_HOTKEY = 0x0312
WM_TIMER = 0x0113
WM_APP_DIAL, WM_APP_KNOB = 0x8002, 0x8003  # = dial.py (not imported without the dial: it needs hidapi)
HK_MAIN = 1
T_CFG, T_BAT = 5, 8  # window timer ids: see menu.py
CFG_POLL_MS = 1000  # config.json changed (editor saved) -> reload when the menu is free
BAT_POLL_MS = 60_000  # knob battery % from Windows (battery.py); the firmware only sends it when it changes
MOD_NOREPEAT = 0x4000
CMD_SETTINGS, CMD_RELOAD, CMD_QUIT = 10, 11, 19
PM_REMOVE = 1
QS_ALLINPUT = 0x04FF


def _sig(dll, name, argtypes, restype):
    f = getattr(dll, name)
    f.argtypes, f.restype = argtypes, restype


_sig(user32, "RegisterHotKey", [W.HWND, C.c_int, W.UINT, W.UINT], W.BOOL)
_sig(user32, "UnregisterHotKey", [W.HWND, C.c_int], W.BOOL)
_sig(user32, "SetTimer", [W.HWND, C.c_size_t, W.UINT, C.c_void_p], C.c_size_t)
_sig(user32, "KillTimer", [W.HWND, C.c_size_t], W.BOOL)
_sig(user32, "MsgWaitForMultipleObjects", [W.DWORD, C.c_void_p, W.BOOL, W.DWORD, W.DWORD], W.DWORD)
_sig(user32, "PeekMessageW", [C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT, W.UINT], W.BOOL)
_sig(user32, "TranslateMessage", [C.POINTER(W.MSG)], W.BOOL)
_sig(user32, "DispatchMessageW", [C.POINTER(W.MSG)], LRESULT)


def open_settings():
    """Settings window in its own process (it keeps one instance itself)."""
    try:
        subprocess.Popen(paths.settings_command(), cwd=paths.DATA_DIR)
    except OSError as e:
        print("[t0] settings window failed:", e)


def _mtime():
    try:
        return os.stat(cfgcheck.CONFIG_PATH).st_mtime_ns
    except OSError:
        return None


class Agent:
    def __init__(self, cfg, dial=True):
        # before the window: its procedure already runs inside CreateWindowEx
        self.menu = None
        self.tray = None
        self.dial = None
        st = cfgcheck.check(cfg)
        self._apply(st)
        self.cfg_mtime = _mtime()
        self.ov = overlay.Overlay(self._on_message)
        self.menu = menu.Menu(self.ov, st, self._on_set)
        if dial:
            import dial as dial_mod  # needs hidapi: only when the dial is used
            self.dial = dial_mod.Dial(self.menu, self.ov.hwnd)

        if not self._register_main():
            raise SystemExit(f"hotkey {self.hotkey} is taken by another program "
                             f"(err {C.get_last_error()}) -- change 'hotkey' in config.json")
        user32.SetTimer(self.ov.hwnd, T_CFG, CFG_POLL_MS, None)
        self.quit = False
        self.bat = None  # (percent, connected) or None
        self.low_alarm = battery.LowAlarm()
        self.tray = tray.Tray(self.tray_tip(), self.tray_items, self.tray_command, CMD_SETTINGS)
        self.watcher = autoswitch.Watcher(self._on_foreground)
        self._auto_start()
        if self.dial:
            self.dial.start()
            self._check_battery()
            user32.SetTimer(self.ov.hwnd, T_BAT, BAT_POLL_MS, None)

    # ---- tray ----
    def tray_tip(self):
        tip = f"Desk agent - {self.menu.set_name}"
        if self.dial:
            tip += " · " + i18n.t("tray.tip_dial_on" if self.dial.connected else "tray.tip_dial_off")
        if self.bat:
            pct, live = self.bat
            tip += " · " + i18n.t("tray.tip_battery" if live else "tray.tip_battery_last", pct=pct)
        return tip

    def _check_battery(self):
        try:
            self.bat = battery.read()
        except OSError as e:
            print("[t0] battery read failed:", e)
            self.bat = None
        if self.bat and self.bat[1] and self.low_alarm.check(self.bat[0]):  # live values only, not a stale one
            self.tray.notify(i18n.t("tray.low_title"), i18n.t("tray.low_text", pct=self.bat[0]))
        self.tray.set_tip(self.tray_tip())

    def tray_items(self):
        t = i18n.t
        items = [(0, t("tray.set", name=self.menu.set_name)), (0, t("tray.hotkey", key=self.hotkey)), None,
                 (CMD_SETTINGS, t("tray.settings")), (CMD_RELOAD, t("tray.reload")), None,
                 (CMD_QUIT, t("tray.quit"))]
        if self.dial:
            items.insert(2, (0, t("tray.dial_on" if self.dial.connected else "tray.dial_off")))
        return items

    def tray_command(self, cmd):
        if cmd == CMD_SETTINGS:
            open_settings()
        elif cmd == CMD_RELOAD:
            self.cfg_mtime = None  # force: next check reads the file
            self._check_reload()
        elif cmd == CMD_QUIT:
            self.quit = True

    def _on_set(self):
        if self.tray:
            self.tray.set_tip(self.tray_tip())

    # ---- config ----
    def _apply(self, st):
        """The app's part of the config; the menu takes its part in Menu.apply."""
        self.cfg = st.cfg
        i18n.use(st.language)
        self.hotkey, self.hk_mods, self.hk_vk = st.hotkey, st.hk_mods, st.hk_vk
        self.rules = autoswitch.Rules(st.cfg["sets"], st.cfg.get("ignore_apps", []))
        self.auto_key = None  # (exe, set index) last decided from the foreground window

    def _register_main(self):
        return user32.RegisterHotKey(self.ov.hwnd, HK_MAIN, self.hk_mods | MOD_NOREPEAT, self.hk_vk)

    def _check_reload(self):
        m = _mtime()
        if m == self.cfg_mtime or self.menu.busy or self.menu.pending is not None:
            return  # unchanged, or busy: try again next tick
        self.cfg_mtime = m
        try:
            st = cfgcheck.check(cfgcheck.load())
        except (cfgcheck.ConfigError, OSError) as e:
            print("[t0] config.json not reloaded (keeping old settings):", e)
            return
        old = (self.hotkey, self.hk_mods, self.hk_vk)
        self._apply(st)
        self.menu.apply(st)
        if (self.hk_mods, self.hk_vk) != old[1:]:
            user32.UnregisterHotKey(self.ov.hwnd, HK_MAIN)
            if not self._register_main():
                print(f"[t0] hotkey {self.hotkey} is taken -- keeping {old[0]}")
                self.hotkey, self.hk_mods, self.hk_vk = old
                self._register_main()
        self.menu.drop_frames()
        self.tray.set_tip(self.tray_tip())
        self._auto_start()  # rules may have changed; the next app change decides
        if self.menu.open:  # pinned menu: show the new config in place
            self.menu.refit()
        print(f"[t0] config reloaded. hotkey={self.hotkey}  set={self.menu.set_name} "
              f"({len(self.menu.slots)} slots)")

    # ---- auto switch: set from the foreground app (autoswitch.py) ----
    def _auto_start(self):
        if self.rules.on:
            self.watcher.start(self.rules.want_title)
            self.watcher.check_now()
        else:
            self.watcher.stop()

    def _on_foreground(self, hwnd):
        app = autoswitch.window_app(hwnd, self.rules.want_title, self.rules.ignore)
        if app is None:  # taskbar, Alt+Tab, this agent ...: change nothing
            return
        idx = self.rules.pick(*app)
        key = (app[0], idx)
        if key == self.auto_key:  # same app (e.g. back from the taskbar): a set picked by hand stays
            return
        self.auto_key = key
        if idx is not None:  # None: no rule and no common set -> keep the current set
            self.menu.want_set(idx, app[0])

    # ---- window messages ----
    def _on_message(self, hwnd, msg, wp, lp):
        if self.menu is None:  # inside CreateWindowEx
            return None
        if msg == WM_APP_KNOB:
            self.tray.set_tip(self.tray_tip())
            return 0
        if msg == WM_APP_DIAL and self.dial:
            self.dial.on_dial_message()
            return 0
        if msg == WM_HOTKEY:
            actions.mask_alt_menu()
            if wp == HK_MAIN:
                self.menu.src = "key"
                self.menu.on_hotkey()
            elif wp == menu.HK_ESC:
                self.menu.close_menu("cancel")
            return 0
        if msg == WM_TIMER and wp == T_CFG:
            self._check_reload()
            return 0
        if msg == WM_TIMER and wp == T_BAT:
            self._check_battery()
            return 0
        return self.menu.on_message(hwnd, msg, wp, lp)

    # ---- loop ----
    def run(self):
        print(f"[t0] ready. hotkey={self.hotkey}  set={self.menu.set_name} "
              f"({len(self.menu.slots)} slots)  Ctrl+C to quit")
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
            self.menu.shutdown()
            self.watcher.stop()
            user32.KillTimer(self.ov.hwnd, T_CFG)
            user32.KillTimer(self.ov.hwnd, T_BAT)
            user32.UnregisterHotKey(self.ov.hwnd, HK_MAIN)
            self.ov.destroy()


def main(dial=True):
    applog.log_to_file_if_no_console()
    applog.ensure_single_instance()
    if dial:
        paths.ensure_config()
    overlay.enable_dpi_awareness()
    try:
        a = Agent(cfgcheck.load(), dial=dial)
    except cfgcheck.ConfigError as e:
        raise SystemExit(f"config.json: {e}")
    a.run()


if __name__ == "__main__":
    main()
