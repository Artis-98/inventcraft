"""0.6.0 batch 6 in the window: the live readout, Measure's names and its
label dragged, Contents, the analysis maps, Section Properties, Compare,
the Check window, the generators and the Hand Checks, and which panels
show for a part and for an assembly.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import asmtools, content, kernel                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch6ui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=4):
    for _ in range(n):
        app.processEvents()


def plate(name, w, d, t, holes=(), material="Generic"):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d),
                                              (0, d)], t, holes=holes)
    doc.material = material
    doc.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    doc.save(path)
    return path


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()

# ==========================================================================
print("a part")
path = plate("Bracket", 40, 20, 10, [((20, 10), 6.0)], "PLA")
win.open_file(path) if hasattr(win, "open_file") else win.open_path(path)
pump(8)
doc = win.document
check("the part is open", doc.shape is not None)
analysis_panel = win._part_only_panels[0]
check_panel = win._assembly_only_panels[0]
check("its analysis panel shows, the assembly checks do not",
      not analysis_panel.isHidden() and check_panel.isHidden())

print("49: the live readout")
faces = kernel.faces(doc.shape)
flat = [f for f in faces if kernel.face_normal(f)
        and abs(kernel.face_normal(f)[2]) > 0.9]
win.viewport.selected_shapes = lambda: [flat[0]]
win.live_readout.update_from_view()
check("a face's area on the status bar",
      win.live_readout.text().startswith("Face: Area"),
      win.live_readout.text())
win.viewport.selected_shapes = lambda: list(flat[:2])
win.live_readout.update_from_view()
check("two faces' gap", "Face to face: 10" in win.live_readout.text(),
      win.live_readout.text())

print("50, 51: Measure names it, and its label moves")
win.open_measure()
pump()
m = win.measure_dialog
m.take(flat[0])
m.take(flat[1])
pump()
text = m.readout.toPlainText()
check("face to face, minimum and maximum", "Face to face" in text
      and "Maximum" in text and "Gap" in text, text)
anchor = m._anchor()
x, y = win.viewport.project(anchor)
check("the label is where its line is", m.near_label(QtCore.QPoint(x, y)))
m.move_label(QtCore.QPoint(x + 80, y - 40))
pump()
moved = m.label_at()
check("dragged, it moves", m.label_offset == (80, -40)
      and moved is not None and win.viewport.project(moved)[0] - x > 60,
      (m.label_offset, moved))
m.close()
pump()
win.viewport.selected_shapes = lambda: []

print("52: contents")
dlg = win.inspect6.contents()
empty = doc.mass_properties()["mass_g"]
dlg.name.setText("Filament")
dlg.mass.setText("1 kg")
dlg.apply()
check("the part weighs its contents too", abs(
    doc.mass_properties()["mass_g"] - empty - 1000.0) < 1e-6)
check("and says so", "Filament" in dlg.out.toPlainText())
dlg.empty()
dlg.close()

print("54, 56: the maps")
dlg = win.inspect6.analysis("draft")
found = dlg.run()
check("draft painted on the part", found is not None and dlg._drawn
      and "too little draft" in dlg.out.toPlainText(),
      dlg.out.toPlainText())
dlg.kind.setCurrentIndex(dlg.kind.findData("thickness"))
dlg.wall.setText("12")
found = dlg.run()
check("wall thickness", found is not None
      and "Thinnest" in dlg.out.toPlainText(), dlg.out.toPlainText())
dlg.kind.setCurrentIndex(dlg.kind.findData("zebra"))
check("zebra", dlg.run() is not None)
dlg.kind.setCurrentIndex(dlg.kind.findData("curvature"))
check("curvature", dlg.run() is not None)
dlg.close()
check("closing takes the map away", not dlg._drawn)

print("53: section properties")
dlg = win.inspect6.section()
dlg.origin.setText("20, 10, 5")
dlg.normal.setCurrentIndex(dlg.normal.findText("+Z"))
got = dlg.run()
check("the cut through it", got is not None and abs(
    got.area - (800 - 3.14159265 * 9)) < 0.01, got and got.area)
win.viewport.selected_faces = lambda: [flat[0]]
dlg.mode.setCurrentIndex(1)
got = dlg.run()
check("a picked face", got is not None and got.pieces == 1)
dlg.close()

print("58: compare")
older = os.path.join(WORK, "Bracket old.icpart")
import shutil                                                      # noqa: E402
shutil.copy(path, older)
dlg = win.inspect6.compare()
dlg.file.setText(older)
got = dlg.run()
check("the same part is unchanged", got is not None and got.same,
      dlg.out.toPlainText())
dlg.close()

dlg = win.inspect6.hand_checks()
dlg.tabs.setCurrentIndex(4)
got = dlg.run()
check("124: a bearing's life by hand", got and "L10" in "\n".join(
    got["lines"]), got)
dlg.close()

# ==========================================================================
print("an assembly")
top = plate("Top", 40, 40, 6, [((10, 20), 5.5), ((30, 20), 5.5)], "PLA")
blk = plate("Block", 40, 40, 20, [((10, 20), 4.2), ((30, 20), 4.2)],
            "Aluminium 6061")
win.new_assembly(prompt=False)
pump()
asm_path = os.path.join(WORK, "rig.icasm")
# the assembly itself saved, so what is made for it has a folder
win.assembly.path = asm_path
win.assembly.save(asm_path)
ui = win.assembly_ui
a = ui.document
ob, ot = a.place(blk), a.place(top)
ui.rebuild()
asmtools.connect(a, ot.id, "Bore 5.5.3", ob.id, "Bore 4.2.1")
asmtools.connect(a, ot.id, "Bore 5.5.4", ob.id, "Bore 4.2.2")
ui.rebuild()
pump()
check("the assembly checks show, the part's analysis does not",
      analysis_panel.isHidden() and not check_panel.isHidden())

print("86, 90: Insert Fasteners")
dlg = win.inspect6.bolted(insert=True)
dlg.part.setCurrentIndex(dlg.part.findData(ot.id))
dlg.port.setCurrentIndex(dlg.port.findData("Bore 5.5.1"))
plan = dlg.preview()
check("it plans an M5 x 16", plan is not None and plan.size == "M5"
      and plan.length == 16, dlg.out.toPlainText())
joints = dlg.apply()
pump()
check("two screws with washers", joints and len(joints) == 2 and sum(
    1 for o in a.occurrences if "4762" in o.name) == 2)
dlg.close()

print("62: Bolted Connection, the hole picked in the view")
dlg = win.inspect6.bolted()
pump()
check("it waits for a pick at once", dlg.picker.button.isChecked()
      and win.view_picker == dlg.picker.took)
from inventcraft.core.features import _line_of  # noqa: E402
bores = [f for f in kernel.faces(ot.placed())
         if _line_of(f) is not None]
real_pick = win.viewport.selected_component_shapes
win.viewport.selected_component_shapes = lambda: [(ot.id, bores[0])]
dlg.picker.took()
win.viewport.selected_component_shapes = real_pick
check("the part and its hole filled in", dlg.part.currentData() == ot.id
      and str(dlg.port.currentData() or "").startswith("Bore"),
      (dlg.part.currentData(), dlg.port.currentData()))
check("then it waits for the face it ends at",
      dlg.picker.button.isChecked() and dlg.picker.waiting_end)
flats = sorted([f for f in kernel.faces(ot.placed())
                if kernel.face_normal(f) is not None
                and abs(kernel.face_normal(f)[2]) > 0.99],
               key=lambda f: kernel.shape_centre(f)[2])
win.viewport.selected_component_shapes = lambda: [(ot.id, flats[0])]
dlg.picker.took()
win.viewport.selected_component_shapes = real_pick
check("the end face taken: three picks", dlg.end_at is not None
      and "face picked" in dlg.ends.text(), dlg.ends.text())
check("and the pick handed back", not dlg.picker.button.isChecked()
      and getattr(win, "view_picker", None) is None)
dlg.close()

print("the checks")
dlg = win.inspect6.check("fasteners")
rep = dlg.run()
check("fasteners: thread enough", rep is not None and dlg.list.count() >= 2
      and not rep.faults, rep and rep.lines())
dlg.list.setCurrentRow(0)
dlg.show_finding(dlg.list.item(0))
for which in ("all", "interference", "clearance", "play", "order",
              "tool_access", "tip_over", "thermal"):
    dlg.which.setCurrentIndex(dlg.which.findData(which))
    rep = dlg.run()
    check("%s runs" % which, rep is not None and dlg.list.count() > 0,
          dlg.out.toPlainText())
check("All checks names where each finding came from",
      any(":" in f.text for f in
          win.inspect6.check("all").run().findings))
print("40: Motion Sweep, a part dragged with arrows")
dlg.which.setCurrentIndex(dlg.which.findData("sweep"))
pump()
check("the drag button shows for a sweep", not dlg.drag.isHidden())
dlg._drag_start(ot.id)
tri = dlg._drag_triad
vp = win.viewport
box_ot = kernel.bounding_box(ot.placed())
box_ob = kernel.bounding_box(ob.placed())
# toward the other part, all the way to its middle
dz = ((box_ob[2] + box_ob[5]) - (box_ot[2] + box_ot[5])) / 2.0
dx = ((box_ob[0] + box_ob[3]) - (box_ot[0] + box_ot[3])) / 2.0
k = 2 if abs(dz) >= abs(dx) else 0
gap = abs(dz if k == 2 else dx)
sign = 1.0 if (dz if k == 2 else dx) > 0 else -1.0
length = tri._length()
mid = tuple(tri.origin[i] + tri.axes[k][i] * length * 0.6 for i in range(3))
g = vp.grabber(*vp.project(mid))
check("its arrow grabbed", g is not None and g.index == k)
far = tuple(mid[i] + tri.axes[k][i] * sign * max(gap, 6.0)
            for i in range(3))
g.move(*vp.project(far))
g.finish()
pump()
rep = dlg.report
check("what it runs into is listed", rep is not None and rep.faults
      and ob.label in rep.faults[0].text, rep and rep.lines())
check("and it is not left moved", kernel.bounding_box(ot.placed())
      == box_ot)
dlg.drag.blockSignals(True)
dlg.drag.setChecked(True)
dlg.drag.blockSignals(False)
dlg.drag.setChecked(False)
check("the arrows go when done", dlg._drag_triad is None)
dlg.close()

print("the generators")
dlg = win.inspect6.generator("bearing")
dlg.shaft.setText("20")
dlg.radial.setText("1000")
dlg.find()
check("bearings for a 20 mm shaft", dlg.choice.count() >= 3)
before = len(a.occurrences)
dlg.apply()
pump()
check("one placed", len(a.occurrences) == before + 1)
dlg.close()
dlg = win.inspect6.generator("shaft")
got = dlg.check()
check("the shaft's stress", got and got["safety"] > 0)
dlg.apply()
dlg.close()
dlg = win.inspect6.generator("gear")
dlg.apply()
pump()
check("a meshing pair", sum(1 for o in a.occurrences
                            if o.name.startswith("Gear")) == 2)
dlg.close()
dlg = win.inspect6.generator("pulley")
check("the belt's numbers", "teeth" in dlg.out.toPlainText())
dlg.close()
dlg = win.inspect6.generator("spring")
check("the spring's rate", "Rate" in dlg.out.toPlainText())
dlg.close()

for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:
        pass
win.document.modified = False
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
