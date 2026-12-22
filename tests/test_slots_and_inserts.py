"""Fastening to a rail's slots and into printed parts: slot ports, plates
bolted to a rail with the screw length worked out, heat-set inserts with
their holes cut (ideas 239, 240, 243), and the C-beam (252)."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops
from inventcraft.bridge.assembly_ops import find_interference
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.workspace import Workspace
from inventcraft.core import (asmcheck, asmtools, frames, kernel, slots)
from inventcraft.core import standard_parts as sp
from inventcraft.core.assembly import AssemblyDocument
from inventcraft.core.content import _Part
from inventcraft.core.document import Document
from inventcraft.core.leaves import flat

failures = []


def check(what, ok, more=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what,
                          "" if ok else "  (%s)" % (more,)))
    if not ok:
        failures.append(what)


def refused(what, fn, words=""):
    try:
        fn()
    except (BridgeError, ValueError) as exc:
        said = str(exc) + " ".join(getattr(exc, "hints", None) or [])
        check(what, words in said, said)
    else:
        check(what, False, "it went through")


folder = tempfile.mkdtemp()
ws = Workspace()
call = lambda which, **kw: ops.OPS[which](ws, **kw)        # noqa: E731
tool = lambda doc, action, **kw: call(                     # noqa: E731
    "assembly_tool", doc=doc, action=action, **kw)


def plate(name, w, l, t, holes, d, material="Steel, Mild"):
    doc = Document()
    b = _Part(doc)
    b.extrude("Plate", 0.0, lambda s: s.add_rectangle(
        (-w / 2, -l / 2), (w / 2, l / 2)), t)
    if holes:
        b.holes("Holes", t, holes, d, t)
    doc.material = material
    doc.rebuild()
    path = os.path.join(folder, name + ".icpart")
    doc.save(path)
    return path


def assembly(name, *files):
    d = AssemblyDocument()
    d.path = os.path.join(folder, name + ".icasm")
    for f in files:
        d.place(f)
    d.occurrences[0].grounded = True
    d.save(d.path)
    h = call("open_document", path=d.path)["doc"]
    d = ws.get(h).document
    return h, d, [o.name for o in d.occurrences]


rail = lambda fam, size, n: sp.write_part(                 # noqa: E731
    sp.spec(fam, size, n), folder)

# ----------------------------------------------------------- the slots
print("slots")
for fam, size, count in (("alu-v-slot", "2020", 4), ("alu-t-slot", "3060", 6),
                         ("alu-v-slot", "4040", 8), ("alu-c-beam", "8040", 14),
                         ("slot-extrusion", "2020", 4)):
    path = rail(fam, size, 200.0)
    held = Document.load(path)
    held.rebuild()
    got = slots.of_part(asmcheck.part_info(path))
    clear = all(not kernel.ray_hits(held.shape, tuple(
        s.at(100) + s.normal * 0.5), tuple(-s.normal))
        or kernel.ray_hits(held.shape, tuple(s.at(100) + s.normal * 0.5),
                           tuple(-s.normal))[0] > s.dims["depth"] for s in got)
    check("%s %s has %d, each open to its core" % (fam, size, count),
          len(got) == count and clear, [s.name for s in got])
area = kernel.face_area(frames.c_beam(**frames.family("alu-c-beam").row(
    "8040")))
one = kernel.face_area(frames.slot_rail(**frames.family("alu-v-slot").row(
    "2020")))
two = kernel.face_area(frames.slot_rail(**frames.family("alu-v-slot").row(
    "2040")))
# six cells joined at five places, each join as a 2040's
want = 6 * one - 5 * (2 * one - two)
check("the C-beam's section is six cells joined at five places",
      abs(area - want) < 0.03 * want, (area, want))
check("nothing else has any", slots.of_part(asmcheck.part_info(plate(
    "Blank", 10, 10, 2, [], 1))) == [])

# ------------------------------------------------ a plate on a rail
print("a plate on a rail")
four = plate("Foot plate", 40, 60, 3, [(0, -20), (0, 20)], 5.5)
h, d, (R, P) = assembly("Slot", rail("alu-v-slot", "2020", 300.0), four)
listed = [p for p in tool(h, "ports", component=R)["ports"]
          if p["kind"] == "slot"]
check("the slots are listed with the ports", len(listed) == 4
      and listed[0]["name"] == "slot +X@", listed)
holes = [p["name"] for p in tool(h, "ports", component=P)["ports"]
         if p["kind"] == "bore" and p["facing"][2] < 0]
refused("a plate off the rail is told how to get there", lambda: tool(
    h, "bolt_to_slot", component=P, onto=R), "slot +X@50")
tool(h, "connect", component=P, port=holes[0], onto=R,
     onto_port="slot +X@120")
o = d.occurrences[1]
at = asmtools.world(o, asmtools.port_named(d, o, holes[0]))
check("a hole goes to 120 along the slot", math.dist(
    at.origin, (10, 0, 120)) < 1e-4, at.origin)
call("constrain", doc=h, kind="parallel", a=P + "/origin.Y", b=R + "/origin.Z")
other = asmtools.world(o, asmtools.port_named(d, o, holes[1]))
check("and the other over it too", abs(other.origin[0] - 10) < 1e-4
      and abs(other.origin[1]) < 1e-4, other.origin)
got = tool(h, "bolt_to_slot", component=P, onto=R)
check("both holes are bolted with M5 x 8", [(j["size"], j["length"])
      for j in got["joints"]] == [("M5", 8.0)] * 2, got["joints"])
clash = find_interference(d)
check("the screws and nuts run into nothing", clash["count"] == 0,
      clash["pairs"])
nut = next(o for o in d.occurrences if "Slot Nut" in o.name)
check("the nut lies along the slot", abs(nut.placement.apply_direction(
    (0, 1, 0))[2]) > 1 - 1e-6)
check("and is held", d.freedom().dof[nut.id] == 0, d.freedom().dof)
fast = asmcheck.fastener_check(d)
check("the fastener check is content", not [f for f in fast.findings if f.level != "ok"], fast.lines())
refused("doing it again finds no free hole", lambda: tool(
    h, "bolt_to_slot", component=P, onto=R), "no free hole")
again = AssemblyDocument()
again.load_dict(d.to_dict())
again.path = d.path
check("it opens again as it was", again.rebuild().ok)

print("the screw's length")
dims = slots.of_part(asmcheck.part_info(rail("alu-v-slot", "2020", 300.0)
                                        ))[0].dims
check("3 mm plate: 8, as 10 meets the core",
      slots.plan_screw(dims, "M5", 3.0).length == 8)
check("5 mm plate: 10", slots.plan_screw(dims, "M5", 5.0).length == 10)
check("a washer under the head counts",
      slots.plan_screw(dims, "M5", 4.0, under=1.0).length == 10)
thin = slots.plan_screw(dims, "M5", 6.0)
check("6 mm: 10, saying it holds by 3 mm only", thin.length == 10
      and "3.0 mm" in " ".join(thin.notes), thin)
refused("no length for the grip says why", lambda: slots.plan_screw(
    dims, "M5", 7.0 + 60), "core")
refused("no M8 nut for a 6 mm slot", lambda: slots.plan_screw(
    dims, "M8", 5.0), "M5")

print("the other slots")
for fam, size, name in (("alu-t-slot", "3030", "M8"),
                        ("alu-t-slot", "4040", "M8"),
                        ("alu-t-slot", "4545", "M8"),
                        ("alu-c-beam", "8040", "M5")):
    hole = {"M8": 9.0, "M5": 5.5}[name]
    p = plate("Plate %s %s" % (fam, size), 18, 40, 6, [(0, 0)], hole)
    h2, d2, (r2, p2) = assembly("On %s %s" % (fam, size),
                                rail(fam, size, 200.0), p)
    slot = "slot -Y@60" if size != "8040" else "slot +Y 2@60"
    under = next(q["name"] for q in tool(h2, "ports", component=p2)["ports"]
                 if q["kind"] == "bore" and q["facing"][2] < 0)
    tool(h2, "connect", component=p2, port=under, onto=r2, onto_port=slot)
    got = tool(h2, "bolt_to_slot", component=p2, onto=r2)
    clash = find_interference(d2)
    check("%s %s: %s x %g in it, touching nothing" % (
        fam, size, name, got["joints"][0]["length"]),
        clash["count"] == 0 and got["joints"][0]["size"] == name,
        clash["pairs"])

# ----------------------------------------------- through a frame
print("a rail in a frame")
sk = call("new_document")["doc"]
call("build", doc=sk, ops=[{"op": "sketch", "plane": "XY", "name": "Lines",
                            "entities": [{"line": [[0, 0], [200, 0]]},
                                         {"line": [[0, 50], [200, 50]]}]}])
call("save_document", doc=sk, path=os.path.join(folder, "Lines.icpart"))
hf, df, _n = assembly("Framed", os.path.join(folder, "Lines.icpart"), four)
call("frame_insert", doc=hf, skeleton=df.occurrences[0].name, sketch="Lines",
     profile="alu-v-slot", size="2020")
check("a skeleton of lines is reference", df.occurrences[0].reference)
fr = df.occurrences[2]
inside = slots.slots_in(df, fr)
check("a frame gives every rail's slots by name", len(inside) == 8
      and inside[0].name.endswith("/slot +X"), [s.name for s in inside])
up = next(s for s in slots.slots_in(df, fr, world=True) if s.normal[2] > .9)
P2 = df.occurrences[1].name
low = next(q["name"] for q in tool(hf, "ports", component=P2)["ports"]
           if q["kind"] == "bore" and q["facing"][2] < 0)
tool(hf, "connect", component=P2, port=low, onto=fr.name,
     onto_port=up.name + "@40")
got = tool(hf, "bolt_to_slot", component=P2, onto=fr.name, port=low)
check("a plate goes on it the same way", got["joints"][0]["length"] == 8
      and find_interference(df)["count"] == 0, got["joints"])
rows = [r["qty"] for r in call("bom", doc=hf)["flat"]
        if "Extrusion" in r["name"]]
check("its two equal rails are one line of the parts list", rows == [2],
      rows)

# ------------------------------------------------------------ inserts
print("inserts")
block = plate("Printed", 30, 30, 12, [(-8, 0), (8, 0)], 3.4, "PLA")
cover = plate("Cover", 30, 30, 3, [(-8, 0), (8, 0)], 3.4, "PLA")
hi, di, (B, C) = assembly("Inserted", block, cover)
di.occurrences[1].placement.position = [0.0, 0.0, 12.0]
screw = di.place(sp.write_part(sp.spec("iso-4762", "M3", 8.0), folder))
screw.placement.position = [-8.0, 0.0, 15.0]
di.rebuild()
head = next(p for p in asmtools.ports_of(di, screw) if p.root)
asmtools.snap(screw, head, asmtools.world(di.occurrences[1], next(
    p for p in asmtools.ports_of(di, di.occurrences[1]) if p.direction[2] > 0
    and p.origin[0] < 0)))
said = " ".join(asmcheck.fastener_check(di).lines())
check("the fastener check names the insert as the fix",
      "M3 heat-set insert" in said and "4 mm" in said, said)
top = next(p["name"] for p in tool(hi, "ports", component=B)["ports"]
           if p["kind"] == "bore" and p["facing"][2] > 0)
before = Document.load(block)
before.rebuild()
got = tool(hi, "set_insert", component=B, port=top, like=True)
check("an insert in each hole like it", len(got["made"]) == 2, got["made"])
ins = [o for o in di.occurrences if "Insert" in o.name]
check("its mouth flush with the part's face", all(abs(
    o.placement.position[2] - 12) < 1e-4 and o.placement.apply_direction(
        (0, 0, 1))[2] > 0.999 for o in ins),
      [o.placement.position for o in ins])
after = Document.load(block)
after.rebuild()
gone = kernel.volume(before.shape) - kernel.volume(after.shape)
want = 2 * math.pi / 4 * (4.0 ** 2 - 3.4 ** 2) * 6.7
check("the holes are in the part's own file, 4 mm and 6.7 deep",
      abs(gone - want) < 0.01, (gone, want))
check("nothing runs into anything", find_interference(di)["count"] == 0,
      find_interference(di)["pairs"])
said = asmcheck.fastener_check(di)
check("and the screw bites now", "5.0 mm into the thread of Heat-Set" in
      " ".join(said.lines()) and "clearance hole" not in
      " ".join(said.lines()), said.lines())
free = plate("Plain", 30, 30, 12, [], 1, "PLA")
hp, dp, (F,) = assembly("Point", free)
got = tool(hp, "set_insert", component=F, at=[5, 5, 12],
           direction=[0, 0, 1], size="M4")
check("at a point on a face, where there was no hole",
      math.dist(dp.occurrences[1].placement.position, (5, 5, 12)) < 1e-4)
snap = open(free, "rb").read()
refused("too thin a wall is refused", lambda: tool(
    hp, "set_insert", component=F, at=[-5, -5, 12], direction=[0, 0, 1],
    size="M6"), "mm long")
check("and leaves the file as it was", open(free, "rb").read() == snap)
wide = plate("Wide", 30, 30, 12, [(0, 0)], 6.0, "PLA")
hw, dw, (W,) = assembly("Widehole", wide)
name = next(p["name"] for p in tool(hw, "ports", component=W)["ports"]
            if p["facing"][2] > 0)
refused("a hole too big for it is refused", lambda: tool(
    hw, "set_insert", component=W, port=name, size="M3"), "fall in")

print("%d failures" % len(failures))
sys.exit(1 if failures else 0)
