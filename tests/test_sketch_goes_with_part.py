"""A part's sketch shown in an assembly goes where the part goes: dragged,
let go, undone and pulled apart (run hidden)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,            # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch         # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=15):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp(prefix="ic_goes_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
sketch = Sketch(STANDARD_PLANES["XY"])
sketch.add_circle((10, 10), 30)
part.add_feature(SketchFeature(sketch=sketch))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))

win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
pump()
ui, vp = win.assembly_ui, win.viewport
ui.place_library_file(path)
ui.place_library_file(path)
pump()
doc = ui.document
occ = doc.occurrences[-1]
occ.grounded = False
ui.show_components(keep_camera=True)


def middle(oid):
    """Where the middle of its circle is drawn now."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.TopLoc import TopLoc_Location
    ais = vp._sketches_by_id[oid][0]
    box = Bnd_Box()
    at = TopLoc_Location(ais.LocalTransformation())
    BRepBndLib.AddOptimal_s(ais.Shape().Moved(at), box, False, False)
    a, b, c, d, e, f = box.Get()
    return tuple(round(v, 3) for v in ((a + d) / 2, (b + e) / 2, (c + f) / 2))


def wanted(o, extra=(0, 0, 0)):
    return tuple(round(p + q + r, 3) for p, q, r in
                 zip(o.placement.position, (10, 10, 0), extra))


check("each part has its sketch", len(vp._sketches_by_id) == 2,
      vp._sketches_by_id)
other = middle(doc.occurrences[0].id)
check("drawn where the part is", middle(occ.id) == wanted(occ),
      (middle(occ.id), wanted(occ)))
home = middle(occ.id)
ui._drag_started(occ.id)
ui._drag_moved((40.0, 15.0, 0.0))
ui._drag_moved((10.0, 0.0, 5.0))
check("dragged, it goes along", middle(occ.id) == wanted(occ)
      and middle(occ.id) != home, (middle(occ.id), wanted(occ)))
ui._drag_finished()
pump()
check("and is there once let go", middle(occ.id) == wanted(occ),
      (middle(occ.id), wanted(occ)))
check("the other part's stays", middle(doc.occurrences[0].id) == other)
ui._drag_started(occ.id)
ui._drag_moved((0.0, -30.0, 0.0))
ui._drag_finished()
pump()
check("a second drag too", middle(occ.id) == wanted(occ),
      (middle(occ.id), wanted(occ)))
win.undo()
pump()
occ = doc.occurrence(occ.id)
check("and undone", middle(occ.id) == wanted(occ),
      (middle(occ.id), wanted(occ)))

print("pulled apart")
from inventcraft.core import explode                               # noqa: E402

view = explode.auto_explode(doc, "Auto")
if view not in explode.views_of(doc):
    doc.exploded = [view]
ui.explode.name = view.name
ui.show_components(keep_camera=True)
for o in doc.occurrences:
    trsf = view.transforms(None).get(o.id)
    by = (0, 0, 0)
    if trsf is not None:
        place = explode.trsf_of(trsf).TranslationPart()
        by = (place.X(), place.Y(), place.Z())
    check("component %d's sketch goes with it" % o.id,
          middle(o.id) == wanted(o, by), (middle(o.id), wanted(o, by)))
check("and something did move", bool(view.transforms(None)))

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
