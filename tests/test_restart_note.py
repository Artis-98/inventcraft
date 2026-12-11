"""Preferences says when a colour scheme or language waits for a restart,
and Restart Now saves, starts InventCraft again and closes this window;
with unsaved work refused, nothing restarts."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.ui import prefs_ui, theme                          # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=200):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
settle(400)

started = []
QtCore.QProcess.startDetached = staticmethod(
    lambda program, args, cwd="": started.append((program, args)) or True)

# the window running in the scheme the preferences name, as at a start
from inventcraft.core import prefs as core_prefs                     # noqa: E402
theme.set_theme(core_prefs.prefs().theme)
d = prefs_ui.PreferencesDialog(win)
d.show()
d.tabs.setCurrentIndex(2)
settle()
check("no note while the scheme is the one running",
      not d.theme_note.isVisible())
other = next(k for k in theme.THEMES if k != theme.current_theme()
             and d.theme_combo.findData(k) >= 0)
d.theme_combo.setCurrentIndex(d.theme_combo.findData(other))
settle()
check("a different scheme says it waits for a restart",
      d.theme_note.isVisible())
d.tabs.setCurrentIndex(0)
settle()
check("the language says nothing while unchanged",
      not d.language_note.isVisible())

# unsaved work, and the answer Cancel: nothing restarts
win._confirm_discard = lambda: False
check("Cancel on unsaved work: no restart", not win.restart_app())
check("and nothing was started", not started)

win._confirm_discard = lambda: True
d.tabs.setCurrentIndex(2)
settle()
d._restart_now()
settle(300)
check("Restart Now saved the new scheme", d.prefs.theme == other,
      d.prefs.theme)
check("and started InventCraft again", len(started) == 1, started)
check("with this program", started and started[0][0] == sys.executable,
      started)
check("and this window closed", not win.isVisible())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
