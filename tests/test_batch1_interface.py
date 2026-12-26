"""0.6.0 Batch 1, interface: the system colour scheme, Repeat, number
fields without trailing zeros, search in Application Options, plain kernel
errors, and the sketcher's own switches, Select Other and constraint menu.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core import prefs as core_prefs                         # noqa: E402
from inventcraft.ui import ribbon, theme                                 # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=3):
    for _ in range(n):
        app.processEvents()


# ==========================================================================
print("164 a colour scheme that follows the system")
dark = theme.system_is_dark()
check("a following scheme is offered for each colour",
      all(c + "_system" in core_prefs.THEMES
          for c in ("midnight", "copper", "charcoal", "olive")))
check("it resolves to the light or dark one as the system is",
      theme.resolve("copper_system") == ("copper" if dark
                                          else "copper_light"))
check("a plain scheme is left alone", theme.resolve("olive") == "olive")
check("it has a name in the list",
      "following the system" in theme.THEME_NAMES["midnight_system"])

# ==========================================================================
print("166 number fields without trailing zeros")
box = QtWidgets.QDoubleSpinBox()
box.setLocale(QtCore.QLocale(QtCore.QLocale.English))   # wherever it runs
box.setDecimals(3)
box.setRange(-1e6, 1e6)
shown = []
for value in (10.0, 2.5, 0.125, 0.0):
    box.setValue(value)
    shown.append(box.text())
check("10, 2.5, 0.125 and 0", shown == ["10", "2.5", "0.125", "0"], shown)

# ==========================================================================
print("171 kernel failures in plain words")


class StdFail_NotDone(Exception):
    pass


text = kernel.explain(StdFail_NotDone("BRep_API: command not done"),
                      "fillet")
check("says what went wrong", text.startswith("the shape could not be made"),
      text)
check("says what to try for a fillet", "smaller radius" in text, text)
check("keeps the kernel's words for a report",
      "(kernel: BRep_API: command not done)" in text, text)

# ==========================================================================
print("167 search in Application Options")
from inventcraft.ui.prefs_ui import PreferencesDialog                    # noqa: E402

dialog = PreferencesDialog()
dialog.show()
pump()
dialog.search.setText("orbit")
titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
check("the page with orbit is counted", any(t.startswith("Display (")
                                           for t in titles), titles)
check("and shown", dialog.tabs.tabText(dialog.tabs.currentIndex())
      .startswith("Display"), titles)
dialog.search.setText("coincident")
check("the Sketch page has its switches",
      dialog.tabs.tabText(dialog.tabs.currentIndex()).startswith("Sketch"))
dialog.search.setText("theme")
titles = [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]
check("theme finds the colour scheme", any(t.startswith("Colours (")
                                           for t in titles), titles)
dialog.search.setText("hotkey")
check("hotkey finds the shortcuts", dialog.tabs.tabText(
    dialog.tabs.currentIndex()).startswith("Shortcuts"),
    dialog.tabs.tabText(dialog.tabs.currentIndex()))
dialog.search.setText("")
check("cleared, the tabs read as before",
      all("(" not in dialog.tabs.tabText(i)
          for i in range(dialog.tabs.count())))
dialog.close()

# ==========================================================================
win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
ed = win.editor

print("165 Repeat the last command")
calls = []
button = ribbon.RibbonButton("extrude", "Thing")
button.clicked.connect(lambda: calls.append(1))
button.click()
check("a command clicked is remembered", ribbon.last_command() == "Thing",
      ribbon.last_command())
check("Repeat runs it again", ribbon.repeat_last() and len(calls) == 2,
      calls)
menu = QtWidgets.QMenu(win)
win._add_repeat(menu)
labels = [a.text() for a in menu.actions() if not a.isSeparator()]
check("the 3D view's menu offers it first", labels[:1] == ["Repeat Thing"],
      labels)
toggle = ribbon.RibbonButton("extrude", "Mode", checkable=True)
toggle.click()
check("a toggle is not remembered as a command",
      ribbon.last_command() == "Thing", ribbon.last_command())

# ==========================================================================
print("17 and 19 the Sketch switches")
p = core_prefs.prefs()
saved = (dict(p.sketch_auto), p.sketch_look_at)


def fresh():
    win.new_document(prompt=False)
    win.start_sketch_on_plane("XY")
    pump()
    ed.snap_grid = False
    return ed.sketch


def click(u, v):
    ed._on_move(u, v, QtCore.Qt.NoModifier)
    ed._on_click(u, v, QtCore.Qt.NoModifier)
    pump(1)


def kinds(sketch):
    return sorted(c.kind for c in sketch.constraints.values())


s = fresh()
ed.set_tool("line")
click(0.0, 0.0)
click(40.0, 0.2)
ed.ok()
check("with them on, a near level line is made horizontal",
      "horizontal" in kinds(s), kinds(s))
win.finish_sketch()
pump()

p.sketch_auto = {"hv": False}
s = fresh()
ed.set_tool("line")
click(0.0, 0.0)
click(40.0, 0.2)
ed.ok()
check("with horizontal and vertical off, it is left free",
      "horizontal" not in kinds(s), kinds(s))
win.finish_sketch()
pump()
p.sketch_auto, p.sketch_look_at = saved

# ==========================================================================
print("18 Select Other: a second click takes the next one under the cursor")
s = fresh()
ed.set_tool("line")
click(0.0, 0.0)
click(40.0, 0.0)
ed.ok()
ed.set_tool("line")
click(0.0, 0.0)
click(40.0, 0.0)
ed.ok()
ed.set_tool("select")
lines = [e for e, ent in s.entities.items() if ent.kind == "line"]
picked = []
for _ in range(4):
    ed._on_click(20.0, 0.0, QtCore.Qt.NoModifier)
    picked.append(tuple(ed.selected_entities))
check("two lines on top of each other", len(lines) == 2, lines)
check("clicks step through them and come round",
      picked[0] != picked[1] and picked[0] == picked[2], picked)

# ==========================================================================
print("26 a constraint symbol's own menu")
cid = next((c for c, con in s.constraints.items()
            if con.kind in ("horizontal", "coincident")), None)
check("there is a constraint to try", cid is not None)
win._badge_under_menu = lambda: cid
menu = QtWidgets.QMenu(win)
win.build_sketch_menu(menu)
labels = [a.text() for a in menu.actions() if not a.isSeparator()]
check("Delete ... Constraint is offered",
      any(t.startswith("Delete") and t.endswith("Constraint")
          for t in labels), labels)
check("and Select Its Geometry", "Select Its Geometry" in labels, labels)
before = len(s.constraints)
next(a for a in menu.actions()
     if a.text().endswith("Constraint")).trigger()
check("Delete takes it away", len(s.constraints) == before - 1)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
