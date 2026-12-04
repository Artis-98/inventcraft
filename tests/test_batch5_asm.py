"""0.6.0 batch 5 without the window: library content and its ports,
search by need, your own parts promoted, assembling by port and by
intent, Place Patterned, stacks, component patterns, mirror, replace
keeping constraints, names kept, limits and Drive, joints passing motion
on, positional representations, flexible sub-assemblies, holes through
several parts, cutouts, holes from another part, keep-outs, and vendor
numbers in the parts list.
"""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import (asmtools, bom, content, fileformat, kernel,  # noqa
                        libsearch, ports, standard_parts as sp)
from inventcraft.core.assembly import (AssemblyConstraint, AssemblyDocument,  # noqa
                                 Attachment)
from inventcraft.core.constraints3d import MATE, PLANE, Frame          # noqa: E402
from inventcraft.core.document import Document                          # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch5_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def save(doc, name):
    doc.rebuild()
    assert doc.last_report.ok, doc.last_report.message
    path = os.path.join(WORK, name + fileformat.extension_for(
        fileformat.PART))
    doc.save(path)
    return path


def plate(name, w, d, t, holes=(), hole=4.0):
    doc = Document()
    b = content._Part(doc)
    b.polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d), (0, d)], t,
              holes=[((x, y), hole) for x, y in holes])
    return save(doc, name)


def pin(name, diameter, length, head=0.0, head_h=2.0):
    """A pin standing on the XY plane up +Z, a head on top if asked."""
    doc = Document()
    b = content._Part(doc)
    b.disc("Pin", 0.0, diameter, length)
    if head:
        b.disc("Head", length, head, head_h)
    return save(doc, name)


def near(a, b, tol=1e-3):
    return all(abs(x - y) < tol for x, y in zip(a, b))


# ==========================================================================
print("library content")
names = {f.id for f in sp.families()}
check("motors, pulleys, lead screws, extrusion, O-rings, springs, boards",
      {"nema-motor", "gt2-pulley", "lead-screw", "lead-nut",
       "slot-extrusion", "o-ring", "compression-spring", "board"} <= names)
lib = os.path.join(WORK, "Library")
motor_path = sp.write_part(sp.spec("nema-motor", "NEMA 17", 40), lib)
motor = Document.load(motor_path)
check("a NEMA 17 names its shaft and face",
      [p.name for p in motor.ports][:3] == ["shaft", "pilot", "mount"])
box = kernel.bounding_box(motor.shape)
check("42.3 square, 40 long, the shaft standing up 26",
      abs(box[3] - box[0] - 42.3) < 0.01 and abs(box[2] + 40) < 0.01
      and abs(box[5] - 26.0) < 0.01, box)
found = ports.found(motor.shape)
check("its four M3 holes are found as bores",
      len([p for p in found if p.kind == "bore"
           and abs(p.diameter - 3.0) < 1e-6]) == 4,
      [p.describe() for p in found])
pulley_path = sp.write_part(sp.spec("gt2-pulley", "20T 5 mm"), lib)
pi_path = sp.write_part(sp.spec("board", "Raspberry Pi 4"), lib)
pi = Document.load(pi_path)
check("a board carries keep-outs for its cables", len(pi.keepouts) == 2)

print("search by need")
hit = libsearch.search("a bearing for a 5 mm shaft under 14 mm OD")
check("a 5 mm bore under 14 outside", hit and all(
    "d 5" in h.why and float(h.why.split("D ")[1]) <= 14 for h in hit),
    [(h.description, h.why) for h in hit[:4]])
hit = libsearch.search("M5 nut")
check("the plain hex nut first for an M5 nut",
      hit and "ISO 4032 M5" in hit[0].description, hit[:1])
hit = libsearch.search("GT2 pulley 20 teeth 8 mm bore")
check("a 20 tooth pulley on an 8 mm shaft",
      hit and hit[0].spec["size"] == "20T 8 mm", hit[:1])
hit = libsearch.search("NEMA 23 motor 56 long")
check("NEMA 23, 56 long", hit and hit[0].spec == {
    "family": "nema-motor", "size": "NEMA 23", "length": 56.0}, hit[:1])
check("nothing for nonsense", libsearch.search("purple elephant") == [])

print("your own parts in the library")
mine = os.path.join(WORK, "My Library")
bracket = plate("Motor Bracket", 50, 50, 4, [(10, 10), (40, 40)])
filed = libsearch.promote(bracket, mine, "Brackets/Motor",
                          "nema17 mount angle")
