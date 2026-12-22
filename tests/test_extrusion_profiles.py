"""Slotted aluminium extrusions as frame profiles, and in the library."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepCheck import BRepCheck_Analyzer                      # noqa: E402

from inventcraft.core import content, frames, kernel              # noqa: E402
from inventcraft.core.document import Document                    # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def crosses(points):
    """Whether a closed polygon runs through itself."""
    def side(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])
    n = len(points)
    edges = [(points[i], points[(i+1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i+2, n):
            if i == 0 and j == n-1:
                continue
            a, b = edges[i]
            c, d = edges[j]
            if side(a, b, c)*side(a, b, d) < -1e-9 \
                    and side(c, d, a)*side(c, d, b) < -1e-9:
                return True
    return False


for fid in ("alu-v-slot", "alu-t-slot"):
    fam = frames.family(fid)
    check("%s comes with InventCraft" % fid,
          fam.builtin and fam.category == "Aluminium Extrusions")
    for size in fam.sizes():
        dims = fam.row(size)
        face = frames.profile_face(fam.kind, dims)
        x0, y0, _z, x1, y1, _z1 = kernel.bounding_box(face)
        area = kernel.face_area(face)
        check("%s %s is a sound section its size" % (fid, size),
              BRepCheck_Analyzer(face).IsValid()
              and abs(x1-x0-dims["b"]) < 1e-3 and abs(y1-y0-dims["h"]) < 1e-3
              and 0.2 < area/(dims["b"]*dims["h"]) < 0.6, area)

# OpenBuilds gives its 20x20 rail as about 0.45 kg a metre
one = frames.family("alu-v-slot").row("2020")
kg = kernel.face_area(frames.slot_rail(**one))*2.7e-3
check("a metre of V-slot 2020 weighs 0.45 kg", abs(kg-0.45) < 0.02, kg)

with tempfile.TemporaryDirectory() as folder:
    fam = frames.family("alu-v-slot")
    path = os.path.join(folder, "Rail.icpart")
    member = frames.Member(id=1, family=fam.id, size="2040")
    frames.write_member_part(path, member, fam, 500.0)
    doc = Document.load(path)
    want = kernel.face_area(frames.slot_rail(**fam.row("2040")))*500
    check("a member is the section run its length",
          abs(kernel.volume(doc.shape)-want) < 1e-3*want)
    check("and aluminium without being told", "Alumin" in doc.material,
          doc.material)

table = next(t for t in content.tables() if t["id"] == "slot-extrusion")
for row in table["rows"]:
    d = dict(zip(table["columns"], row[1:]))
    outline = frames.slot_profile(d["a"], d["opening"], d["lip"], d["cavity"],
                                  d["web"], d["depth"])
    check("the library's %s does not cross itself" % row[0],
          not crosses(outline))
    doc = Document()
    content.extrusion(doc, d, 100.0)
    doc.rebuild()
    area = sum(a[0]*b[1]-b[0]*a[1] for a, b in
               zip(outline, outline[1:]+outline[:1]))/2 - math.pi*d["core"]**2/4
    check("and is one sound body", len(kernel.solids(doc.shape)) == 1
          and abs(kernel.volume(doc.shape)-area*100) < 1)

print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
