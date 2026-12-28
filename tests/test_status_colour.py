"""The colour of a warning in the status bar goes when the next message comes,
also when that one asks for no colour of its own (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import i18n                                     # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def turn():
    for _ in range(5):
        app.processEvents()


win = MainWindow()
win.show()
turn()
WARN = "color: #ff8800;"
for code in ("en", "de"):
    if code == "de":
        i18n.load("de")
        i18n.translated_label(win.status_message)
    label = win.status_message
    label.setStyleSheet(WARN)
    label.setText("Ready")
    check(code + ": a warning has its colour", label.styleSheet() == WARN)
    label.setText("Ready")
    check(code + ": also when its words are put together in two goes",
          label.styleSheet() == WARN)
    turn()
    check(code + ": it keeps it while it stands", label.styleSheet() == WARN)
    label.setText("Ready")
    check(code + ": the next message does not have it",
          label.styleSheet() == "", label.styleSheet())
    label.setText("Ready")
    label.setStyleSheet(WARN)
    turn()
    check(code + ": a colour set after the words stays",
          label.styleSheet() == WARN)
    label.setStyleSheet("")

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
