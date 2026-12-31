"""A copy of InventCraft that keeps everything of its own beside it.

A folder named ``settings`` next to InventCraft.exe, in a copy that was
unpacked and not installed, holds the preferences, the recent files, the
plugins and the recovery copies, so a USB stick carries them from one
computer to the next, and the profile and the registry there stay as they
were.  The first project is still made in Documents.  Without that folder a
copy keeps its settings in the user's profile, as it always did.
"""

from __future__ import annotations

import os
import sys

FOLDER = "settings"


def installed(folder: str) -> bool:
    """Whether the installer put it there: it leaves an uninstaller beside
    the program, even in a folder somebody chose."""
    try:
        return any(name.lower().startswith("unins")
                   and name.lower().endswith(".exe")
                   and os.path.isfile(os.path.join(folder, name))
                   for name in os.listdir(folder))
    except OSError:
        return False


def folder() -> str:
    """The settings folder beside the program, or "" for a copy that keeps
    its settings in the profile."""
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return ""
    here = os.path.dirname(os.path.abspath(sys.executable))
    mine = os.path.join(here, FOLDER)
    if not os.path.isdir(mine) or installed(here):
        return ""
    return mine


def use() -> str:
    """Called first of all, by every way the program starts.  The folder in
    the environment is what everything else asks for (prefs.config_dir),
    and what the processes it starts are given too."""
    mine = folder()
    if mine:
        os.environ["INVENTCRAFT_CONFIG_DIR"] = mine
        from PySide6 import QtCore
        # Qt's own settings, which are in the registry otherwise
        QtCore.QSettings.setPath(QtCore.QSettings.IniFormat,
                                 QtCore.QSettings.UserScope, mine)
        QtCore.QSettings.setDefaultFormat(QtCore.QSettings.IniFormat)
    return mine
