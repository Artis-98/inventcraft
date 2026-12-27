"""Extrude, Revolve and Hole where they parted from Inventor, measured there.

Through All went both ways whatever the direction; a cut that met no
material said nothing; a taper only counted for a distance one way; and a
counterbore no wider than its hole, or a turn past 360 degrees, was built
as something else.  The volumes here are Inventor 2027's for the same part.
"""
import itertools
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                  # noqa: E402

from inventcraft.core import kernel                            # noqa: E402
from inventcraft.core.document import Document                 # noqa: E402
from inventcraft.core.features import (                        # noqa: E402
    CUT, ExtrudeFeature, HoleFeature, RevolveFeature, SketchFeature)
from inventcraft.core.naming import RefSet                     # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def sketch(doc, z, *rects, points=()):
    f = SketchFeature()
    f.sketch = Sketch(SketchPlane((0, 0, z), (0, 0, 1), (1, 0, 0)))
    for a, b in rects:
        f.sketch.add_rectangle(a, b)
    for p in points:
        f.sketch.add_circle(p, 1)
    doc.add_feature(f)
    return f


def add(doc, kind, sk, **fields):
    f = kind()
    f.sketch_id = sk.id
    for key, value in fields.items():
        # setattr would take a field that is not there
        if key not in ("one_way", "tapers"):
            assert hasattr(f, key), key
        setattr(f, key, value)
    doc.add_feature(f)
    return f


def plate():
    """60 x 40 x 20: 48000."""
    doc = Document()
    add(doc, ExtrudeFeature, sketch(doc, 0, ((0, 0), (60, 40))),
        distance="20")
    return doc


SQUARE = ((20, 10), (40, 30))


def cut(z, **fields):
    doc = plate()
    f = add(doc, ExtrudeFeature, sketch(doc, z, SQUARE), **fields)
    return doc, f, doc.rebuild()


def volume(doc):
    return kernel.volume(doc.shape) if doc.shape is not None else 0.0


def is_(name, doc, want):
    check(name, abs(volume(doc) - want) < 0.02, (volume(doc), want))


THROUGH = dict(extent="through_all", operation=CUT, one_way=True)

print("Through All goes the way it points")
is_("from the top, down", cut(20, reversed=True, **THROUGH)[0], 40000)
is_("from the middle it leaves the other half",
    cut(10, reversed=True, **THROUGH)[0], 44000)
is_("symmetric takes both", cut(10, extent="through_all",
                                operation=CUT)[0], 40000)
doc, f, report = cut(20, **THROUGH)
is_("up from the top there is nothing", doc, 48000)
check("and it says so", report.ok and len(report.warnings) == 1
      and "removes nothing" in report.warnings[0], report.warnings)
doc, f, report = cut(50, operation=CUT, distance="10")
check("so does a distance that stops short of the part", report.ok
      and any("removes nothing" in w for w in report.warnings),
      report.warnings)
check("and still does when nothing had to be built again",
      any("removes nothing" in w for w in doc.rebuild().warnings))
check("one that cuts says nothing",
      not cut(20, operation=CUT, distance="5", reversed=True)[2].warnings)

print("a taper counts for each of them")
is_("through all", cut(20, reversed=True, taper="5", **THROUGH)[0], 38518.54)
is_("the other lean", cut(20, reversed=True, taper="-5", **THROUGH)[0],
    41318.17)
is_("both ways, from the sketch", cut(
    10, extent="through_all", operation=CUT, taper="5")[0], 39279.68)
is_("a join down to the next face", cut(
    50, extent="to_next", reversed=True, taper="5")[0], 63425.15)
is_("a cut through the next material", cut(
    50, extent="to_next", reversed=True, taper="5", operation=CUT)[0],
    33400.57)
narrow = cut(50, extent="to_next", reversed=True, taper="-10")
check("sides that would meet far past the face do not stop it",
      narrow[2].ok and 48000 < volume(narrow[0]) < 60000, narrow[2].message)
for extend in (False, True):
    doc = plate()
    doc.rebuild()
    top = next(f for f in kernel.faces(doc.shape)
               if abs(kernel.shape_centre(f)[2] - 20) < 1e-6)
    ref = RefSet()
    ref.capture_from(doc.shape, "face", [top])
    add(doc, ExtrudeFeature, sketch(doc, 50, SQUARE), extent="to_plane",
        to_ref=ref, taper="5", extend_face=extend)
    doc.rebuild()
    is_("up to a face" + (", run out" if extend else ""), doc, 63425.15)
doc = Document()
f = add(doc, ExtrudeFeature, sketch(doc, 0, ((0, 0), (20, 10))),
        extent="symmetric", distance="10", taper="10")
doc.rebuild()
is_("symmetric leans each way from the sketch", doc, 2274.85)

print("a file from before keeps its shape")
data = f.field_dict()
data.pop("tapers", None)
f.load_fields(data)
doc.rebuild()
is_("its symmetric leans one way all along", doc, 2570.44)
check("and is saved as it was", "tapers" not in f.field_dict())
doc, f, _report = cut(10, extent="through_all", operation=CUT, taper="5")
data = f.field_dict()
for key in ("tapers", "one_way"):
    data.pop(key, None)
f.load_fields(data)
doc.rebuild()
is_("its Through All runs both ways, with no taper", doc, 40000)


def drilled(z, at=(30, 20), **fields):
    doc = plate()
    f = add(doc, HoleFeature, sketch(doc, z, points=[at]), diameter="10",
            **fields)
    return doc, f, doc.rebuild()


