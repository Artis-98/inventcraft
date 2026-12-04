"""0.6.0 batch 6, headless: inspect, analysis and generators.

Live readout and named measure, filled properties, region and section
properties, draft, zebra, curvature and thickness maps, revisions' faces;
interference, clearance, motion sweep, play, order, tool access,
fastener, tip-over and thermal checks; bolted connections and Insert
Fasteners, bearings with their life, shafts with their stress, gears,
pulleys, belts and springs, and the hand checks; and the agent's side.
"""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import (asmcheck, asmtools, content, generators as g,  # noqa
                        inspection as ins, kernel)
from inventcraft.core.assembly import (AssemblyConstraint, AssemblyDocument,  # noqa
                                 Attachment)
from inventcraft.core.constraints3d import MATE, PLANE, Frame  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch6_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-3):
    return abs(a - b) <= tol * max(1.0, abs(b))


def plate(name, w, d, t, holes=(), material="Generic"):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d),
                                              (0, d)], t, holes=holes)
    doc.material = material
    doc.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    doc.save(path)
    return path


# ==========================================================================
print("49, 50: the readout and a named measure")
box = kernel.box(40, 20, 10)
faces = kernel.faces(box)
flat = [f for f in faces if kernel.face_normal(f)
        and abs(kernel.face_normal(f)[2]) > 0.9]
check("one face: its area", ins.readout([flat[0]]).startswith("Face: Area"),
      ins.readout([flat[0]]))
check("several faces: their total", "total area" in ins.readout(faces[:3]))
r = ins.named(flat[0], flat[1])
check("face to face, with its gap", r["what"] == "face to face"
      and near(r["gap"], 10.0), r)
check("and the farthest", near(r["max"]["distance"],
                               math.sqrt(40 ** 2 + 20 ** 2 + 10 ** 2), 0.01),
      r["max"])
c1 = [f for f in kernel.faces(kernel.cylinder(5, 30))
      if not kernel.face_normal(f)][0]
c2 = [f for f in kernel.faces(kernel.translate(kernel.cylinder(3, 30),
                                               (20, 0, 0)))
      if not kernel.face_normal(f)][0]
r = ins.named(c1, c2, farthest=False)
check("axis to axis", r["what"] == "axis to axis"
      and near(r["axis_distance"], 20.0) and near(r["distance"], 12.0), r)

print("52: filled")
spool = Document()
content._Part(spool).disc("Spool", 0.0, 200, 60, 52)
spool.material = "PLA"
spool.rebuild()
empty = spool.mass_properties()["mass_g"]
ins.set_contents(spool, "Filament", "1 kg")
full = spool.mass_properties()
check("the contents count", near(full["mass_g"], empty + 1000.0)
      and near(full["empty_mass_g"], empty), (empty, full.get("mass_g")))
check("grams as typed", ins.grams("5 kg") == 5000.0
      and ins.grams("750 g") == 750.0 and ins.grams("2 lb") > 900)
ins.set_contents(spool, "", 0)
check("emptied", near(spool.mass_properties()["mass_g"], empty))

print("53: region and section")
s = ins.section(box, (20, 10, 5), (1, 0, 0))
check("a box's section", near(s.area, 200.0) and near(
    sorted([s.iuu, s.ivv])[0], 20 * 10 ** 3 / 12.0) and near(
    sorted([s.iuu, s.ivv])[1], 10 * 20 ** 3 / 12.0), s.to_dict())
s = ins.region([flat[0]])
check("a face's region", near(s.area, 800.0) and near(s.perimeter, 120.0)
      and near(s.i1, 20 * 40 ** 3 / 12.0) and near(s.i2, 40 * 20 ** 3 / 12),
      s.to_dict())

print("54, 56: maps")
m = ins.draft(box, (0, 0, 1), 1.0)
check("a box's walls have no draft", len(m.summary["weak_faces"]) == 4, m.lines())
tapered = kernel.cone(20, 18, 10) if hasattr(kernel, "cone") else None
if tapered is not None:
    m = ins.draft(tapered, (0, 0, 1), 1.0)
    check("a tapered one has", not m.summary["weak_faces"], m.lines())
