"""Rectangular details, how far behind its cut a section looks, slices, and
an assembly drawn over itself in its other positions."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402
from PySide6.QtTest import QTest                                   # noqa: E402

from inventcraft.core import asmtools, drawing as dwg, hlr         # noqa: E402
from inventcraft.core.assembly import AssemblyDocument             # noqa: E402
from inventcraft.core.document import Document                     # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature        # noqa: E402
from inventcraft.ui import drawing_forms, drawingexport            # noqa: E402
from inventcraft.ui.main_window import MainWindow                  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOT")
WORK = tempfile.mkdtemp(prefix="ic_fences_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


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


# steps going away from the eye on the front view, each higher: cut at the
# front, how many are seen says how deep the section looks
steps = part("Steps", ("box", 60, 10, 10, (0, 0, 0), None),
             ("box", 60, 10, 20, (0, 10, 0), None),
             ("box", 60, 10, 30, (0, 20, 0), None),
             ("box", 60, 10, 40, (0, 30, 0), None),
             ("cylinder", 3, 60, 0, (30, 20, -5), CUT))
box = part("Box", ("box", 80, 50, 40, (0, 0, 0), None))
lid = part("Lid", ("box", 80, 50, 5, (0, 0, 0), None))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Chest.icasm")
one, two = asm.place(box), asm.place(lid)
one.grounded = two.grounded = True
two.placement.position = [0.0, 0.0, 40.0]
asm.rebuild()
asmtools.capture(asm, "Shut")
two.placement.position = [0.0, 0.0, 70.0]
asm.rebuild()
asmtools.capture(asm, "Lifted")
asmtools.activate(asm, "Shut")
asm.rebuild()
CHEST = asm.save(asm.path)

win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_drawing(prompt=False)
settle(300)
win.drawing.path = os.path.join(WORK, "Views.icdraw")
win.save_document()
settle(200)
ui, canvas = win.drawing_ui, win.drawing_ui.canvas
d, u = hlr.ORIENTATIONS["right"]
base = ui.create_views({"path": steps, "scale": 1.0, "name": "Side"},
                       d, u, 90.0, 200.0, [])
settle(200)
sheet = win.drawing.active()
layout = canvas.layout

print("a rectangular detail")
canvas.select([base.id])
ui.add_detail()
tool = canvas.placer
check("its window has both fences", tool.form is not None
      and tool.form.fence is not None and not tool.form.fence.rectangle())
tool.form.fence.square.click()
if SHOTS:
    tool.form.grab().save(os.path.join(SHOTS, "detail_form.png"))
corner = (base.x + 10.0, base.y + 5.0)
tool.press(corner, None)
check("it asks for a corner", "corner" in tool.prompt(), tool.prompt())
tool.press((corner[0] + 9.0, corner[1] + 4.0), None)
check("across and up are kept apart", (round(tool.radius, 6), round(
    tool.tall, 6)) == (9.0, 4.0), (tool.radius, tool.tall))
check("its edge is drawn and its scale said, unless told not to",
      tool.form.edge.isChecked() and tool.form.show_scale.isChecked())
tool.press((180.0, 200.0), None)
settle(200)
detail = sheet.views[-1]
check("drawn", detail.kind == dwg.DETAIL and detail.projection is not None,
      detail.error)
check("twice the rectangle, its fence round it",
      abs(detail.projection.width - 36.0) < 0.01
      and abs(detail.projection.height - 16.0) < 0.01,
      (detail.projection.width, detail.projection.height))
ui.end_placement()
canvas.select([detail.id])
settle(100)
edge = [g for g in canvas._fence_grips() if g[1] == "edge"][0][2]
target = layout().to_device(base.x + 10 + 12, base.y + 5 + 7)
target = QtCore.QPoint(round(target[0]), round(target[1]))
QTest.mousePress(canvas, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier,
                 edge.toPoint())
QTest.mouseMove(canvas, target)
QTest.mouseRelease(canvas, QtCore.Qt.LeftButton, QtCore.Qt.NoModifier, target)
settle(300)
detail = sheet.view(detail.id)
check("its corner drags both ways", abs(detail.radius - 12) < 0.6
      and abs(detail.tall - 7) < 0.6, (detail.radius, detail.tall))
win.drawing.undo()
sheet = win.drawing.active()
detail = sheet.view(detail.id)
check("and one undo puts it back", (round(detail.radius, 6), round(
    detail.tall, 6)) == (9.0, 4.0), (detail.radius, detail.tall))
ui.rebuild()
base = sheet.view(base.id)
form = drawing_forms.ViewDialog(win, win.drawing, sheet, detail)
check("its window knows it", form.fence.rectangle() and form.edge.isChecked())
form.fence.round.click()
form.apply()
check("and makes it a circle", detail.tall == 0.0)
form.deleteLater()

print("how far behind the cut")
# cut through the lowest step, looking at the ones behind it, each higher
b = base.projection.box
tops = {}
for ln in base.projection.lines:
    for x, y in ln.points:
        tops[round(x)] = max(tops.get(round(x), -99.0), y)
left = tops[round(b[0])] < tops[round(b[2])]
x = b[0] + 5.0 if left else b[2] - 5.0
ends = ((x, b[1] - 5.0), (x, b[3] + 5.0))
if not left:
    ends = ends[::-1]
made = [ui.create_section(base.id, *ends, 200.0 + 70 * i, 90.0, **given)
        for i, given in enumerate(({}, {"depth": 12.0}, {"slice": True}))]
high = [round(v.projection.height, 3) if v.projection else v.error
        for v in made]
check("all of it is 40 high, 12 mm of it 20, only the cut 10",
      high == [40.0, 20.0, 10.0], high)
check("the slice is what the line goes through", all(
    line.kind in (hlr.CUT, hlr.VISIBLE, hlr.OUTLINE)
    for line in made[2].projection.lines)
    and made[2].projection.of_kind(hlr.CUT), high)
form = drawing_forms.ViewDialog(win, win.drawing, sheet, made[1])
check("its window says how deep", form.shows.kind.currentData() == "depth"
      and form.shows.depth.value() == 12.0)
form.show()
settle(150)
if SHOTS:
    form.grab().save(os.path.join(SHOTS, "section_form.png"))
form.shows.set("slice")
check("no depth to give a slice", not form.shows.depth.isVisible())
form.apply()
check("and changes it", made[1].slice and made[1].depth == 0.0)
form.close()

print("an overlay")
fd, fu = hlr.ORIENTATIONS["front"]
chest = ui.create_views({"path": CHEST, "scale": 1.0, "name": "Chest"},
                        fd, fu, 330.0, 200.0, [])
settle(200)
check("the other position is offered", ui.positions(CHEST) in (
    ["Lifted"], ["Lifted", "Master"], ["Master", "Lifted"]),
    ui.positions(CHEST))
before = chest.projection.height
ui.set_overlays(chest, ["Lifted"])
settle(200)
over = chest.projection.of_kind(hlr.OVERLAY)
check("the lid is drawn again where it is lifted to", over and abs(
    chest.projection.height - before - 30.0) < 0.01,
    (before, chest.projection.height, chest.error))
check("only the lid, not the box", over and max(p[1] for ln in over
      for p in ln.points) - min(p[1] for ln in over for p in ln.points)
      < 5.01)
low = min(p[1] for ln in over for p in ln.points)
shut = max(p[1] for ln in chest.projection.lines if ln.kind != hlr.OVERLAY
           for p in ln.points)
check("25 mm clear of the lid shut", abs(low - shut - 25.0) < 0.01,
      (low, shut))
ui.set_overlays(chest, ["Nowhere"])
check("one that is not there says so", "Nowhere" in chest.error, chest.error)
ui.set_overlays(chest, ["Lifted"])
dialog = drawing_forms.OverlayDialog(win, ["Lifted", "Folded"], ["Lifted"])
dialog.show()
settle(150)
check("its window ticks what is on", dialog.chosen() == ["Lifted"])
if SHOTS:
    dialog.grab().save(os.path.join(SHOTS, "overlay_form.png"))
dialog.close()

print("kept in the file")
path = win.drawing.save()
again = dwg.DrawingDocument.load(path)
back = {v.id: v for v in again.active().views}
check("overlays, slices, depths and fences", back[chest.id].overlays
      == ["Lifted"] and back[made[2].id].slice
      and back[detail.id].bounded)
out = drawingexport.to_dxf(win.drawing, sheet, os.path.join(WORK, "v.dxf"))
check("on a layer of its own in DXF", "VIEW_OVERLAY" in open(out).read())
if SHOTS:
    drawingexport.to_image(win.drawing, sheet,
                           os.path.join(SHOTS, "views_sheet.png"), 130)

win.close()
print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
