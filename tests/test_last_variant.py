"""The variant of a sketch tool last used is the one its button starts with,
in the next window too, and its key where Application Options says so (run
hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

from inventcraft.core import prefs  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402


FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def section(name):
    print(name, flush=True)


def pump(n=12):
    for _ in range(n):
        app.processEvents()




win = MainWindow()
win.resize(1500, 900)
win.show()
win.new_document(prompt=False)
pump()

section("as it comes: a key starts the plain one")
win.start_sketch_on_plane("XY")
pump()
check("the setting is off", prefs.Preferences().keys_last_variant is False
      and prefs.Preferences.from_dict({}).keys_last_variant is False)
for button, variant, plain in (
        (win.rect_button, "rect_centre", "rect"),
        (win.circle_button, "circle_3pt", "circle"),
        (win.arc_button, "arc_3pt", "arc")):
    button._pick(variant)
    win.editor.set_tool("select")
    check("the button remembers " + variant, button.current == variant,
          button.current)
    win._last_tool(button)
    check("its key draws " + plain, win.editor.tool == plain,
          win.editor.tool)
prefs.prefs().keys_last_variant = True
check("the setting is kept", prefs.Preferences.from_dict(
    prefs.prefs().to_dict()).keys_last_variant is True)

section("the variant last used")
win.rect_button._pick("rect_centre")
win.editor.set_tool("select")
win._last_tool(win.rect_button)
check("the key draws the rectangle last used",
      win.editor.tool == "rect_centre", win.editor.tool)
check("and the button still shows it",
      win.rect_button.current == "rect_centre", win.rect_button.current)
win.rect_button._pick("slot")
win._last_tool(win.rect_button)
check("a slot used since is not a rectangle",
      win.editor.tool == "rect_centre", win.editor.tool)
win.circle_button._pick("circle_3pt")
win._last_tool(win.circle_button)
check("circles too", win.editor.tool == "circle_3pt", win.editor.tool)
win.finish_sketch()
pump()
other = MainWindow()
check("the next window starts with it",
      other.rect_button.current == "rect_centre"
      and other.circle_button.current == "circle_3pt",
      (other.rect_button.current, other.circle_button.current))
other.close()
from inventcraft.ui.ribbon import _settings  # noqa: E402
check("and it is kept in this test's own folder, not left for the next",
      os.path.samefile(os.path.dirname(_settings().fileName()),
                       os.environ["INVENTCRAFT_CONFIG_DIR"]),
      _settings().fileName())

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
