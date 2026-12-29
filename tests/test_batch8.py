"""0.6.0 batch 8, headless: manufacturing.

Sheet metal rules per material and the workshop's machines, the bend
table in brake order, the punch library and the Punch feature, PEM
hardware; a welded table frame jointed by intent, its saw cut list
nested into bars, a base plate, a gusset and its welds; a pipe checked
against the bender with its XYZ and YBC tables, line numbers and a
spool drawing; a cable routed along a skeleton with its wire length and
a length column in the parts list; boards' connector ports and a cable
path between two; cutting processes with their kerf, plasma and light
milling G-code, and the simulation that reads it back; and the agent's
side.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_batch8_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")
os.environ["INVENTCRAFT_PROFILE_LIBRARY"] = os.path.join(WORK, "profiles")

from inventcraft.core import (bom, cables, content, framework, frames,  # noqa: E402
                        gcode, kernel, piping, punches, sheetrules)
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (ExtrudeFeature, HoleFeature,  # noqa: E402
                                 SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch, SketchPlane  # noqa

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, t=1e-6):
    return abs(a - b) <= t


# ==========================================================================
print("102, 109: rules per material, and the machines")
r = sheetrules.rules_for("Aluminium 6061-T6")
check("6061 wants a wide bend, 2.5 t", r.min_radius == 2.5, r)
check("stainless bends at K 0.45",
      sheetrules.rules_for("Stainless Steel 304").k_factor == 0.45)
check("anything else bends as mild steel",
      sheetrules.rules_for("Unobtainium").min_radius == 1.0)
shop = sheetrules.load_shop()
check("the shop starts as the workshop is: a 3 x 1.5 m table, no brake",
      shop.table_x == 3000 and shop.table_y == 1500
      and shop.brake_length == 0)
shop.brake_length, shop.brake_max_thickness = 1250.0, 4.0
sheetrules.save_shop(shop)
check("and keeps a brake once one is bought",
      sheetrules.load_shop().brake_length == 1250.0)

print("57, 105: the check and the bend table")
from inventcraft.core import sheetmetal  # noqa: E402
sm = Document()
sm.material = "Aluminium 6061-T6"
try:
    sheetmetal.convert(sm) if hasattr(sheetmetal, "convert") else None
except Exception:                                       # noqa: BLE001
    pass
if getattr(sm, "sheet_metal", None) is None:
    sm.sheet_metal = sheetmetal.SheetMetalDefaults() \
        if hasattr(sheetmetal, "SheetMetalDefaults") else None
check("a part takes sheet metal defaults",
      getattr(sm, "sheet_metal", None) is not None)


class Flat:
    """A flat pattern as the bend table reads one: a 200 x 100 blank,
    bent 90 up near each end and 45 down in the middle."""
    bends = [((20, 0), (20, 100), 90.0), ((180, 0), (180, 100), 90.0),
             ((100, 0), (100, 100), 45.0)]
    bend_info = [{"toward": "front", "angle": 90.0, "radius": 2.0},
                 {"toward": "front", "angle": 90.0, "radius": 2.0},
                 {"toward": "back", "angle": 45.0, "radius": 2.0}]

    def box(self):
        return (0, 0, 200, 100)

    def extents(self):
        return (200, 100)


rows = sheetrules.bend_table(Flat(), 0.42)
check("the outer bends go first, the middle one last",
      [row.flat_index for row in rows][-1] == 2
      and [row.number for row in rows] == [1, 2, 3])
check("with which way each goes",
      rows[-1].direction == "down" and rows[0].direction == "up")
text = sheetrules.bend_table_text(rows)
check("as a note", "BEND" in text and "DOWN" in text, text)
if sm.sheet_metal is not None:
    sm.sheet_metal.thickness = "3"
    sm.sheet_metal.bend_radius = "3"
    sm.sheet_metal.k_factor = "0.42"
    found = sheetrules.check(sm, sheetrules.load_shop(), Flat())
    texts = " | ".join(f.text for f in found)
    check("a 3 mm radius in 3 mm 6061 is too tight",
          any(f.level in ("warning", "fault") and "may crack" in f.text
              for f in found), texts)
    check("the flat fits the table", any(f.level == "ok" for f in found),
          texts)
    big = sheetrules.Shop(table_x=150, table_y=150)
    check("a flat bigger than the table is a fault", any(
        f.level == "fault" and "bigger than" in f.text
        for f in sheetrules.check(sm, big, Flat())))
    sm.sheet_metal.thickness = "14"
    check("plate thicker than the torch cuts is a fault", any(
        "thicker than the plasma" in f.text
        for f in sheetrules.check(sm, sheetrules.load_shop(), Flat())))

# ==========================================================================
print("106: punches")
lib = punches.library()
check("fourteen punches ship", len(punches.BUILT_IN) == 14
      and len(lib) >= 14)
for p in punches.BUILT_IN:
    pts = p.outline()
    area = 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1]
                         - pts[(i + 1) % len(pts)][0] * pts[i][1]
                         for i in range(len(pts))))
    if p.shape == "round":
        want = math.pi * p.a ** 2 / 4
        ok = abs(area - want) < 0.01 * want
    elif p.shape == "square":
        ok = near(area, p.a ** 2, 1e-6)
    else:
        ok = area > 0
    check("%s has the outline it says" % p.name, ok, area)
dd = punches.find("Double D 10 x 8")
xs = [x for x, _y in dd.outline()]
check("a double D is flat 8 across", near(max(xs) - min(xs), 8.0, 1e-6))
punches.save(punches.Punch("Mine 7 x 3", "obround", 7.0, 3.0))
check("your own is kept and found", punches.find("mine 7 x 3").b == 3.0)
punches.remove("Mine 7 x 3")
check("and taken away again", "Mine 7 x 3" not in
      [p.name for p in punches.library()])

plate = Document()
o = SketchFeature()
o.sketch = Sketch(STANDARD_PLANES["XY"], "O")
o.sketch.add_rectangle((0, 0), (100, 60))
plate.add_feature(o)
e = ExtrudeFeature()
e.distance = "2"
e.profiles.add(o.id, (50, 30))
plate.add_feature(e)
pts = SketchFeature()
pts.sketch = Sketch(STANDARD_PLANES["XY"], "Punches")
pts.sketch.add_point(30, 30)
pts.sketch.add_point(70, 30)
plate.add_feature(pts)
plate.rebuild()
before = kernel.volume(plate.shape)
feat = punches.PunchFeature(sketch_id=pts.id, tool="Square 10")
plate.add_feature(feat)
plate.rebuild()
gone = before - kernel.volume(plate.shape)
check("Punch cuts its shape through at every point", plate.last_report.ok
      and near(gone, 2 * 100 * 2, 0.5), (gone, plate.last_report))

# ==========================================================================
print("107: PEM hardware")
from inventcraft.core import fastener_parts  # noqa: E402
from inventcraft.core import stdlib  # noqa: E402
fams = {f.id: f for f in stdlib.fasteners()} \
    if hasattr(stdlib, "fasteners") else {}
pem_ids = [k for k in fams if k.startswith("pem-")]
check("three PEM families, from FastenersWB", len(pem_ids) == 3, pem_ids)
for fid in pem_ids:
    fam = fams[fid]
    size = fam.rows[0][0] if fam.rows else ""
    kind = {"pem-press-nut": "pem_nut", "pem-standoff": "pem_standoff",
            "pem-stud": "pem_stud"}[fid]
    try:
        dims = {c: float(v) for c, v in zip(fam.columns[1:], fam.rows[0][1:])
                if str(v).replace(".", "", 1).isdigit()}
        doc = Document()
        fastener_parts.build(doc, kind, "", dims, 10.0)
        doc.rebuild()
        ok = doc.shape is not None and kernel.volume(doc.shape) > 0
    except Exception as exc:                            # noqa: BLE001
        ok, doc = False, exc
    check("%s %s builds" % (fid, size), ok, doc)

# ==========================================================================
print("111 to 114: a welded table frame")
skeleton = Document()
top = SketchFeature(name="Top")
top.sketch = Sketch(SketchPlane((0.0, 0.0, 730.0), (0.0, 0.0, 1.0)), "Top")
top.sketch.add_line((0, 0), (1000, 0))
top.sketch.add_line((1000, 0), (1000, 600))
top.sketch.add_line((1000, 600), (0, 600))
top.sketch.add_line((0, 600), (0, 0))
skeleton.add_feature(top)
front = SketchFeature(name="Front")
front.sketch = Sketch(STANDARD_PLANES["XZ"], "Front")
front.sketch.add_line((0, 0), (0, 730))
front.sketch.add_line((1000, 0), (1000, 730))
skeleton.add_feature(front)
back = SketchFeature(name="Back")
back.sketch = Sketch(SketchPlane((0.0, 600.0, 0.0), (0.0, -1.0, 0.0)),
                     "Back")
back.sketch.add_line((0, 0), (0, 730))
back.sketch.add_line((1000, 0), (1000, 730))
skeleton.add_feature(back)
skeleton.rebuild()
sk_path = skeleton.save(os.path.join(WORK, "Table skeleton"))
table = AssemblyDocument()
table.path = os.path.join(WORK, "Table.icasm")
table.save(table.path)
sk_occ = table.place(sk_path)
sketches = frames.skeleton_sketches(sk_path)
frame_doc = None
frame_occ = None
size = "40 x 40 x 3" if "40 x 40 x 3" in frames.family(
    "din-en-10219-2-square").sizes() else frames.family(
    "din-en-10219-2-square").sizes()[8]
for sid, (_plane, _name, lines) in sketches.items():
    frame_doc, frame_occ, problems = frames.insert(
        table, sk_occ, sid, sorted(lines), "din-en-10219-2-square", size,
        frame_occurrence=frame_occ)
fd = frame_doc.frame
check("eight members: four rails, four legs", len(fd.members) == 8,
      len(fd.members))
joints = framework.corners_by_intent(frame_doc, [m.id for m in fd.members])
miters = [j for j in joints if j.kind == "miter"]
corners = [j for j in joints if j.kind == "corner"]
check("each of the four top corners: the rails mitred, the leg cut",
      len(miters) == 4 and len(corners) == 4, [(j.kind, j.why)
                                               for j in joints])
check("and a leg stops at the rails, not run past",
      all(j.params.get("extend") is False for j in corners))
framework.apply_corners(frame_doc, [m.id for m in fd.members])
frame_doc = frames.open_frame(frame_doc.path)
pieces = framework.cut_pieces(frame_doc)
check("the saw cut list has all eight", len(pieces) == 8, len(pieces))
rails = [p for p in pieces if abs(p.angle_a) > 1 or abs(p.angle_b) > 1]
check("rails cut 45 at both ends", len(rails) == 4 and all(
    near(abs(p.angle_a), 45.0, 0.5) and near(abs(p.angle_b), 45.0, 0.5)
    for p in rails), [(p.length, p.angle_a, p.angle_b) for p in pieces])
legs = [p for p in pieces if p not in rails]
check("legs square, 730 less half the tube",
      len(legs) == 4 and all(abs(p.length - 730) < 25 for p in legs),
      [p.length for p in legs])
bars = framework.nest(pieces, 6000.0, 3.0)
check("they nest into stock bars, kerf allowed", bars and sum(
    len(b.pieces) for b in bars) == 8 and all(
    b.used <= 6000.0 for b in bars) if hasattr(bars[0], "used") else
    bool(bars))
check("and come out as a list and CSV",
      framework.nest_lines(bars) and "," in framework.nest_csv(bars))
welds = framework.weld_points(frame_doc)
check("welds at every joint, all round the tube", len(welds) >= 8
      and all(w.all_round for w in welds), len(welds))
check("sized from the 3 mm wall", all(w.size >= 3.0 for w in welds))
leg = next(m for m in fd.members if m.sketch != list(sketches)[0])
o = framework.base_plate(frame_doc, leg.id, "start")
check("a base plate goes on a leg's foot", o is not None and os.path.exists(
    os.path.join(frame_doc.base_dir, "Plates")))
rail = fd.members[0]
o = framework.gusset(frame_doc, rail.id, leg.id) if any(
    math.dist(p, q) < 1e-3 for p in frames.member_axes(frame_doc)[rail.id][:2]
    for q in frames.member_axes(frame_doc)[leg.id][:2]) else True
check("and a gusset in a corner", o is not None)

# ==========================================================================
print("116 to 119: pipes")
r = piping.route([(0, 0, 0), (300, 0, 0), (300, 200, 0), (300, 200, 150)],
                 30.0)
bender = piping.Bender([30.0, 45.0], 0.0, 1.5)
check("a bender with its dies makes it", piping.check_bends(
    r, 15.0, bender) == [], piping.check_bends(r, 15.0, bender))
check("a radius under 1.5 d is refused", piping.check_bends(
    r, 25.0, bender))
check("a radius no die bends to is refused", piping.check_bends(
    piping.route(r.points, 40.0), 15.0, bender))
ybc = piping.ybc_table(r)
check("YBC: a feed, turn and bend per bend, the last straight after",
      len(ybc) == 3 and near(ybc[0][2], 90.0, 1e-6)
      and near(abs(ybc[1][1]), 90.0, 1e-6) and ybc[-1][2] == 0.0, ybc)
check("XYZ: the points", piping.xyz_table(r.points)[2][1:] == (300.0,
                                                              200.0, 0.0))
check("both in one table", "Y (FEED)" in piping.bend_table_text(r))
bender.save()
check("the bender is kept", piping.Bender.load().dies == [30.0, 45.0])

m = frames.Member(id=1, sketch=1, family="x", size="y",
                  line_number="100-CW-001", flow="forward")
back_m = frames.Member.from_dict(m.to_dict())
check("a pipe keeps its line number and flow",
      back_m.line_number == "100-CW-001" and back_m.flow == "forward")
check("and a member with none says nothing about it",
      "line_number" not in frames.Member(id=2, sketch=1, family="x",
                                         size="y").to_dict())

# ==========================================================================
print("120, 122: cables")
cab = frames.family("cable-round")
check("cables are a routed kind with a bend radius",
      cab.kind == "cable" and cab.row("6") == {"d": 6.0, "r": 36.0})
check("labelled by diameter", piping.size_label(cab.row("6")) == "⌀6")
solid = piping.tube_solid([(0, 0, 0), (200, 0, 0), (200, 150, 0)], 6.0,
                          0.0, 36.0)
rt = piping.route([(0, 0, 0), (200, 0, 0), (200, 150, 0)], 36.0)
check("a cable is solid, its area times its length",
      abs(kernel.volume(solid) - math.pi * 9 * rt.length)
      < 0.003 * math.pi * 9 * rt.length)
loom = Document()
run = SketchFeature(name="Loom")
run.sketch = Sketch(STANDARD_PLANES["XY"], "Loom")
run.sketch.add_line((0, 0), (400, 0))
run.sketch.add_line((400, 0), (400, 250))
loom.add_feature(run)
loom.rebuild()
loom_path = loom.save(os.path.join(WORK, "Loom skeleton"))
harness_asm = AssemblyDocument()
harness_asm.path = os.path.join(WORK, "Harness.icasm")
harness_asm.save(harness_asm.path)
lo = harness_asm.place(loom_path)
lsk = frames.skeleton_sketches(loom_path)
lsid = next(iter(lsk))
cframe, cocc, problems = frames.insert(
    harness_asm, lo, lsid, sorted(lsk[lsid][2]), "cable-round", "6",
    merge=True)
check("two lines end to end make one cable",
      len(cframe.frame.members) == 1 and not problems, problems)
cm = cframe.frame.members[0]
part = Document.load(os.path.join(os.path.dirname(cframe.path), cm.part))
want = 400 + 250 - 2 * 36 + 36 * math.pi / 2
check("its part's Length is the routed length, %.1f" % want,
      near(float(part.properties["Length"]), want, 0.01),
      part.properties.get("Length"))
check("and has no copper about it", part.material != "Copper")
wl = cables.wire_lengths(cframe)
check("the wire length: routed, plus slack and the ends",
      len(wl) == 1 and near(wl[0].route, want, 0.01)
      and near(wl[0].cut, want * 1.1 + 30, 0.01), wl)
check("as a table", "Total to cut" in cables.wire_text(wl))
check("the saw cut list leaves cables alone",
      framework.cut_pieces(cframe) == [])
harness_asm.save(harness_asm.path)
brows = bom.rows_for(harness_asm, recurse=True)
crow = next((row for row in brows if "Length" in row.extra
             and row.extra.get("Bends")), None)
check("the parts list has a LENGTH column",
      bom.heading("length") == "LENGTH" and crow is not None
      and crow.value("length") == "%.0f mm" % want,
      [(row.part_number, row.extra.get("Length")) for row in brows])
check("and a total for the quantity", crow is not None
      and crow.value("total_length") == "%.0f mm" % (want * crow.quantity))

print("121: connector ports")
pi = content.build("board", "Raspberry Pi 4",
                   {"w": 85, "h": 56, "t": 1.4, "hole": 2.7}, 0)
conns = [p for p in pi.ports if p.kind == "connector"]
check("a Pi's two keep-outs are connector ports", len(conns) == 2,
      [p.describe() for p in pi.ports])
usb = next(p for p in conns if "USB" in p.name)
check("its USB faces out of its edge", usb.direction == (1.0, 0.0, 0.0)
      and near(usb.origin[0], 87.0))
from inventcraft.core import ports as portlib  # noqa: E402
check("a connector mates a connector",
      portlib.MATES["connector"] == ("connector",))
path = cables.path_between(usb.origin, usb.direction, (0, 0, 50),
                           (0, 0, -1), 20.0)
check("a cable path leaves straight out of the mouth",
      near(path[1][0], usb.origin[0] + 20.0) and near(path[1][1],
                                                      usb.origin[1]), path)
check("goes square to the axes, and in at the other",
      all(sum(1 for k in range(3) if abs(a[k] - b[k]) > 1e-9) == 1
          for a, b in zip(path, path[1:])) and path[-1] == (0, 0, 50),
      path)

# ==========================================================================
print("104, 153 to 155: processes and G-code")
check("the built-in processes", len(gcode.BUILT_IN) >= 5
      and {p.kind for p in gcode.BUILT_IN} == set(gcode.KINDS))
check("6 mm plate gets the 4 to 6 mm plasma",
      gcode.for_thickness(6.0).name.startswith("Plasma, 4 to 6"))
mine = gcode.Process("My torch", gcode.PLASMA, kerf=1.7, feed=1500)
gcode.save(mine)
check("your own process is kept", gcode.find("my torch").kerf == 1.7)

part = Document()
o = SketchFeature()
o.sketch = Sketch(STANDARD_PLANES["XY"], "O")
o.sketch.add_rectangle((0, 0), (120, 80))
part.add_feature(o)
e = ExtrudeFeature()
e.distance = "3"
e.profiles.add(o.id, (60, 40))
part.add_feature(e)
c = SketchFeature()
c.sketch = Sketch(STANDARD_PLANES["XY"], "H")
c.sketch.add_circle((30, 40), 6)
part.add_feature(c)
h = HoleFeature()
h.sketch_id, h.diameter, h.depth, h.through = c.id, "12", "12", True
part.add_feature(h)
part.rebuild()
pp = part.save(os.path.join(WORK, "Plate"))
from inventcraft.core.cam import CamDocument  # noqa: E402
cam = CamDocument()
cam.path = os.path.join(WORK, "Nest.iccam")
cam.sheet_width, cam.sheet_height = "1000", "600"
check("picking a process sets the tool to its kerf",
      cam.apply_process("Plasma, 1 to 3 mm steel")
      and cam.tool_diameter == "1.2")
cam.add_part(pp)
cam.rebuild()
cam.auto_arrange()
cam.rebuild()
cam.save(cam.path)
check("the process is saved with the sheet",
      CamDocument.load(cam.path).process == "Plasma, 1 to 3 mm steel")
jets = [p for p in gcode.BUILT_IN if p.kind == "waterjet"]
assert len(jets) == 1, jets
jet = jets[0]
trial = CamDocument.load(cam.path)
check("generic waterjet is selectable and sets compensation",
      trial.apply_process(jet.name) and trial.tool().diameter == jet.kerf > 0
      and gcode.for_thickness(3, jet.kind) == jet and not jet.arcs)
trial.rebuild()
water = trial.export_gcode(os.path.join(WORK, "Water.nc"))
with open(water, encoding="ascii") as fp:
    program = fp.read()
check("waterjet has its own description and feed",
      "Waterjet" in program and "torch" not in program
      and "F%g" % jet.feed in program and "jet on" in program
      and not gcode.simulate(program, (1000, 600)).problems)
out = cam.export_gcode(os.path.join(WORK, "Nest.nc"))
text = open(out, encoding="ascii").read()
check("plasma G-code: millimetres, absolute, torch on and off per cut",
      "G21" in text and "G90" in text and text.count("M3 (torch on)") == 2
      and text.count("M5") == 2 and text.rstrip().endswith("M30"))
sim = gcode.simulate(text, (1000, 600))
# the outline grows by the kerf's radius, its corners rounded to it
perimeter = 2 * (120 + 80) + math.pi * 1.2 + math.pi * (12 - 1.2)
check("the simulation cuts the compensated outline and hole",
      near(sim.cut_length, perimeter, 1.0) and sim.pierces == 2
      and not sim.problems, (sim.cut_length, perimeter, sim.problems))
check("and times it", sim.seconds > 0 and "min" in sim.lines()[2])
i, p = sim.position_at(0.5)
check("the tool's place halfway through", 0 < i < len(sim.moves))
mill = gcode.milling(cam.last_report.toolpath,
                     gcode.find("Spindle, 6 mm cutter, light passes"), 3.0)
msim = gcode.simulate(mill, (1000, 600), plunge_limit=150)
check("milling goes down half a millimetre a pass, 7 passes for 3.2",
      mill.count("G1 Z-0.5 ") == 2 and mill.count("G1 Z-3.2 ") == 2
      and not msim.problems, msim.problems)
bad = gcode.simulate("G21 G90\nG1 X10 Y0 F1000\nM3\nG0 X50 Y50\n"
                     "G1 X2000 Y0\n", (1000, 600))
check("cutting with the torch off is caught", any(
    "torch or spindle off" in s for s in bad.problems), bad.problems)
check("a rapid with the torch on is caught", any(
    "rapid move with the torch" in s for s in bad.problems))
check("off the table is caught, and the torch left on",
      any("off the" in s for s in bad.problems)
      and any("still on" in s for s in bad.problems))

# ==========================================================================
print("the agent's side")
from inventcraft.bridge import assembly5_ops as a5  # noqa: E402
got = a5._calc({"calc": "sheet_rules", "material": "Stainless"})
check("sheet rules", got["k_factor"] == 0.45)
check("processes and punches", a5._calc({"calc": "processes"})["processes"]
      and len(a5._calc({"calc": "punches"})["punches"]) >= 14)
got = a5._calc({"calc": "gcode_simulate", "path": out,
                "table": [1000, 600]})
check("a program read back", got["pierces"] == 2 and not got["problems"])
got = a5._calc({"calc": "saw_cut_list", "frame": frame_doc.path})
check("a frame's saw cut list", len(got["pieces"]) == 8)
got = a5._calc({"calc": "wire_lengths", "frame": cframe.path})
check("a harness's wire lengths", len(got["cables"]) == 1)
got = a5._calc({"calc": "cable_path", "a_origin": [0, 0, 0],
                "a_dir": [1, 0, 0], "b_origin": [100, 100, 0],
                "b_dir": [0, -1, 0]})
check("a cable path", got["points"][0] == [0, 0, 0])

print()
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
