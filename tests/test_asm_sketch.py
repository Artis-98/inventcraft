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
check("it is in the tree", rows == ["Sketch1"], rows)
check("its lines are drawn", len(win.asm_sketch.lines()) == 1)

print("Extrude cuts its rectangle through both plates")
dialog = win.asm_sketch.extrude()
check("the dialog opens", dialog is not None)
dialog._ok()
pump()
cut_area = 20 * 15
check("both plates cut, through all",
      abs(kernel.volume(low.shape) - (FULL - cut_area * 6)) < 1e-3
      and abs(kernel.volume(high.shape) - (FULL - cut_area * 6)) < 1e-3,
      (kernel.volume(low.shape), kernel.volume(high.shape)))

print("Hole at its point, the top plate only")
dialog = win.asm_sketch.hole()
check("the sketch's hole dialog", type(dialog).__name__ == "SketchHoleDialog",
      type(dialog).__name__)
dialog.diameter.setText("6")
for i in range(dialog.target_list.count()):
    item = dialog.target_list.item(i)
    item.setCheckState(QtCore.Qt.Checked if item.data(QtCore.Qt.UserRole)
                       == high.id else QtCore.Qt.Unchecked)
dialog._ok()
pump()
hole = math.pi * 9 * 6
check("drilled in the top plate", abs(kernel.volume(high.shape) - (
    FULL - cut_area * 6 - hole)) < 1e-3, kernel.volume(high.shape))
check("not in the bottom one", abs(kernel.volume(low.shape) - (
    FULL - cut_area * 6)) < 1e-3, kernel.volume(low.shape))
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
    FULL - 40 * 15 * 6)) < 1e-3, kernel.volume(low.shape))

print("Undo")
win.undo()
pump()
check("the narrow cut back", abs(kernel.volume(win.assembly.occurrences[0]
                                             .shape) - (FULL - cut_area * 6))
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