check("filed under its category", os.path.exists(filed)
      and os.path.join("Brackets", "Motor") in filed)
hit = libsearch.search("nema17 mount bracket", own=[mine])
check("and found by its words", any(h.path == filed for h in hit),
      [(h.description, h.path) for h in hit[:3]])

# ==========================================================================
print("ports and assembling by them")
base = plate("Base", 60, 40, 8, [(15, 20), (45, 20)], hole=5.0)
peg = pin("Peg", 5.0, 20, head=9.0)
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "ports.icasm")
b = asm.place(base)
p = asm.place(peg)
asm.rebuild()
p.placement.position = [100.0, 0.0, 40.0]
named = asmtools.ports_of(asm, p)
check("the peg's ports: its tip and its root under the head, and the "
      "head's two faces", sorted(round(x.diameter) for x in named)
      == [5, 5, 9, 9], [x.describe() for x in named])
c = asmtools.intent(asm, p.id)
asm.resolve()
check("intent puts it in a hole", c is not None and c.kind == "insert")
wa = asmtools.world(p, ports.find(asmtools.ports_of(asm, p), c.a.text))
wb = asmtools.world(b, ports.find(asmtools.ports_of(asm, b), c.b.text))
check("the two circles on each other, facing",
      near(wa.origin, wb.origin) and ports._dot(wa.direction,
                                                 wb.direction) < -0.999,
      (wa.origin, wb.origin))
before = len(asm.occurrences)
added = asmtools.place_patterned(asm, p.id)
asm.resolve()
check("Place Patterned fills the other hole on that side",
      len(added) == 1 and len(asm.occurrences) == before + 1)
copy = asm.occurrence(added[0])
check("the copy keeps the name it came with",
      copy.name == "Peg:2", copy.name)
xs = sorted(round(o.placement.position[0], 3) for o in asm.occurrences[1:])
check("one peg in each hole", len(xs) == 2 and abs(xs[1] - xs[0] - 30)
      < 1e-3, xs)
asm.save()
again = AssemblyDocument.load(asm.path)
again.rebuild()
check("port constraints come back from the file",
      sum(1 for k in again.constraints if k.a.kind == "port") == 2
      and again.last_report.ok, again.last_report.message)

print("a motor and its pulley by port")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "drive.icasm")
m = asm.place(motor_path)
q = asm.place(pulley_path)
asm.rebuild()
asmtools.connect(asm, q.id, "bore", m.id, "shaft", "3")
asm.resolve()
box = kernel.bounding_box(q.placed())
check("the pulley 3 up the shaft from the pilot",
      abs(box[2] - 5.0) < 0.01, box)

# ==========================================================================
print("stacks")
washer = plate("Shim", 20, 20, 1.5)
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "stack.icasm")
w = asm.place(washer)
asm.rebuild()
asmtools.stack(asm, w.id, 5, "Z", "0.5")
report = asm.resolve()
zs = sorted(round(o.placement.position[2], 3) for o in asm.occurrences)
check("five shims, 2 apart", zs == [0.0, 2.0, 4.0, 6.0, 8.0], zs)
check("and solved", report.ok, report.message)
asm.save()

print("component patterns follow their original")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "pattern.icasm")
g = asm.place(base)
s = asm.place(peg)
asm.rebuild()
s.placement.position = [0.0, 0.0, 20.0]
pat = asmtools.pattern_components(asm, [s.id], "rect", count=3,
                                  spacing="25", count2=2, spacing2="30")
asm.resolve()
check("a 3 by 2 grid", len(asm.occurrences) == 2 + 5)
pos = sorted(tuple(round(v, 3) for v in o.placement.position)
             for o in asm.occurrences if o.pattern == pat.id)
check("where the grid puts them", (50.0, 30.0, 20.0) in pos
      and (25.0, 0.0, 20.0) in pos, pos)
s.placement.position = [5.0, 0.0, 20.0]
asm.resolve()
check("move the original and the copies come too", any(
    near(o.placement.position, (55.0, 30.0, 20.0)) for o in asm.occurrences
    if o.pattern == pat.id))
pat.count = 2
asmtools.update_pattern(asm, pat)
check("fewer in the row, copies go", len(asm.occurrences) == 2 + 3)
circ = asmtools.pattern_components(asm, [s.id], "circ", count=4,
                                   origin=(0.0, 0.0, 0.0),
                                   axis=(0.0, 0.0, 1.0), angle="360")
