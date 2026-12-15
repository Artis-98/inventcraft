"""Swept freeform shapes missing a 2D PCurve must not segfault in _integrate.

OpenCASCADE 7.9.3's BRepTools_NurbsConvertModification::NewCurve2d dereferences
a null Geom2d_Curve handle (SIGSEGV) when BRepBuilderAPI_NurbsConvert is given
a swept spline shape whose face edge has no 2D PCurve.  kernel._integrate must
guard against missing PCurves and fall back to mesh integration instead of
crashing the process.
"""
import json
import math
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


CHILD_CODE = r"""
import json, math, sys
sys.path.insert(0, sys.argv[1])

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.Geom2d import Geom2d_Curve
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
from OCP.TopoDS import TopoDS

from inventcraft.core import kernel
from inventcraft.core.sketch import Entity, Sketch, SketchPlane

# Build a swept B-spline solid (an extruded airfoil: _freeform == "swept")
pts = []
n, chord, thick = 18, 40.0, 0.12
xs = [(1 - math.cos(math.pi * i / (n - 1))) / 2 for i in range(n)]
def half(x):
    return 5 * thick * (0.2969 * math.sqrt(x) - 0.126 * x - 0.3516 * x * x
                        + 0.2843 * x ** 3 - 0.1015 * x ** 4)
upper = [(chord * x, chord * half(x)) for x in reversed(xs)]
ring = upper + [(chord * x, -chord * half(x)) for x in xs[1:]]

sk = Sketch(SketchPlane(origin=(0.0, 0.0, 0.0)), "section")
sid = sk.add_spline(ring)
line = sk.add_line(ring[-1], ring[0])
ends = sk.entities[sid].points
sk.entities[line].points = [ends[-1], ends[0]]
faces = kernel.sketch_faces(sk)
solid = kernel.extrude(faces[0], sk.plane.normal, 20.0)

ref_vol = kernel.volume(solid)
ref_area = kernel.surface_area(solid)

# Strip the 2D PCurve from one edge on a face to reproduce the OCCT
# NewCurve2d null-handle condition.
builder = BRep_Builder()
stripped = False
for f in kernel.explore(solid, TopAbs_FACE):
    face = TopoDS.Face_s(f)
    for e in kernel.explore(face, TopAbs_EDGE):
        edge = TopoDS.Edge_s(e)
        if not BRep_Tool.Degenerated_s(edge):
            builder.UpdateEdge(edge, None, face, 1e-6)
            stripped = True
            break
    if stripped:
        break

vol, centre = kernel.volume_and_centre(solid)
area = kernel.surface_area(solid)
print(json.dumps({
    "kind": kernel._freeform(solid),
    "stripped": stripped,
    "ref_vol": ref_vol,
    "ref_area": ref_area,
    "vol": vol,
    "area": area,
    "centre": list(centre),
}))
"""

root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
proc = subprocess.run(
    [sys.executable, "-c", CHILD_CODE, root],
    capture_output=True, text=True, timeout=60,
)
check("measuring swept solid with missing PCurve does not crash (SIGSEGV)",
      proc.returncode == 0,
      "returncode=%s stderr=%s" % (proc.returncode, proc.stderr.strip()))

if proc.returncode == 0:
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    check("shape is classified as swept", data["kind"] == "swept", data["kind"])
    check("PCurve was stripped from a face edge", data["stripped"])
    check("volume stays within 2% of intact solid",
          abs(data["vol"] - data["ref_vol"]) <= 0.02 * abs(data["ref_vol"]),
          (data["vol"], data["ref_vol"]))
    check("area stays within 2% of intact solid",
          abs(data["area"] - data["ref_area"]) <= 0.02 * abs(data["ref_area"]),
          (data["area"], data["ref_area"]))

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
