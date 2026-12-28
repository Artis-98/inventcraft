"""Insert Part: another part's body in this one, held by constraints.

The numbers are SolidWorks' own (2020 SP5), measured with the same block of
100 x 60 x 40 and the same part of 20 x 10 x 10 with a hole of 4 in it: the
tops level, the ends 30 and 25 in.  The part grows, the block grows, and the
body keeps to both.  Two that cannot be met together are refused there too.
"""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import constraints3d as c3  # noqa: E402
from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, modelparams, placing, sketch  # noqa: E402
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_insert_")
X, Y, Z = (1, 0, 0), (0, 1, 0), (0, 0, 1)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pushed(doc, draw, **fields):
    made = F.SketchFeature()
    made.sketch = sketch.Sketch(sketch.SketchPlane((0, 0, 0), Z, X))
    draw(made.sketch)
    doc.add_feature(made)
    out = F.ExtrudeFeature()
    out.sketch_id = made.id
    for key, value in fields.items():
        setattr(out, key, value)
    doc.add_feature(out)
    doc.rebuild()
    return out


def block(a, b, c, hole=None):
    doc = Document()
    pushed(doc, lambda s: s.add_rectangle((0, 0), (a, b)), distance=str(c))
    if hole:
        x, y, r = hole
        pushed(doc, lambda s: s.add_circle((x, y), r), distance=str(2 * c),
               operation="cut")
        assert abs(kernel.volume(doc.shape)
                   - (a * b - math.pi * r * r) * c) < 1e-3
    return doc


def saved(doc, name):
    time.sleep(0.02)
    return doc.save(os.path.join(WORK, name + ".icpart"))


def flat(shape, way):
    """The flat face that looks ``way``, the furthest that way."""
    held = [(f, c3.frame_from_shape(f)) for f in kernel.faces(shape)]
    held = [(f, fr) for f, fr in held if fr.kind == c3.PLANE and sum(
        p * q for p, q in zip(fr.direction, way)) > 0.99]
    return max(held, key=lambda it: sum(
        p * q for p, q in zip(it[1].origin, way)))[0]


def bore(shape):
    return next(f for f in kernel.faces(shape)
                if c3.frame_from_shape(f).kind == c3.AXIS)


def rim(shape):
    """The round edge at the top."""
    held = [(e, c3.frame_from_shape(e)) for e in kernel.edges(shape)]
    return max((it for it in held if it[1] and it[1].kind == c3.CIRCLE),
               key=lambda it: it[1].origin[2])[0]


def inserted(doc, **fields):
    made = DeriveFeature(name="cup", source=PART, source_name="cup",
                         placed=True)
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def hold(doc, made, kind, own, here, offset="0", flip=False):
    """One more constraint: ``own`` of the part, ``here`` of the block, a
    face or edge or one of the origin's by name."""
    c = placing.new_constraint(made, kind)
    body = made._body[1]
    base = doc._state_before(made.id)
    base = [s for _n, s in base.bodies][0]
    c.a = placing.named_end(1, own) if isinstance(own, str) \
        else placing.picked_end(1, body, own(body))
    c.b = placing.named_end(0, here) if isinstance(here, str) \
        else placing.picked_end(0, base, here(base))
    c.offset, c.flip = offset, flip
    placing.seat(c, body, base)
    doc.rebuild()
    return c


def at(made):
    return [round(v, 3) for v in kernel.bounding_box(made._made[1])]


top, end, side = (lambda s: flat(s, Z)), (lambda s: flat(s, X)), \
    (lambda s: flat(s, Y))
cup = block(20, 10, 10, (5, 5, 2))
PART = saved(cup, "cup")
CUP = kernel.volume(cup.shape)

print("as SolidWorks puts it")
doc = block(100, 60, 40)
made = inserted(doc)
check("in by its origin, a solid of its own", not made.error
      and at(made) == [0, 0, 0, 20, 10, 10] and len(doc.bodies) == 2,
      (made.error, at(made)))
hold(doc, made, c3.FLUSH, top, top)
check("the tops level, three ways left, not moved across",
      at(made) == [0, 0, 30, 20, 10, 40]
      and made._stand.free == 3, (at(made), made._stand.free))
one = hold(doc, made, c3.FLUSH, end, end, "30")
two = hold(doc, made, c3.FLUSH, side, side, "25")
check("the ends 30 and 25 in, nothing left free",
      at(made) == [50, 25, 30, 70, 35, 40] and made._stand.free == 0,
      (at(made), made._stand.free, made.error))
check("and it says so", "fully constrained" in made.summary(),
      made.summary())

