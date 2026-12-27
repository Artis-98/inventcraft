"""Faces moved, turned, taken away or put on a plane, and the faces round
them following, as in Inventor.

The volumes are the ones Inventor 2027 gives for the same block and the same
move: a side with a fillet on it, one wall of a pocket, the floor of a blind
hole, a pocket with leaning walls. Then a file from before, which keeps its
shape, and a face pulled by a distance, which stays a solid.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # noqa: E402
from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # noqa: E402
from OCP.gp import gp_Pnt  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, sketch  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.naming import RefSet  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %r" % (extra,)))
    if not cond:
        FAILS.append(name)


def draw(doc, z, distance, op=F.JOIN, back=False, box=None, ring=None,
         taper="0"):
    f = F.SketchFeature()
    f.sketch = sketch.Sketch(
        sketch.SketchPlane((0, 0, z), (0, 0, 1), (1, 0, 0)))
    if ring:
        f.sketch.add_circle(ring[:2], ring[2])
    else:
        f.sketch.add_rectangle(box[:2], box[2:])
    doc.add_feature(f)
    e = F.ExtrudeFeature()
    e.sketch_id, e.distance, e.operation = f.id, str(distance), op
    e.reversed, e.taper = back, taper
    doc.add_feature(e)
    doc.rebuild()
    assert not e.error, e.error


def rounded(doc, radius, wanted):
    f = F.FilletFeature()
    f.radius = str(radius)
    picked = []
    for edge in kernel.edges(doc.shape):
        b = kernel.exact_bounding_box(edge)
        if wanted(b[:3], b[3:]):
            picked.append(edge)
    f.refs = RefSet()
    f.refs.capture_from(doc.shape, "edge", picked)
    doc.add_feature(f)
    doc.rebuild()
    assert picked and not f.error, f.error


def near(a, b):
    return abs(a - b) < 1e-3


def block(kind=""):
    """60 x 40 x 20, with one thing on it."""
    doc = Document()
    draw(doc, 0, 20, box=(0, 0, 60, 40))
    if kind.startswith("hole"):
        draw(doc, 20, 20, F.CUT, True, ring=(20, 20, 5))
    if kind == "blind":
        draw(doc, 20, 10, F.CUT, True, ring=(20, 20, 5))
    if kind.startswith("pocket"):
        draw(doc, 20, 10, F.CUT, True, box=(20, 10, 40, 30))
    if kind == "leaning":
        draw(doc, 20, 10, F.CUT, True, box=(20, 10, 40, 30), taper="-5")
    if kind == "boss":
        draw(doc, 20, 10, box=(20, 10, 40, 30))
    if kind == "hole rounded":
        rounded(doc, 2, lambda a, b: near(a[2], 20) and near(b[2], 20)
                and near(b[0] - a[0], 10))
    if kind == "pocket rounded":
        rounded(doc, 3, lambda a, b: near(a[2], 10) and near(b[2], 20)
                and near(a[0], b[0]) and near(a[1], b[1]))
    if kind == "side rounded":
        rounded(doc, 4, lambda a, b: near(a[2], 20) and near(a[0], 60))
    if kind == "top rounded":
        rounded(doc, 3, lambda a, b: near(a[2], 20) and near(b[2], 20))
    return doc


def at(doc, points):
    """The faces nearest these points."""
    found = []
    for p in points:
        spot = BRepBuilderAPI_MakeVertex(
            gp_Pnt(*[float(v) for v in p])).Vertex()
        found.append(min(kernel.faces(doc.shape), key=lambda f:
                         BRepExtrema_DistShapeShape(spot, f).Value()))
    refs = RefSet()
    refs.capture_from(doc.shape, "face", found)
    return refs


def edited(kind, points, **fields):
    doc = block(kind)
    step = F.FEATURE_TYPES["direct"]()
    step.refs = at(doc, points)
    for name, value in fields.items():
        assert hasattr(step, name), name
        setattr(step, name, value)
    doc.add_feature(step)
    doc.rebuild()
    return doc, step


def same(name, volume, count, kind, points, **fields):
    doc, step = edited(kind, points, **fields)
    got = (step.error, kernel.volume(doc.shape),
           len(kernel.faces(doc.shape)))
    check(name, not step.error and abs(got[1] - volume) < 0.05
          and got[2] == count, got)


TOP, SIDE = [(5, 5, 20)], [(60, 20, 5)]
WALL, FLOOR = [(40, 20, 15)], [(30, 20, 10)]
WALLS = [(40, 20, 15), (20, 20, 15), (30, 10, 15), (30, 30, 15)]

print("one flat face")
same("a top slid sideways stays", 48000, 6, "", TOP, dx="5")
same("one wall of a pocket moves alone", 43000, 11, "pocket", WALL, dx="5")
same("and out through the side", 40000, 10, "pocket", WALL, dx="25")
same("the floor of a blind hole goes down", 46821.90, 8, "blind",
     [(20, 20, 10)], dz="-5")
same("and right through", 46429.20, 7, "blind", [(20, 20, 10)], dz="-15")
same("a leaning wall keeps its lean", 43383.49, 11, "leaning",
     [(39.56, 20, 15)], dx="5")
same("and a floor between leaning walls", 43369.00, 11, "leaning", FLOOR,
     dz="-3")
same("a top turned", 48000, 6, "", TOP, mode="rotate", axis="Y", angle="10")

print("a feature of its own")
same("a pocket moved and deepened", 42800, 11, "pocket", WALLS + FLOOR,
     dx="5", dy="2", dz="-3")
same("a hole moved up still goes through", 46429.20, 7, "hole",
     [(25, 20, 10)], dz="5")
same("a blind hole by its wall alone", 47214.60, 8, "blind",
     [(25, 20, 15)], dx="10")
same("a boss moved up still stands on the block", 53200, 11, "boss",
     [(40, 20, 25), (20, 20, 25), (30, 10, 25), (30, 30, 25),
      (30, 20, 30)], dx="5", dy="2", dz="3")
same("a hole turned goes right through", 46404.97, 7, "hole",
     [(25, 20, 10)], mode="rotate", axis="Y", angle="10")
same("four walls turned", 44000, 11, "pocket", WALLS, mode="rotate",
     axis="Z", angle="30")

print("fillets beside them")
same("a side with a fillet: the top stays", 51862.65, 7, "side rounded",
     SIDE, dx="5")
same("a top with a fillet: the side stays", 59862.65, 7, "side rounded",
     TOP, dz="5")
same("fillets that meet at corners", 51604.76, 10, "top rounded", SIDE,
     dx="5")
same("a hole with a rounded rim", 46399.83, 8, "hole rounded",
     [(25, 20, 10)], dx="5")
same("a pocket with round corners", 43077.26, 15, "pocket rounded", WALL,
     dx="5")

print("taken away")
same("a wall: the pocket runs out through the side", 40000, 10, "pocket",
     WALL, mode="delete")
same("a whole pocket", 48000, 6, "pocket", WALLS + FLOOR, mode="delete")
doc, step = edited("", TOP, mode="delete")
check("a top, which nothing can close, is refused", bool(step.error),
      kernel.volume(doc.shape))

print("put on a plane")


def on_plane(kind, spot, z):
    doc = block(kind)
    plane = F.WorkPlaneFeature()
    plane.name, plane.mode = "Goal", "placed"
    plane.origin, plane.normal = ("0", "0", str(z)), ("0", "0", "1")
    plane.xdir = ("1", "0", "0")
    doc.add_feature(plane)
    doc.rebuild()
    step = F.FEATURE_TYPES["replace_face"]()
    step.faces, step.tool_name = at(doc, [spot]), "Goal"
    doc.add_feature(step)
    doc.rebuild()
    return doc, step


doc, step = on_plane("hole", (5, 5, 20), 30)
check("a top with a hole in it", not step.error
      and abs(kernel.volume(doc.shape) - 69643.81) < 0.05,
      (step.error, kernel.volume(doc.shape)))
doc, step = on_plane("boss", (30, 20, 30), 35)
check("the top of a boss alone", not step.error
      and abs(kernel.volume(doc.shape) - 54000) < 0.05,
      (step.error, kernel.volume(doc.shape)))
doc, step = on_plane("side rounded", (5, 5, 20), 30)
check("a fillet beside it is refused, as in Inventor", bool(step.error),
      kernel.volume(doc.shape))

print("a file from before, with a fillet beside the face replaced")
doc, step = on_plane("side rounded", (5, 5, 20), 12)
check("a new one is refused", bool(step.error), kernel.volume(doc.shape))
saved = {k: v for k, v in step.field_dict().items() if k != "fillets_stop"}
step.load_fields(saved)
doc.rebuild()
check("the old one keeps its shape", not step.error
      and abs(kernel.volume(doc.shape) - 28800) < 0.01,
      (step.error, kernel.volume(doc.shape)))
step.load_fields(step.field_dict())
check("and stays an old one when saved again", not step.fillets_stop)

print("files, and a face pulled")
doc, step = edited("pocket", WALL, dx="5")
again = F.FEATURE_TYPES["direct"]()
again.load_fields(step.field_dict())
check("a new one is kept as it is", again.follow)
before = {k: v for k, v in step.field_dict().items() if k != "follow"}
again.load_fields(before)
check("one from before keeps the shape it was saved with",
      not again.follow)
doc, step = edited("pocket rounded", TOP, mode="size", distance="5")
check("a face pulled by a distance leaves a solid", not step.error
      and len(kernel.explore(doc.shape, kernel.TopAbs_SOLID)) == 1,
      step.error)
try:
    draw(doc, 25, 5, F.CUT, True, ring=(10, 20, 4))
    cut = kernel.volume(doc.shape)
except AssertionError as exc:
    cut = str(exc)
check("which can still be cut", not isinstance(cut, str)
      and abs(cut - (54115.885 - 251.327)) < 0.05, cut)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), FAILS))
    sys.exit(1)
print("ALL FACE EDIT CHECKS PASSED")
