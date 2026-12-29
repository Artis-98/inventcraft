"""Extend Surface grows every edge picked, or says that it cannot.

A sheet extruded from a spline came back as it was, whichever edge was
picked, and so did a round one at its surface's own zero angle: nothing was
said.  A step saved by 0.6.8 or before still builds as it did.
"""
import itertools
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge  # noqa: E402
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeCone,  # noqa: E402
                             BRepPrimAPI_MakeSphere, BRepPrimAPI_MakeTorus)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402

from inventcraft.core import kernel as k, surfaces as s  # noqa: E402
from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import surfacefeatures as sf  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-4):
    return abs(a - b) <= tol * max(1.0, abs(b))


print("a sheet extruded from a spline, 80 deep, by 10")
curve = k._spline_curve([(-70, 0, 0), (-40, 0, 22), (0, 0, 4), (46, 0, 14)],
                        (0, 1, 0), True, False)
sheet = k.extrude(BRepBuilderAPI_MakeEdge(curve).Edge(), (0, 1, 0), 80)
edges = k.edges(sheet)
ends = [e for e in edges if near(k.edge_length(e), 80)]
for n in (1, 2, 3, 4):
    for pick in itertools.combinations(edges, n):
        made = s.extend(sheet, pick, 10)
        corners = sum(1 for a in pick for b in pick
                      if any(a is e for e in ends)
                      and not any(b is e for e in ends))
        want = 10 * sum(k.edge_length(e) for e in pick) + 100 * corners
        got = k.surface_area(made) - k.surface_area(sheet)
        check("%d edge(s), %d corner(s), all of it" % (n, corners),
              near(got, want) and k.is_valid(made)
              and len(k.explore(made, s.TopAbs_SHELL)) <= 1, (got, want))

print("round ones: both ends grow alike")
up = gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1))
for name, solid in (
        ("a cone", BRepPrimAPI_MakeCone(20, 10, 30, 2.0).Shape()),
        ("a ball", BRepPrimAPI_MakeSphere(up, 20, -0.5, 0.5, 2.0).Shape()),
        ("a ring", BRepPrimAPI_MakeTorus(up, 30, 8, 0.0, 1.5, 2.0).Shape())):
    skin = s.quilt([max(k.faces(solid), key=lambda f: (
        k.face_normal(f) is None, k.surface_area(f)))])
    gains = []
    for e in s.free_edges(skin):
        made = s.extend(skin, [e], 5)
        gains.append((round(k.edge_length(e), 3),
                      k.surface_area(made) - k.surface_area(skin)))
    check(name + ": every edge", len(gains) == 4
          and all(g > 1 for _l, g in gains), gains)
    check(name + ": ends as long as each other alike", all(
        near(g, h) for n, g in gains for m, h in gains if n == m), gains)

print("up to a plane")
flat = k.extrude(BRepBuilderAPI_MakeEdge(gp_Pnt(-10, 0, 0),
                                         gp_Pnt(100, 0, 0)).Edge(),
                 (0, 0, 1), 40)


def at(shape, x, z):
    return min(k.edges(shape), key=lambda e: math.dist(
        k.shape_centre(e), (x, 0, z)))


def upto(shape, picks, origin, normal, whole=True):
    try:
        return k.surface_area(s.extend_to(shape, picks, s.big_plane(
            origin, normal, shape), whole))
    except k.KernelError as exc:
        return str(exc)


right, left, top = at(flat, 100, 20), at(flat, -10, 20), at(flat, 45, 40)
got = upto(flat, [right], (130, 0, 0), (1, 0, 0))
check("ahead of the edge", near(got, 140 * 40), got)
got = upto(flat, [right], (130, 0, 0), (1, 0, 1))
check("a leaning one", near(got, 140 * 40 - 800), got)
got = upto(flat, [right], (0, 0, 0), (1, 0, 0))
check("behind the edge, through the surface: it says so",
      isinstance(got, str), got)
got = upto(flat, [right, left], (130, 0, 0), (1, 0, 0))
check("two edges, and one never gets there", isinstance(got, str), got)
got = upto(flat, [top, right], (130, 0, 0), (1, 0, 0))
check("nor the one beside it", isinstance(got, str), got)
got = upto(flat, [right], (0, 0, 0), (1, 0, 0), False)
check("a file from before builds as it did", not isinstance(got, str), got)
half = k.cylinder(20, 40, (0, 0, 0), (0, 0, 1))
tube = s.quilt([max(k.faces(half), key=k.surface_area)])
rim = min(k.edges(tube), key=lambda e: math.dist(k.shape_centre(e),
                                                 (0, 0, 40)))
got = upto(tube, [rim], (0, 0, 55), (0, 0.3, 1))
check("a tube up to a leaning plane", near(got, 40 * math.pi * 55), got)

print("files from before")
step = sf.ExtendFeature(distance="10")
check("a new step says it is new", step.to_dict().get("whole") is True)
old = step.to_dict()
old.pop("whole")
back = type(step).from_dict(old)
check("an old one is not", back.whole is False
      and "whole" not in back.to_dict())
for e in edges:
    check("and leaves the sheet as it did", near(k.surface_area(s.extend(
        sheet, [e], 10, False)), k.surface_area(sheet), 1e-12))
doc = Document()
base = F.SketchFeature()
base.sketch.add_spline([(-70.0, 0.0), (-40.0, 22.0), (0.0, 4.0),
                        (46.0, 14.0)])
doc.add_feature(base)
doc.add_feature(F.ExtrudeFeature(sketch_id=base.id, distance="80",
                                 operation=F.SURFACE))
doc.rebuild()
refs = F.RefSet()
refs.capture_from(doc.everything, "edge", k.edges(doc.everything)[:1])
for new in (False, True):
    step = sf.ExtendFeature(edges=refs, distance="10", whole=new)
    doc.add_feature(step)
    doc.rebuild()
    told = [t for t in doc.last_report.warnings if "did not grow" in t]
    check("a new step has nothing to tell" if new
          else "an old one says what did not grow", bool(told) != new,
          (told, step.error))
    doc.remove_feature(step.id)
box = k.box(100, 60, 40)
lid = s.quilt([max(k.faces(box), key=lambda f: k.shape_centre(f)[2])])
for n in (1, 2, 4):
    pick = k.edges(lid)[:n]
    check("a flat one, %d edges, the same either way" % n,
          k.surface_area(s.extend(lid, pick, 10))
          == k.surface_area(s.extend(lid, pick, 10, False)))

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