asm.resolve()
spun = [o for o in asm.occurrences if o.pattern == circ.id]
check("four round an axis", len(spun) == 3 and any(
    near(o.placement.position, (0.0, 5.0, 20.0)) for o in spun),
    [o.placement.position for o in spun])
asm.save()
again = AssemblyDocument.load(asm.path)
again.rebuild()
check("patterns come back from the file", len(again.patterns) == 2
      and len(again.occurrences) == len(asm.occurrences))

# ==========================================================================
print("mirror")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "mirror.icasm")
lop = plate("Lopsided", 30, 20, 5, [(5, 5)])
sym = pin("Round", 6.0, 10)
one = asm.place(lop)
two = asm.place(sym)
asm.rebuild()
one.placement.position = [10.0, 0.0, 0.0]
two.placement.position = [20.0, 30.0, 0.0]
made = asmtools.mirror_components(asm, [one.id, two.id], (0, 0, 0),
                                  (1, 0, 0), WORK)
asm.rebuild()
lo_m, sym_m = asm.occurrence(made[0]), asm.occurrence(made[1])
check("a round part is placed again, the same file",
      sym_m.ref.path == two.ref.path)
check("a lopsided one gets a mirrored part of its own",
      "Mirrored" in lo_m.ref.name, lo_m.ref.name)
a_box = kernel.bounding_box(one.placed())
m_box = kernel.bounding_box(lo_m.placed())
check("where the mirror puts it", abs(m_box[0] + a_box[3]) < 1e-3
      and abs(m_box[3] + a_box[0]) < 1e-3, (a_box, m_box))
hole_a = [x for x in ports.found(one.placed()) if x.kind == "bore"]
hole_m = [x for x in ports.found(lo_m.placed()) if x.kind == "bore"]
check("its hole mirrored too", hole_a and hole_m and abs(
    hole_a[0].origin[0] + hole_m[0].origin[0]) < 1e-3,
    ([h.origin for h in hole_a], [h.origin for h in hole_m]))

print("replace a component, keeping its constraints")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "replace.icasm")
g = asm.place(base)
s = asm.place(peg)
asm.rebuild()
asmtools.connect(asm, s.id, "Shaft 5.1", g.id, "Bore 5.1")
asm.resolve()
longer = pin("Long Peg", 5.0, 35, head=9.0)
kept, lost = asmtools.replace_component(asm, s.id, longer)
report = asm.rebuild()
check("its port constraint kept", kept == 1 and lost == 0, (kept, lost))
check("and solved with the new part", report.ok and not report.errors and abs(
    kernel.bounding_box(s.placed())[5] - kernel.bounding_box(
        g.placed())[5] - 2.0) < 0.01, (report.errors, report.warnings,
                                        report.missing, report.solver))

# ==========================================================================
print("limits and Drive")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "drive2.icasm")
g = asm.place(base)
blk = asm.place(plate("Block", 10, 10, 10))
asm.rebuild()
slide = AssemblyConstraint(
    id=asm.new_id(), kind=MATE, name="Lift",
    a=Attachment(occurrence=blk.id, kind="face",
                 frame=Frame(PLANE, (5, 5, 0), (0, 0, -1))),
    b=Attachment(occurrence=g.id, kind="face",
                 frame=Frame(PLANE, (30, 20, 8), (0, 0, 1))),
    offset="0", high="15")
asm.constraints.append(slide)
asm.resolve()
steps = asmtools.drive(asm, slide.id, 0, 30, 6, collisions=True)
heights = [round(st.placements[blk.id].position[2], 3) for st in steps]
check("driven up, held at its limit of 15", heights[0] == 8.0
      and max(heights) == 23.0, heights)
check("put back afterwards", slide.offset == "0"
      and abs(blk.placement.position[2] - 8.0) < 1e-6)
clash = asmtools.drive(asm, slide.id, -5, 0, 5, collisions=True,
                       stop_at_clash=True)
check("pushed into the base, the clash is found and it stops",
      clash[-1].clashes and len(clash) < 6,
      [(st.value, st.clashes) for st in clash])

