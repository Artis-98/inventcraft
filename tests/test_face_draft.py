"""Draft, against what Inventor 2027 makes of the same 60 x 40 x 20 block."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel, rescale  # noqa: E402
from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.facedraft import FaceDraftFeature  # noqa: E402
from inventcraft.core.naming import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def block(doc=None):
    doc = doc or Document()
    made = F.PrimitiveFeature()
    made.kind, made.a, made.b, made.c = "box", "60", "40", "20"
    doc.add_feature(made)
    doc.rebuild()
    x, y, z = kernel.bounding_box(doc.shape)[:3]
    made.origin = tuple(str(round(-v, 6)) for v in (x, y, z))
    doc.rebuild()
    return doc


def refs(doc, kind, test):
    out = RefSet()
    pool = kernel.edges if kind == "edge" else kernel.faces
    out.capture_from(doc.shape, kind, [s for s in pool(doc.shape)
                                       if test(s)])
    return out


def add(doc, made, **fields):
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def is_(doc, name, want, made):
    got = kernel.volume(doc.shape)
    check(name, not made.error and abs(got - want) < 0.02,
          (made.error, got, want))


def normal(face):
    return kernel.face_normal(face) or (0.0, 0.0, 0.0)


def wall(face):
    return abs(normal(face)[2]) < 1e-6


def right(face):
    return normal(face)[0] > 0.99


def top(face):
    return normal(face)[2] > 0.99


def upright(edge):
    a, b = kernel.edge_ends(edge)
    return abs(a[2] - b[2]) > 1


def low(edge):
    return all(abs(p[2]) < 1e-6 for p in kernel.edge_ends(edge))


def rounded():
    doc = block()
    add(doc, F.FilletFeature(), refs=refs(doc, "edge", upright), radius="5")
    return doc


def level(doc, height):
    return add(doc, F.WorkPlaneFeature(), base="XY", offset=str(height)).name


print("a fixed plane")
for name, want, picked, height, more in (
        ("four walls from the bottom", 45932.99, wall, 0, {}),
        ("pulled the other way", 50125.61, wall, 0, {"flip": True}),
        ("from the middle", 48007.32, wall, 10, {}),
        ("from the top", 50125.61, wall, 20, {}),
        ("one wall", 47580.74, right, 0, {}),
        ("a negative angle adds", 50125.61, wall, 0, {"angle": "-3"})):
    doc = block()
    if height:
        more = dict(more, plane=level(doc, height))
    is_(doc, name, want, add(doc, FaceDraftFeature(), **dict(
        {"angle": "3", "faces": refs(doc, "face", picked)}, **more)))

doc = rounded()
is_(doc, "a wall between rounds leans alone", 47151.24, add(
    doc, FaceDraftFeature(), angle="3", faces=refs(doc, "face", right)))
doc = rounded()
is_(doc, "all of them, rounds and walls", 45587.47, add(
    doc, FaceDraftFeature(), angle="3",
    faces=refs(doc, "face", lambda f: kernel.face_normal(f) is None
               or wall(f))))

print("fixed edges")
doc = block()
is_(doc, "the walls turn about them", 45932.99, add(
    doc, FaceDraftFeature(), angle="3", mode="edge",
    edges=refs(doc, "edge", low)))
doc = block()
made = add(doc, FaceDraftFeature(), mode="edge",
           edges=refs(doc, "edge", upright))
check("an edge along the pull is refused", "square to the pull"
      in str(made.error), made.error)

print("both sides of the parting plane")
doc = block()
made = add(doc, FaceDraftFeature(), angle="3", both=True,
           plane=level(doc, 10), faces=refs(doc, "face", wall))
# each half is a 10 mm slab leaned from its foot
t = math.tan(math.radians(3))
half = sum((60 - 2 * t * (z + .5)) * (40 - 2 * t * (z + .5))
           for z in range(10))
check("each half leans away from it", not made.error and abs(
    kernel.volume(doc.shape) - 2 * half) < 0.5,
    (made.error, kernel.volume(doc.shape), 2 * half))
check("and it is still one solid", len(kernel.explore(
    doc.shape, kernel.TopAbs_SOLID)) == 1)
said = made.to_dict()
check("saved with it", said.get("both") is True)
back = Document.from_dict(doc.to_dict()) if hasattr(
    Document, "from_dict") else None
if back is not None:
    back.rebuild()
    check("opened again it is the same", abs(kernel.volume(
        back.shape) - kernel.volume(doc.shape)) < 1e-3)

print("what cannot be")
doc = block()
made = add(doc, FaceDraftFeature(), angle="0",
           faces=refs(doc, "face", wall))
check("no angle", "zero" in str(made.error), made.error)
doc = block()
made = add(doc, FaceDraftFeature(), faces=refs(doc, "face", top))
check("a face square to the pull", bool(made.error), made.error)

print("the window")
check("the angles are no lengths, to grow when the part's units change",
      not rescale.length_attrs("face_draft"),
      rescale.length_attrs("face_draft"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win.new_document(prompt=False)
block(win.document)
pump()
win.new_feature(FaceDraftFeature)
pump()
d = win._active_dialog
check("opens with the faces to pick", d is not None and d.faces.picking)
check("  only what a fixed plane needs", d.faces.isVisibleTo(d)
      and not d.edges.isVisibleTo(d) and not d.angle2.isVisibleTo(d))
d.faces.on_view([f for f in kernel.faces(win.document.shape) if wall(f)])
d.angle.set_text("3")
d.preview()
pump()
check("four faces taken", len(d.feature.faces) == 4, len(d.feature.faces))
check("the preview leans them", abs(kernel.volume(
    win.document.shape) - 45932.99) < .02, kernel.volume(win.document.shape))
d.sides.set_value("both")
d._sync()
check("both sides asks for the other angle", d.angle2.isVisibleTo(d))
d.sides.set_value("one")
d.commit()
pump()
made = win.document.features[-1]
check("OK keeps it", isinstance(made, FaceDraftFeature)
      and abs(kernel.volume(win.document.shape) - 45932.99) < .02)
win.edit_feature(made.id)
pump()
d = win._active_dialog
check("opened again it is as it was", d.angle.text() == "3"
      and len(d.feature.faces) == 4)
d.cancel()
pump()
names = [b.toolTip() for b in win.findChildren(QtWidgets.QToolButton)]
check("a button in the ribbon", any("moulded part" in n for n in names))

print()
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
