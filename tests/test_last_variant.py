"""The variant of a sketch tool last used is the one its button and its key
start with, in the next window too (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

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

section("the variant last used")
win.start_sketch_on_plane("XY")
pump()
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

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
