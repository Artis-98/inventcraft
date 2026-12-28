"""Copy Components with what holds them to the rest.

SolidWorks' Copy with Mates, measured there (2020 SP5) with this same plate
of 100 x 40 x 10, holes at 20 and 80, and a pin: into the other hole with
the face repeated the pin stands in it; everything repeated, it is where the
first one is; a constraint given no place is left out.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

import numpy as np  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import asmcopy, constraints3d as c3  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,  # noqa: E402
                                       AssemblyDocument)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_held_")
UP, DOWN = (0, 0, 1), (0, 0, -1)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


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


PLATE = part("Plate", ("box", 100, 40, 10, (0, 0, 0), None),
             ("cylinder", 4, 30, 0, (20, 20, -5), CUT),
             ("cylinder", 4, 30, 0, (80, 20, -5), CUT))
PIN = part("Pin", ("cylinder", 4, 30, 0, (0, 0, 0), None),
           ("cylinder", 7, 5, 0, (0, 0, 30), None))
CAP = part("Cap", ("box", 14, 14, 4, (-7, -7, 0), None))


def bore(doc, occ, x):
    return doc.attach(occ, "face", min(
        (f for f in kernel.faces(occ.shape)
         if c3.frame_from_shape(f).kind == c3.AXIS),
        key=lambda f: (abs(c3.frame_from_shape(f).origin[0] - x),
                       c3.frame_from_shape(f).radius)))


def flat(doc, occ, way):
    held = [(f, c3.frame_from_shape(f)) for f in kernel.faces(occ.shape)]
    return doc.attach(occ, "face", max(
        ((f, fr) for f, fr in held if fr.kind == c3.PLANE
         and np.dot(fr.direction, way) > 0.99),
        key=lambda it: np.dot(it[1].origin, way))[0])


def bench():
    """A pin in the first hole, its foot level with the plate's top, and a
    cap on its head."""
    doc = AssemblyDocument()
    doc.path = os.path.join(WORK, "Bench.icasm")
    plate, pin, cap = doc.place(PLATE), doc.place(PIN), doc.place(CAP)
    plate.grounded, pin.grounded, cap.grounded = True, False, False
    doc.rebuild()
    for kind, a, b in (
            (c3.MATE, bore(doc, pin, 0), bore(doc, plate, 20)),
            (c3.MATE, flat(doc, pin, DOWN), flat(doc, plate, UP)),
            (c3.MATE, flat(doc, cap, DOWN), flat(doc, pin, UP))):
        doc.add_constraint(AssemblyConstraint(kind=kind, a=a, b=b))
    assert doc.rebuild().ok, doc.last_report.message
    return doc, plate, pin, cap


def at(occ):
    return [round(float(v), 3) + 0.0 for v in occ.placement.position]


doc, plate, pin, cap = bench()
hole, face, over = doc.constraints
assert at(pin) == [20, 20, 10], at(pin)

print("as SolidWorks puts it")
check("two hold the pin to the plate, the cap's is one more",
      [c.id for c in asmcopy.outside(doc, [pin.id])]
      == [hole.id, face.id, over.id]
      and [c.id for c in asmcopy.outside(doc, [pin.id, cap.id])]
      == [hole.id, face.id])
other = bore(doc, plate, 80)
count = len(doc.constraints)
trial, made = asmcopy.tried(doc, [pin.id], {hole.id: other, face.id: None})
check("tried first, with nothing touched", at(trial.occurrence(made[0]))
      == [80, 20, 10] and len(doc.occurrences) == 3
      and len(doc.constraints) == count, at(trial.occurrence(made[0])))
one = doc.occurrence(asmcopy.copy_held(
    doc, [pin.id], {hole.id: other, face.id: None})[0])
doc.rebuild()
check("in the other hole, on the same face", at(one) == [80, 20, 10]
      and doc.last_report.ok, at(one))
check("the original has not moved", at(pin) == [20, 20, 10], at(pin))
check("on two constraints of its own, named as such",
      len(doc.constraints) == count + 2
      and len({c.name for c in doc.constraints}) == count + 2,
      [c.name for c in doc.constraints])
same = doc.occurrence(asmcopy.copy_held(
    doc, [pin.id], {hole.id: None, face.id: None})[0])
doc.rebuild()
check("all repeated, it is where the first is", at(same) == [20, 20, 10]
      and doc.last_report.ok, at(same))
free = doc.occurrence(asmcopy.copy_held(doc, [pin.id], {hole.id: other})[0])
doc.rebuild()
check("one with no place is left out", at(free)[:2] == [80, 20]
      and sum(c.uses(free.id) for c in doc.constraints) == 1)

print("more than SolidWorks' example")
doc, plate, pin, cap = bench()
hole, face, over = doc.constraints
new = asmcopy.copy_held(doc, [pin.id, cap.id], {
    hole.id: bore(doc, plate, 80), face.id: flat(doc, plate, DOWN)})
doc.rebuild()
two, lid = map(doc.occurrence, new)
way = two.placement.apply_direction(UP)
check("from below, turned over", doc.last_report.ok
      and at(two) == [80, 20, 0] and way[2] < -0.999, (at(two), way))
check("what is on it goes with it", at(lid)[2] == -35
      and any(c.uses(lid.id) and c.uses(two.id) for c in doc.constraints),
      at(lid))
turned = asmcopy.copy_held(doc, [pin.id], {
    hole.id: bore(doc, plate, 80), face.id: None}, flips=[face.id])
doc.rebuild()
turned = doc.occurrence(turned[0])
check("the other way round, it hangs in the hole", doc.last_report.ok
      and turned.placement.apply_direction(UP)[2] < -0.999,
      (at(turned), doc.last_report.message))
check("a face does not take a hole's place", not asmcopy.fits(
    doc, hole, [pin.id], flat(doc, plate, UP)))
check("nor a part that is copied itself", not asmcopy.fits(
    doc, face, [pin.id, cap.id], flat(doc, cap, UP)))
slanted = AssemblyDocument()
slanted.path = os.path.join(WORK, "Two.icasm")
a, b, p = slanted.place(PLATE), slanted.place(PLATE), slanted.place(PIN)
a.grounded = b.grounded = True
p.grounded = False
b.placement.position, b.placement.rotation = [0, 200, 30], [0.4, 0.7, -0.3]
slanted.rebuild()
for x, y in ((bore(slanted, p, 0), bore(slanted, a, 20)),
             (flat(slanted, p, DOWN), flat(slanted, a, UP))):
    slanted.add_constraint(AssemblyConstraint(kind=c3.MATE, a=x, b=y))
slanted.rebuild()
new = slanted.occurrence(asmcopy.copy_held(slanted, [p.id], {
    slanted.constraints[0].id: bore(slanted, b, 80),
    slanted.constraints[1].id: flat(slanted, b, UP)})[0])
aim = b.placement.apply_point((80, 20, 10))
check("on another part at a slant, there before it is solved",
      np.allclose(new.placement.position, aim, atol=1e-6)
      and np.allclose(new.placement.apply_direction(UP),
                      b.placement.apply_direction(UP), atol=1e-6),
      (new.placement.position, aim))
slanted.rebuild()
check("and after", slanted.last_report.ok
      and np.allclose(new.placement.position, aim, atol=1e-3))

print("the window")
from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
doc, plate, pin, cap = bench()
path = doc.save(doc.path)
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


win.open_path(path)
pump()
ui, doc = win.assembly_ui, win.assembly
plate, pin, cap = doc.occurrences
hole, face, over = doc.constraints


def click(oid, attachment):
    """A click on that face, where the component stands."""
    occ = doc.occurrence(oid)
    shape = attachment.ref.resolve(occ.shape).Moved(occ.placement.location())
    view = win.viewport
    was = view.selected_component_shapes
    view.selected_component_shapes = lambda: [(oid, shape)]
    try:
        form.took()
    finally:
        view.selected_component_shapes = was
    pump()


form = ui.tools.copies()
pump()
check("nothing held is listed with nothing picked", not form.lines)
form.picked("components", pin.id, None)
form.picked("components", cap.id, None)
form.changed()
check("what holds the two to the plate is", list(form.lines)
      == [hole.id, face.id] and form.rest.isVisible(), form.lines)
check("left out unless said otherwise", not form.places
      and form.step[0].isEnabled())
form.lines[face.id]["same"].setChecked(True)
form.take("to:%d" % hole.id)
click(plate.id, flat(doc, plate, UP))
check("a face is refused for a hole", hole.id not in form.places)
click(plate.id, bore(doc, plate, 80))
check("the hole is taken, no step is asked", form.places.get(hole.id)
      is not None and not form.step[0].isEnabled() and form.role == "")
shown = [kernel.bounding_box(s) for s in form.ghosts()]
check("shown where it will stand", len(shown) == 2
      and abs(shown[0][0] - 73) < 0.1 and not form.found.text(),
      (shown, form.found.text()))
form.again()
pump()
check("made, and ready for the next hole", len(doc.occurrences) == 5
      and doc.last_report.ok and at(doc.occurrences[3]) == [80, 20, 10]
      and form.places == {face.id: None}
      and form.role == "to:%d" % hole.id,
      (len(doc.occurrences), form.places, form.role))
form.close()
pump()
ui.undo() if hasattr(ui, "undo") else win.undo()
pump()
check("one undo takes them away", len(win.assembly.occurrences) == 3
      and len(win.assembly.constraints) == 3)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
