"""A sweep that opens, closes or turns along its path, or keeps facing the
way it was drawn: against what Inventor 2027 makes of the same sketches."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, modelparams, rescale, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def swept(doc=None, path="straight", shape="square", **fields):
    """A 10 mm profile up 30, on round a 20 mm quarter or off a corner."""
    doc = doc or Document()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0)))
    if shape == "circle":
        drawn.sketch.add_circle((0, 0), 5)
    elif shape == "holes":
        drawn.sketch.add_rectangle((-8, -5), (8, 5))
        drawn.sketch.add_circle((4, 0), 2)
        drawn.sketch.add_circle((-4, 0), 2)
    else:
        drawn.sketch.add_rectangle((-5, -5), (5, 5))
    doc.add_feature(drawn)
    way = F.SketchFeature()
    way.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 0), (0, -1, 0), (1, 0, 0)))
    way.sketch.add_line((0, 0), (0, 30))
    if path == "arc":
        way.sketch.add_arc((20, 30), 20, math.pi / 2, math.pi)
    elif path == "corner":
        way.sketch.add_line((0, 30), (30, 30))
    doc.add_feature(way)
    made = F.SweepFeature()
    made.sketch_id, made.path_id = drawn.id, way.id
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


def off(doc, wanted):
    """How far a volume is from Inventor's, as a part of it."""
    return abs(kernel.volume(doc.shape) - wanted) / wanted \
        if doc.shape is not None else 1.0


for path, shape, taper, twist, wanted in (
        ("straight", "square", "3", "0", 4042.22),
        ("straight", "square", "-3", "0", 2155.54),
        ("straight", "square", "15", "0", 10407.77),
        ("straight", "circle", "3", "0", 3174.75),
        ("arc", "square", "3", "0", 10943.69),
        ("arc", "square", "-3", "0", 3036.36),
        ("arc", "circle", "3", "0", 8595.00),
        ("arc", "circle", "-3", "0", 2384.77),
        ("straight", "square", "0", "90", 3000.0),
        ("straight", "square", "0", "360", 3000.0),
        ("arc", "square", "0", "90", 6141.59),
        ("arc", "square", "0", "-45", 6141.59),
        ("straight", "square", "3", "90", 4042.44)):
    doc, made = swept(path=path, shape=shape, taper=taper, twist=twist)
    check("as Inventor: %s, %s, taper %s, twist %s"
          % (shape, path, taper, twist),
          not made.error and kernel.is_valid(doc.shape)
          and off(doc, wanted) < 1e-4,
          (made.error, doc.shape and kernel.volume(doc.shape)))

doc, made = swept(taper="3")
box = kernel.bounding_box(doc.shape)
check("a taper above 0 opens", abs(box[3] - 6.57) < 0.01, box)
doc, made = swept(twist="45")
top = [f for f in kernel.faces(doc.shape)
       if abs(kernel.shape_centre(f)[2] - 30) < 1e-6]
box = kernel.bounding_box(top[0])
check("the far end is turned by the whole twist",
      abs(box[3] - 5 * math.sqrt(2)) < 0.01, box)

doc, made = swept(path="arc", orientation="parallel")
check("as Inventor: a fixed profile faces the same way all along",
      not made.error and off(doc, 5000.0) < 1e-5
      and abs(kernel.bounding_box(doc.shape)[3] - 25.0) < 1e-3, made.error)
doc, made = swept(path="corner", orientation="parallel")
check("and is refused round a sharp corner, as Inventor refuses it",
      "corners" in str(made.error), made.error)
doc, made = swept(path="corner", twist="90")
check("a twist too", "corners" in str(made.error), made.error)
doc, made = swept(taper="-15")
check("a taper that closes before the end is refused", made.error != "",
      made.error)

ring = 160 - 8 * math.pi
doc, made = swept(path="arc", shape="holes", twist="90")
check("holes turn with it", not made.error and len(kernel.faces(doc.shape))
      == 8 and off(doc, ring * (30 + 10 * math.pi)) < 1e-4, made.error)
