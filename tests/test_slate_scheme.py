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
light = theme.THEMES["slate_light"]
for ink, ground in (("on_tab_fill", "tab_fill"), ("on_file", "file_button")):
    ratio = contrast(light[ink], light[ground])
    check("slate_light: %s reads on it" % ground, ratio >= 4.5,
          "%.1f" % ratio)


def shown(colour):
    """A sketch colour as the screen has it: the view brightens it."""
    if isinstance(colour, str):
        colour = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(255 * (
        12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055))
        for c in colour)


for ink in sorted(k for k in light if k.startswith("sketch_") and k not in (
        "sketch_hover", "sketch_magnet", "sketch_drag", "sketch_selected",
        "sketch_picked", "sketch_fixed")):
    ratio = contrast(shown(light[ink]), shown(light["bg_top"]))
    check("slate_light: %s shows on the darkest of its sky" % ink,
          ratio >= 3.0, "%.1f" % ratio)
check("the other schemes keep their tabs and File as they were", all(
    not s["tab_fill"] and not s["file_button"] and not s["ribbon_line"]
    for k, s in theme.THEMES.items() if k != "slate_light"))
theme.set_theme("slate_light")
sheet = theme.stylesheet()
check("its tab in front is filled", "background: %s" % light["tab_fill"]
      in sheet)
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
