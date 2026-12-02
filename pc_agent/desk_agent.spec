# PyInstaller spec for desk_agent.exe (agent + settings window in one program).
# Build with build_exe.bat. ONEFILE=1 in the environment -> single exe; default = folder (onedir).
#   onedir : starts fast, nothing unpacked to %TEMP% (better with antivirus / EDR)
#   onefile: one file to copy, unpacks to %TEMP% at every start
import os

ONEFILE = os.environ.get("ONEFILE") == "1"
SRC = os.path.abspath(SPECPATH)

# Not used by the agent or the settings window (checked by running the built exe).
EXCLUDES = [
    # Pillow parts we never touch: we only draw RGBA and save PNG
    "PIL._avif", "PIL.AvifImagePlugin", "PIL._webp", "PIL.WebPImagePlugin",
    "PIL._imagingtk", "PIL.ImageTk", "PIL._imagingcms", "PIL.ImageCms", "PIL.ImageQt",
    "PIL.ImageShow", "PIL.ImageGrab", "PIL.ImageMath", "PIL.ImageFilter",
    # stdlib we never use (no network, no compression, no GUI toolkits)
    "tkinter", "_tkinter", "ssl", "_ssl", "_hashlib", "_bz2", "_lzma", "_decimal",
    "unittest", "pydoc", "doctest", "lib2to3", "xmlrpc", "multiprocessing",
    "setuptools", "pkg_resources",
]

# binaries dropped after analysis. (WebView2Loader for arm64/x86 stays: pywebview checks those folders exist)
DROP = ("libcrypto", "libssl")


def keep(entry):
    name = entry[0].replace("\\", "/")
    return not any(d in name for d in DROP)


a = Analysis(
    [os.path.join(SRC, "main.py")],
    pathex=[SRC],
    datas=[
        (os.path.join(SRC, "editor", "index.html"), "editor"),
        (os.path.join(SRC, "editor", "editor.css"), "editor"),
        (os.path.join(SRC, "editor", "editor.js"), "editor"),
        (os.path.join(SRC, "editor", "glyphs.json"), "editor"),
        (os.path.join(SRC, "agent.ico"), "."),
        (os.path.join(SRC, "config.json.sample"), "."),
        (os.path.join(SRC, "config.ko.json.sample"), "."),
        (os.path.join(SRC, "lang", "en.json"), "lang"),
        (os.path.join(SRC, "lang", "ko.json"), "lang"),
    ],
    hiddenimports=["agent", "config_editor", "i18n", "dial"],  # dial: imported inside Agent()
    excludes=EXCLUDES,
    noarchive=False,
)
a.binaries = [b for b in a.binaries if keep(b)]
a.datas = [d for d in a.datas if keep(d)]
pyz = PYZ(a.pure)

exe_args = dict(
    name="desk_agent",
    icon=os.path.join(SRC, "agent.ico"),
    console=False,
    upx=False,          # UPX-packed files trip antivirus more often
    strip=False,
    version=None,
)

if ONEFILE:
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **exe_args)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **exe_args)
    coll = COLLECT(exe, a.binaries, a.datas, name="desk_agent", upx=False, strip=False)