lean = math.tan(math.radians(1))
whole = sum((16 + 2 * lean * s) * (10 + 2 * lean * s)
            - 2 * math.pi * (2 - lean * s) ** 2
            for s in (30 * (i + 0.5) / 2000 for i in range(2000))) * 30 / 2000
doc, made = swept(shape="holes", taper="1")
check("and close as the outside opens",
      not made.error and off(doc, whole) < 1e-4, made.error)

doc, made = swept()
check("the file says nothing new of a plain one", not
      {"orientation", "taper", "twist"} & set(made.field_dict())
      and not modelparams.feature_fields(made))
doc, made = swept(taper="3", twist="90")
again = F.SweepFeature()
again.load_fields(made.field_dict())
check("and keeps what one was given",
      (again.taper, again.twist, again.orientation) == ("3", "90", "follow"))
check("both are parameters of the model", [row[0] for row in
      modelparams.feature_fields(made)] == ["taper", "twist"])
check("neither is a length, to grow when the part's units change",
      not rescale.length_attrs("sweep"), rescale.length_attrs("sweep"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def settle():
    for _ in range(20):
        app.processEvents()


settle()
win.new_document(prompt=False)
doc, made = swept(win.document, path="arc")
settle()
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("Sweep asks for a taper and a twist", dlg.taper.isVisibleTo(dlg)
      and dlg.twist.isVisibleTo(dlg))
dlg.orientation.setCurrentIndex(dlg.orientation.findData("parallel"))
settle()
check("which a fixed profile has not", not dlg.taper.isVisibleTo(dlg)
      and not dlg.twist.isVisibleTo(dlg))
dlg.orientation.setCurrentIndex(dlg.orientation.findData("follow"))
dlg.taper.set_text("3")
dlg.commit()
settle()
check("and makes it", not made.error and off(doc, 10943.69) < 1e-4,
      made.error)
win.edit_feature(made.id)
settle()
dlg = win._active_dialog
check("which it still is when opened again",
      dlg.taper.text().split()[0] == "3", dlg.taper.text())
dlg.cancel()


# whichever way the path was drawn, it leaves the profile
def along(draw, **fields):
    doc = Document()
    drawn = F.SketchFeature()
    drawn.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 0), (0, 0, 1), (1, 0, 0)))
    drawn.sketch.add_rectangle((-5, -5), (5, 5))
    doc.add_feature(drawn)
    way = F.SketchFeature()
    way.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, 0), (0, -1, 0), (1, 0, 0)))
    draw(way.sketch)
    doc.add_feature(way)
    made = F.SweepFeature()
    made.sketch_id, made.path_id = drawn.id, way.id
    for key, value in fields.items():
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


for fields in ({"taper": "3"}, {"twist": "90"}):
    doc, made = along(lambda s: s.add_line((0, 0), (0, 30)), **fields)
    back, turned = along(lambda s: s.add_line((0, 30), (0, 0)), **fields)
    check("a path drawn towards the profile is the same sweep, %s" % fields,
          not turned.error and all(abs(a - b) < 1e-3 for a, b in zip(
              kernel.bounding_box(doc.shape),
              kernel.bounding_box(back.shape))),
          (turned.error, kernel.bounding_box(back.shape)))
    doc, made = along(lambda s: s.add_line((0, -10), (0, 30)), **fields)
    check("and one that runs through the profile is refused, %s" % fields,
          "runs through it" in made.error, made.error)
# a circle starts at its own right, here across from the profile
doc, made = along(lambda s: s.add_circle((40, 0), 40), twist="90")
check("a closed path is walked from the profile",
      not made.error and off(doc, 8000 * math.pi) < 1e-3,
      (made.error, doc.shape and kernel.volume(doc.shape)))

print("\n%s" % ("all passed" if not FAILS else "%d failed: %s" % (
    len(FAILS), ", ".join(FAILS))))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