m = ins.zebra(kernel.sphere(10))
check("zebra stripes, both shades", len(set(map(tuple, m.colours))) == 2)
m = ins.curvature(kernel.sphere(10))
check("a ball's curvature", near(m.summary["tightest_radius"], 10.0, 0.02),
      m.lines())
m = ins.thickness(plate_shape := kernel.box(30, 30, 2), 3.0)
check("a 2 mm plate is thin", near(m.summary["thinnest"], 2.0, 0.01)
      and m.summary["thin_faces"], m.lines())

print("58: revisions' faces")
before = kernel.box(20, 20, 10)
after = kernel.boolean(before, kernel.cylinder(3, 10, (10, 10, 0)), "cut")
changes = ins.face_changes(before, after)
check("the hole's face is new", len(changes["new"]) >= 1
      and len(changes["same"]) >= 4, changes["lines"])

# ==========================================================================
print("the assembly checks")
top = plate("Top", 40, 40, 6, [((10, 20), 5.5), ((30, 20), 5.5)], "PLA")
blk = plate("Block", 40, 40, 20, [((10, 20), 4.2), ((30, 20), 4.2)],
            "Aluminium 6061")
a = AssemblyDocument()
a.path = os.path.join(WORK, "rig.icasm")
a.save(a.path)
ob, ot = a.place(blk), a.place(top)
a.rebuild()
asmtools.connect(a, ot.id, "Bore 5.5.3", ob.id, "Bore 4.2.1")
asmtools.connect(a, ot.id, "Bore 5.5.4", ob.id, "Bore 4.2.2")
a.rebuild()

print("86, 90: Insert Fasteners")
joints = g.insert_fasteners(a, ot.id, "Bore 5.5.1")
a.rebuild()
check("a screw in each hole", len(joints) == 2
      and all(j.size == "M5" and j.length == 16 for j in joints),
      [j.lines() for j in joints])
check("with washers", sum(1 for o in a.occurrences
                          if "7089" in o.name) == 2)
rep = asmcheck.fastener_check(a)
check("enough thread in the aluminium", sum(
    1 for f in rep.findings if f.level == "ok") == 2, rep.lines())
rep = asmcheck.interference(a)
check("the threads are not interference", not rep.faults
      and len(rep.findings) == 3, rep.lines())
rep = asmcheck.tool_access(a)
check("room for the key", all(f.level == "ok" for f in rep.findings),
      rep.lines())
rep = asmcheck.order(a)
check("it goes together in order", not rep.faults, rep.lines())

print("100: what the fastener check finds")
b = AssemblyDocument()
b.path = os.path.join(WORK, "short.icasm")
b.save(b.path)
pb = b.place(plate("Deep", 40, 40, 20, [((20, 20), 4.2)], "PLA"))
pt = b.place(plate("Lid", 40, 40, 4, [((20, 20), 5.5)], "PLA"))
b.rebuild()
asmtools.connect(b, pt.id, "Bore 5.5.2", pb.id, "Bore 4.2.1")
b.rebuild()
from inventcraft.core import standard_parts as sp                     # noqa: E402
screw = b.place(sp.write_part(sp.spec("iso-4762", "M5", 8), WORK))
b.rebuild()
asmtools.connect(b, screw.id, "Shaft 5.1", pt.id, "Bore 5.5.1")
b.rebuild()
rep = asmcheck.fastener_check(b)
text = "\n".join(rep.lines())
check("too little thread in PLA", any(
    f.level == "fault" and "thread" in f.text for f in rep.findings), text)
check("and no washer on a printed part", "washer" in text, text)

print("94: clearance")
c = AssemblyDocument()
c.path = os.path.join(WORK, "gap.icasm")
c.save(c.path)
o1 = c.place(plate("A", 10, 10, 10))
o2 = c.place(plate("B", 10, 10, 10))
o2.placement.position = [10.5, 0.0, 0.0]
c.rebuild()
rep = asmcheck.clearance(c, 1.0)
check("the half millimetre", any(f.value and near(f.value, 0.5)
                                 for f in rep.findings), rep.lines())
