"""Belts round pulleys and idlers, cut open at a carriage and with their
teeth drawn, the parts that hold them, play in printed gears, and the
parts library's new content (ideas 241, 242, 244, 252 to 254)."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops
from inventcraft.bridge.assembly_ops import find_interference
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.workspace import Workspace
from inventcraft.core import (asmcheck, belts, content, generators, kernel,
                              libsearch, motion_parts)
from inventcraft.core import standard_parts as sp
from inventcraft.core.assembly import AssemblyDocument
from inventcraft.core.constraints3d import Placement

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
        check(what, words in str(exc), str(exc))
    else:
        check(what, False, "it went through")


def overlap(a, b):
    try:
        return kernel.volume(kernel.boolean(a, b, "intersect"))
    except Exception as exc:                            # noqa: BLE001
        if "removed all material" in str(exc):
            return 0.0
        raise


folder = tempfile.mkdtemp()
ws = Workspace()
call = lambda which, **kw: ops.OPS[which](ws, **kw)        # noqa: E731
tool = lambda doc, action, **kw: call(                     # noqa: E731
    "assembly_tool", doc=doc, action=action, **kw)

# ------------------------------------------------------- the pitch line
print("the pitch line")
two = [belts.Round((0, 0), 20 / math.pi, 1, 20),
       belts.Round((100, 0), 20 / math.pi, 1, 20)]
check("two 20T at 100: 240 mm", abs(sum(
    r.length for r in belts.path(two)) - 240) < 1e-9)
odd = [belts.Round((0, 0), 20 / math.pi, 1, 20),
       belts.Round((100, 0), 60 / math.pi, 1, 60)]
want = generators.belt(20, 60, 100.0)["length"]
check("20T and 60T: within a hair of the usual formula", abs(sum(
    r.length for r in belts.path(odd)) - want) < 0.1)
runs = belts.path([two[0], two[1], belts.Round((50, 10), 6.376, -1)])
check("each run starts where the last one ends", all(
    math.dist(a.end, b.start) < 1e-9 for a, b in zip(runs, runs[1:] + runs)))
check("and in the same direction", all(
    float(a.at(a.length)[1] @ b.at(0)[1]) > 1 - 1e-9
    for a, b in zip(runs, runs[1:] + runs[:1]) if min(
        a.length, b.length) > 1e-6))
check("an idler inside the loop's bend runs on the back",
      belts.ways([(0, 0), (100, 0), (50, 15)]) == [1, 1, 1]
      and belts.ways([(0, 0), (100, 0), (100, 60), (50, 20), (0, 60)])
      == [1, 1, 1, -1, 1])

# ---------------------------------------------------- round real parts
print("round placed pulleys")
pulley = sp.write_part(sp.spec("gt2-pulley", "20T 5 mm"), folder)
idler = sp.write_part(sp.spec("belt-idler", "12 mm on 5"), folder)


def assembly(name, *placed):
    d = AssemblyDocument()
    d.path = os.path.join(folder, name + ".icasm")
    for path, at in placed:
        o = d.place(path)
        o.placement.position = list(map(float, at))
        o.grounded = True
    d.save(d.path)
    h = call("open_document", path=d.path)["doc"]
    d = ws.get(h).document
    return h, d, [o.name for o in d.occurrences]


up = float(content.build("gt2-pulley", "20T 5 mm", dict(zip(
    ["teeth", "bore", "width", "hub", "hub_h"], [20, 5, 6, 13, 7])), 0
    ).properties["Belt Height"])
z = up - 4.25                       # the idlers' belt at the same height
five = [(pulley, (0, 0, 0)), (pulley, (200, 0, 0)), (idler, (200, 60, z)),
        (idler, (100, 40, z)), (idler, (0, 60, z))]
h, d, n = assembly("Five", *five)
got = tool(h, "generate", part="belt", around=n)
clash = find_interference(d)
check("a belt round two pulleys and three idlers", clash["count"] == 0,
      clash["pairs"])
belt = d.occurrences[-1]
check("held at their height", abs(belt.placement.position[2] - up) < 1e-6)
# moved a little into the belt, the idler meets it
low = Placement([100.0, 40.0 - 0.1, z], [0, 0, 0])
other = d.occurrences[3].shape.Moved(low.location())
check("its back lies on the one it bends round backwards",
      overlap(belt.placed(), other) > 0.05, overlap(belt.placed(), other))
h0, d0, n0 = assembly("Press", (pulley, (0, 0, 0)), (pulley, (200, 0, 0)),
                      (idler, (100, 10, z)))
tool(h0, "generate", part="belt", around=n0, back=[n0[2]])
check("an idler named as pressing on the back does",
      find_interference(d0)["count"] == 0
      and kernel.bounding_box(d0.occurrences[-1].placed())[4] < 8)
h1, d1, n1 = assembly("Back", (pulley, (0, 0, 0)), (pulley, (200, 0, 0)),
                      (pulley, (200, 60, 0)), (pulley, (100, 20, 0)),
                      (pulley, (0, 60, 0)))
refused("a toothed pulley on the belt's back is refused", lambda: tool(
    h1, "generate", part="belt", around=n1), "toothed pulley")
h1, d1, n1 = assembly("Low", (pulley, (0, 0, 0)), (pulley, (200, 0, 3)))
refused("one out of line is named", lambda: tool(
    h1, "generate", part="belt", around=n1), n1[1])

print("cut open")
h2, d2, n2 = assembly("Open", (pulley, (0, 0, 0)), (pulley, (200, 0, 0)),
                      (idler, (120, 30, 0)))
got = tool(h2, "generate", part="belt", around=n2[:2], cut_at=n2[2], gap=30)
belt = d2.occurrences[-1]
one = d2.library.shape(d2.component_path(belt))
closed = belts.part(two[:1] + [belts.Round((200, 0), 20 / math.pi, 1, 20)])[0]
gone = (kernel.volume(closed.shape) - kernel.volume(one)) / (
    (0.254 + 0.376) * 6)
check("30 mm of it is gone", abs(gone - 30) < 1e-6, gone)
check("at the carriage, on the side it is on", math.dist(
    got["cut_at"], (120, 20 / math.pi, up)) < 0.02, got["cut_at"])
check("its cut length is in the parts list", asmcheck.part_info(
    d2.component_path(belt))["properties"]["Length"] == "410", got["lines"])
refused("a gap longer than the run is refused", lambda: tool(
    h2, "generate", part="belt", around=n2[:2], cut_at=n2[2], gap=300),
    "straight run")

print("with its teeth")
h3, d3, n3 = assembly("Toothed", (pulley, (0, 0, 0)), (pulley, (100, 0, 0)))
got = tool(h3, "generate", part="belt", around=n3, show_teeth=True)
belt = d3.occurrences[-1]
solid = d3.library.shape(d3.component_path(belt))
plain = belts.part(two)[0]
per = (kernel.volume(solid) - kernel.volume(plain.shape)) / 120 / 6
check("120 teeth, each its own", 0.4 < per < 0.7, per)
check("and it is sound", kernel.sound(solid))
check("they sit in both pulleys' grooves", find_interference(d3)["count"]
      == 0, find_interference(d3)["pairs"])

print("clamp and tensioner")
h4, d4, n4 = assembly("Holders", (idler, (0, 0, -4.25)))
got = tool(h4, "generate", part="belt_clamp", width=6, teeth=8)
got = tool(h4, "generate", part="belt_tensioner", onto=n4[0],
           onto_port="bore")
base, lid, fork = d4.occurrences[1:4]
check("a block, a lid and a fork", all(kernel.sound(o.shape) and len(
    kernel.solids(o.shape)) == 1
    for o in (base, lid, fork)))
check("the clamp's belt slot takes the belt and its teeth",
      len(kernel.faces(base.shape)) > 8 * 6)

# ---------------------------------------------------------------- gears
print("play in gears")
for play in (0.0, 0.2):
    pair = generators.gear_pair(2.0, 20, 40, 8.0, backlash=play)
    a = generators.spur_gear(2.0, 20, 8.0, 5.0, backlash=play).shape
    b = generators.spur_gear(2.0, 40, 8.0, 5.0, backlash=play).shape

    def turned(extra):
        return b.Moved(Placement([pair["centre_distance"], 0, 0], [
            0, 0, math.radians(pair["second_turn_deg"]) + extra]).location())
    r2 = 40.0
    if play:
        check("0.2 mm of play: free with 0.09 of it either way", all(
            overlap(a, turned(s * 0.09 / r2)) < 1e-3 for s in (-1, 0, 1)))
        check("and touching past it", all(
            overlap(a, turned(s * 0.14 / r2)) > 1e-3 for s in (-1, 1)))
    else:
        check("without, no room to turn", overlap(a, turned(
            0.04 / r2)) > 1e-3)
refused("play wider than a tooth is refused", lambda: generators.spur_gear(
    1.0, 20, 6.0, backlash=1.5), "backlash")
h5, d5, n5 = assembly("Gears", (idler, (0, 0, 100)))
got = tool(h5, "generate", part="gear_pair", module=1.5, z1=18, z2=36,
           bore=5, backlash=0.15)
check("the pair says how much", any("0.15" in s for s in got["lines"]),
      got["lines"])
check("and is made with it", asmcheck.part_info(d5.component_path(
    d5.occurrences[-1]))["properties"].get("Backlash") == "0.15")

# --------------------------------------------------------- the content
print("the library's new parts")
bad = []
for t in motion_parts.tables():
    for row in t["rows"]:
        dims = dict(zip(t["columns"], row[1:]))
        one = content.build(t["id"], row[0], dims, t.get("default_length", 0))
        one.rebuild()
        grams = kernel.volume(one.shape) / 1000 * one.density
        if not one.last_report.ok or not kernel.sound(one.shape) or (
                "grams" in dims and abs(grams / dims["grams"] - 1) > 0.01):
            bad.append((t["id"], row[0], one.last_report.errors, grams))
check("every size builds, sound, and weighs what it should", not bad, bad)


def made(family, size, length=0.0):
    path = sp.write_part(sp.spec(family, size, length), folder)
    one = generators.Document.load(path)
    one.rebuild()
    return one


for size in ("MGN9", "MGN12"):
    rail, car = made("linear-rail", size, 200), made("rail-carriage",
                                                     size + "H")
    at = car.shape.Moved(Placement([60, 0, 0], [0, 0, 0]).location())
    check("%s: the carriage runs on its rail" % size,
          overlap(rail.shape, at) == 0.0)
leaf = made("hinge-leaf", "2020 M5").shape
for turn in (0, 60, 90):
    # turned half round about Z, then folded up about the pin
    r = 4.0
    half = Placement([0, 0, 0], [0, 0, math.pi]).location()
    a = math.radians(turn)
    fold = Placement([-r * math.sin(a), 0, r - r * math.cos(a)],
                     [0, a, 0]).location()
    check("two hinge leaves clear each other at %d" % turn, overlap(
        leaf, leaf.Moved(half).Moved(fold)) < 1e-3, overlap(
        leaf, leaf.Moved(half).Moved(fold)))
ecc = made("eccentric-spacer", "M5 6 mm")
boss, bore = ecc.ports[0], ecc.ports[1]
check("an eccentric spacer's bore is 0.79 off its boss", abs(math.dist(
    boss.origin[:2], bore.origin[:2]) - 0.79) < 1e-9)
cam = made("camera", "DSLR")
check("the camera's thread faces down and it weighs 1.8 kg",
      cam.ports[0].name == "tripod" and cam.ports[0].direction[2] == -1
      and abs(kernel.volume(cam.shape) / 1000 * cam.density - 1800) < 1)
h6, d6, n6 = assembly("Load", (made("camera", "DSLR").path or sp.write_part(
    sp.spec("camera", "DSLR"), folder), (0, 0, 0)))
check("and tip over weighs it so", abs(asmcheck.centre_of_gravity(d6)[0]
                                       - 1800) < 1)
print("found by words")
for text, family, size in (
        ("corner bracket 2020", "corner-bracket", "2020 M5"),
        ("end cap 4040", "end-cap", "4040"),
        ("MGN12 rail 300 long", "linear-rail", "MGN12"),
        ("MGN12H carriage", "rail-carriage", "MGN12H"),
        ("linear bearing for an 8 mm shaft", "ball-bushing", "LM8UU"),
        ("smooth rod 400 long", "smooth-rod", "8 mm"),
        ("DSLR", "camera", "DSLR"), ("levelling foot M8", "levelling-foot",
                                     "M8"),
        ("eccentric spacer", "eccentric-spacer", "M5 6 mm"),
        ("smooth idler", "belt-idler", "12 mm on 5"),
        ("20T idler", "gt2-pulley", "20T 5 mm idler"),
        ("hinge for 3030", "hinge-leaf", "3030 M6"),
        ("5 kg load", "load", "5 kg"),
        ("M5 nut", "iso-4032", "M5"), ("M5 x 16 socket head screw",
                                       "iso-4762", "M5")):
    hits = libsearch.search(text)
    check(text, any(x.spec["family"] == family and x.spec["size"] == size
                    for x in hits[:6]), [x.spec for x in hits[:3]])

print("%d failures" % len(failures))
sys.exit(1 if failures else 0)