print("a hole")
is_("through, from the middle, one way", drilled(10, one_way=True)[0],
    47214.60)
is_("through both ways", drilled(10)[0], 46429.20)
doc, f, report = drilled(20, at=(90, 20), one_way=True)
check("beside the part says it removes nothing",
      any("removes nothing" in w for w in report.warnings), report.warnings)
doc, f, report = drilled(20, one_way=True, flip=True,
                         hole_type="counterbore", cb_diameter="18",
                         cb_depth="5")
is_("turned round on a face, from the far side with its head", doc, 45549.56)
for kind in ("counterbore", "countersink"):
    for wide in ("8", "10"):
        doc, f, report = drilled(20, hole_type=kind, cb_diameter=wide)
        check("a %s of %s on a hole of 10 is refused" % (kind, wide),
              not report.ok and "wider" in report.message, report.message)

print("a turn")
for angle, fine in (("360", True), ("400", False), ("-400", False)):
    doc = Document()
    add(doc, RevolveFeature, sketch(doc, 0, ((10, 0), (20, 10))), axis="Y",
        angle=angle)
    report = doc.rebuild()
    check("%s degrees %s" % (angle, "builds" if fine else "is refused"),
          report.ok == fine and (fine or "360" in report.message),
          report.message)

print("a file from before those were refused")


def older(doc, feature):
    """The same feature as an older file has it, built."""
    data = {k: v for k, v in feature.to_dict().items() if k != "strict"}
    feature.load_fields(data)
    report = doc.rebuild()
    return report, any("wider" in w or "360" in w for w in report.warnings)


doc, f, report = drilled(20, hole_type="counterbore", cb_diameter="8")
report, said = older(doc, f)
check("still builds with a small counterbore, and says so",
      report.ok and said, (report.message, report.warnings))
check("  and stays so when it is saved again", "strict" not in f.to_dict())
doc = Document()
f = add(doc, RevolveFeature, sketch(doc, 0, ((10, 0), (20, 10))), axis="Y",
        angle="400")
report, said = older(doc, f)
check("still builds past 360 degrees, and says so",
      report.ok and said, (report.message, report.warnings))

print("the windows")
from inventcraft.ui.dialogs import ExtrudeDialog, HoleDialog   # noqa: E402
from inventcraft.ui.main_window import MainWindow              # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
WORK = tempfile.mkdtemp(prefix="ic_extents_")
COUNT = itertools.count()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def opened(doc, feature, is_new=False):
    """The feature's window over that part, opened from its file."""
    path = os.path.join(WORK, "p%d.icpart" % next(COUNT))
    doc.save(path)
    win.open_path(path)
    pump()
    mine = win.document.feature(feature.id)
    dialog = (ExtrudeDialog if isinstance(mine, ExtrudeFeature)
              else HoleDialog)(win, mine, is_new)
    dialog.show()
    pump()
    return dialog, mine


def press(dialog, way):
    dialog.direction.set_value(way)
    dialog.direction.changed.emit(way)
    pump()


doc = cut(10, extent="through_all", operation=CUT)[0]
dialog, f = opened(doc, doc.features[-1])
check("a Through All from before opens as Symmetric",
      dialog.direction.value() == "symmetric")
dialog.store()
check("and stays both ways", f.extent == "through_all" and not f.one_way)
press(dialog, "flipped")
dialog.store()
check("Flipped is one way", f.one_way and f.reversed)
for mode, fine in (("distance", True), ("through_all", True),
                   ("to_next", True), ("to_plane", True),
                   ("from_to", False)):
    dialog.extent.setCurrentIndex(dialog.extent.findData(mode))
    pump()
    check("the taper is %s for %s" % ("there" if fine else "off", mode),
          dialog.taper.isEnabled() == fine)
dialog.extent.setCurrentIndex(dialog.extent.findData("distance"))
press(dialog, "asymmetric")
dialog.extent.setCurrentIndex(dialog.extent.findData("through_all"))
pump()
check("Through All does not stay Asymmetric",
      dialog.direction.value() == "default")
dialog.cancel()
pump()

old = plate()
f = add(old, ExtrudeFeature, sketch(old, 10, SQUARE), extent="through_all",
        operation=CUT, taper="5", tapers=False)
dialog, f = opened(old, f)
dialog.store()
check("a taper an old file kept unused is not brought to life",
      float(f.taper) == 0, f.taper)
dialog.cancel()
pump()
old = plate()
f = add(old, ExtrudeFeature, sketch(old, 20, SQUARE), extent="symmetric",
        taper="5", tapers=False)
dialog, f = opened(old, f)
dialog.store()
check("an old symmetric keeps its lean when only looked at", not f.tapers)
dialog.taper.set_text("6")
dialog.store()
check("until the taper is changed", f.tapers)
dialog.cancel()
pump()

doc, f, _report = drilled(10, flip=True)
dialog, f = opened(doc, f)
check("a hole from before opens as Symmetric",
      dialog.direction.value() == "symmetric")
dialog.store()
check("and keeps its side", f.flip and not f.one_way)
dialog.through.setChecked(False)
pump()
check("a blind one goes one way: the side it had",
      dialog.direction.value() == "flipped"
      and not dialog.direction._buttons["symmetric"].isEnabled())
dialog.cancel()
pump()
doc, f, _report = drilled(10)
dialog, f = opened(doc, f, True)
dialog.store()
check("a new hole goes one way", f.one_way and not f.flip)
dialog.cancel()
pump()

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.stdout.flush()
    os._exit(1)
print("all good")
sys.stdout.flush()
os._exit(0)
