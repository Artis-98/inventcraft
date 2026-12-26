"""0.6.0 batch 3, the items finished last, headless: a body's origin
reset (bottom centre, centre, lowest corner), a honeycomb lattice region,
Knurl straight and diamond, and the feature types known whichever module
is imported first.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (MoveFeature, PrimitiveFeature,  # noqa: E402
                                 Body, BuildContext, RefSet)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, t=1e-6):
    return abs(a - b) <= t


def box(x, y, z, at=("0", "0", "0")):
    doc = Document()
    p = PrimitiveFeature()
    p.kind, p.a, p.b, p.c = "box", str(x), str(y), str(z)
    p.origin = list(at)
    doc.add_feature(p)
    doc.rebuild()
    return doc


print("44: a body's origin reset")
for origin, want in (("bottom", (-20, -10, 0, 20, 10, 6)),
                     ("centre", (-20, -10, -3, 20, 10, 3)),
                     ("corner", (0, 0, 0, 40, 20, 6))):
    doc = box(40, 20, 6, ("100", "50", "30"))
    m = MoveFeature(origin=origin)
    doc.add_feature(m)
    doc.rebuild()
    bb = kernel.bounding_box(doc.shape)
    check("%s to the origin" % origin, all(near(a, b, 1e-6)
                                           for a, b in zip(bb, want)),
          [round(c, 3) for c in bb])
doc = box(40, 20, 6, ("100", "50", "30"))
m = MoveFeature(origin="bottom", dz="5")
doc.add_feature(m)
doc.rebuild()
check("and a move counts from there",
      near(kernel.bounding_box(doc.shape)[2], 5.0))
back = MoveFeature()
back.load_fields(m.field_dict())
check("kept in the file", back.origin == "bottom")
check("and said in the tree", "bottom centre" in m.summary())
check("an old Move Body says nothing of it",
      "origin" not in MoveFeature().field_dict())

print("Move Body selection")
ctx = BuildContext({})
ctx.bodies = [Body("Base", kernel.box(10, 10, 5)),
              Body("Cap", kernel.box(10, 10, 4, (0, 0, 9)))]


def heights():
    return [round(kernel.bounding_box(b.shape)[2], 5) for b in ctx.live]


MoveFeature(dz="2").build(ctx)
check("no selection moves both", heights() == [2, 11], heights())
MoveFeature(dz="30", solids=["Cap"]).build(ctx)
check("only Cap moves", heights() == [2, 41], heights())
MoveFeature(origin="bottom", solids=["Cap"]).build(ctx)
check("reset origin uses just Cap", heights() == [2, 0], heights())

print("41: a honeycomb lattice region")
from inventcraft.core.printfeatures import LighteningFeature  # noqa: E402
doc = box(100, 60, 4)
top = max(kernel.faces(doc.shape), key=lambda f: kernel.bounding_box(f)[2])
lf = LighteningFeature(pattern="hex", cell="10", web="2", margin="4",
                       corner="0", depth="2")
lf.refs = RefSet()
lf.refs.capture_from(doc.shape, "face", [top])
doc.add_feature(lf)
r = doc.rebuild()
gone = 100 * 60 * 4 - kernel.volume(doc.shape)
hexes = gone / (2 * (math.sqrt(3) / 2 * 10 ** 2))
check("hexagons 10 across the flats pocketed 2 deep", r.ok
      and hexes > 10 and abs(hexes - round(hexes)) < 0.6, (r.message, hexes))
lf2 = LighteningFeature()
lf2.load_fields(lf.field_dict())
check("the pattern is kept", lf2.pattern == "hex")

print("41: knurl")
from inventcraft.core.printjoints import KnurlFeature  # noqa: E402


def knurled(pattern, pitch="1.5", r="10", h="30"):
    doc = Document()
    p = PrimitiveFeature()
    p.kind, p.a, p.b = "cylinder", r, h
    doc.add_feature(p)
    doc.rebuild()
    v0 = kernel.volume(doc.shape)
    side = max(kernel.faces(doc.shape), key=kernel.face_area)
    k = KnurlFeature(pattern=pattern, pitch=pitch, modelled=True)
    k.refs = RefSet()
    k.refs.capture_from(doc.shape, "face", [side])
    doc.add_feature(k)
    rep = doc.rebuild()
    return doc, rep, v0 - kernel.volume(doc.shape)


doc, rep, gone = knurled("straight")
n = round(2 * math.pi * 10 / 1.5)
v_groove = 0.5 * 0.5 * 30            # a right angled V half a mm deep
check("straight: %d V grooves along the face" % n, rep.ok
      and abs(gone - n * v_groove) < 0.03 * n * v_groove, (gone, rep))
doc, rep, gone = knurled("diamond", pitch="3", r="6", h="10")
n = round(2 * math.pi * 6 / 3)
one_way = n * 0.25 * 10
check("diamond: both ways, more than one way and less than two",
      rep.ok and one_way * 1.05 < gone < 2 * one_way, (gone, one_way, rep))
k = KnurlFeature()
k.load_fields({"pattern": "straight", "pitch": "2"})
check("kept in the file", k.pattern == "straight" and k.pitch == "2"
      and k.modelled)
doc = Document()
p = PrimitiveFeature()
p.kind, p.a, p.b = "cylinder", "10", "30"
doc.add_feature(p)
doc.rebuild()
v0 = kernel.volume(doc.shape)
k = KnurlFeature(pattern="diamond", modelled=False)
k.refs = RefSet()
k.refs.capture_from(doc.shape, "face", [max(kernel.faces(doc.shape),
                                            key=kernel.face_area)])
doc.add_feature(k)
import time  # noqa: E402
t0 = time.time()
rep = doc.rebuild()
check("drawn only: drawn at once, lines both ways, the solid untouched",
      rep.ok and len(k.lines) == 2 * 42 and abs(kernel.volume(doc.shape)
                                                - v0) < 1e-6
      and time.time() - t0 < 3.0, (rep.message, time.time() - t0))
doc = Document()
p = PrimitiveFeature()
p.kind, p.a, p.b, p.c = "box", "10", "10", "10"
doc.add_feature(p)
doc.rebuild()
k = KnurlFeature()
k.refs = RefSet()
k.refs.capture_from(doc.shape, "face", [kernel.faces(doc.shape)[0]])
doc.add_feature(k)
rep = doc.rebuild()
check("a flat face is refused, saying why", not rep.ok
      and "round face" in (k.error or rep.message), k.error)

doc = Document()
p = PrimitiveFeature()
p.kind, p.a, p.b = "cylinder", "6", "10"
doc.add_feature(p)
cross = PrimitiveFeature()
cross.kind, cross.a, cross.b, cross.c = "box", "20", "1.5", "1.5"
cross.origin = ["-10", "-0.75", "4.25"]
from inventcraft.core.features import CUT  # noqa: E402
cross.operation = CUT
doc.add_feature(cross)
doc.rebuild()
holed = kernel.volume(doc.shape)
side = max(kernel.faces(doc.shape), key=kernel.face_area)
k = KnurlFeature(pattern="diamond", pitch="3")
k.refs = RefSet()
k.refs.capture_from(doc.shape, "face", [side])
doc.add_feature(k)
rep = doc.rebuild()
check("a hole through the knurled skin stays a hole (the slow way taken)",
      rep.ok and kernel.volume(doc.shape) < holed - 1.0, (rep.message,
                                                          holed))

print("41: decal")
from inventcraft.core.printjoints import DecalFeature  # noqa: E402
ICON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "inventcraft", "ui", "assets", "icons", "punch.png")
doc = box(60, 40, 5)
v0 = kernel.volume(doc.shape)
top = max(kernel.faces(doc.shape), key=lambda f: kernel.bounding_box(f)[2])
dec = DecalFeature(image=ICON, width="20")
dec.refs = RefSet()
dec.refs.capture_from(doc.shape, "face", [top])
doc.add_feature(dec)
rep = doc.rebuild()
check("on a flat face: a 20 x 20 patch over it, the solid untouched",
      rep.ok and dec.patch is not None
      and abs(kernel.face_area(dec.patch) - 400) < 0.5
      and abs(kernel.volume(doc.shape) - v0) < 1e-6
      and abs(kernel.bounding_box(dec.patch)[2] - 5.02) < 1e-6,
      (rep.message, dec.patch and kernel.face_area(dec.patch)))
doc = Document()
p = PrimitiveFeature()
p.kind, p.a, p.b = "cylinder", "15", "40"
doc.add_feature(p)
doc.rebuild()
side = max(kernel.faces(doc.shape), key=kernel.face_area)
dec = DecalFeature(image=ICON, width="30")
dec.refs = RefSet()
dec.refs.capture_from(doc.shape, "face", [side])
doc.add_feature(dec)
rep = doc.rebuild()
check("round a cylinder: wrapped 30 round it and 30 up it",
      rep.ok and dec.patch is not None
      and abs(kernel.face_area(dec.patch) - 30 * 30 * (15.02 / 15.02)) < 1,
      (rep.message, dec.patch and kernel.face_area(dec.patch)))
dec.image = "missing.png"
rep = doc.rebuild()
check("no picture, it says so", not rep.ok and "picture" in (dec.error or ""))
d2 = DecalFeature()
d2.load_fields({"image": "logo.png", "width": "12"})
check("kept in the file", d2.image == "logo.png" and d2.width == "12")

print("the feature types, whichever is imported first")
import subprocess  # noqa: E402
for first in ("printjoints", "punches", "printfeatures", "features"):
    out = subprocess.run(
        [sys.executable, "-c",
         "import inventcraft.core.%s\n"
         "from inventcraft.core import features as f, printfeatures as pf\n"
         "print(all(t in f.FEATURE_TYPES for t in ('knurl','punch',"
         "'tab_slot','decal')), len(pf.PRINT_FEATURES) == len(set("
         "pf.PRINT_FEATURES)))" % first],
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        capture_output=True, text=True)
    check("%s first" % first, out.stdout.strip() == "True True",
          (out.stdout, out.stderr[-300:]))

print()
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