print("joints passing motion on")
wheel = asm.place(plate("Rider", 10, 10, 10))
asm.rebuild()
ride = AssemblyConstraint(
    id=asm.new_id(), kind=MATE, name="Ride",
    a=Attachment(occurrence=wheel.id, kind="face",
                 frame=Frame(PLANE, (5, 5, 0), (0, 0, -1))),
    b=Attachment(occurrence=g.id, kind="face",
                 frame=Frame(PLANE, (50, 20, 8), (0, 0, 1))),
    offset="0")
asm.constraints.append(ride)
link = asmtools.add_motion(asm, "screw", slide.id, ride.id, "8")
slide.offset = "720"
slide.high = ""
asm.resolve()
check("a lead screw: two turns of an 8 mm lead lift it 16",
      abs(wheel.placement.position[2] - 24.0) < 1e-3,
      wheel.placement.position)
link.kind, link.ratio = "gear", "0.5"
slide.offset = "10"
asm.resolve()
check("a gear of half the speed", abs(wheel.placement.position[2] - 13.0)
      < 1e-3, wheel.placement.position)
asm.remove_constraint(slide.id)
check("the joint goes with its constraint", not asm.motions)

print("positional representations")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "lid.icasm")
g = asm.place(base)
lid = asm.place(plate("Lid", 20, 20, 2))
asm.rebuild()
open_ = AssemblyConstraint(
    id=asm.new_id(), kind=MATE, name="Opening",
    a=Attachment(occurrence=lid.id, kind="face",
                 frame=Frame(PLANE, (10, 10, 0), (0, 0, -1))),
    b=Attachment(occurrence=g.id, kind="face",
                 frame=Frame(PLANE, (30, 20, 8), (0, 0, 1))),
    offset="0")
asm.constraints.append(open_)
asm.resolve()
asmtools.capture(asm, "Open")
open_.offset = "30"
asm.resolve()
asmtools.capture(asm, "Open")
asmtools.activate(asm, asmtools.MASTER)
asm.resolve()
check("the Master as it was", open_.offset == "0" and abs(
    lid.placement.position[2] - 8.0) < 1e-6)
asmtools.activate(asm, "Open")
asm.resolve()
check("Open puts it 30 up", abs(lid.placement.position[2] - 38.0) < 1e-6)
asmtools.activate(asm, asmtools.MASTER)
asm.save()

print("a flexible sub-assembly")
top = AssemblyDocument()
top.path = os.path.join(WORK, "top.icasm")
one = top.place(asm.path)
two = top.place(asm.path)
top.rebuild()
two.placement.position = [100.0, 0.0, 0.0]
two.flexible, two.flex = True, {"Opening": "12"}
top.rebuild()
h1 = kernel.bounding_box(one.placed())[5]
h2 = kernel.bounding_box(two.placed())[5]
check("one copy shut, the other open 12", abs(h1 - 10.0) < 1e-3
      and abs(h2 - 22.0) < 1e-3, (h1, h2))
two.flexible, two.flex = False, {}
two.model_state = "Open"
top.rebuild()
check("or in one of its representations",
      abs(kernel.bounding_box(two.placed())[5] - 40.0) < 1e-3)

# ==========================================================================
print("a hole through several parts at once")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "holes.icasm")
lower = asm.place(plate("Lower", 40, 40, 5))
upper = asm.place(plate("Upper", 40, 40, 5))
asm.rebuild()
upper.placement.position = [0.0, 0.0, 5.0]
asm.resolve()
v0 = kernel.volume(lower.shape) + kernel.volume(upper.shape)
asmtools.add_hole(asm, (20, 20, 10), (0, 0, -1), 6.0)
asm.resolve()
cut = kernel.volume(lower.shape) + kernel.volume(upper.shape)
check("a 6 mm hole through both", abs(v0 - cut - math.pi * 9 * 10) < 0.5,
      (v0 - cut, math.pi * 9 * 10))
check("the parts' own files untouched", abs(kernel.volume(
    Document.load(fileformat_path := asm.component_path(lower)).shape)
    - 8000) < 1e-3, fileformat_path)
asm.resolve()
check("cut once, however often it is solved", abs(
    kernel.volume(lower.shape) + kernel.volume(upper.shape) - cut) < 1e-6)