rep = asmcheck.clearance(c, 1.0, ids=[o1.id], axis="+X")
check("how far it moves along X", any(f.value is not None and near(
    f.value, 0.5, 0.02) for f in rep.findings), rep.lines())

print("95, 96: the sweep and the play")
lift = AssemblyConstraint(
    id=c.new_id(), kind=MATE, name="Slide",
    a=Attachment(occurrence=o2.id, kind="face",
                 frame=Frame(PLANE, (0, 5, 5), (-1, 0, 0))),
    b=Attachment(occurrence=o1.id, kind="face",
                 frame=Frame(PLANE, (10, 5, 5), (1, 0, 0))),
    offset="5")
c.constraints.append(lift)
c.rebuild()
rep = asmcheck.sweep(c, lift.id, 5.0, -2.0, 7)
check("the sweep finds the clash", rep.faults
      and "B:1" in rep.faults[0].text, rep.lines())
rep = asmcheck.play(c)
check("a mate leaves it free to slide and turn", any(
    "slides along" in f.text and "turns about +X" in f.text
    for f in rep.findings), rep.lines())

print("101: tip-over")
t = AssemblyDocument()
t.path = os.path.join(WORK, "tower.icasm")
t.save(t.path)
t.place(plate("Base", 40, 40, 5, (), "Steel, Mild"))
mast = t.place(plate("Mast", 5, 5, 100, (), "Steel, Mild"))
mast.placement.position = [17.5, 17.5, 5.0]
t.rebuild()
rep = asmcheck.tip_over(t)
check("stands, and says when it falls", rep.data["stable"] and
      5.0 < rep.data["tip_angle"] < 60.0, rep.lines())
mast.placement.position = [120.0, 17.5, 5.0]
t.occurrences[1].grounded = True
t.rebuild()
rep = asmcheck.tip_over(t)
check("a mast hung out over the edge does not", not rep.data["stable"]
      or rep.data["tip_angle"] < 5.0, rep.lines())

print("126: thermal")
h = AssemblyDocument()
h.path = os.path.join(WORK, "hot.icasm")
h.save(h.path)
motor = h.place(sp.write_part(sp.spec("nema-motor", "NEMA 17"),
                              os.path.join(WORK, "Library")))
bracket = h.place(plate("Bracket", 42, 42, 5, (), "PLA"))
h.rebuild()
box_m = kernel.bounding_box(motor.placed())
bracket.placement.position = [box_m[0], box_m[1], box_m[5]]
h.rebuild()
rep = asmcheck.thermal(h)
check("PLA on a stepper", any("PLA" in f.text and "PETG" in f.text
                              for f in rep.findings), rep.lines())
from inventcraft.core import asmcheck as _ac                             # noqa: E402
check("PETG there is fine", _ac._softens("PETG") > 65.0)

# ==========================================================================
print("87: bearings")
c608, info = g.rating_estimate(8, 22)
check("a 608's rating near its catalogue 3.45 kN", 3000 < c608 < 3900,
      c608)
life = g.bearing_life("608", 200, 0, 1500)
check("its life", near(life.hours, (c608 / 200) ** 3 * 1e6 / 90000, 0.001),
      life.lines())
pick = g.choose_bearing(20, 1000, 0, 1000, 20000)
check("one that lasts first", pick[0].hours >= 20000, [
    (b.name, round(b.hours)) for b in pick])
bd = g.bearing_part("6204")
check("a bearing as a part", near(kernel.bounding_box(bd.shape)[3], 23.5,
                                  0.01))

print("88: shafts")
sh = g.Shaft([(20, 17), (80, 20), (20, 17), (30, 12)])
part = sh.part()
check("the stepped shaft", near(kernel.volume(part.shape), math.pi / 4 * (
    17 ** 2 * 20 + 20 ** 2 * 80 + 17 ** 2 * 20 + 12 ** 2 * 30), 0.002)
    and any(p.name.startswith("shoulder") for p in part.ports))
