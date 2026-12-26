"""A ribbon short of room folds whole groups into one button each, once
every group is down to icons; a press opens the group, and a command picked
there runs and closes it.  And nothing holds the window at the width of its
widest tab, or of the start page nobody is looking at.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtTest, QtWidgets                       # noqa: E402

from inventcraft.core import levels, prefs                          # noqa: E402
from inventcraft.ui import theme                                    # noqa: E402
from inventcraft.ui.command_search import ribbon_commands           # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=20):
    for _ in range(n):
        app.processEvents()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
prefs.prefs().level = levels.EXPERT
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
pump()

print("the window")
check("the ribbon does not hold it open",
      win.ribbon.stack.minimumSizeHint().width() <= 400
      and win.ribbon.strip.minimumWidth() <= 400)
check("nor the start page, out of sight",
      win.stack.minimumSizeHint().width()
      < win.start_page.minimumSizeHint().width(),
      win.stack.minimumSizeHint().width())

print("the row of tab names")


def cut():
    """The tabs with less than their name takes."""
    return [b.text() for b in win.ribbon._buttons.values()
            if b.isVisible() and b.width() < b.sizeHint().width()]


app.setStyleSheet(theme.stylesheet())
pump()
win.resize(1000, win.height())
pump()
check("on a window of 1000 every name is whole", not cut(), cut())
check("  the chat keeps to its icon", win.ribbon.chat_button.toolButtonStyle()
      == QtCore.Qt.ToolButtonIconOnly)
win.resize(1700, win.height())
pump()
check("on a wide one the chat says its name", win.ribbon.chat_button
      .toolButtonStyle() == QtCore.Qt.ToolButtonTextBesideIcon)

print("a narrow tab")
tab = win.ribbon.tab("Sketch")
stack = win.ribbon.stack
before = {c.name for c in ribbon_commands(win.ribbon)} \
    if hasattr(ribbon_commands(win.ribbon)[0], "name") \
    else len(ribbon_commands(win.ribbon))


def at(width):
    stack.setFixedWidth(width)
    pump()
    pump()
    return [p.title for p in tab.panels if p.folded]


check("with room, nothing is folded", not at(4000))
some = at(800)
check("without it, some groups are", 0 < len(some) < len(tab.panels), some)
check("  from the right", "Create" not in some, some)
shown = [p for p in tab.panels if not p.isHidden()]
check("  and the ribbon fits", tab._needed(
    [p for p in tab.panels if p.folded]) <= 800)
check("  each in its place, none over another", all(
    a.geometry().right() < b.geometry().left() + 1
    for a, b in zip(shown, shown[1:])))
check("  Finish Sketch is still there to press",
      not tab.panel("Exit").folded)
fewer = len(at(640))
check("less room folds more", fewer > len(some), fewer)

panel = tab.panel("Modify")
at(640)
check("Modify is folded", panel.folded)
button = panel._fold_button
check("  into a button of its name", button.isVisible()
      and button.text() == "Modify" and not button.icon().isNull(),
      button.text())
check("  its commands off the ribbon",
      not any(b.isVisible() for b in panel.small_buttons()))
QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton)
pump()
check("a press opens the group", panel._popup.isVisible()
      and all(b.isVisible() for b in panel.small_buttons()
              if not b.left_out))
trim = win.tool_buttons["trim"]
trim.click()
pump()
check("picking one runs it", win.editor.tool == "trim", win.editor.tool)
check("  and closes the group", not panel._popup.isVisible())

check("a group is not a command to search for", before == (
    {c.name for c in ribbon_commands(win.ribbon)}
    if isinstance(before, set) else len(ribbon_commands(win.ribbon))))

print("the boxes at the top")
at(900)
from inventcraft.ui.materials_ui import MaterialBar  # noqa: E402
bar = win.findChild(MaterialBar)
row = [w for w in bar.children() if isinstance(w, QtWidgets.QWidget)
       and not w.isHidden()]
row.sort(key=lambda w: w.x())
check("none lies over the next", all(
    a.geometry().right() < b.x() for a, b in zip(row, row[1:])),
    [(w.x(), w.width()) for w in row])

print("room again")
check("everything comes back", not at(4000))
check("  the buttons on the ribbon", all(
    b.isVisible() and b.window() is win for b in panel.small_buttons()
    if not b.left_out))
check("  and the group's name under them", panel.label.isVisible()
      and not button.isVisible())

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
