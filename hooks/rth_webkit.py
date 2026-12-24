"""Materialise the WebKit2GTK helper processes for a PyInstaller onefile bundle.

``libwebkit2gtk-4.1`` has the helper directory
(``/usr/lib/x86_64-linux-gnu/webkit2gtk-4.1``) compiled in, so on a host
without the webkit2gtk package the UI process cannot spawn
``WebKitWebProcess`` / ``WebKitNetworkProcess`` and aborts with

    Unable to spawn a new child process: Failed to spawn child process
    '.../WebKitNetworkProcess' (No such file or directory)

The bundle copies its own (unpatched-path) helpers to a fixed scratch directory
that matches the path baked into the bundled library.  Copying is idempotent:
files are only rewritten when the size differs (e.g. after an app update).
"""

from __future__ import annotations

import os
import shutil
import sys

_DST = "/tmp/astren-webkit-4.1"


def _sync(src: str, dst: str) -> None:
    try:
        os.makedirs(dst, exist_ok=True)
    except OSError:
        return
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_root = dst if rel == "." else os.path.join(dst, rel)
        try:
            os.makedirs(target_root, exist_ok=True)
        except OSError:
            continue
        for name in files:
            s = os.path.join(root, name)
            d = os.path.join(target_root, name)
            try:
                if not os.path.isfile(d) or os.path.getsize(d) != os.path.getsize(s):
                    shutil.copy2(s, d)
                os.chmod(d, 0o755)
            except OSError:
                pass


if hasattr(sys, "_MEIPASS"):
    _src = os.path.join(sys._MEIPASS, "webkit2gtk-4.1")
    if os.path.isdir(_src):
        _sync(_src, _DST)