print("it follows its file and the block")
file = Document.load(PART)
grown = next(f for f in file.features if f.type_name == "extrude")
grown.distance = "16"
file.rebuild()
saved(file, "cup")
doc.rebuild()
check("deeper in its file, deeper here, its top still level",
      at(made) == [50, 25, 24, 70, 35, 40], (at(made), made.error))
grown.distance = "35"
file.rebuild()
saved(file, "cup")
doc.rebuild()
check("much deeper, its top is still its top",
      at(made) == [50, 25, 5, 70, 35, 40], (at(made), made.error))
grown.distance = "16"
file.rebuild()
saved(file, "cup")
doc.features[1].distance = "50"
doc.rebuild()
check("the block higher, it goes up with it",
      at(made) == [50, 25, 34, 70, 35, 50], (at(made), made.error))
made.operation = "cut"
doc.rebuild()
check("cut out of the block", not made.error and len(doc.bodies) == 1
      and abs(kernel.volume(doc.shape) - (300000 - 1.6 * CUP)) < 0.01,
      (made.error, kernel.volume(doc.shape)))
made.scale = "1.02"
doc.rebuild()
check("bigger for the shrinkage, its top still level", not made.error
      and abs(kernel.volume(doc.shape) - (300000 - 1.6 * CUP * 1.02 ** 3))
      < 0.01 and at(made)[5] == 50 and abs(at(made)[3] - 70) < 1e-3,
      (made.error, at(made)))
for op, want in (("join", 300000), ("intersect", 1.6 * CUP * 1.02 ** 3)):
    made.operation = op
    doc.rebuild()
    check(op, not made.error
          and abs(kernel.volume(doc.shape) - want) < 0.01,
          (made.error, kernel.volume(doc.shape)))

print("kept, and changed after")
made.operation = "cut"
doc.params.add("in_by", "30")
one.offset = "in_by"
doc.rebuild()
path = saved(doc, "mould")
again = Document.load(path)
again.rebuild()
back = again.features[-1]
check("a parameter only a constraint uses is said to be used",
      modelparams.consumers(again, "in_by") == [back.name],
      modelparams.consumers(again, "in_by"))
check("opened again as it was", back.placed and len(back.mates) == 3
      and not back.error and at(back) == at(made), (back.error, at(back)))
again.set_parameter("in_by", "10")
again.rebuild()
check("a parameter moves it", at(back)[3] == 90, at(back))
again.rename_parameter("in_by", "inset")
check("renamed, the constraint says the new name",
      back.mates[1].offset == "inset", back.mates[1].offset)
again.rebuild()
back.mates[1].suppressed = True
again.rebuild()
check("one suppressed, one way free", back._stand.free == 1
      and not back.error, back._stand.free)
os.rename(PART, PART + ".away")
lost = Document.load(path)
lost.rebuild()
check("its file away, it stays as it was and where it was",
      not lost.features[-1].error and at(lost.features[-1]) == at(made),
      lost.features[-1].error)
os.rename(PART + ".away", PART)

print("the other constraints")
grown.distance = "10"
file.rebuild()
saved(file, "cup")
doc = block(100, 60, 40, (70, 30, 5))
made = inserted(doc)
hold(doc, made, c3.MATE, bore, bore)
hold(doc, made, c3.FLUSH, top, top)
check("one hole over the other, the tops level: only the turn is free",
      not made.error and at(made)[2::3] == [30, 40] and abs(
          made._stand.placement.apply_point((5, 5, 0))[0] - 70) < 1e-3
      and made._stand.free == 1, (at(made), made._stand.free, made.error))
made.mates.clear()
hold(doc, made, c3.INSERT, rim, rim)
turned = made._stand.placement
check("an Insert puts one rim on the other in one go, going in", not made.error
      and made._stand.free == 1 and max(abs(p - q) for p, q in zip(
          turned.apply_point((5, 5, 10)), (70, 30, 40))) < 1e-3,
      (made.error, turned))
doc = block(100, 60, 40)
made = inserted(doc)
hold(doc, made, c3.MATE, top, top)
check("faces turned to each other: it stands on the block, upside down",
      at(made)[2::3] == [40, 50] and made._stand.free == 3, at(made))
check("turned over and no more: square to the block, over where it was",
      max(abs(p - q) for p, q in zip(at(made), (0, 0, 40, 20, 10, 50)))
      < 1e-3, at(made))
made.mates.clear()
hold(doc, made, c3.FLUSH, lambda s: flat(s, (0, 0, -1)), top)
check("and so sunk in it, its underside level with the top",
      max(abs(p - q) for p, q in zip(at(made), (0, 0, 30, 20, 10, 40)))
      < 1e-3, at(made))
