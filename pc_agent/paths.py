"""Where files live, as a script or as a PyInstaller exe.

RES_DIR  = read-only files shipped with the program (editor/, lang/, agent.ico, config*.json.sample)
DATA_DIR = files the user keeps (config.json, usage_log.csv, agent.log):
           the exe's folder if writable, else %LOCALAPPDATA%\\desk_agent
"""
import os
import shutil
import sys

FROZEN = getattr(sys, "frozen", False)
SRC_DIR = os.path.dirname(os.path.abspath(__file__))
RES_DIR = getattr(sys, "_MEIPASS", SRC_DIR) if FROZEN else SRC_DIR


def _writable(d):
    try:
        os.makedirs(d, exist_ok=True)
        probe = os.path.join(d, ".write_probe")
        with open(probe, "w") as f:
            f.write("x")
        os.remove(probe)
        return True
    except OSError:
        return False


def _data_dir():
    if not FROZEN:
        return SRC_DIR
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    if _writable(exe_dir):
        return exe_dir
    return os.path.join(os.environ.get("LOCALAPPDATA", exe_dir), "desk_agent")


DATA_DIR = _data_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")


def res(*parts):
    return os.path.join(RES_DIR, *parts)


def data(name):
    return os.path.join(DATA_DIR, name)


def ensure_config():
    """First run: start from the shipped example config, in the Windows display language if there is
    one (config.<code>.json.sample, e.g. config.ko.json.sample), else English (config.json.sample)."""
    if not os.path.exists(CONFIG_PATH):
        import i18n  # here, not at the top: i18n imports this module
        code = i18n.resolve(i18n.AUTO)
        sample = res(f"config.{code}.json.sample")
        if code == i18n.DEFAULT or not os.path.exists(sample):
            sample = res("config.json.sample")
        os.makedirs(DATA_DIR, exist_ok=True)
        shutil.copyfile(sample, CONFIG_PATH)


def settings_command():
    """argv that starts the settings window as its own process (no console)."""
    if FROZEN:
        return [sys.executable, "--settings"]
    exe = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return [exe if os.path.exists(exe) else sys.executable, os.path.join(SRC_DIR, "config_editor.py")]
