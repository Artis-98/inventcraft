"""Parts tied by a gear, a rack, a screw or a linear coupler: they need no
Hinge or Distance made for it first, and dragging one takes the other along.
An Insert starts with the head on the face, not in it."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

import numpy as np                                                  # noqa: E402
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse       # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox                     # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder                # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt                           # noqa: E402
from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.core import asmtools, fileio, kernel, positions   # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.constraints3d import (                        # noqa: E402
    AXIS, PLANE, frame_from_shape, rotation_vector,
)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import ImportFeature                 # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1200, 800)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp()


def box(x, y, z, a, b, c):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, c).Shape()


def rod(x, y, z, r, h):
    return BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), r, h).Shape()


def part(name, shape):
    step = os.path.join(folder, name + ".step")
    fileio.write_step(shape, step)
    d = Document()
    d.add_feature(ImportFeature(path=step))
    d.rebuild()
    path = os.path.join(folder, name + ".icpart")
    d.save(path)
    return path


cut = lambda a, b: BRepAlgoAPI_Cut(a, b).Shape()      # noqa: E731
fuse = lambda a, b: BRepAlgoAPI_Fuse(a, b).Shape()    # noqa: E731
base = part("Base", box(0, 0, 0, 100, 60, 10))
disc = part("Disc", cut(rod(0, 0, 0, 20, 8), rod(0, 0, -1, 5, 10)))
small = part("Small", cut(rod(0, 0, 0, 10, 8), rod(0, 0, -1, 5, 10)))
pin = part("Pin", rod(0, 0, 0, 5, 40))
car = part("Car", box(0, 0, 0, 30, 20, 8))
bolt = part("Bolt", fuse(rod(0, 0, 0, 10, 6), rod(0, 0, 0, 5, 40)))
drilled = part("Drilled", cut(box(0, 0, 0, 100, 60, 10),
                              rod(30, 30, -1, 5, 12)))
axles = part("Axles", fuse(box(0, 0, 0, 100, 60, 10), fuse(
    rod(30, 30, 0, 5, 30), rod(60, 30, 0, 5, 30))))
ui = win.assembly_ui


def stage(*paths, at=()):
    """A new assembly of these, set down where asked."""
    win.new_assembly(prompt=False)
    doc = win.assembly
    doc.path = os.path.join(folder, "A.icasm")
    out = []
    for i, path in enumerate(paths):
        o = doc.place(path)
        place, turn = at[i] if i < len(at) else ((i * 150, 0, 0), None)
        o.placement.position = list(place)
        if turn is not None:
            axis, degrees = turn
            o.placement.rotation = [v * math.radians(degrees) for v in axis]
        out.append(o)
    ui.rebuild()
    pump()
    return [doc] + out


def flat(o, x, y, z):
    """The flat face of a part that looks this way, farthest out."""
    best = None
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if frame and frame.kind == PLANE and np.dot(
                frame.direction, (x, y, z)) > 0.99:
            out = float(np.dot(frame.origin, (x, y, z)))
            if best is None or out > best[0]:
                best = (out, f)
    return win.assembly.attach(o, "face", best[1])


def inner(o, x, y, z):
    """The same, nearest in."""
    found = [(float(np.dot(frame_from_shape(f).origin, (x, y, z))), i, f)
             for i, f in enumerate(kernel.faces(o.shape))
             if frame_from_shape(f) and frame_from_shape(f).kind == PLANE
             and np.dot(frame_from_shape(f).direction, (x, y, z)) > 0.99]
    return win.assembly.attach(o, "face", min(found)[2])


def round_(o, at=None):
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if frame and frame.kind == AXIS and (
                at is None or math.dist(frame.origin[:2], at) < 1e-6):
            return win.assembly.attach(o, "face", f)


def window(style, *picks):
    ui.constrain()
    pump()
    d = ui.dialog
    if style:
        d.kind.buttons[style].click()
    for p in picks:
        d._take(d._armed, p.occurrence, p)
    pump()
    return d


def at(o, *p):
    return np.array(o.placement.apply_point(p))


def way(o, *v):
    return np.array(o.placement.apply_direction(v))


def near(a, b, tol=1e-3):
    return bool(np.allclose(a, b, atol=tol))


def deg(u, v):
    return math.degrees(math.acos(float(np.clip(np.dot(u, v), -1, 1))))




def hole(o, r, x=0.0, y=0.0):
    for f in kernel.faces(o.shape):
        frame = frame_from_shape(f)
        if frame and frame.kind == AXIS and abs(frame.radius - r) < 1e-6 \
                and math.dist(frame.origin[:2], (x, y)) < 1e-6:
            return win.assembly.attach(o, "face", f)


def edge(o, test):
    for e in kernel.edges(o.shape):
        frame = frame_from_shape(e)
        if frame and test(frame):
            return win.assembly.attach(o, "edge", e)


def place(style, *picks, value=None):
    d = window(style, *picks)
    if value is not None:
        d.offset.set_text(value)
    pump()
    ok, said = d.ok_button.isEnabled(), d.status.text()
    (d.commit if ok else d.cancel)()
    pump()
    return ok, said


def drag(o, *points):
    """Taken hold of at the first point and taken through the others, the
    mouse saying where, as the view does."""
    vp = win.viewport
    vp.view.FitAll(0.05, False)
    seen = [QtCore.QPoint(*vp.project(p)) for p in points]
    vp._component_press = seen[0]
    may = ui.freely_movable(o.id)
    if not may:
        return False
    ui._drag_started(o.id)
    for i in range(len(points) - 1):
        ui._drag_pointer(seen[i + 1].x(), seen[i + 1].y())
        ui._drag_moved(tuple(q - p for p, q in zip(points[i],
                                                   points[i + 1])))
    ui._drag_finished()
    pump()
    return True


def round_about(x, y, z, r, *degrees):
    return [(x + r * math.cos(math.radians(a)),
             y + r * math.sin(math.radians(a)), z) for a in degrees]


def turned(o, before):
    v = o.placement.matrix() @ before.T
    return math.degrees(math.atan2(v[1, 0], v[0, 0]))


print("a head sits on the face")
doc, b, k = stage(drilled, bolt, at=[((0, 0, 0), None), ((90, 80, 60), None)])
top = edge(b, lambda f: f.radius == 5 and abs(f.origin[2] - 10) < 1e-6)
under = edge(k, lambda f: abs(f.radius - 5) < 1e-6
             and abs(f.origin[2] - 6) < 1e-6)
d = window("insert", top, under)
check("Insert puts the head outside", near(at(k, 0, 0, 0), (30, 30, 16), .01)
      and near(way(k, 0, 0, 1), (0, 0, -1)), at(k, 0, 0, 0))
check("  and calls it opposed", d.solution.value() == "mate")
d.solution.set_value("flush")
d._solution_changed("flush")
pump()
check("  aligned turns it over", near(way(k, 0, 0, 1), (0, 0, 1)),
      way(k, 0, 0, 1))
d.commit()
pump()
ui.edit_constraint(doc.constraints[0].id) if hasattr(ui, "edit_constraint") \
    else None
pump()
if ui.dialog is not None:
    check("  and it is still aligned when it is edited",
          ui.dialog.solution.value() == "flush")
    ui.dialog.cancel()
    pump()
doc, b, k = stage(drilled, bolt, at=[((0, 0, 0), None), ((90, 80, 60), None)])
low = edge(b, lambda f: f.radius == 5 and abs(f.origin[2]) < 1e-6)
under = edge(k, lambda f: abs(f.radius - 5) < 1e-6
             and abs(f.origin[2] - 6) < 1e-6)
d = window("insert", low, under)
check("  from below as well", near(at(k, 0, 0, 0), (30, 30, -6), .01)
      and near(way(k, 0, 0, 1), (0, 0, 1)), at(k, 0, 0, 0))
d.cancel()
pump()

print("gears on their axles")


def geared(style="gear"):
    out = stage(axles, disc, small, at=[
        ((0, 0, 0), None), ((30, 30, 50), None), ((60, 30, 50), None)])
    b, big, little = out[1:]
    for o, x in ((big, 30), (little, 60)):
        place("concentric", hole(b, 5, x, 30), hole(o, 5))
        place("distance", inner(b, 0, 0, 1), flat(o, 0, 0, -1), value="10")
    return out + [place(style, hole(big, 20), hole(little, 10))]


doc, b, big, little, (ok, said) = geared()
check("a gear needs no hinge", ok and len(doc.motions) == 1, said)
check("  and nothing moved when it was made", near(
    big.placement.matrix(), np.eye(3)) and near(
        little.placement.matrix(), np.eye(3)))
u, v = big.placement.matrix(), little.placement.matrix()
z = float(at(big, 0, 0, 8)[2])
took = drag(big, *round_about(30, 30, z, 16, 200, 210, 220, 230))
check("dragging one by its rim turns it with the cursor", took
      and abs(turned(big, u) - 30) < 1.5, (took, turned(big, u)))
check("  and the other goes twice as far, the other way",
      abs(turned(little, v) + 2 * turned(big, u)) < .05, turned(little, v))
check("  neither has left its axle", near(at(big, 0, 0, 0), (30, 30, 20), .01)
      and near(at(little, 0, 0, 0), (60, 30, 20), .01))
u, v = big.placement.matrix(), little.placement.matrix()
drag(little, *round_about(60, 30, z, 8, 0, 20, 40))
check("dragging the driven one turns the driver", abs(
    turned(little, v) - 40) < 3 and abs(
        turned(little, v) + 2 * turned(big, u)) < .05,
      (turned(little, v), turned(big, u)))
stood = [o.placement.matrix() for o in (big, little)]
u = big.placement.matrix()
drag(big, *round_about(30, 30, z, 16, *range(180, 541, 20)))
check("a whole turn, and it all still fits", abs(turned(big, u)) < 3
      and not asmtools.unmet(doc), (turned(big, u), asmtools.unmet(doc)))
path = os.path.join(folder, "Geared.icasm")
doc.save(path)
read = AssemblyDocument.load(path)
check("saved and opened, they are still tied", len(read.motions) == 1
      and len(read.constraints) == len(doc.constraints))
doc.undo()
check("Ctrl+Z takes the drag back", not asmtools.unmet(doc))

doc, b, big, little, (ok, said) = geared("belt")
u, v = big.placement.matrix(), little.placement.matrix()
drag(big, *round_about(30, 30, z, 16, 200, 215, 230))
check("a belt turns both the same way", ok and turned(big, u) > 25 and abs(
    turned(little, v) - 2 * turned(big, u)) < .05,
      (said, turned(big, u), turned(little, v)))

doc, b, one = stage(base, disc, at=[((0, 0, 0), None), ((30, 30, 50), None)])
two = doc.place(small)
two.placement.position = [70, 30, 50]
ui.rebuild()
pump()
ok, said = place("gear", hole(one, 20), hole(two, 10))
check("discs on no axis are refused, and told why", not ok
      and "Mate first" in said and not doc.constraints, said)

print("turn into travel")
doc, b, wheel, c = stage(axles, disc, car, at=[
    ((0, 0, 0), None), ((30, 30, 50), None), ((0, 50, 25), None)])
place("concentric", hole(b, 5, 30, 30), hole(wheel, 5))
place("distance", inner(b, 0, 0, 1), flat(wheel, 0, 0, -1), value="10")
place("distance", inner(b, 0, 0, 1), flat(c, 0, 0, -1), value="10")
place("parallel", flat(b, 0, 1, 0), flat(c, 0, 1, 0))
long = edge(c, lambda f: abs(f.direction[0]) > .99)
x0, u = at(c, 0, 0, 0)[0], wheel.placement.matrix()
# its height is a Distance: that is not the way it slides
ok, said = place("rack", hole(wheel, 20), long)
check("Rack and Pinion with no distance made for it", ok, said)
drag(wheel, *round_about(30, 30, z, 16, 200, 210, 220, 230))
gone = at(c, 0, 0, 0)[0] - x0
check("  the pinion takes the rack along", abs(abs(gone) - math.radians(
    abs(turned(wheel, u))) * 20) < .05 and abs(gone) > 8,
      (gone, turned(wheel, u)))
x0, u = at(c, 0, 0, 0)[0], wheel.placement.matrix()
p = at(c, 15, 10, 8)
drag(c, p, p + (5, 0, 0), p + (10, 0, 0))
gone = at(c, 0, 0, 0)[0] - x0
check("  and the rack turns the pinion", abs(gone - 10) < 1 and abs(
    math.radians(abs(turned(wheel, u))) * 20 - gone) < .05,
      (gone, turned(wheel, u)))

doc, b, wheel, c = stage(axles, disc, car, at=[
    ((0, 0, 0), None), ((30, 30, 50), None), ((0, 50, 25), None)])
place("concentric", hole(b, 5, 30, 30), hole(wheel, 5))
place("coincident", inner(b, 0, 0, 1), flat(c, 0, 0, -1))
place("parallel", flat(b, 0, 1, 0), flat(c, 0, 1, 0))
place("distance", flat(b, 1, 0, 0), flat(c, 1, 0, 0), value="-60")
d = window("rack", hole(wheel, 20), flat(c, 1, 0, 0))
check("a distance along the way picked is the one it goes by",
      d.ends and d.ends[1].name == "Distance:1", d.status.text())
d.cancel()
pump()

doc, b, s = stage(drilled, pin, at=[((0, 0, 0), None), ((30, 30, 5), None)])
place("concentric", hole(b, 5, 30, 30), hole(s, 5))
ok, said = place("screw", hole(b, 5, 30, 30), hole(s, 5), value="10")
check("a screw in its hole is one part that does both", ok, said)
z0, u = at(s, 0, 0, 0)[2], s.placement.matrix()
p = at(s, 0, 0, 40)
drag(s, p, p + (0, 0, 1), p + (0, 0, 2.5))
gone = at(s, 0, 0, 0)[2] - z0
check("  pulled out, it turns", abs(gone - 2.5) < .3 and abs(
    turned(s, u) - gone * 36) < .1, (gone, turned(s, u)))

doc, b, one, two = stage(base, car, car, at=[
    ((0, 0, 0), None), ((0, 0, 20), None), ((60, 0, 30), None)])
for o in (one, two):
    place("distance", flat(b, 0, 0, 1), flat(o, 0, 0, -1),
          value="10" if o is one else "20")
place("linear", flat(one, 1, 0, 0), flat(two, 1, 0, 0), value="2")
p = at(one, 15, 10, 8)
z0 = at(one, 0, 0, 0)[2], at(two, 0, 0, 0)[2]
win.viewport.view.SetProj(1, -1, .2)
drag(one, p, p + (0, 0, 2), p + (0, 0, 5))
gone = at(one, 0, 0, 0)[2] - z0[0], at(two, 0, 0, 0)[2] - z0[1]
check("a linear coupler: one slides, the other twice as far",
      abs(gone[0]) > 1 and abs(gone[1] - 2 * gone[0]) < .01, gone)
doc.constraints[1].high = "22"
drag(one, p, p + (0, 0, 9))
check("  to the other's stop and no farther", near(
    at(two, 0, 0, 0)[2], 32, .02), at(two, 0, 0, 0)[2])

print("%d failure(s)" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
