"""0.6.0 batch 8 in the window: the Sheet Metal tab's Punch, Tab and
Slot, Check Sheet, Bend Table, Shop and Punch Library; a drawing's Bend
Table and Weld Symbols; the Design tab's Corners by Intent, Saw Cut List,
Base Plate, Gusset, Welds, Pipe Bends, Line Number and Wire Lengths; and
the CAM tab's process, Write G-code and the simulation.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(900, exit=True)

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_batch8ui_")
os.environ["APPDATA"] = WORK
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")
os.environ["INVENTCRAFT_PROFILE_LIBRARY"] = os.path.join(WORK, "profiles")

from PySide6 import QtWidgets                                     # noqa: E402

FAILS = []
SAID = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda parent, title, text, *a, **k: SAID.append(text) or
        QtWidgets.QMessageBox.Yes))
SAVE_AS = []
QtWidgets.QFileDialog.getSaveFileName = staticmethod(
    lambda *a, **k: (SAVE_AS.pop(0) if SAVE_AS else "", ""))
QtWidgets.QDialog.exec = lambda self: QtWidgets.QDialog.Accepted

from inventcraft.core import drawing as dwg, frames, gcode, punches  # noqa: E402
from inventcraft.core import sheetmetal as sm                          # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                 # noqa: E402
from inventcraft.core.document import Document                         # noqa: E402
from inventcraft.core.features import (ContourFlangeFeature,           # noqa: E402
                                 SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch, SketchPlane  # noqa
from inventcraft.ui import manufacture_ui as mu                        # noqa: E402
from inventcraft.ui.main_window import MainWindow, TAB_SHEET           # noqa: E402


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=8):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()

# ==========================================================================
print("the Sheet Metal tab")
bent = Document()
sm.convert(bent)
bent.params.set_expression("Thickness", "2")
path = SketchFeature(name="Path")
path.sketch = Sketch(STANDARD_PLANES["XZ"], "Path")
path.sketch.add_line((0.0, 30.0), (0.0, 0.0))
path.sketch.add_line((0.0, 0.0), (40.0, 0.0))
path.sketch.add_line((40.0, 0.0), (40.0, 30.0))
bent.add_feature(path)
contour = ContourFlangeFeature()
contour.sketch_id = path.id
contour.width = "100"
bent.add_feature(contour)
bent.material = "Steel, Mild"
bent.rebuild()
bent_path = bent.save(os.path.join(WORK, "Bracket"))
win.open_path(bent_path)
pump(20)
labels = {b.text().replace("\n", " ").strip()
          for b in win.findChildren(QtWidgets.QAbstractButton)}
check("Punch, Tab and Slot, Check Sheet, Bend Table, Shop, Punch Library",
      {"Punch", "Tab and Slot", "Check Sheet", "Bend Table", "Shop",
       "Punch Library"} <= labels)
report = mu.sheet_check(win)
check("Check Sheet reports the bend rules and the machines",
      report is not None and "bend radius" in report.text.lower()
      and "press brake" in report.text.lower(), report and report.text)
check("and that the bends go out, there being no brake",
      report is not None and "go out for bending" in report.text)
report.close()
table = mu.bend_table(win)
check("Bend Table lists the two bends, brake order",
      table is not None and table.text.count("UP") +
      table.text.count("DOWN") == 2, table and table.text)
csv_path = os.path.join(WORK, "bends.csv")
check("and saves them as CSV", table is not None and table.save(csv_path)
      and open(csv_path).read().startswith("Bend,Direction"))
table.close()
dialog = mu.shop(win)
dialog.edits["brake_length"].setValue(1000.0)
dialog.accept()
from inventcraft.core import sheetrules  # noqa: E402
check("Shop keeps the press brake", sheetrules.load_shop().brake_length
      == 1000.0)
lib = mu.punch_library(win)
lib.name.setText("Panel switch")
lib.shape.setCurrentIndex(lib.shape.findData("d"))
lib.a.setValue(12.0)
lib.b.setValue(11.0)
lib.add()
check("Punch Library saves your own", punches.find("Panel switch").a == 12.0)
check("kept with the profiles", os.path.exists(os.path.join(
    WORK, "profiles", "punches", "Panel switch.json")))
# a punch of your own shape, from a sketch: a triangle
win.new_document(prompt=False)
tri = SketchFeature(name="Arrow")
tri.sketch = Sketch(SketchPlane((0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), "A")
tri.sketch.add_line((0.0, 0.0), (16.0, 0.0))
tri.sketch.add_line((16.0, 0.0), (8.0, 12.0))
tri.sketch.add_line((8.0, 12.0), (0.0, 0.0))
win.document.add_feature(tri)
win.document.rebuild()
lib.name.setText("")
check("From a Sketch takes the shape", lib.from_sketch(tri.id)
      and lib.shape.currentData() == "outline" and len(lib.points) >= 3,
      lib.message.text())
lib.name.setText("Arrow 16")
lib.add()
mine = punches.find("Arrow 16")
check("saved, its size from the shape", mine.shape == "outline"
      and abs(mine.a - 16.0) < 1e-6 and abs(mine.b - 12.0) < 1e-6,
      (mine.a, mine.b))
lib.close()

print("Punch on a flat plate")
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("80")
d.b.set_text("50")
d.c.set_text("2")
d.commit()
pts = SketchFeature(name="Punch points")
pts.sketch = Sketch(SketchPlane((0.0, 0.0, 2.0), (0.0, 0.0, 1.0)), "P")
pts.sketch.add_point(20, 25)
pts.sketch.add_point(60, 25)
win.document.add_feature(pts)
win.document.rebuild()
dlg = win.new_punch()
pump()
check("Punch opens its dialog with the library in it",
      dlg is not None and dlg.widgets["tool"][0].count()
      >= len(punches.BUILT_IN))
w = dlg.widgets["tool"][0]
w.setCurrentIndex(w.findData("Round 10"))
pump()
dlg.commit()
pump()
from inventcraft.core.punches import PunchFeature  # noqa: E402
made = [f for f in win.document.features if isinstance(f, PunchFeature)]
check("and cuts the punch", made and made[0].tool == "Round 10"
      and win.document.last_report.ok)
made[0].tool = "Arrow 16"
win.document.rebuild()
check("an outline punch of your own cuts too",
      win.document.last_report.ok, win.document.last_report.message)

# ==========================================================================
print("a table frame")
skeleton = Document()
top = SketchFeature(name="Top")
top.sketch = Sketch(SketchPlane((0.0, 0.0, 730.0), (0.0, 0.0, 1.0)), "Top")
for a, b in (((0, 0), (1000, 0)), ((1000, 0), (1000, 600)),
             ((1000, 600), (0, 600)), ((0, 600), (0, 0))):
    top.sketch.add_line(a, b)
skeleton.add_feature(top)
front = SketchFeature(name="Front")
front.sketch = Sketch(STANDARD_PLANES["XZ"], "Front")
front.sketch.add_line((0, 0), (0, 730))
front.sketch.add_line((1000, 0), (1000, 730))
skeleton.add_feature(front)
skeleton.rebuild()
sk_path = skeleton.save(os.path.join(WORK, "Table skeleton"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Table.icasm")
asm.save(asm.path)
occ = asm.place(sk_path)
fam = "din-en-10219-2-square"
size = frames.family(fam).sizes()[8]
frame_doc = frame_occ = None
for sid, (_p, _n, lines) in frames.skeleton_sketches(sk_path).items():
    frame_doc, frame_occ, _problems = frames.insert(
        asm, occ, sid, sorted(lines), fam, size, frame_occurrence=frame_occ)
asm.save(asm.path)
win.open_path(asm.path)
pump(30)
labels = {b.text().replace("\n", " ").strip()
          for b in win.findChildren(QtWidgets.QAbstractButton)}
check("the Design tab has the fabrication tools",
      {"Corners by Intent", "Saw Cut List", "Base Plate", "Gusset",
       "Welds", "Pipe Bends", "Line Number", "Spool Drawing",
       "Wire Lengths"} <= labels)
check("and the CAM tab Write G-code and Simulate",
      {"Write G-code", "Simulate"} <= labels)
made = mu.corners_by_intent(win)
check("Corners by Intent joints the six members", made >= 3,
      (made, win.status_message.text()))
cut = mu.saw_cut_list(win)
check("Saw Cut List shows six pieces, nested", cut is not None
      and len(cut.pieces) == 6 and "Nested" in cut.text, cut and cut.text)
cut.stock.setValue(2000.0)
pump()
check("and nests again into other bars",
      "2000" in cut.text or cut.text.count("Bar") >= 2, cut.text)
cut.close()
from inventcraft.core import kernel  # noqa: E402
o = mu.base_plate(win)
check("Base Plate puts a plate on a member's end", o is not None,
      win.status_message.text())


def placed_box(occ):
    """Where a part made in the frame sits, the frame read afresh."""
    fd = mu._frame(win)[0]
    fd.rebuild()
    got = fd.occurrence(occ.id)
    return kernel.bounding_box(got.placed()) if got is not None         and got.placed() is not None else None


pb = placed_box(o) if o is not None else None
check("on a leg's foot, not up at the top", pb is not None
      and pb[5] < 50.0, pb)
o = mu.gusset(win)
check("Gusset goes in the corner two members make", o is not None,
      win.status_message.text())
gb = placed_box(o) if o is not None else None
check("a leg's corner: it stands up, not flat in the top",
      gb is not None and gb[5] - gb[2] > 30.0, gb)
welds = mu.welds(win)
check("Welds lists the joints, all round", welds is not None
      and "all round" in welds.text, welds and welds.text)
welds.close()
check("Pipe Bends says when there are none",
      "No pipes picked" in mu.pipe_bends(win).text)
check("Wire Lengths says there are no cables",
      mu.wire_lengths(win) is None
      and "no cables" in win.status_message.text())
n = mu.line_number(win, "200-HW-002", "forward")
check("Line Number sets every picked member's",
      n == 6 and all(m.line_number == "200-HW-002" for m in
                     frames.open_frame(frame_doc.path).frame.members))

print("Weld Symbols and Bend Table on a drawing")
from inventcraft.core import manual  # noqa: E402
draw = dwg.DrawingDocument()
draw.path = os.path.join(WORK, "Frame.icdraw")
sheet = draw.add_sheet("A3", dwg.LANDSCAPE)
fv = dwg.View(kind=dwg.BASE, orientation="front", scale=0.2, x=150, y=150)
fv.ref = manual._ref(draw, frame_doc.path)
draw.add_view(sheet, fv)
bv = dwg.View(kind=dwg.BASE, orientation="front", scale=1.0, x=330,
              y=150)
bv.ref = manual._ref(draw, bent_path)
draw.add_view(sheet, bv)
draw.save(draw.path)
win.open_path(draw.path)
pump(20)
ui = win.drawing_ui
ui.rebuild()
pump(20)
sheet = win.drawing.active()
fv, bv = sheet.views[0], sheet.views[1]
made = ui.add_weld_symbols(fv.id)
welds_on = [n for n in sheet.annotations if n.kind == dwg.WELD]
check("Weld Symbols puts fillet welds on the frame's view",
      made >= 2 and len(welds_on) == made
      and all(dwg.weld_parts(n.text)[0] == "fillet" for n in welds_on),
      (made, win.status_message.text()))
note = ui.add_bend_table(bv.id)
check("Bend Table puts the bracket's bends beside its view",
      note is not None and "BEND" in note.text, win.status_message.text())

# ==========================================================================
print("the CAM tab")
win.new_cam(prompt=False)
pump()
cam = win.cam_ui.document
cam.path = os.path.join(WORK, "Nest.iccam")
plate = Document()
o = SketchFeature()
o.sketch = Sketch(STANDARD_PLANES["XY"], "O")
o.sketch.add_rectangle((0, 0), (120, 80))
plate.add_feature(o)
from inventcraft.core.features import ExtrudeFeature  # noqa: E402
e = ExtrudeFeature()
e.distance = "3"
e.profiles.add(o.id, (60, 40))
plate.add_feature(e)
plate.rebuild()
cam.add_part(plate.save(os.path.join(WORK, "Blank")))
cam.sheet_width, cam.sheet_height = "1000", "600"
win.cam_ui.rebuild()
cam.auto_arrange()
win.cam_ui.rebuild()
from inventcraft.ui.cam_ui import SheetDialog  # noqa: E402
sd = SheetDialog(win.cam_ui)
sd.process.setCurrentIndex(sd.process.findData("Plasma, 1 to 3 mm steel"))
pump()
check("picking a process in Sheet and Tool sets its kerf",
      cam.process == "Plasma, 1 to 3 mm steel"
      and sd.diameter.text() == "1.2")
sd.commit()
pump()
nc = os.path.join(WORK, "Nest.nc")
SAVE_AS.append(nc)
written = win.cam_ui.write_gcode() or (nc if os.path.exists(nc) else None)
check("Write G-code writes it", os.path.exists(nc)
      and "M3 (torch on)" in open(nc).read(), win.status_message.text())
sim = getattr(win.cam_ui, "_sim_dialog", None)
check("and plays it back", sim is not None and sim.sim.pierces == 1
      and "Nothing looks wrong" == sim.problems.item(0).text())
sim.slider.setValue(0)
sim.play.setChecked(True)
for _ in range(30):
    sim._tick()
check("Play moves the tool along", 0 < sim.slider.value() <= 1000)
sim.play.setChecked(False)
sim.close()
sim2 = win.cam_ui.simulate_gcode()
check("Simulate shows the sheet's program without writing it",
      getattr(win.cam_ui, "_sim_dialog", None) is not None
      and win.cam_ui._sim_dialog.sim.moves)
win.cam_ui._sim_dialog.close()

print()
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
