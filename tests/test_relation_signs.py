"""The signs of an assembly's constraints, shown in the view and taken
away again."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import constraints3d as c3, kernel            # noqa: E402
from inventcraft.core.assembly import AssemblyConstraint            # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow, TAB_ASSEMBLE     # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 900)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp()
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
d.rebuild()
path = os.path.join(folder, "Block.icpart")
d.save(path)

win.new_assembly(prompt=False)
doc, ui = win.assembly, win.assembly_ui
doc.path = os.path.join(folder, "A.icasm")
one, two, three = (doc.place(path) for _ in range(3))
two.placement.position = [0, 0, 30]
three.placement.position = [80, 0, 0]
ui.rebuild()
pump()


def face(o, z):
    return next(doc.attach(o, "face", f) for f in kernel.faces(o.shape)
                if c3.frame_from_shape(f).direction[2] * z > 0.99)


def hold(a, b, offset):
    c = AssemblyConstraint(kind=c3.MATE, a=a, b=b, offset=offset)
    doc.add_constraint(c)
    return c


print("the panel")
panel = win.ribbon.tab(TAB_ASSEMBLE).panel("Relationships")
small = [b.english() for b in panel.small_buttons()]
check("Show, Show Sick and Hide All are in it",
      {"Show", "Show Sick", "Hide All"} <= set(small), small)

print("the signs")
signs = ui.relations
apart = hold(face(one, 1), face(two, -1), "20")
ui.rebuild()
pump()
check("nothing is shown until asked for", not signs._drawn)
check("Show Sick has nothing to show", not win.show_sick_button.isEnabled())
ui.viewport.select_components([])
ui.browser.select_occurrences([])
win.show_relations_button.click()
pump()
check("Show with nothing picked waits for a click", signs.asking
      and win.show_relations_button.isChecked())
signs.picked([three.id])
check("  a part with none shows none", not signs._drawn and signs.asking)
signs.picked([two.id])
check("  one with a constraint shows both ends and the line",
      len(signs._drawn) == 3, len(signs._drawn))
ui.on_escape()
check("Esc ends the asking, not the signs", not signs.asking
      and not win.show_relations_button.isChecked() and signs._drawn)
apart.offset = "0"
ui.resolve()
pump()
check("together they are one sign", len(signs._drawn) == 1,
      len(signs._drawn))
ui.rebuild()
pump()
check("a rebuild keeps them", len(signs._drawn) == 1)
win.show_relations_button.isEnabled()
clash = hold(face(one, 1), face(two, -1), "12")
ui.resolve()
pump()
bad = signs.sick()
check("two that cannot both hold are sick", bad and
      win.show_sick_button.isEnabled(), (bad, clash.error))
signs.hide()
check("Hide All takes them away", not signs._drawn and not signs.shown())
win.show_sick_button.click()
pump()
check("Show Sick shows those alone", signs.shown() == bad and signs._drawn)
doc.remove_constraint(clash.id) if hasattr(doc, "remove_constraint") \
    else ui.delete_constraint(clash.id)
apart.error = ""
ui.resolve()
pump()
check("put right, the button has nothing to show",
      not win.show_sick_button.isEnabled())
win.new_assembly(prompt=False)
pump()
check("another assembly starts with none", not signs.shown()
      and not signs._drawn)

print("%d failure(s)" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
