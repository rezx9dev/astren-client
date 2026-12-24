# -*- mode: python ; coding: utf-8 -*-
"""Cross-platform PyInstaller spec for Astren Client v1.0 (Windows .exe, macOS .app, Linux AppImage)."""

import os
import sys
from pathlib import Path

block_cipher = None
is_win = sys.platform.startswith("win")
is_mac = sys.platform == "darwin"
is_linux = sys.platform.startswith("linux")
if is_win:
    icon_file = "ui/icons/astren.ico"
elif is_mac and Path("ui/icons/astren.icns").exists():
    icon_file = "ui/icons/astren.icns"
else:
    icon_file = "ui/icons/astren-256.png"
if not Path(icon_file).exists():
    icon_file = None
version_file = "installer/version_info.txt" if (is_win and Path("installer/version_info.txt").exists()) else None


def _windows_webview_payload():
    """Collect pywebview Edge WebView2 / WinForms DLLs and pythonnet/clr_loader assets on Windows."""
    binaries, datas = [], []
    try:
        from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs
    except Exception:
        return binaries, datas
    for pkg in ("webview", "clr_loader", "pythonnet"):
        try:
            datas.extend(collect_data_files(pkg))
        except Exception:
            pass
        try:
            binaries.extend(collect_dynamic_libs(pkg))
        except Exception:
            pass
    return binaries, datas


# --- WebKit2GTK payload (Linux only) -----------------------------------------
# pywebview's GTK backend imports `gi.repository.WebKit2` lazily.  PyInstaller
# ships no hook for the namespace and records it as a "missing module"
# (see warn-AstrenClient.txt), so the typelib, the shared libraries and the
# helper processes (WebKitWebProcess / WebKitNetworkProcess / WebKitGPUProcess)
# are staged explicitly here.
#
# The helper directory is compiled into libwebkit2gtk as an absolute path, so the
# library is copied and re-pointed at a fixed scratch directory; hooks/rth_webkit.py
# materialises the helpers there at launch.  That keeps the AppImage portable to
# hosts that do not have libwebkit2gtk installed.
def _webkit_payload():
    import glob
    import os
    import re
    import shutil

    def _search(patterns):
        for pat in patterns:
            hits = sorted(g for g in glob.glob(pat) if os.path.isfile(g))
            if hits:
                return hits[0]
        return None

    typelib_dirs = [d for d in (os.environ.get("GI_TYPELIB_PATH") or "").split(os.pathsep) if d]
    typelib_dirs += ["/usr/lib/girepository-1.0", "/usr/lib64/girepository-1.0"]
    typelib_dirs += glob.glob("/usr/lib/*/girepository-1.0")

    lib_dirs = [d for d in (os.environ.get("LD_LIBRARY_PATH") or "").split(os.pathsep) if d]
    lib_dirs += ["/usr/lib/x86_64-linux-gnu", "/usr/lib64", "/usr/lib", "/lib/x86_64-linux-gnu"]

    datas, binaries = [], []
    for ns in ("WebKit2-4.1", "JavaScriptCore-4.1", "Soup-3.0"):
        typelib = _search([os.path.join(d, ns + ".typelib") for d in typelib_dirs])
        if typelib:
            datas.append((typelib, "gi_typelibs"))

    lib = _search([os.path.join(d, "libwebkit2gtk-4.1.so.0") for d in lib_dirs])
    if not lib:
        return binaries, datas

    _root = globals().get("SPECPATH") or os.getcwd()
    out_dir = os.path.join(_root, "build", "webkit_payload")
    os.makedirs(out_dir, exist_ok=True)
    patched = os.path.join(out_dir, os.path.basename(lib))
    if not os.path.isfile(patched) or os.path.getmtime(lib) > os.path.getmtime(patched):
        shutil.copy2(lib, patched)
        with open(patched, "rb") as fh:
            blob = bytearray(fh.read())
        for pattern, new in (
            (rb"/[^\x00]*?/webkit2gtk-4\.1/injected-bundle/", b"/tmp/astren-webkit-4.1/injected-bundle/"),
            (rb"/[^\x00]*?/webkit2gtk-4\.1\x00", b"/tmp/astren-webkit-4.1\x00"),
        ):
            match = re.search(pattern, bytes(blob))
            if match and len(new) <= match.end() - match.start():
                i = match.start()
                blob[i:match.end()] = new + b"\x00" * (match.end() - match.start() - len(new))
        with open(patched, "wb") as fh:
            fh.write(bytes(blob))
        os.chmod(patched, 0o755)
    binaries.append((patched, "."))

    def _elf_needed(path):
        import subprocess
        try:
            out = subprocess.check_output(
                ["readelf", "-d", path], text=True, stderr=subprocess.DEVNULL
            )
        except Exception:
            return []
        return re.findall(r"Shared library: \[([^\]]+)\]", out)

    _skip = {
        "libc.so.6", "libm.so.6", "libpthread.so.0", "libdl.so.2", "librt.so.1",
        "libresolv.so.2", "ld-linux-x86-64.so.2", "linux-vdso.so.1",
        "libutil.so.1", "libnsl.so.1", "libcrypt.so.1",
    }
    seen = set()
    queue = [lib]
    while queue:
        current = queue.pop()
        for name in _elf_needed(current):
            if name in _skip or name in seen:
                continue
            seen.add(name)
            found = _search([os.path.join(d, name) for d in lib_dirs])
            if found:
                binaries.append((found, "."))
                queue.append(found)

    proc_dir = os.path.join(os.path.dirname(lib), "webkit2gtk-4.1")
    if os.path.isdir(proc_dir):
        for name in sorted(os.listdir(proc_dir)):
            src = os.path.join(proc_dir, name)
            if name.startswith("WebKit") and os.path.isfile(src) and os.access(src, os.X_OK):
                binaries.append((src, "webkit2gtk-4.1"))
        injected = os.path.join(proc_dir, "injected-bundle")
        if os.path.isdir(injected):
            for name in sorted(os.listdir(injected)):
                src = os.path.join(injected, name)
                if os.path.isfile(src):
                    binaries.append((src, "webkit2gtk-4.1/injected-bundle"))
    return binaries, datas


