"""Slate Blue, the blue-grey scheme: offered, kept, and readable.

    python tests/test_slate_scheme.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import prefs  # noqa: E402
from inventcraft.ui import theme  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def contrast(a, b):
    """The WCAG ratio of two "#rrggbb" colours."""
    light = []
    for colour in (a, b):
        r, g, b_ = theme._linear(colour)
        light.append(0.2126 * r + 0.7152 * g + 0.0722 * b_)
    return (max(light) + 0.05) / (min(light) + 0.05)


for key in ("slate_light", "slate", "slate_system"):
    kept = prefs.Preferences.from_dict({"theme": key})
    check(key + " can be chosen and stays chosen",
          key in prefs.THEMES and kept.theme == key, kept.theme)
    check(key + " has a name in the list", key in theme.THEME_NAMES)
for key in ("slate_light", "slate"):
    scheme = theme.THEMES.get(key, theme.LIGHT)
    check(key + " has its icons and its beaver",
          key in theme.ICON_TONES and key in theme.THEME_BRAND)
    for ink, ground, least in (("text", "panel", 7.0), ("text", "ribbon", 7.0),
                               ("text_dim", "panel", 4.0),
                               ("on_accent", "accent", 4.5)):
        ratio = contrast(scheme[ink], scheme[ground])
        check("%s: %s reads on %s" % (key, ink, ground), ratio >= least,
              "%.1f" % ratio)
theme.set_theme("slate")
check("it is a dark one", theme.is_dark() and theme.current_theme() == "slate")

import harness  # noqa: E402,F401
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyleSheet(theme.stylesheet())
win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_document(prompt=False)
for _ in range(20):
    app.processEvents()
stack = win.ribbon.stack
image = stack.grab().toImage()
ground = QtGui.QColor(theme.C.window).rgb()
count = sum(image.pixel(x, y) == ground
            for x in range(0, image.width(), 5)
            for y in range(0, image.height(), 5))
check("the ribbon is its own colour, not the window's in patches",
      count == 0, count)
win.document.modified = False
win.close()
print("ALL PASSED" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.exit(1 if FAILS else 0)