hold(doc, made, c3.FLUSH, lambda s: flat(s, (-1, 0, 0)), end, "-30")
check("a side facing the other way is brought round in its plane",
      not made.error and at(made)[2::3] == [30, 40]
      and abs(abs(made._stand.placement.apply_direction(X)[0]) - 1) < 1e-6
      and made._stand.free == 1, (at(made), made.error))
made.mates.clear()
hold(doc, made, c3.FLUSH, top, top)
for name, own, tall in (
        ("its end", end, (10, 10, 20)),
        ("its other end", lambda s: flat(s, (-1, 0, 0)), (10, 10, 20)),
        ("its side", side, (20, 10, 10)),
        ("its other side", lambda s: flat(s, (0, -1, 0)), (20, 10, 10))):
    made.mates.clear()
    hold(doc, made, c3.MATE, own, top)
    box = at(made)
    check("%s on the block, a quarter turn: square to it" % name,
          not made.error and box[2] == 40 and all(
              abs(box[i + 3] - box[i] - tall[i]) < 2e-3 for i in range(3)),
          (box, made.error))
made.mates.clear()
hold(doc, made, c3.MATE, end, top)
hold(doc, made, c3.FLUSH, side, end)
box = at(made)
check("and a second face brought round with it", not made.error
      and box[2] == 40 and box[3] == 100 and made._stand.free == 1
      and abs(box[4] - box[1] - 10) < 2e-3, (box, made.error))
made.mates.clear()
hold(doc, made, c3.FLUSH, top, top)
lean = hold(doc, made, c3.ANGLE, end, end, "30")
way = made._stand.placement.apply_direction(X)
check("turned 30 degrees", abs(abs(math.degrees(math.atan2(
    way[1], way[0]))) - 30) < 1e-3 and not made.error,
      (way, made.error))
lean.flip = True
doc.rebuild()
other = made._stand.placement.apply_direction(X)
check("and the other way round", abs(other[1] + way[1]) < 1e-5, (way, other))
made.mates.clear()
hold(doc, made, c3.FLUSH, "own:XY", "plane:XY", "0")
hold(doc, made, c3.MATE, "own:Z", "axis:Z")
check("by the origins' planes and axes", not made.error
      and at(made)[2] == 0, (made.error, at(made)))
work = F.WorkPlaneFeature(name="Parting", offset="12")
doc.add_feature(work, 0)
made.mates.clear()
hold(doc, made, c3.FLUSH, "own:XY", "plane:Parting")
check("on a work plane", not made.error and at(made)[2] == 12,
      (made.error, at(made)))
work.offset = "20"
doc.rebuild()
check("which moves it", at(made)[2] == 20, at(made))

print("moved and turned, and what is wrong is said")
made.mates.clear()
made.dx, made.dy, made.rz = "50", "30", "90"
doc.rebuild()
check("moved and turned by numbers", at(made) == [40, 30, 0, 50, 50, 10],
      at(made))
hold(doc, made, c3.FLUSH, top, top)
check("a constraint takes only what it holds",
      at(made) == [40, 30, 30, 50, 50, 40], at(made))
hold(doc, made, c3.FLUSH, top, top, "8")
check("two that cannot both be met are refused",
      "cannot be met" in made.error, made.error)
made.mates.pop()
doc.rebuild()
gone = hold(doc, made, c3.MATE, bore, "axis:Z")
plain = Document.load(PART)
for f in list(plain.features)[2:]:
    plain.remove_feature(f.id)
plain.rebuild()
saved(plain, "cup")
doc.rebuild()
check("its hole gone from its file, it says what is missing",
      "gone" in made.error and "Mate" in made.error, made.error)
saved(cup, "cup")
doc.rebuild()
check("back, it is held again", not made.error, made.error)
old = DeriveFeature(name="old", source=PART)
check("a Derive says nothing of all this in the file",
      "placed" not in old.field_dict() and "mates" not in old.field_dict())

print("the window")
from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
WIN_BLOCK = saved(block(100, 60, 40), "window block")
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


def click(shape):
    """A click on it in the view."""
    view = win.viewport
    was, view.selected_shapes = view.selected_shapes, lambda: [shape]
    try:
        win._active_dialog.on_selection()
    finally:
        view.selected_shapes = was
    pump()


def stands(made, *low):
    """Its low corner is there; a body that was drawn has a looser box."""
    return all(abs(p - q) < 0.05 for p, q in zip(at(made), low))


def spot(state):
    return [round(v, 3) for v in state[0] + state[1]] + [round(state[3], 3)]


