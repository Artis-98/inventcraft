"""Sketches and features of the assembly itself (GitHub #56).

Two plates are stacked in an assembly.  On its 3D Model tab a 2D Sketch is
started on the XY plane, a rectangle and a point drawn, and Finish Sketch
puts it in the assembly, in the tree under Sketches.  Extrude cuts the
rectangle through both plates and Hole drills the point through the top
one only; the plates' own files are not changed.  The sketch is edited
again, the cut follows it.  Undo, save and open again, delete.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow, TAB_ASM_MODEL  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asm_sketch_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


d = Document()
box = PrimitiveFeature()
box.kind = "box"
box.a, box.b, box.c = "80", "60", "6"
d.add_feature(box)
d.rebuild()
plate = d.save(os.path.join(WORK, "plate.icpart"))
plate_bytes = open(plate, "rb").read()
asm = AssemblyDocument()
low = asm.place(plate)
high = asm.place(plate)
low.grounded = True
high.placement.position = [0.0, 0.0, 10.0]
path = asm.save(os.path.join(WORK, "stack.icasm"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
app.processEvents()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win.open_assembly(path)
pump()
doc = win.assembly
low, high = doc.occurrences
FULL = 80 * 60 * 6
check("the 3D Model tab is there for an assembly",
      TAB_ASM_MODEL in win.ribbon._tabs)

print("2D Sketch on the XY plane")
win.asm_sketch.start()
check("picking where to sketch", win.asm_sketch.picking)
win.viewport.picked_plane = lambda: "XY"
win._on_viewport_selection()
del win.viewport.picked_plane
pump()
check("the sketcher is open on it", win.editor.active
      and win.asm_sketch.editing)
sketch = win.editor.sketch
sketch.add_rectangle((10, 10), (30, 25))
sketch.add_point(60, 40)
win.finish_sketch()
pump()
check("Finish Sketch puts it in the assembly",
      [s.name for s in doc.sketches] == ["Sketch1"],
      [s.name for s in doc.sketches])
check("the sketcher is closed, the assembly's tab in front",
      not win.editor.active and not win.asm_sketch.editing)
tree = win.assembly_ui.browser
rows = [it.text(0) for it in tree.findItems(
    "Sketch1", QtCore.Qt.MatchRecursive | QtCore.Qt.MatchExactly)]
check("it is in the tree, at the top level", rows == ["Sketch1"], rows)
check("its lines are drawn", len(win.asm_sketch.lines()) == 1)

print("Extrude: the part's own, always a cut, through whatever it meets")
dialog = win.asm_sketch.extrude()
check("the dialog opens", dialog is not None)
check("the one region is taken unasked",
      len(dialog.profiles.to_list()) == 1, dialog.profiles.to_list())
check("Direction and every extent of the part's Extrude",
      [dialog.extent.itemData(i) for i in range(dialog.extent.count())]
      == ["distance", "to_next", "to_plane", "from_to", "through_all"])
check("Through All to start with",
      dialog.extent.currentData() == "through_all")
dialog.finish(True)
pump()
cut_area = 20 * 15
check("both plates cut, through all",
      abs(kernel.volume(low.shape) - (FULL - cut_area * 6)) < 1e-3
      and abs(kernel.volume(high.shape) - (FULL - cut_area * 6)) < 1e-3,
      (kernel.volume(low.shape), kernel.volume(high.shape)))
cut = doc.cuts[0]
check("called Extrusion 1", cut.name == "Extrusion 1", cut.name)

print("edit it: 13 up from the sketch, only the top plate is reached")
win.asm_sketch.action("edit_feature", cut.id)
dialog = win.asm_sketch.dialog
check("the dialog opens on it", dialog is not None and dialog.cut is cut)
dialog.extent.setCurrentIndex(dialog.extent.findData("distance"))
dialog.distance.setText("13")
pump()
check("its preview is drawn", bool(dialog._drawn))
dialog.finish(True)
pump()
check("the bottom plate cut through, the top one 3 deep",
      abs(kernel.volume(low.shape) - (FULL - cut_area * 6)) < 1e-3
      and abs(kernel.volume(high.shape) - (FULL - cut_area * 3)) < 1e-3,
      (kernel.volume(low.shape), kernel.volume(high.shape)))
dialog = win.asm_sketch.extrude(cut.id)
dialog.extent.setCurrentIndex(dialog.extent.findData("through_all"))
dialog.finish(True)
pump()

print("the tree, as Inventor's")
tree = win.assembly_ui.browser
from inventcraft.ui.assembly_browser import ROLE_ID, ROLE_KIND  # noqa: E402
top = tree.topLevelItem(0)
kinds = [(top.child(i).data(0, ROLE_KIND), top.child(i).text(0))
         for i in range(top.childCount())]
names = [k for k in kinds if k[0] in ("asm_feature", "asm_end",
                                      "asm_sketch")]
check("Extrusion 1, then End of Features, at the top level",
      names == [("asm_feature", "Extrusion 1"),
                ("asm_end", "End of Features")], names)
row = next(top.child(i) for i in range(top.childCount())
           if top.child(i).data(0, ROLE_KIND) == "asm_feature")
check("its sketch inside it", row.childCount() == 1
      and row.child(0).text(0) == "Sketch1")
check("only End of Features drags",
      bool(next(top.child(i) for i in range(top.childCount())
                if top.child(i).data(0, ROLE_KIND) == "asm_end").flags()
           & QtCore.Qt.ItemIsDragEnabled)
      and not row.flags() & QtCore.Qt.ItemIsDragEnabled)

print("End of Features above it: the cut is left out")
win.asm_sketch.action("end", 0)
pump()
check("the plates whole", abs(kernel.volume(low.shape) - FULL) < 1e-3)
top = tree.topLevelItem(0)
order = [top.child(i).data(0, ROLE_KIND) for i in range(top.childCount())
         if top.child(i).data(0, ROLE_KIND) in ("asm_feature", "asm_end")]
check("the marker above it in the tree", order == ["asm_end", "asm_feature"],
      order)
win.asm_sketch.action("end", -1)
pump()
check("back to the end: cut again",
      abs(kernel.volume(low.shape) - (FULL - cut_area * 6)) < 1e-3)

print("suppressed in one representation only")
from inventcraft.core import asmtools  # noqa: E402
asmtools.capture(doc, "Open")
win.asm_sketch.action("suppress", cut.id)
pump()
check("suppressed: the plates whole", abs(kernel.volume(low.shape) - FULL)
      < 1e-3)
asmtools.capture(doc, "Open")
asmtools.activate(doc, asmtools.MASTER)
doc.rebuild()
check("the Master keeps it", not cut.suppressed
      and abs(kernel.volume(doc.occurrences[0].shape) - (FULL - cut_area * 6))
      < 1e-3)
asmtools.activate(doc, "Open")
check("Open has it off", cut.suppressed)
asmtools.activate(doc, asmtools.MASTER)
doc.rebuild()
win.assembly_ui.rebuild()
pump()

print("Hole at its point, through whatever it meets")
dialog = win.asm_sketch.hole()
check("the sketch's hole dialog", type(dialog).__name__ == "SketchHoleDialog",
      type(dialog).__name__)
dialog.diameter.setText("6")
dialog._ok()
pump()
hole = math.pi * 9 * 6
check("drilled through both", abs(kernel.volume(high.shape) - (
    FULL - cut_area * 6 - hole)) < 1e-3 and abs(kernel.volume(
        low.shape) - (FULL - cut_area * 6 - hole)) < 1e-3,
    (kernel.volume(low.shape), kernel.volume(high.shape)))
check("the plate's file is untouched", open(plate, "rb").read()
      == plate_bytes)

print("edit the sketch: the rectangle twice as wide")
win.asm_sketch.action("edit", doc.sketches[0].id)
pump()
sk = win.editor.sketch
xs = sorted({round(p.x, 6) for p in sk.points.values() if not p.origin})
for p in sk.points.values():
    if abs(p.x - 30) < 1e-6:
        p.x = 50.0
win.finish_sketch()
pump()
check("the cut follows it", abs(kernel.volume(low.shape) - (
    FULL - 40 * 15 * 6 - hole)) < 1e-3, kernel.volume(low.shape))

print("Undo")
win.undo()
pump()
check("the narrow cut back", abs(kernel.volume(win.assembly.occurrences[0]
                                             .shape) - (FULL - cut_area * 6
                                                        - hole))
      < 1e-3, kernel.volume(win.assembly.occurrences[0].shape))
win.redo()
pump()

print("save and open again")
win.save_document()
again = AssemblyDocument()
from inventcraft.core import assembly as assembly_core  # noqa: E402
again = assembly_core.open_any(path)
again.rebuild()
check("the sketch and both cuts read back",
      [s.name for s in again.sketches] == ["Sketch1"]
      and sorted(c.kind for c in again.cuts) == ["extrude", "sketch_holes"],
      ([s.name for s in again.sketches], [c.kind for c in again.cuts]))

print("a sketch on a component's face")
from OCP.TopoDS import TopoDS  # noqa: E402
doc = win.assembly
top = doc.occurrences[1]
placed = top.placed()
face = max(kernel.faces(placed), key=lambda f: kernel.shape_centre(f)[2])
win.asm_sketch.start()
win.viewport.selected_component_shapes = lambda: [(top.id, face)]
win._on_viewport_selection()
del win.viewport.selected_component_shapes
pump()
check("the sketcher opens on the top face, 16 up",
      win.editor.active and abs(win.editor.sketch.plane.origin[2] - 16.0)
      < 1e-6 and win.editor.sketch.plane.normal[2] > 0.99,
      win.editor.sketch.plane.origin if win.editor.active else None)
win.editor.sketch.add_point(5, 5)
win.finish_sketch()
pump()
check("a second sketch, Sketch2", [s.name for s in doc.sketches]
      == ["Sketch1", "Sketch2"], [s.name for s in doc.sketches])
check("the component picks are back to normal",
      win.viewport.selection_mode == "assembly"
      and win.viewport.component_freely_movable is not None)

print("delete the sketch")
doc = win.assembly
win.asm_sketch.delete(doc.sketches[0].id)
pump()
check("the sketch and what was cut from it are gone",
      [s.name for s in doc.sketches] == ["Sketch2"] and not doc.cuts,
      (doc.sketches, doc.cuts))
check("the plates whole again",
      abs(kernel.volume(doc.occurrences[0].shape) - FULL) < 1e-3)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
