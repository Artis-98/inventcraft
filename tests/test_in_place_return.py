"""A part edited in place: Return is on every tab of it, the Sheet Metal
tab with the others, and what the tree lit up in the view as the pointer
was on its row does not stay behind, in the assembly's place, once the
part is what is seen; nor the other way about.
"""
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import levels, workspaces  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.core.sheetmetal import SheetMetalDefaults  # noqa: E402
from inventcraft.ui import main_window as mw  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_return_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = mw.MainWindow()
win.resize(1400, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def part(name, sheet=False):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="2"))
    if sheet:
        doc.sheet_metal = SheetMetalDefaults()
    return doc.save(os.path.join(WORK, name + ".icpart"))


asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Rig.icasm")
asm.place(part("Plain"))
asm.place(part("Bent", True))
asm.occurrences[1].placement.position = [0.0, 0.0, 80.0]
inner = asm.save(asm.path)
top = AssemblyDocument()
top.path = os.path.join(WORK, "Top.icasm")
top.place(inner)
win.open_path(inner)
pump()
buttons = win.ribbon._buttons


def returns():
    """The Return button on the tab in front, if it can be seen."""
    pump(4)
    tab = win.ribbon.stack.currentWidget()
    return [b for b in tab.findChildren(QtWidgets.QToolButton)
            if b.text() == "Return" and b.isVisible()]


def tabs():
    return [t for t, b in buttons.items() if b.isVisible()]


found = [c for c in win._commands() if c.name == "Return"]
check("Search commands knows it once for a part, once for an assembly",
      len(found) == 2, [c.where for c in found])
check("in the assembly no tab has a Return", not any(
    win.ribbon.show_tab(t) or returns() for t in tabs()))
ui = win.assembly_ui
for n, kind in ((0, "a plain part"), (1, "a sheet metal part")):
    o = win.assembly.occurrences[n]
    ui.show_hover("occurrence", o.id)
    check(kind + ": its row under the pointer lights it", ui._hover_drawn)
    win.edit_in_place(o.id)
    pump()
    check("in it, the light is out", win.in_place and not ui._hover_drawn)
    without = [t for t in tabs() if win.ribbon.show_tab(t) or not returns()]
    check("Return is on every tab", tabs() and not without, without)
    if n:
        check("the Sheet Metal tab one of them", mw.TAB_SHEET in tabs())
    win._tree_hovered("plane", "XY")
    check("a plane under the pointer is drawn", win._tree_pick_drawn)
    win.ribbon.show_tab(tabs()[0])
    with patch.object(win.assembly_ui, "rebuild",
                      wraps=win.assembly_ui.rebuild) as rebuild:
        returns()[0].click()
        pump()
    check("Return rebuilds the parent once", rebuild.call_count == 1,
          rebuild.call_count)
    check("pressed, back in the assembly", not win.in_place
          and win.in_assembly)
    check("and the plane is out", not win._tree_pick_drawn)
    check("with no Return left", not any(
        win.ribbon.show_tab(t) or returns() for t in tabs()))

win.close_all()                         # with a tab of its own it is edited there
win.open_path(top.save(top.path))
pump()
win.edit_in_place(win.assembly.occurrences[0].id)
pump()
without = [t for t in tabs() if win.ribbon.show_tab(t) or not returns()]
check("an assembly in an assembly: on every tab too", tabs()
      and not without, without)
win.edit_in_place(win.assembly.occurrences[1].id)
pump()
check("two levels down", len(win.in_place) == 2)
win.ribbon.show_tab(mw.TAB_SHEET)
returns()[0].click()
check("Return comes up one", len(win.in_place) == 1)

print("another tab taken with the pointer still on a row, by the keys")
win.finish_in_place()
rig = win.session.active
loose = part("Loose")
win.open_path(loose)
pump()
bent = win.session.active


def lit():
    return bool(ui._hover_drawn or win._tree_pick_drawn)


win.activate(rig)
for name, go in (("another tab", lambda: win.activate(bent)),
                 ("a new part", lambda: win.new_document(prompt=False)),
                 ("Home", lambda: win.activate(None))):
    win.activate(rig)
    pump()
    ui.show_hover("occurrence", win.assembly.occurrences[0].id)
    was = lit()
    go()
    pump()
    check("%s: what the assembly's row lit is out" % name, was and not lit())
    win.activate(bent)
    pump()
    win._tree_hovered("plane", "XY")
    was = lit()
    if name == "another tab":
        win.activate(rig)
    else:
        go()
    pump()
    check("%s: and what a part's row lit" % name, was and not lit())
win.activate(rig)
pump()

print("whatever the workspace and the level show")
win.finish_in_place()
sheet = next(o for o in win.assembly.occurrences)
win.edit_in_place(sheet.id)
win.edit_in_place(win.assembly.occurrences[1].id)
pump()
for trade in workspaces.names({}):
    for level in (levels.SIMPLE, levels.ADVANCED, levels.EXPERT):
        win.set_trade(trade)
        win.set_level(level)
        without = [t for t in tabs() if win.ribbon.show_tab(t)
                   or not returns()]
        if without:
            check("%s, %s: Return is on every tab" % (trade, level), False,
                  without)
check("Return is on every tab in all of them", not without)

print("%d failures" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