win.open_path(WIN_BLOCK)
pump()
seen = win.viewport.camera_state()
win.derive_part(PART)
pump()
dialog = win._active_dialog
made = dialog.feature
check("its own window, ready for the first pick",
      type(dialog).__name__ == "DerivePartDialog"
      and dialog.first.pick.picking and len(made.mates) == 1)
box_now = kernel.bounding_box(win.pick_shape())
check("the inserted part is what can be clicked", abs(box_now[3] - 20) < 0.1,
      box_now)
check("and this one is still in view, see-through round it",
      [round(kernel.bounding_box(s)[3]) for s in dialog._here()] == [100]
      and len(win._preview_drawn) >= 1, len(win._preview_drawn))
click(flat(win.pick_shape(), Z))
check("then this one, for the second", dialog.second.pick.picking
      and abs(kernel.bounding_box(win.pick_shape())[3] - 100) < 0.1)
check("seen from where it was", spot(win.viewport.camera_state())
      == spot(seen), (win.viewport.camera_state(), seen))
click(flat(win.pick_shape(), Z))
dialog.solution.set_value(c3.FLUSH)
dialog.preview()
check("level with the top", stands(made, 0, 0, 30) and not made.error,
      (at(made), made.error))
check("and free three ways", made._stand.free == 3
      and "3 DOF" in dialog.status.text(), dialog.status.text())
for ours, theirs, gap in (("own:YZ", (1, 0, 0), "30"),
                          ("own:XZ", (0, -1, 0), "25")):
    dialog.add_constraint()
    pump()
    dialog.take_name(placing.INSERTED, ours)
    pump()
    click(flat(win.pick_shape(), theirs))
    dialog.solution.set_value(c3.FLUSH)
    dialog.offset.set_text(gap)
    dialog.preview()
check("held both other ways, by its planes", made._stand.free == 0
      and stands(made, 70, 25, 30) and "fully constrained" in dialog.status.text(),
      (at(made), dialog.status.text()))
dialog.operation.set_value("cut")
dialog.scale.set_text("1.02")
dialog.preview()
dialog.add_constraint()
pump()
dialog.commit()
pump()
SOURCE = kernel.volume(Document.load(PART).shape)
LEFT = 240000 - SOURCE * 1.02 ** 3
check("cut out, bigger; one begun and left is not kept",
      len(made.mates) == 3 and win._active_dialog is None
      and abs(kernel.volume(win.document.shape) - LEFT) < 0.5,
      (len(made.mates), kernel.volume(win.document.shape), LEFT))
win.edit_feature(made.id)
pump()
dialog = win._active_dialog
check("opened again in the same window",
      type(dialog).__name__ == "DerivePartDialog"
      and dialog.held_list.count() == 3
      and dialog.offset.text() in ("0", "0 mm"), dialog.offset.text())
dialog.held_list.setCurrentRow(1)
pump()
dialog.offset.set_text("40")
dialog.preview()
moved = stands(dialog.feature, 60, 25, 29.8)
dialog.held_list.setCurrentRow(2)
dialog.drop_constraint()
pump()
check("one changed, one deleted", moved
      and len(dialog.feature.mates) == 2, (moved, at(dialog.feature)))
dialog.cancel()
pump()
made = win.document.features[-1]
check("cancelled, it is as it was", len(made.mates) == 3
      and made.mates[1].offset.startswith("30")
      and abs(kernel.volume(win.document.shape) - LEFT) < 0.5,
      [c.offset for c in made.mates])

print("the part it comes from, in the tree")
from PySide6 import QtCore                                          # noqa: E402
from inventcraft.ui import browser as _browser                      # noqa: E402

win.browser.refresh()
pump()
rows = win.browser.findItems(
    made.name, QtCore.Qt.MatchStartsWith | QtCore.Qt.MatchRecursive)
row = next((r for r in rows if r.data(0, _browser.ROLE_ID) == made.id
            and r.data(0, _browser.ROLE_KIND) == "feature"), None)
base = row.child(0) if row is not None and row.childCount() else None
check("it is under what it made, as a sketch is",
      base is not None and base.text(0) == made.source_name,
      base and base.text(0))
check("its menu opens it", base is not None and [
    a.text() for a in win.browser.menu_for(base).actions()]
    == ["Open Base Component"])
if base is not None:
    path = made.source_path(os.path.dirname(win.document.path or ""))
    win.browser._double_clicked(base, 0)
    pump()
    check("and so does a double-click",
          os.path.normcase(os.path.abspath(win.document.path))
          == os.path.normcase(os.path.abspath(path)), win.document.path)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