r = sh.check((10, 110), [(60, 0, -1000)], 0.0)
check("its bending stress by hand", near(r["max_stress"],
                                         32 * 25000 / (math.pi * 20 ** 3),
                                         0.02), r["lines"])
check("the deflection by hand", near(r["max_deflection"],
                                     1000 * 100 ** 3 / (48 * 210000 *
                                                        math.pi * 20 ** 4
                                                        / 64), 0.05),
      r["max_deflection"])

print("89: gears, pulleys, springs")
gear = g.spur_gear(1.0, 20, 6, 5)
check("a gear's tip", near(kernel.bounding_box(gear.shape)[3], 11.0, 0.01))
pair = g.gear_pair(1.0, 20, 40, 6)
check("their centre distance", pair["centre_distance"] == 30.0
      and 1.4 < pair["contact_ratio"] < 1.9)
check("a pulley", kernel.volume(g.pulley(30, 6.35).shape) > 0)
bt = g.belt(20, 40, 150)
check("the belt", bt["teeth"] == 180 and abs(bt["centre_for_belt"] - 150)
      < 1)
spring = g.Spring(1.0, 10, 30, 8)
check("a spring's rate", near(spring.rate, 79300 / (8 * 9 ** 3 * 8), 1e-6))
check("and its part", kernel.volume(spring.part().shape) > 0)

print("124: hand checks")
check("a snap that is fine", g.snap_fit(15, 1.5, 1.0)["ok"])
check("one that is not", not g.snap_fit(8, 2, 1.5)["ok"])
bm = g.beam(100, 100, "simply", "point", "round", 10)
check("a beam", near(bm["stress"], 2500 * 5 / (math.pi * 10 ** 4 / 64)))
bs = g.bolt_shear(5000, "M5", 2)
check("bolts in shear", near(bs["stress"], 5000 / (2 * 14.2)))

# ==========================================================================
print("the agent's side")
from inventcraft.bridge.host import InProcessHost                       # noqa: E402

host = InProcessHost()
got = host.call("assembly_tool", {"action": "calc", "calc": "bearing_life",
                                  "bearing": "6204", "radial": 1000,
                                  "rpm": 1000})
check("a bearing's life with no document", got.get("hours", 0) > 1000,
      got)
part = host.call("new_document", {"type": "part"})["doc"]
host.call("save_document", {"doc": part, "path": os.path.join(
    WORK, "agentpart.icpart")})
got = host.call("open_document", {"path": blk})
d = got["doc"]
got = host.call("inspect", {"doc": d, "analysis": {
    "kind": "section", "origin": [20, 20, 10], "normal": [0, 0, 1]}})
check("a section through the block", near(
    got["analysis"]["area"], 1600 - 2 * math.pi * 2.1 ** 2, 0.01), got)
got = host.call("inspect", {"doc": d, "analysis": {"kind": "thickness",
                                                   "minimum": 3}})
check("its thinnest wall", got["analysis"].get("thinnest", 0) > 0, got)
asm = host.call("open_document", {"path": a.path})["doc"]
got = host.call("assembly_tool", {"doc": asm, "action": "check",
                                  "check": "order"})
check("a check by the agent", "findings" in got and got["faults"] == 0,
      got)
got = host.call("assembly_tool", {"doc": asm, "action": "generate",
                                  "part": "gear_pair", "module": 1,
                                  "z1": 18, "z2": 36, "width": 5,
                                  "bore": 5})
check("a gear pair placed", len(got.get("placed", [])) == 2, got)

# ==========================================================================
print("bearings past a 10 mm bore, from BOLTS")
from inventcraft.core import bearings as _b, libsearch                  # noqa: E402
check("a 6305 in the library", _b.find("6305") is not None
      and _b.find("6305").outside == 62.0)
check("a shielded one by its name", _b.find("16005-2Z") is not None)
hits = libsearch.search("a bearing for a 25 mm shaft under 50 OD")
check("search finds them", hits and all(h.spec.get("size", "").startswith(
    ("6005", "16005")) for h in hits[:4]), [h.spec for h in hits[:4]])