if is_linux:
    _PLATFORM_BINARIES, _PLATFORM_DATAS = _webkit_payload()
elif is_win:
    _PLATFORM_BINARIES, _PLATFORM_DATAS = _windows_webview_payload()
else:
    _PLATFORM_BINARIES, _PLATFORM_DATAS = ([], [])

a = Analysis(
    ["app.py"],
    pathex=["."],
    binaries=_PLATFORM_BINARIES,
    datas=[
        ("ui", "ui"),
        ("assets", "assets"),
        *_PLATFORM_DATAS,
        *(
            [("launcher/assets/shifter", "launcher/assets/shifter")]
            if Path("launcher/assets/shifter").is_dir()
            else []
        ),
        *(
            [(p, p) for p in (
                "astren-shifter/core/src/main/java",
                "astren-shifter/src/main/java",
                "astren-shifter/src/main/resources",
                "astren-shifter/versions/1.20-1.21/src/main/java",
            ) if Path(p).is_dir()]
        ),
        *(
            [("bin/astren-core.exe" if is_win else "bin/astren-core", "bin")]
            if Path("bin/astren-core.exe" if is_win else "bin/astren-core").is_file()
            else []
        ),
    ],
    hiddenimports=[
        "webview",
        "bottle",
        "proxy_tools",
        "minecraft_launcher_lib",
        "PIL",
        "PIL.Image",
        "PIL.ImageDraw",
        "psutil",
        "requests",
        *(
            [
                "webview.platforms.edgechromium",
                "webview.platforms.winforms",
                "webview.platforms.mshtml",
                "clr",
                "pythonnet",
                "clr_loader",
                "winreg",
                "ctypes.wintypes",
            ]
            if is_win
            else []
        ),
        *(
            [
                "webview.platforms.cocoa",
                "objc",
                "Foundation",
                "AppKit",
                "WebKit",
                "Cocoa",
                "Quartz",
                "Security",
                "PyObjCTools",
                "PyObjCTools.AppHelper",
            ]
            if is_mac
            else []
        ),
        *(
            [
                "gi",
                "gi.repository",
                "gi.repository.Gtk",
                "gi.repository.Gdk",
                "gi.repository.GLib",
                "gi.repository.Gio",
                "gi.repository.GObject",
                "gi.repository.WebKit2",
                "cairo",
                "webview.platforms.gtk",
            ]
            if is_linux
            else []
        ),
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=["hooks/rth_webkit.py"] if is_linux else [],
    excludes=[
        "tkinter",
        "ftplib",
        "imaplib",
        "poplib",
        "smtplib",
        "telnetlib",
        "nntplib",
        "mailbox",
        "pydoc_data",
        "unittest",
        "test",
        "pydoc",
        "doctest",
        "lib2to3",
        "sqlite3",
        "xmlrpc",
        "email.test",
        "pdb",
        "bdb",
        "cProfile",
        "profile",
        "pstats",
        "trace",
        "tracemalloc",
        "curses",
        "idlelib",
        "turtle",
        "turtledemo",
        "ensurepip",
        "venv",
        "pip",
        "setuptools",
        "wheel",
        "matplotlib",
        "numpy",
        "scipy",
        "pandas",
        "IPython",
        "jupyter",
        "pytest",
        "sphinx",
        "pygments",
        "docutils",
        "PIL.ImageTk",
        "PIL.ImageQt",
        "PIL.ImageShow",
        "PIL.ImageGrab",
        "PIL.SpiderImagePlugin",
        "PIL.FpxImagePlugin",
        "PIL.MicImagePlugin",
        "PIL.MpegImagePlugin",
        "PIL.PalmImagePlugin",
        "PIL.PdfImagePlugin",
        "PIL.PsdImagePlugin",
        "PIL.SunImagePlugin",
        "PIL.TgaImagePlugin",
        "PIL.WmfImagePlugin",
        "PIL.XbmImagePlugin",
        "PIL.XpmImagePlugin",
        "psutil.tests",
        "PyQt5",
        "PyQt6",
        "PySide6",
        "shiboken6",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineQuick",
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "PySide6.Qt3DInput",
        "PySide6.Qt3DLogic",
        "PySide6.Qt3DAnimation",
        "PySide6.Qt3DExtras",
        "PySide6.QtMultimedia",
        "PySide6.QtMultimediaWidgets",
        "PySide6.QtCharts",
        "PySide6.QtDataVisualization",
        "PySide6.QtPdf",
        "PySide6.QtPdfWidgets",
        "PySide6.QtSvg",
        "PySide6.QtSql",
        "PySide6.QtTest",
        "PySide6.QtBluetooth",
        "PySide6.QtNfc",
        "PySide6.QtPositioning",
        "PySide6.QtSensors",
        "PySide6.QtSerialPort",
        "PySide6.QtWebSockets",
        "PySide6.QtXml",
        "PySide6.QtDBus",
        "PySide6.QtNetwork",
        "PySide6.QtPrintSupport",
    ],
    noarchive=False,
    optimize=2,
)

# Trim unused Qt translations, debug maps, and static archives to shrink output size
_DROP_PREFIXES = (
    "PySide6/Qt/translations/",
    "PySide6/translations/",
    "share/locale/",
    "share/icons/",
    "share/themes/",
    "share/doc/",
    "share/man/",
    "share/gtk-doc/",
    "share/gir-1.0/",
    "share/gtksourceview",
    "share/backgrounds/",
    "share/sounds/",
    "share/mime/",
)
_DROP_EXTS = (".pdb", ".map", ".a", ".pyi", ".c", ".h", ".pxd")
a.datas = [
    d for d in a.datas
    if not str(d[0]).replace("\\", "/").startswith(_DROP_PREFIXES)
    and not str(d[0]).lower().endswith(_DROP_EXTS)
]
a.binaries = [
    b for b in a.binaries
    if not str(b[0]).lower().endswith(_DROP_EXTS)
]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

if is_mac:
    # Proper onedir EXE -> COLLECT -> BUNDLE for macOS so Apple Silicon codesign
    # signs every framework/dylib cleanly without onefile /var/folders extraction issues.
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="AstrenClient",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,
        disable_windowed_traceback=False,
        target_arch=os.environ.get("ASTREN_TARGET_ARCH") or None,
        codesign_identity=None,
        entitlements_file=None,
        icon=icon_file,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.zipfiles,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="AstrenClient",
    )
    app = BUNDLE(
        coll,
        name="AstrenClient.app",
        icon=icon_file,
        bundle_identifier="com.astrenclient.launcher",
        info_plist={
            "CFBundleName": "Astren Client",
            "CFBundleDisplayName": "Astren Client",
            "CFBundleShortVersionString": "1.0.0",
            "CFBundleVersion": "1.0.0",
            **({"CFBundleIconFile": Path(icon_file).name} if icon_file else {}),
            "NSHighResolutionCapable": True,
            "NSSupportsAutomaticGraphicsSwitching": False,
            "NSAppSleepDisabled": True,
            "LSSupportsGameMode": True,
            "LSApplicationCategoryType": "public.app-category.games",
            "LSMinimumSystemVersion": "12.0",
            "NSHumanReadableCopyright": "Copyright © Astren Client Contributors (MIT License)",
        },
    )
else:
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name="AstrenClient",
        debug=False,
        bootloader_ignore_signals=False,
        strip=(not is_win and not is_mac),
        upx=False,
        upx_exclude=[],
        runtime_tmpdir=None,
        console=False,
        uac_admin=False,
        disable_windowed_traceback=False,
        target_arch=None,
        codesign_identity=None,
        entitlements_file=None,
        icon=icon_file,
        version=version_file,
    )
