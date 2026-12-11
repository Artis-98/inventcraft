"""Extrude To Next stopping at another part, edited in place (GitHub #49).

A post stands under a plate.  The post is edited in place, and its
extrusion runs To the plate's underside, picked in the view where the
plate is ghosted round the post.  The assembly ties the two: the plate
goes up and the post grows to meet it.  Saved and opened on its own the
post keeps the length it last had.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    ExtrudeFeature, PrimitiveFeature, ProfileSelection, SketchFeature,
)
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_extrude_next_other_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


plate_doc = Document()
slab = PrimitiveFeature()
slab.kind = "box"
slab.a, slab.b, slab.c = "80", "60", "6"
plate_doc.add_feature(slab)
plate_doc.rebuild()
plate = plate_doc.save(os.path.join(WORK, "plate.icpart"))

post_doc = Document()
foot = PrimitiveFeature()
foot.kind = "box"
foot.a, foot.b, foot.c = "20", "20", "5"
post_doc.add_feature(foot)
ring = SketchFeature()
ring.sketch = Sketch(SketchPlane((0, 0, 5), (0, 0, 1), (1, 0, 0), "Top"),
                     "Ring")
ring.sketch.add_circle((10, 10), 4)
post_doc.add_feature(ring)
post_doc.rebuild()
post = post_doc.save(os.path.join(WORK, "post.icpart"))

asm = AssemblyDocument()
first = asm.place(plate)
second = asm.place(post)
second.grounded = True
first.grounded = False
first.placement.position = [0.0, 0.0, 40.0]
path = asm.save(os.path.join(WORK, "stand.icasm"))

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
plate_occ, post_occ = doc.occurrences
win.edit_in_place(post_occ.id)
pump()

print("the dialog, in place")
win.new_feature(ExtrudeFeature)
pump()
dialog = win._active_dialog
check("an Extrude dialog is open", dialog is not None
      and hasattr(dialog, "next_others"), dialog)
if dialog is not None and hasattr(dialog, "next_others"):
    dialog.extent.setCurrentIndex(dialog.extent.findData("to_next"))
    pump()
    check("To Next offers Stop at Other Parts, ticked",
          dialog.next_others.isVisibleTo(dialog)
          and dialog.next_others.isChecked())
    dialog.extent.setCurrentIndex(dialog.extent.findData("distance"))
    pump()
    check("a distance does not", not dialog.next_others.isVisibleTo(dialog))
    dialog.cancel()
    pump()

print("To Next, stopping at the parts round it")
part = win.document
grow = ExtrudeFeature()
grow.sketch_id = ring.id
grow.profiles = ProfileSelection()
grow.profiles.add(ring.id, kernel.sketch_regions(
    part.feature(ring.id).sketch)[0]["centre"])
grow.extent = "to_next"
grow.next_others = True
win.collect_next_obstacles(grow)
check("the plate kept as what it may stop at", bool(grow.next_outside))
part.add_feature(grow)
win.rebuild()
win._link_outside(grow.id)
pump()
check("no error", not grow.error, grow.error)
volume = lambda d: kernel.volume(d.shape)        # noqa: E731
expect = 20 * 20 * 5 + math.pi * 16 * 35
check("the post runs up to the plate", abs(volume(part) - expect) < 1.0,
      (volume(part), expect))
check("one link, for To Next",
      [(l.kind, l.feature) for l in doc.adaptive] == [("next", grow.id)],
      [(l.kind, l.feature) for l in doc.adaptive])
win.finish_in_place()
pump()

print("the plate goes up 10")
plate_occ.placement.position = [0.0, 0.0, 50.0]
win.assembly_ui.rebuild()
pump()
held = win._in_place_document(post)
expect = 20 * 20 * 5 + math.pi * 16 * 45
check("the post grows to meet it", abs(volume(held) - expect) < 1.0,
      (volume(held), expect))

print("the plate slides off to the side")
plate_occ.placement.position = [200.0, 0.0, 50.0]
win.assembly_ui.rebuild()
pump()
check("nothing in the way: it says so, and keeps the part",
      bool(held.feature(grow.id).error), held.feature(grow.id).error)
plate_occ.placement.position = [0.0, 0.0, 50.0]
win.assembly_ui.rebuild()
pump()
check("back over it, it reaches it again",
      abs(volume(held) - expect) < 1.0 and not held.feature(grow.id).error,
      volume(held))

print("saved, and opened on its own")
held.save(post)
from inventcraft.core import assembly as assembly_core  # noqa: E402
alone = assembly_core.open_any(post)
alone.rebuild()
check("the post keeps its length", abs(volume(alone) - expect) < 1.0,
      volume(alone))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
