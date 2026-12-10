"""Opening a folder or file in whatever the system shows them with.

Qt's QDesktopServices does it by starting xdg-open on Linux, and in the
packaged build that child inherits the bundle's LD_LIBRARY_PATH, so the
file manager it starts loads InventCraft's copies of Qt and friends and
quietly dies: "Open Containing Folder doesn't do anything" (GitHub #36).
So on Linux xdg-open is started here with the environment the program was
launched with, which PyInstaller keeps in the *_ORIG variables.
"""

from __future__ import annotations

import os
import subprocess
import sys

from PySide6 import QtCore, QtGui


def clean_environment() -> dict:
    """The environment as it was before the bundle changed it."""
    env = dict(os.environ)
    for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH",
                 "PYTHONPATH", "PYTHONHOME", "SSL_CERT_FILE", "GDK_PIXBUF_MODULE_FILE"):
        original = env.pop(name + "_ORIG", None)
        if original is not None:
            env[name] = original
        elif getattr(sys, "frozen", False):
            env.pop(name, None)
    return env


def open_path(path: str) -> bool:
    """Show a folder, or open a file, the way the system would."""
    if not path:
        return False
    if sys.platform.startswith("linux"):
        for command in (["xdg-open", path], ["gio", "open", path]):
            try:
                subprocess.Popen(command, env=clean_environment(),
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL,
                                 start_new_session=True)
                return True
            except OSError:
                continue
    return QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(path))


def open_folder(path: str) -> bool:
    """The folder a file is in, or the folder itself."""
    folder = path if os.path.isdir(path) else os.path.dirname(path)
    return open_path(folder)
