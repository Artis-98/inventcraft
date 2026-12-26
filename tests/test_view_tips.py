"""The tips of the buttons round the view cube and of the navigation bar
come in the language in use, from one button straight to the next too."""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets

from inventcraft.ui import i18n
from inventcraft.ui.main_window import MainWindow
from inventcraft.ui.viewport import Viewport

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


folder = os.path.join(HERE, "inventcraft", "ui", "assets", "lang")
for name in sorted(os.listdir(folder)):
    with open(os.path.join(folder, name), encoding="utf-8") as handle:
        table = json.load(handle)["strings"]
    missing = [t for t in Viewport.BUTTON_TIPS.values() if t not in table]
    check("%s has every tip" % name, not missing, missing)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()
vp = win.viewport
i18n.load("de")
shown = []
was = QtWidgets.QToolTip.showText
QtWidgets.QToolTip.showText = lambda _at, text, *_rest: shown.append(text)
try:
    for button in ("nav_pan", "nav_zoom", "nav_orbit"):
        vp.button_at = lambda _x, _y, b=button: b
        vp._hover_buttons(QtCore.QPoint(10, 10))
finally:
    QtWidgets.QToolTip.showText = was
    del vp.button_at
check("each tip is given translated",
      len(shown) == 3 and not set(shown) & set(vp.BUTTON_TIPS.values()),
      shown)

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
