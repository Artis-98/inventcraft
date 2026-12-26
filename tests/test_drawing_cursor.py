"""A tool that draws has a cross and its point for a pointer, and shows
where it is in X and Y until the first click, which can be typed instead.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []
NONE = QtCore.Qt.NoModifier


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
app.processEvents()
vp, ed = win.viewport, win.editor
vp.finish_animation()
ed.snap_grid = False


def look():
    """The colour of the pointer right where a click counts from."""
    image = vp.cursor().pixmap().toImage()
    if image.isNull():
        return ""
    k = image.width() / 32.0
    spot = vp.cursor().hotSpot()
    colour = image.pixelColor(int(spot.x() * k), int(spot.y() * k))
    return ("yellow" if colour.red() > 200 and colour.green() > 200
            else "green" if colour.green() > 150 else "other")


def boxes():
    return [w.text() for w in ed.live.labels] if ed.live.isVisible() else []


def key(text):
    for letter in text:
        ed._on_key(ord(letter.upper()), letter)


check("select has the plain pointer", look() == "")
ed.set_tool("line")
check("a line has the point under the click itself", look() == "yellow",
      look())
ed._on_move(-21.07, 13.677, NONE)
check("X and Y are shown", boxes() == ["X", "Y"], boxes())
shown = [f.text() for f in ed.live.fields]
check("in the part's units", shown[0].startswith("-21.07")
      and shown[0].endswith(" mm"), shown)
ed._on_move(0.0, 0.0, NONE)
check("green on the origin", look() == "green", look())
ed._on_move(30.0, 17.0, NONE)
check("yellow off it", look() == "yellow", look())

key("c")
check("a letter is still a shortcut, not a value",
      not ed.live.any_locked())
key("12")
ed._on_key(QtCore.Qt.Key_Tab, "\t")
key("-5")
ed._on_key(QtCore.Qt.Key_Return, "")
check("typed, it is the first point", ed._pending
      and abs(ed._pending[0][0] - 12.0) < 1e-6
      and abs(ed._pending[0][1] + 5.0) < 1e-6, ed._pending)
ed._on_move(30.0, 10.0, NONE)
check("then the line's own boxes", boxes() == ["L", "∠"], boxes())
ed.escape()
ed._on_move(31.0, 10.0, NONE)
check("the chain ended, X and Y again", boxes() == ["X", "Y"], boxes())

ed.set_tool("circle")
ed._on_move(20.0, 20.0, NONE)
key("40")
ed._on_click(21.0, 22.0, NONE)
check("X typed and the rest clicked", ed._pending
      and abs(ed._pending[0][0] - 40.0) < 1e-6
      and abs(ed._pending[0][1] - 22.0) < 0.5, ed._pending)
ed.escape()

ed._on_move(20.0, 20.0, NONE)
app.sendEvent(vp, QtCore.QEvent(QtCore.QEvent.Leave))
check("gone with the pointer from the view", not ed.live.isVisible())
ed.set_tool("trim")
ed._on_move(20.0, 20.0, NONE)
check("trim picks: the plain pointer, no boxes",
      look() == "" and not boxes(), (look(), boxes()))
ed.set_tool("rect")
ed._on_move(20.0, 20.0, NONE)
win.finish_sketch()
check("the sketch finished, all of it goes",
      look() == "" and not ed.live.isVisible())

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
