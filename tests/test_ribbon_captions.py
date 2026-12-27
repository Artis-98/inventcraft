"""The sketch's drawing tools are captioned as Inventor's are, Circle and
not Circle Center Point, and its constraints are a grid of icons that still
say their names; with only the few of the Simple level they are in words.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import levels, prefs                          # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
prefs.prefs().level = levels.EXPERT
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
for _ in range(20):
    app.processEvents()

button = win.circle_button
check("a drawing tool is one word", button.text() == "Circle", button.text())
check("  its tip has the variant", button.toolTip() == "Circle - Center Point",
      button.toolTip())
button.set_current("circle_3pt")
check("  the one picked last", button.text() == "Circle"
      and button.toolTip() == "Circle - Three Point", button.toolTip())
button.set_current("ellipse")
check("  and no dash with nothing after it", button.toolTip() == "Ellipse",
      button.toolTip())
check("the start of a sketch still says which",
      "\n" in win.sketch_button.text(), win.sketch_button.text())

print("the tip of a small button")
from PySide6 import QtCore, QtGui                                   # noqa: E402
from inventcraft.ui import ribbon                                    # noqa: E402

small = ribbon.RibbonSmallButton("shell", "Shell", "Hollows a body")
check("its name, a colon and what it does",
      small.tip_text() == "Shell: Hollows a body", small.tip_text())
said = []
shown = QtWidgets.QToolTip.showText
QtWidgets.QToolTip.showText = staticmethod(lambda *a: said.append(a[1]))
app.sendEvent(small, QtGui.QHelpEvent(
    QtCore.QEvent.ToolTip, QtCore.QPoint(3, 3), QtCore.QPoint(3, 3)))
QtWidgets.QToolTip.showText = shown
check("  hovering shows it, the name in bold",
      len(said) == 1 and "<b>Shell</b>: Hollows a body" in said[0], said)
long = ribbon.named_tip("Check Profile", "Check Profile: Find open ends "
                        "and preview joins before adding constraints")
label = QtWidgets.QLabel(long)
label.setWordWrap(True)                 # as Qt's tips are with bold in them
check("  on one line, however long",
      label.heightForWidth(120) < 2 * label.fontMetrics().height(),
      label.heightForWidth(120))
check("  a sign in the words stays a sign", ribbon.named_tip(
    "GD&T", "GD&T: <1 mm").count("<b>GD&amp;T</b>: &lt;1 mm") == 1)
check("a name with nothing to add is not said twice",
      ribbon.RibbonSmallButton("box", "Box").tip_text() == "Box")
check("nor one its words begin with", ribbon.RibbonSmallButton(
    "box", "GD&T", "GD&T frames on a face").tip_text()
    == "GD&T frames on a face")
check("a list of variants says its own", button.tip_text() == "Ellipse",
      button.tip_text())

tab = win.ribbon.tab("Sketch")
panel = tab.panel("Constrain")
tab.resize(6000, tab.height())
tab.fit()
check("with all the room there is, the constraints are icons", panel.compact)
check("  and the other groups are in words",
      not tab.panel("Modify").compact)
check("  each says its name on hover", all(
    b.toolTip() for b in panel.small_buttons()))
pictures = [b.icon().pixmap(17, 17).toImage() for b in panel.small_buttons()]
check("  and no two look the same", all(
    a != b for i, a in enumerate(pictures) for b in pictures[:i]))
panel.leave_out(lambda name: levels.shows(
    levels.SIMPLE, "Sketch/Constrain/" + name))
tab.fit()
check("with only the Simple level's they are in words", not panel.compact)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
