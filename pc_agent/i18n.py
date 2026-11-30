"""UI text from JSON language files (agent, tray, settings window).

Files:  lang/<code>.json, e.g. en.json, ko.json, pt-BR.json
          {"name": "English", "strings": {"tray.quit": "Quit", "tray.set": "Set: {name}", ...}}
  - shipped ones are in RES_DIR/lang; a file in DATA_DIR/lang (next to the exe) with the same code
    is laid on top (fix a few strings), a new code adds a language. No rebuild needed.
  - en.json is the reference: a key missing from another file falls back to English.
  - {name} in a string is filled in by the program. A translation that uses a placeholder English
    does not have falls back to English for that string (logged once).
config.json "language": "auto" (Windows display language, else English) or a file code.

Language files may come from anyone, so they are treated as plain data: only strings, size-limited,
filled with a simple {word} replacement (never str.format - format strings can reach object attributes),
and the settings window puts them on screen as text only (textContent, no HTML).
"""
import ctypes as C
import json
import os
import re

import paths

DEFAULT = "en"
AUTO = "auto"
FILE_MAX = 256 * 1024
TEXT_MAX = 600
NAME_MAX = 40
CODE_RE = re.compile(r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")
_PH = re.compile(r"\{(\w+)\}")

_DIRS = (paths.res("lang"), paths.data("lang"))  # later wins

_en = None          # {key: text}
_cur = None         # {key: text}, complete (en filled in)
_cur_code = None


def _log(msg):
    print(f"[i18n] {msg}", flush=True)


def _files():
    """{lower code: [paths]} for every language file, shipped first, then the user's (overlay)."""
    out = {}
    for d in _DIRS:
        try:
            names = os.listdir(d)
        except OSError:
            continue
        for n in names:
            code, ext = os.path.splitext(n)
            if ext.lower() == ".json" and CODE_RE.match(code):
                out.setdefault(code.lower(), []).append(os.path.join(d, n))
    return out


def _read(path):
    """-> (name, {key: text}) or None. Only string values are kept."""
    try:
        if os.path.getsize(path) > FILE_MAX:
            _log(f"{path}: larger than {FILE_MAX} bytes, ignored")
            return None
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f)
    except (OSError, ValueError) as e:
        _log(f"{path}: {e}")
        return None
    if not isinstance(doc, dict) or not isinstance(doc.get("strings"), dict):
        _log(f"{path}: needs {{\"name\": ..., \"strings\": {{...}}}}")
        return None
    name = doc.get("name")
    name = name.strip()[:NAME_MAX] if isinstance(name, str) and name.strip() else None
    strings = {k: v for k, v in doc["strings"].items()
               if isinstance(k, str) and isinstance(v, str) and len(v) <= TEXT_MAX}
    return name, strings


def _english():
    global _en
    if _en is None:
        got = _read(paths.res("lang", "en.json"))  # the reference: always the shipped file
        _en = got[1] if got else {}
    return _en


def available():
    """[(code, display name)] sorted by code; code as written in the file name."""
    out = []
    for code, plist in sorted(_files().items()):
        got = [g for g in map(_read, plist) if g]
        if got:
            name = next((g[0] for g in reversed(got) if g[0]), code)
            out.append((os.path.splitext(os.path.basename(plist[0]))[0], name))
    return out


def windows_language():
    """e.g. 'ko-KR' (Windows display language), or '' if it can't be read."""
    try:
        k = C.WinDLL("kernel32")
        lcid = k.GetUserDefaultUILanguage()
        buf = C.create_unicode_buffer(85)
        if k.LCIDToLocaleName(lcid, buf, 85, 0):
            return buf.value
    except (OSError, AttributeError):
        pass
    return ""


def resolve(setting):
    """config value -> code of an existing file (falls back to en)."""
    files = _files()
    want = setting if isinstance(setting, str) and setting.strip() else AUTO
    want = want.strip()
    if want.lower() == AUTO:
        want = windows_language()
    parts = want.split("-") if want else []
    for n in range(len(parts), 0, -1):  # ko-KR -> ko-kr, then ko
        c = "-".join(parts[:n]).lower()
        if c in files:
            return c
    return DEFAULT


def strings_for(code):
    """Complete table for a code: English, overlaid by the translation where it is safe."""
    en = _english()
    out = dict(en)
    plist = _files().get(code.lower(), [])
    if code.lower() == DEFAULT:
        plist = plist[1:] if plist and os.path.dirname(plist[0]) == paths.res("lang") else plist
    for path in plist:  # shipped translation, then the user's file on top
        got = _read(path)
        if not got:
            continue
        for k, v in got[1].items():
            if k not in en:
                continue  # unknown key (old or misspelled): ignore
            extra = set(_PH.findall(v)) - set(_PH.findall(en[k]))
            if extra:
                _log(f"{code}: '{k}' uses {sorted(extra)} which the program does not fill - English used")
                continue
            out[k] = v
    return out


def use(setting):
    """Pick the language for this process (call again after config.json changes)."""
    global _cur, _cur_code
    code = resolve(setting)
    if code != _cur_code:
        _cur, _cur_code = strings_for(code), code
        _log(f"language {code} (setting {setting!r})")
    return code


def current():
    if _cur is None:
        use(AUTO)
    return _cur_code


def t(key, /, **vals):
    """Text for key with {word} filled from vals. Unknown key -> the key itself (visible, not a crash)."""
    if _cur is None:
        use(AUTO)
    text = _cur.get(key, key)
    if not vals:
        return text
    return _PH.sub(lambda m: str(vals[m.group(1)]) if m.group(1) in vals else m.group(0), text)


def from_config_file():
    """Best effort 'language' from config.json, for messages shown before the config is checked."""
    try:
        with open(paths.CONFIG_PATH, encoding="utf-8") as f:
            v = json.load(f).get("language", AUTO)
        return v if isinstance(v, str) else AUTO
    except (OSError, ValueError, AttributeError):
        return AUTO
