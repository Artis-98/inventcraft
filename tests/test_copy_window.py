"""Copy Components, Mirror and the clipboard as a person uses them: what
holds the parts together comes along."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import asmtools, constraints3d as c3  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOT")
WORK = tempfile.mkdtemp(prefix="ic_copy_ui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=150):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def part(name, *some):
    d = Document()
    for kind, a, b, c, at, op in some:
        f = PrimitiveFeature(kind=kind, a=str(a), b=str(b), c=str(c))
        f.origin = tuple(str(v) for v in at)
        if op:
            f.operation = op
        d.add_feature(f)
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


def bore(doc, occ, x):
    best = min((f for f in kernel.faces(occ.shape)
                if (c3.frame_from_shape(f) or c3.Frame()).kind in c3.AXIAL),
               key=lambda f: abs(c3.frame_from_shape(f).origin[0] - x))
    return doc.attach(occ, "face", best)


base = part("Base", ("box", 200, 40, 10, (-100, -20, 0), None),
            ("cylinder", 5, 30, 0, (-80, 0, -5), CUT),
            ("cylinder", 5, 30, 0, (80, 0, -5), CUT))
arm = part("Arm", ("box", 60, 20, 6, (0, -10, 0), None),
           ("box", 10, 8, 20, (45, -9, 6), None),
           ("cylinder", 5, 30, 0, (12, 0, -5), CUT))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
one, two = asm.place(base), asm.place(arm)
one.grounded, two.grounded = True, False
two.placement.position = [68.0, 0.0, 14.0]
asm.rebuild()
hinge = AssemblyConstraint(kind=c3.HINGE, a=bore(asm, one, 80),
                           b=bore(asm, two, 12), loose=True)
hinge.flip = asmtools.nearer_flip(asm, hinge)
asm.add_constraint(hinge)
asm.rebuild()
asm.save(asm.path)

win = MainWindow()
win.resize(1400, 900)
win.show()
win.open_path(asm.path)
settle(700)
ui, doc = win.assembly_ui, win.assembly
tools = ui.tools
one, two = doc.occurrences
win.viewport.set_view("iso")
win.viewport.fit_all()
settle()

print("mirror")
form = tools.mirror()
settle()
form.picked("components", two.id, None)
form.changed()
check("constraints are kept unless said otherwise", form.keep.isChecked()
      and not form.ground.isChecked())
form.keep.setChecked(False)
check("without them the new ones are grounded", form.ground.isChecked())
form.keep.setChecked(True)
form.take_origin(0, "YZ")
settle()
if SHOTS:
    form.grab().save(os.path.join(SHOTS, "mirror_window.png"))
made = form.apply()
form.close()
settle(300)
check("one new arm on a hinge of its own", len(made) == 1
      and len(doc.constraints) == 2 and doc.last_report.ok,
      (made, len(doc.constraints)))
box = kernel.bounding_box(doc.occurrence(made[0]).placed())
check("on the other side", box[3] < 0, box)

print("copy")
both = [one.id, two.id]
form = tools.copies()
settle()
check("nothing picked, nothing to do", not form.ready())
for oid in both:
    form.picked("components", oid, None)
form.changed()
check("the step clears the originals by itself", form.steps()[0] > 200,
      form.steps())
form.count.setValue(2)
check("each copy is shown first", len(form.ghosts()) == 4)
if SHOTS:
    form.grab().save(os.path.join(SHOTS, "copy_window.png"))
    win.viewport.fit_all()
    settle(200)
    win.viewport.grab_image(os.path.join(SHOTS, "copy_view.png"))
form.step[0].setText("0")
try:
    form.apply()
    check("on top of itself is refused", False)
except ValueError:
    check("on top of itself is refused", True)
form.step[1].setText("90")
made = form.apply()
form.close()
settle(300)
check("two more of each, on hinges of their own", len(made) == 4
      and len(doc.constraints) == 4 and doc.last_report.ok,
      (made, len(doc.constraints)))
check("where they were put", abs(doc.occurrence(made[2]).placement.position[1]
                                 - 180) < 1e-3)
ui.undo() if hasattr(ui, "undo") else win.undo()
settle(300)
check("one undo takes them away", len(win.assembly.occurrences) == 3
      and len(win.assembly.constraints) == 2,
      len(win.assembly.occurrences))
doc = win.assembly

print("the clipboard")
ui.selected_occurrences = lambda: both
ui.copy_selected()
ui.paste()
settle(400)
check("pasted with the hinge between them", len(doc.occurrences) == 5
      and len(doc.constraints) == 3 and doc.last_report.ok,
      (len(doc.occurrences), len(doc.constraints)))
new = {o.id for o in doc.occurrences[-2:]}
check("which holds the pasted ones", {
    doc.constraints[-1].a.occurrence, doc.constraints[-1].b.occurrence}
    == new)
pose = np.array(doc.occurrences[-1].placement.position) - np.array(
    doc.occurrences[-2].placement.position)
check("as the first two stand", np.allclose(pose, np.array(
    two.placement.position) - np.array(one.placement.position), atol=1e-3),
    pose)

win.close()
print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