check("a thin one rates less than a wide one", g.rating_estimate(
    25, 47, 8)[0] < g.rating_estimate(25, 47, 12)[0])

print("batch 4's print joints")
from inventcraft.core import printjoints as pj, printfeatures as pf     # noqa: E402
from inventcraft.core.sketch import Sketch                              # noqa: E402
from inventcraft.core.features import SketchFeature                     # noqa: E402


def joint(cls, draw, **kw):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (60, 0), (60, 40),
                                              (0, 40)], 10)
    doc.rebuild()
    v0 = kernel.volume(doc.shape)
    sk = Sketch(content._xy(10), "S")
    draw(sk)
    sf = SketchFeature(name="S")
    sf.sketch = sk
    doc.add_feature(sf)
    f = cls(sketch_id=sf.id, **kw)
    doc.add_feature(f)
    doc.rebuild()
    bad = [x.name for x in doc.features if getattr(x, "error", None)]
    return kernel.volume(doc.shape) - v0, bad


along = lambda s: s.add_line((5, 20), (55, 20))                 # noqa: E731
dot = lambda s: s.add_point(30, 20)                              # noqa: E731
dv, bad = joint(pj.TabSlotFeature, along)
check("two tabs", not bad and near(dv, 2 * 8 * 3 * 3), (dv, bad))
dv, bad = joint(pj.TabSlotFeature, along, kind="slot")
check("and their slots, with the fit", not bad and dv < -2 * 8 * 3 * 3)
dv, bad = joint(pj.DovetailFeature, lambda s: s.add_line((0, 20), (60, 20)))
check("a dovetail tongue", not bad and near(dv, 60 * 4 * (8 + 8 + 8 * math.tan(
    math.radians(15))) / 2, 0.002), (dv, bad))
dv, bad = joint(pj.FingerJointFeature, lambda s: s.add_line((0, 0), (60, 0)))
check("finger joint", not bad and near(dv, 3 * (12 - 0.3) * 3 * 3), dv)
dv, bad = joint(pj.TBoltPocketFeature, dot)
check("a T-bolt pocket", not bad and dv < -500, dv)
dv, bad = joint(pj.RestFeature, lambda s: s.add_circle((30, 20), 8))
check("a rest", not bad and near(dv, math.pi * 64 * 2, 0.01), dv)
dv, bad = joint(pj.TwistLockFeature, dot)
check("a twist lock's spigot", not bad and dv > math.pi * 100 * 9, dv)
dv, bad = joint(pj.TwistLockFeature, dot, kind="socket", diameter="16")
check("and its socket", not bad and dv < -math.pi * 8.25 ** 2 * 6.7, dv)
dv, bad = joint(pf.SnapFitFeature, dot, style="nub")
check("a snap fit with a nub", not bad and dv > 12 * 1.6 * 5, dv)
tray = Document()
b = content._Part(tray)
b.polygon("Tray", 0.0, [(0, 0), (60, 0), (60, 40), (0, 40)], 20)
b.polygon("Pocket", 2.0, [(2, 2), (58, 2), (58, 38), (2, 38)], 18,
          operation="cut")
tray.rebuild()
v0 = kernel.volume(tray.shape)
sk = Sketch(content._xy(15), "S")
sk.add_line((20, 10), (40, 10))
sf = SketchFeature(name="S")
sf.sketch = sk
tray.add_feature(sf)
tray.add_feature(pj.RibFeature(sketch_id=sf.id))
tray.rebuild()
check("a rib down to the floor and out to the walls", near(
    kernel.volume(tray.shape) - v0, 1.6 * 13 * 56, 0.01))

print("an unsaved assembly")
try:
    g._library_folder(AssemblyDocument())
    said = ""
except g.NotSaved as exc:
    said = str(exc)
check("asks to be saved before parts are made for it", "save" in said)

print("zebra, smooth")
m = ins.zebra(kernel.cylinder(10, 20), (1, 1, -1), up=(0, 0, 1))
check("the stripes' edges split finer", len(m.mesh.triangles) > len(
    ins.mesh(kernel.cylinder(10, 20), 0.08, 0.2).triangles))

print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
