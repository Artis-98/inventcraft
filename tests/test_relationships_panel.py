"""The Relationships panel: Joint and Constrain, and the rest under its
name, as Inventor keeps what is wanted seldom."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.ui import ribbon as rb  # noqa: E402
from inventcraft.ui.command_search import ribbon_commands  # noqa: E402
from inventcraft.ui.main_window import MainWindow, TAB_ASSEMBLE  # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 900)
win.show()
app.processEvents()
panel = win.ribbon.tab(TAB_ASSEMBLE).panel("Relationships")
big = [b.english() for b in panel.findChildren(rb.RibbonButton)]
check("two big buttons", big == ["Joint", "Constrain"], big)
under = [b.english() for b in panel._more.findChildren(rb.RibbonSmallButton)]
check("the rest is under its name", under == ["Assemble", "Motion"], under)
panel.label.pressed_open.emit()
app.processEvents()
check("  which opens it", panel._more.isVisible())
panel._more.hide()
found = {c.name for c in ribbon_commands(win.ribbon)}
check("  and the search finds it still", {"Assemble", "Motion"} <= found)
print("%d failure(s)" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
