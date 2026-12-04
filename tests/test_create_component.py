"""Create Component, as Inventor's Create In-Place Component (GitHub #32):

* named and saved beside the assembly, then a click on a flat face of a
  part, or on an origin plane, for its first sketch;
* placed with its XY plane on that face, held there by a Flush, and opened
  in place with the sketch started, the rest of the assembly round it;
* sketched and extruded there, and back up it sits on the face it was
  made on; on the assembly's own plane it is grounded instead.
"""
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.core import constraints3d, kernel                   # noqa: E402
from inventcraft.core.features import ExtrudeFeature                 # noqa: E402
from inventcraft.ui import assembly_ui                               # noqa: E402
from inventcraft.ui.main_window import MainWindow                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_create_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=600):
    clock = QtCore.QElapsedTimer()
    clock.start()
    while clock.elapsed() < ms:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


cart = os.path.join(WORK, "cart")
shutil.copytree(os.path.join(REPO, "examples", "weld-cart"), cart)
win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(os.path.join(cart, "Welding Cart.icasm"))
settle(3000)
ctrl = win.assembly_ui
asm = win.assembly
count = len(asm.occurrences)

print("the dialog")
dialog = assembly_ui.CreateComponentDialog(win, asm)
check("a free name, beside the assembly",
      dialog.path() == os.path.join(cart, "Part1.icpart"), dialog.path())
dialog.name.setText("Bracket")
dialog._ok()
check("accepted", dialog.result() == QtWidgets.QDialog.Accepted)

print("a flat face clicked")
host = next(o for o in asm.occurrences if o.shape is not None)
face = None
for f in kernel.faces(host.shape):
    attached = asm.attach(host, "face", f)
    if attached is not None and attached.frame.kind == constraints3d.PLANE:
        face, target = f, attached
        break
check("found a flat face to make it on", face is not None)
ctrl._pending_create = os.path.join(cart, "Bracket.icpart")
win.viewport.picked_plane = lambda: None
win.viewport.selected_component_shapes = lambda: [
    (host.id, face.Moved(host.placement.location()))]
ctrl.on_selection()
del win.viewport.picked_plane
del win.viewport.selected_component_shapes
settle(1500)
check("the part file is made", os.path.isfile(
    os.path.join(cart, "Bracket.icpart")))
check("placed in the assembly", len(asm.occurrences) == count + 1)
new = asm.occurrences[-1]
flush = [c for c in asm.constraints
         if c.kind == constraints3d.FLUSH and c.uses(new.id)]
check("flush to the face it was made on, and not grounded",
      len(flush) == 1 and flush[0].a.occurrence == host.id
      and not new.grounded)
frame = target.frame
on = host.placement.apply_point(frame.origin)
n = host.placement.apply_direction(frame.direction)
z = new.placement.apply_direction((0.0, 0.0, 1.0))
o = new.placement.apply_point((0.0, 0.0, 0.0))
check("its XY plane on the face, facing out of it",
      sum(z[k] * n[k] for k in range(3)) > 0.999
      and abs(sum((o[k] - on[k]) * n[k] for k in range(3))) < 1e-6,
      (z, n))
check("opened in place", bool(win.in_place) and win.in_part
      and os.path.basename(win.document.path) == "Bracket.icpart")
check("with a sketch started on its XY plane",
      win.editor.active and abs(win.editor.sketch.plane.normal[2] - 1.0)
      < 1e-9)

print("sketched and extruded there")
sk = win.editor.sketch
win.editor.begin_change()
sk.add_rectangle((0.0, 0.0), (40.0, 25.0))
win.editor._touch()
win.finish_sketch()
settle(500)
part = win.document
sketch_feature = part.features[-1]
part.push_undo()
part.add_feature(ExtrudeFeature(sketch_id=sketch_feature.id, distance="6"))
win.rebuild()
settle(500)
check("the part has a body", part.shape is not None)
win.finish_in_place()
settle(1500)
check("back in the assembly", win.in_assembly)
new = win.assembly.occurrence(new.id)
check("the new part is drawn there", new.shape is not None)
box = kernel.bounding_box(new.placed())
low = min(sum(c * n[k] for k, c in enumerate(corner))
          for corner in ((box[0], box[1], box[2]), (box[3], box[4], box[5])))
plane_d = sum(on[k] * n[k] for k in range(3))
check("and it stands on the face", abs(
    min(sum(c * n[k] for k, c in enumerate(kernel.shape_centre(f)))
        for f in kernel.faces(new.placed())) - plane_d) < 1e-3)
win.save_document()
settle(500)

print("on the assembly's own plane")
ctrl._pending_create = os.path.join(cart, "Plate.icpart")
win.viewport.picked_plane = lambda: "XZ"
ctrl.on_selection()
del win.viewport.picked_plane
settle(1500)
plate = win.assembly.occurrences[-1] if not win.in_place else None
if win.in_place:
    win.finish_sketch()
    settle(300)
    win.finish_in_place()
    settle(1000)
plate = win.assembly.occurrences[-1]
check("placed on it and grounded", plate.grounded and plate.label.startswith(
    "Plate"), (plate.label, plate.grounded))
y = plate.placement.apply_direction((0.0, 0.0, 1.0))
check("its XY on the assembly's XZ", abs(abs(y[1]) - 1.0) < 1e-9, y)

print("Esc while waiting")
ctrl._pending_create = os.path.join(cart, "Never.icpart")
check("cancels it", ctrl.on_escape() and ctrl._pending_create is None
      and not os.path.exists(os.path.join(cart, "Never.icpart")))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