print("holes from another part, and a cutout for one")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "case.icasm")
floor = asm.place(plate("Case Floor", 100, 70, 3))
board = asm.place(pi_path)
asm.rebuild()
board.placement.position = [5.0, 5.0, 8.0]
asm.resolve()
v0 = kernel.volume(floor.shape)
made = asmtools.holes_from(asm, board.id, floor.id, clearance=0.5)
asm.resolve()
check("four holes from the board's four", len(made) == 4)
check("through the floor at 3.2", abs(
    v0 - kernel.volume(floor.shape) - 4 * math.pi * 1.6 ** 2 * 3) < 0.05,
    v0 - kernel.volume(floor.shape))
wall = asm.place(plate("Case Wall", 3, 70, 30))
asm.rebuild()
wall.placement.position = [70.0, 0.0, 0.0]
asm.resolve()
v1 = kernel.volume(wall.shape)
asmtools.cutout_for(asm, board.id, [wall.id], clearance=0.5)
asm.resolve()
check("the board's connectors cut out of the wall",
      kernel.volume(wall.shape) < v1 - 100, (v1, kernel.volume(wall.shape)))

print("keep-outs")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "keep.icasm")
board = asm.place(pi_path)
lump = asm.place(plate("Lump", 10, 10, 10))
asm.rebuild()
lump.placement.position = [95.0, 20.0, 2.0]
asm.resolve()
hit = asmtools.keepout_clashes(asm)
check("a part where the USB cables go is in the way",
      any("USB" in k and who == lump.label for k, who, _v in hit), hit)
lump.placement.position = [-50.0, -50.0, 0.0]
asm.resolve()
check("moved clear, nothing", not asmtools.keepout_clashes(asm))
asmtools.add_keepout(asm, "fan", (-60, -60, 0), (-40, -40, 20))
check("the assembly's own too", any(
    k == "fan" for k, _w, _v in asmtools.keepout_clashes(asm)))

# ==========================================================================
print("vendor numbers in the parts list")
shim = Document.load(washer)
shim.properties["Vendor"] = "Misumi"
shim.properties["Vendor Part Number"] = "SHPR20-1.5"
shim.properties["Vendor Link"] = "https://example.com/shim"
shim.save(washer)
asm = AssemblyDocument.load(os.path.join(WORK, "stack.icasm"))
asm.rebuild()
rows = bom.rows_for(asm, asm.base_dir)
row = next(r for r in rows if r.value("vendor") == "Misumi")
check("the vendor columns", row.value("vendor_part") == "SHPR20-1.5"
      and row.value("link").startswith("https://") and row.quantity == 5)
buy = bom.purchase_list(rows)
check("and a purchase list by vendor", buy[1][:3] == ["Misumi",
                                                      "SHPR20-1.5", "5"],
      buy)

# ==========================================================================
print("the agent's side")
from inventcraft.bridge.host import InProcessHost                       # noqa: E402

h = InProcessHost()
got = h.call("library_search", {"text": "NEMA 17 motor"})
check("library_search finds the motor", got.get("hits") and
      got["hits"][0]["spec"]["size"] == "NEMA 17", got)
d = h.call("new_document", {"type": "assembly"})["doc"]
h.call("save_document", {"doc": d, "path": os.path.join(WORK,
                                                        "agent.icasm")})
h.call("place_component", {"doc": d, "file": base})
h.call("place_component", {"doc": d, "file": peg})
got = h.call("assembly_tool", {"doc": d, "action": "ports",
                               "component": "Peg"})
check("ports of a component", len(got.get("ports", [])) == 4, got)
got = h.call("assembly_tool", {"doc": d, "action": "fit",
                               "component": "Peg"})
check("fit, by the agent", "constraint" in got, got)
got = h.call("assembly_tool", {"doc": d, "action": "place_patterned",
                               "component": "Peg"})
check("and Place Patterned", got.get("made") == ["Peg:2"], got)
got = h.call("assembly_tool", {"doc": d, "action": "keepout",
                               "name": "cable", "min": [10, 15, 8],
                               "max": [20, 25, 30]})
check("a keep-out the peg is in is reported",
      got.get("in_keepouts"), got)
try:
    h.call("assembly_tool", {"doc": d, "action": "nonsense"})
    said = ""
except Exception as exc:                                    # noqa: BLE001
    said = str(getattr(exc, "hints", "")) + str(exc)
check("an unknown action lists the actions", "place_patterned" in said,
      said)
got = h.call("library_search", {"text": "GT2 pulley 20 teeth 5 mm bore",
                                "place": 1, "doc": d})
check("and places a library hit", got.get("placed", {}).get(
    "occurrence", {}).get("name", "").startswith("GT2"), got)

print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
