"""Bend Part and Twist (278): the sizes come out right, what is simple stays
simple, roles and later features survive, and what cannot be says why."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from collections import Counter  # noqa: E402

from OCP.BRepAdaptor import BRepAdaptor_Surface  # noqa: E402
from OCP.GeomAbs import GeomAbs_Cylinder, GeomAbs_Plane  # noqa: E402
from OCP.TopoDS import TopoDS  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import kernel as k  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:500]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


host = InProcessHost()


def part(*ops):
    h = host.call("new_document", {"type": "part"})["doc"]
    r = host.call("build", {"doc": h, "ops": list(ops)}) if ops else {}
    return h, r


def shape(h):
    return host.workspace.get(h).document.shape


def kinds(s):
    return Counter(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()
                   for f in k.faces(s))


def near(a, b, tol=1e-3):
    return abs(a - b) < tol


PLATE = [
    {"op": "sketch", "id": "base", "plane": "XY",
     "entities": [{"rect": {"size": [100, 40], "center": [50, 20]}}]},
    {"op": "extrude", "id": "plate", "sketch": "$base", "distance": 5},
    {"op": "sketch", "id": "bendline", "plane": "XY",
     "entities": [{"line": [[40, 0], [40, 40]]}]},
]


def bent(R, a, w0, w1, b=40.0, whole=100.0):
    """The volume of a plate bent: w is height over the line's plane, up
    the side it bends to."""
    return b * ((w1 - w0) * (whole - R * a) + a / 2 * (
        (R - w0) ** 2 - (R - w1) ** 2))


print("bend")
h, r = part(*PLATE, {"op": "bend_part", "sketch": "$bendline",
                     "radius": 20, "angle": 90})
check("built", r.get("ok"), r)
s = shape(h)
check("the volume to a thousandth", near(k.volume(s), bent(
    20, math.pi / 2, 0, 5)), k.volume(s))
box = k.exact_bounding_box(s)
# 40 flat, a quarter of 20, and up with what is left
check("where it ends", near(box[3], 60, .01) and near(
    box[5], 20 + 60 - 10 * math.pi, .01), box)
got = kinds(s)
check("true cylinders, nothing fitted", got[GeomAbs_Cylinder] == 2
      and got[GeomAbs_Plane] == sum(got.values()) - 2, got)
rs = sorted(round(BRepAdaptor_Surface(TopoDS.Face_s(f)).Cylinder().Radius(),
                  6) for f in k.faces(s) if BRepAdaptor_Surface(
                      TopoDS.Face_s(f)).GetType() == GeomAbs_Cylinder)
check("their radii", rs == [15.0, 20.0], rs)

for name, extra, want in (
        ("reverse", {"reverse": True}, bent(20, math.pi / 2, -5, 0)),
        ("radius and arc length", {"kind": "radius_arc", "arc": 10},
         bent(20, 0.5, 0, 5)),
        ("arc length and angle", {"kind": "arc_angle", "arc": 40,
                                  "angle": 60},
         bent(40 / math.radians(60), math.radians(60), 0, 5)),
        ("the left side", {"side": "left", "angle": 45},
         bent(20, math.pi / 4, 0, 5)),
        ("both sides", {"side": "both", "angle": 45},
         bent(20, math.pi / 2, 0, 5))):
    h2, r = part(*PLATE, dict({"op": "bend_part", "sketch": "$bendline",
                               "radius": 20, "angle": 90}, **extra))
    v = k.volume(shape(h2)) if r.get("ok") else r
    check(name, r.get("ok") and near(v, want), (v, want))

print("roles and later work")
h, r = part(
    *PLATE[:2],
    {"op": "sketch", "id": "hs", "plane": "XY",
     "entities": [{"circle": {"center": [x, 20], "diameter": 8}}
                  for x in (20, 55, 85)]},
    {"op": "extrude", "sketch": "$hs", "distance": 5, "operation": "cut"},
    PLATE[2],
    {"op": "bend_part", "id": "bend", "sketch": "$bendline", "radius": 20,
     "angle": 90},
    {"op": "sketch", "id": "onend", "plane": "XZ",
     "entities": [{"circle": {"center": [50, 40], "diameter": 6}}]})
check("with holes, one of them through the bend", r.get("ok"), r)
d = host.workspace.get(h).document
from inventcraft.core import provenance  # noqa: E402
tags = provenance.for_shape(d.shape)
roles = {x for f in k.faces(d.shape) for x in (tags.roles(f) if tags else ())}
plate = next(f for f in d.features if f.type_name == "extrude")
check("faces still know what made them",
      any(x.startswith("%d:" % plate.id) for x in roles), roles)
check("and is one sound solid", k.is_valid(d.shape)
      and len(k.solids(d.shape)) == 1)
bend = next(f for f in d.features if f.type_name == "bend_part")
bend.angle = "40"
d.mark_dirty(bend.id) if hasattr(d, "mark_dirty") else None
d.rebuild()
check("a new angle, no error", not bend.error, bend.error)
path = os.path.join(tempfile.mkdtemp(prefix="ic_bend_"), "bent.icpart")
host.call("save_document", {"doc": h, "path": path})
again = InProcessHost()
h3 = again.call("open_document", {"path": path})["doc"]
f = next(f for f in again.workspace.get(h3).document.features
         if f.type_name == "bend_part")
check("saved and read back", f.angle == "40" and f.field_dict()
      == bend.field_dict(), f.field_dict())

print("twist")
bar = [{"op": "sketch", "id": "sq", "plane": "XY",
        "entities": [{"rect": {"size": [20, 20], "center": [0, 0]}}]},
       {"op": "extrude", "sketch": "$sq", "distance": 100}]
h, r = part(*bar, {"op": "twist", "angle": 180})
s = shape(h)
check("a bar half round keeps its volume", r.get("ok")
      and near(k.volume(s), 40000, .05), (r, s and k.volume(s)))
check("no wider than its corners", s and near(
    k.exact_bounding_box(s)[3], 10 * math.sqrt(2), .02),
    s and k.exact_bounding_box(s))
h, r = part(*bar, {"op": "sketch", "id": "bore", "plane": "XY",
                   "entities": [{"circle": {"center": [0, 0], "diameter": 8}}]},
            {"op": "extrude", "sketch": "$bore", "distance": 100,
             "operation": "cut"}, {"op": "twist", "angle": 720})
s = shape(h)
check("a bore about the axis is still a bore", r.get("ok")
      and kinds(s)[GeomAbs_Cylinder] == 1 and near(
          k.volume(s), 40000 - 1600 * math.pi, .1), (r, kinds(s)))
cut = k.boolean(s, k.box(30, 30, 20, (-15, -15, 40)), "cut")
check("and can be cut through after", near(
    k.volume(cut), 0.8 * k.volume(s), .5) and k.is_valid(cut),
    k.volume(cut))
h, r = part(*bar, {"op": "twist", "angle": 90, "whole": False, "start": 30,
                   "length": 40})
s = shape(h)
check("a length of it: both ends still flat bars", r.get("ok")
      and kinds(s)[GeomAbs_Plane] >= 10 and near(k.volume(s), 40000, .05),
      (r, s and kinds(s)))

print("what cannot be")


def why(*ops):
    try:
        r = part(*ops)[1]
    except BridgeError as exc:
        return str(exc)
    return "" if r.get("ok") else str(r)


t = why(*PLATE, {"op": "bend_part", "sketch": "$bendline", "radius": 4,
                 "angle": 90})
check("tighter than the plate is thick", "too small" in t, t)
t = why(*PLATE[:2], dict(PLATE[2], entities=[
    {"line": [[120, 0], [120, 40]]}]), {
        "op": "bend_part", "sketch": "$bendline", "radius": 20, "angle": 90})
check("a line past the end", "nothing of the solid" in t, t)
t = why(*bar, {"op": "twist", "angle": 0})
check("no twist at all", "nothing" in t, t)

print("dialogs")
from inventcraft.core.bendpart import BendPartFeature, TwistFeature  # noqa
from inventcraft.ui.main_window import MainWindow  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 950)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


h, r = part(*PLATE)
path = os.path.join(os.path.dirname(path), "plate.icpart")
host.call("save_document", {"doc": h, "path": path})
win.open_path(path)
pump()
win.new_feature(BendPartFeature)
pump()
dlg = win._active_dialog
check("Bend Part opens on the line", dlg.line.count() == 1
      and dlg.arc.isHidden() and not dlg.radius.isHidden())
dlg.kind.setCurrentIndex(1)
check("radius and arc length asks for those", dlg.angle.isHidden()
      and not dlg.arc.isHidden())
dlg.kind.setCurrentIndex(0)
dlg.radius.set_text("15")
dlg.angle.set_text("120")
pump()
if os.environ.get("IC_SHOT"):
    dlg.preview()
    pump()
    win.navigate_view("home")
    pump()
    dlg.grab().save(os.path.join(os.environ["IC_SHOT"], "bend_dlg.png"))
dlg.commit()
pump()
f = win.document.features[-1]
check("OK makes it", isinstance(f, BendPartFeature) and f.angle == "120"
      and not f.error, f.error)
if os.environ.get("IC_SHOT"):
    win.navigate_view("home")
    pump(30)
    win.viewport.grab_image(os.path.join(os.environ["IC_SHOT"],
                                             "bend_view.png"))
win.new_feature(TwistFeature)
pump()
dlg = win._active_dialog
check("Twist asks for the angle only", dlg.start.isHidden()
      and not dlg.angle.isHidden())
dlg.whole.setChecked(False)
check("or for a length too", not dlg.length.isHidden())
dlg.cancel()
win.document.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
