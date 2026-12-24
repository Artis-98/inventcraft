"""Static simulation (#275): studies checked against what is worked out by
hand, kept with the model, and refused in plain words when they cannot be.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

harness.needs_mesher()

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import study as st  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_sim_")
STEEL = next(n for n, m in materials.library().materials.items()
             if abs(m.youngs_modulus - 210.0) < 1e-6 and m.yield_strength > 0)
E = 210000.0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)))
    if not cond:
        FAILS.append(name)


def near(a, b, part=0.03):
    return abs(a - b) <= part * abs(b)


def box(size, material=STEEL, hole=None):
    d = Document()
    b = PrimitiveFeature()
    b.kind = "box"
    b.a, b.b, b.c = [str(v) for v in size]
    d.add_feature(b)
    if hole:
        h = PrimitiveFeature()
        h.kind, h.a, h.b = "cylinder", str(hole[2]), str(size[2] * 3)
        h.origin = [str(hole[0]), str(hole[1]), str(-size[2])]
        h.operation = CUT
        d.add_feature(h)
    d.material = material
    d.rebuild()
    return d


def spot(shape, kind, point):
    """The face or edge of a shape whose middle is nearest a point."""
    some = kernel.faces(shape) if kind == "face" else kernel.edges(shape)
    return min(some, key=lambda s: math.dist(kernel.shape_centre(s), point))


def item(doc, study, kind, at, what="face", occurrence=0, **more):
    whole = doc.shape if not occurrence else doc.occurrence(occurrence).shape
    rows = [at] if not isinstance(at[0], (tuple, list)) else at
    made = st.Item(kind=kind, targets=[
        st.capture(doc, spot(whole, what, p), occurrence) for p in rows],
        **more)
    return study.add(made)


def refused(doc, study):
    try:
        st.run(doc, study)
    except st.StudyError as exc:
        return str(exc)
    return ""


print("a plate far wider than it is thick")
plate = box((300, 100, 3))
s = st.Study(fineness=1.5)
item(plate, s, st.FIXED, (0, 50, 1.5))
item(plate, s, st.FORCE, (300, 50, 1.5), value="5", direction=(0, 0, -1))
r = st.run(plate, s)
# between a beam's answer and that of a plate wide enough not to narrow
drop, most = r.summary["max_displacement"], 5 * 300 ** 3 / (
    3 * E * 100 * 27 / 12)
check("bends as a plate does", 0.90 * most < drop < 1.01 * most,
      (drop, most))

print("a beam held at one end")
beam = box((100, 10, 10))
s = st.Study()
item(beam, s, st.FIXED, (0, 5, 5))
item(beam, s, st.FORCE, (100, 5, 5), value="100", direction=(0, 0, -1))
steps = []
r = st.run(beam, s, steps.append)
bend = 100 * 100 ** 3 / (3 * E * 10 ** 4 / 12)
check("it bends as the formula says", near(r.summary["max_displacement"],
                                           bend, 0.02),
      (r.summary["max_displacement"], bend))
mid = np.abs(r.x[:, 0] - 50) < 1.5
got = np.abs(r.stress[mid, 0]).max()
check("and halfway along the stress is 30 MPa", near(got, 30.0, 0.08), got)
check("the wall takes the load", near(r.summary["reactions"][0]["force"][2],
                                      100.0, 0.001), r.summary["reactions"])
check("it says what it is doing", any("Meshing" in t for t in steps)
      and any("Solving" in t for t in steps), steps)
strength = materials.library().materials[STEEL].yield_strength
check("the safety factor is the yield strength over the peak",
      near(r.safety, strength / r.summary["max_stress"], 0.001), r.safety)
check("the report reads", any("Moves 0.1" in t for t in r.lines()),
      r.lines())

print("on an edge, with an expression, and the other way")
s.items[1].targets = [st.capture(beam, spot(beam.shape, "edge",
                                            (100, 5, 10)))]
s.items[1].value, s.items[1].flip = "2 * 50", True
r = st.run(beam, s)
top = int(np.abs(r.u[:, 2]).argmax())
check("the end goes up", r.u[top, 2] > 0
      and near(r.u[top, 2], bend, 0.03), r.u[top])
check("a line load's own stress is warned of",
      any("means nothing" in n for n in r.summary["notes"]),
      r.summary["notes"])

print("pulled, held so it may thin")
s = st.Study()
item(beam, s, st.FRICTIONLESS, [(0, 5, 5), (50, 0, 5), (50, 5, 0)])
item(beam, s, st.PRESSURE, (100, 5, 5), value="50", flip=True)
r = st.run(beam, s)
check("the stress is the same all over", near(r.mises.min(), 50, 0.001)
      and near(r.mises.max(), 50, 0.001), (r.mises.min(), r.mises.max()))
check("it grows and thins as it should",
      near(r.u[:, 0].max(), 50 / E * 100, 0.001)
      and near(-r.u[:, 1].min(), 0.3 * 50 / E * 10, 0.01),
      (r.u.max(0), r.u.min(0)))

print("twisted, and under its own weight")
s = st.Study()
item(beam, s, st.FIXED, (0, 5, 5))
item(beam, s, st.MOMENT, (100, 5, 5), value="10")
r = st.run(beam, s)
mid = np.abs(r.x[:, 0] - 50) < 4
got = np.linalg.norm(r.stress[mid][:, [3, 5]], axis=1).max()
check("10 N m twists it to 48 MPa of shear", near(got, 48.1, 0.1), got)
s = st.Study(gravity=True)
item(beam, s, st.FIXED, (0, 5, 5))
r = st.run(beam, s)
weight = materials.library().materials[STEEL].density * 10 * 9.81 / 1000
check("it weighs what it weighs", near(r.summary["weight"], weight, 0.001),
      (r.summary["weight"], weight))

print("a hole, pressed on by a pin")
plate = box((200, 40, 5), hole=(100, 20, 5))
s = st.Study()
item(plate, s, st.FIXED, (0, 20, 2.5))
item(plate, s, st.FORCE, (200, 20, 2.5), value="20000", flip=True)
s.fineness = 1.5
r = st.run(plate, s)
bore = np.hypot(r.x[:, 0] - 100, r.x[:, 1] - 20) < 5.01
got = r.stress[bore, 0].max()
want = 2.42 * 20000 / (30 * 5)
check("the stress beside a hole is what the handbook says",
      near(got, want, 0.07), (got, want))
s.items[1] = st.Item(kind=st.BEARING, id=2, name="Bearing", value="1000",
                     targets=[st.capture(plate, spot(
                         plate.shape, "face", (100, 20, 2.5)))],
                     direction=(1, 0, 0))
r = st.run(plate, s)
check("a bearing load pushes the way it is told",
      near(r.summary["applied"][0], 1000, 0.001)
      and abs(r.summary["applied"][1]) < 5, r.summary["applied"])
s.items[0] = st.Item(kind=st.PIN, id=1, name="Pin", tangential=True,
                     targets=list(s.items[1].targets))
s.items[1] = st.Item(kind=st.FORCE, id=2, name="Force", value="1000",
                     targets=[st.capture(plate, spot(
                         plate.shape, "face", (200, 20, 2.5)))])
r = st.run(plate, s)
check("a pin holds it", near(abs(r.summary["reactions"][0]["force"][0]),
                             1000, 0.001), r.summary["reactions"])

print("refused, in words")
s = st.Study()
check("nothing holds it", "nothing holds it" in refused(beam, s))
item(beam, s, st.FRICTIONLESS, (0, 5, 5))
check("nothing pushes on it", "nothing pushes" in refused(beam, s))
item(beam, s, st.FORCE, (100, 5, 5))
said = refused(beam, s)
check("held too little, and how it gets away", "slide along Y" in said
      and "turn about X" in said and "slide along X" not in said, said)
s.items[1].value = "wide"
check("a size that is no size", "wide" in refused(beam, s))
s.items[1] = st.Item(kind=st.PIN, id=2, name="Pin 1",
                     targets=list(s.items[0].targets))
s.gravity = True
check("a pin on a flat face", "round face" in refused(beam, s))

print("two plates welded, in an assembly")
base, rib = box((100, 40, 8)), box((8, 40, 52), "Aluminium 6061")
paths = [os.path.join(WORK, n) for n in ("Base.icpart", "Rib.icpart")]
base.save(paths[0])
rib.save(paths[1])
asm = AssemblyDocument()
low, up = asm.place(paths[0]), asm.place(paths[1])
up.placement.position = [46, 0, 8]
asm.rebuild()
s = st.Study()
item(asm, s, st.FIXED, [(0, 20, 4), (100, 20, 4)], occurrence=low.id)
item(asm, s, st.FORCE, (4, 20, 52), occurrence=up.id, value="500",
     direction=(1, 0, 0))
r = st.run(asm, s)
check("the load goes through the joint into the base",
      near(r.summary["reactions"][0]["force"][0], -500, 0.001),
      r.summary["reactions"])
rows = {b["name"]: b for b in r.summary["bodies"]}
check("each part with its own material", {b["material"] for b in
                                          rows.values()}
      == {STEEL, "Aluminium 6061"}, rows)
rise = 500 * 52 ** 3 / (3 * 68900 * 40 * 8 ** 3 / 12)
check("the rib bends at least as much as one built in would",
      rise < r.summary["max_displacement"] < 1.6 * rise,
      (rise, r.summary["max_displacement"]))
skin = st.bands(r, "mises", 10.0)
check("the face between them is not on the outside", not (
    (np.abs(skin.points[skin.triangles][:, :, 2] - 8).max(1) < 0.2)
    & (np.abs(skin.points[skin.triangles][:, :, 0] - 50).max(1) < 3)
    & (np.abs(skin.points[skin.triangles][:, :, 1] - 20).max(1) < 19)).any())
up.placement.position = [46, 0, 9]
asm.rebuild()
said = refused(asm, s)
check("1 mm apart they are not joined, and it says which is loose",
      "Rib" in said and "touch" in said, said)
up.placement.position = [46, 0, 8]
asm.rebuild()

print("kept with the model")
st.keep(beam, st.Study("Bend", gravity=True))
b = st.studies_of(beam)[0]
item(beam, b, st.FIXED, (0, 5, 5))
item(beam, b, st.FORCE, (100, 5, 5), value="L / 2",
     direction=(0, 0, -1))
st.keep(beam, b)
path = beam.save(os.path.join(WORK, "Beam.icpart")) \
    or os.path.join(WORK, "Beam.icpart")
again = Document.load(path)
again.rebuild()
kept = st.studies_of(again)
check("saved and opened", len(kept) == 1 and kept[0].to_dict()
      == b.to_dict(), [k.to_dict() for k in kept])
again.features[0].a = "140"
again.rebuild()
kept[0].items[1].value = "100"
r = st.run(again, kept[0])
check("a longer beam keeps its load on its end",
      near(r.x[int(np.abs(r.u[:, 2]).argmax()), 0], 140, 0.001),
      r.summary["max_displacement_at"])
st.keep(asm, s)
where = os.path.join(WORK, "Weld.icasm")
asm.save(where)
check("in an assembly too",
      len(st.studies_of(AssemblyDocument.load(where))) == 1)

print("finer until it settles")
s = st.Study(refine=3)
item(plate, s, st.FIXED, (0, 20, 2.5))
item(plate, s, st.FORCE, (200, 20, 2.5), value="20000", flip=True)
r = st.run(plate, s)
check("more than one mesh, and the last two agree", len(r.tried) > 1
      and near(r.tried[-1]["max_stress"], r.tried[-2]["max_stress"], 0.1),
      r.tried)

print("the picture")
for what, _name, _unit in st.Result.FIELDS:
    got = st.bands(r, what)
    if not (len(got.triangles) and np.isfinite(got.points).all()
            and len(got.legend) == 12):
        check(what, False)
flat = st.bands(r, "mises")
p = flat.points[flat.triangles]
area = np.linalg.norm(np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]),
                      axis=1).sum() / 2
check("cut into bands it is still the whole outside", near(
    area, kernel.surface_area(plate.shape), 0.01),
    (area, kernel.surface_area(plate.shape)))
check("a scale that shows the bend", st.natural_scale(r) >= 1)

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
