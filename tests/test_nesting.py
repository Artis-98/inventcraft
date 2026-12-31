"""Nesting: parts laid out by their outline, or for straight cuts, over as
many sheets as they take."""

import json
import math
import os
import random
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

import numpy as np                                                # noqa: E402

from inventcraft.core import dxf, fileformat, gcode, nesting, sheet, toolpath             # noqa: E402
from inventcraft.core.cam import (                                # noqa: E402
    NO_SHEET, STRAIGHT_CUTS, CamDocument)
from inventcraft.core.document import Document                    # noqa: E402
from inventcraft.core.features import (                           # noqa: E402
    ExtrudeFeature, HoleFeature, SketchFeature)
from inventcraft.core.nesting import (                            # noqa: E402
    Item, Placed, Stock, StraightCuts, TrueShape, problems)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch       # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def box(w, h):
    return [(0, 0), (w, 0), (w, h), (0, h)]


def ell(a, b, t):
    return [(0, 0), (a, 0), (a, t), (t, t), (t, b), (0, b)]


def disc(r, n=40, x=0.0, y=0.0):
    return [(x + r * math.cos(2 * math.pi * i / n),
             y + r * math.sin(2 * math.pi * i / n)) for i in range(n)]


def lot(*shapes, turns=(0, 90, 180, 270)):
    return [Item((i, k), rings, turns, shape=i)
            for i, (rings, many) in enumerate(shapes) for k in range(many)]


def nest(kind, items, stocks, gap, tries=6, **more):
    found = kind(items, stocks, gap, **more).run(0, tries=tries)
    return found, problems(found, items, stocks, gap)


def zero_gap(first, x, y):
    items = [Item(0, first, (0,)), Item(1, [box(10, 10)], (0,))]
    layout = nesting.Layout([Placed(0, 0, 0, 0, 0), Placed(1, 0, x, y, 0)], [0])
    return problems(layout, items, [Stock(40, 40)], 0.0)


check("aligned squares overlapping by 2 mm at zero gap are rejected",
      bool(zero_gap([box(10, 10)], 8, 0)))
check("a shared side is legal at zero gap", not zero_gap([box(10, 10)], 10, 0))
frame = [box(30, 30), [(5, 5), (5, 25), (25, 25), (25, 5)]]
check("contact inside a window is legal", not zero_gap(frame, 5, 5))
check("overlapping a window corner is not", bool(zero_gap(frame, 4, 5)))


print("a shape is split into convex pieces that cover it exactly")
rnd = random.Random(3)
wrong = 0
for _ in range(120):
    n = rnd.randint(9, 28)
    ring = [(r * math.cos(2 * math.pi * i / n),
             r * math.sin(2 * math.pi * i / n)) for i in range(n)
            for r in (100 * rnd.uniform(.35, 1),)]
    rings = [ring] + [disc(rnd.uniform(2, 6), rnd.randint(3, 12), x, y)
                      for x, y in ((0, 0), (14, 3), (-13, -5), (2, 15))
                      [:rnd.randint(0, 4)]]
    for shape in (rings, nesting.simpler(rings)):
        pieces = nesting.convex_pieces(shape)
        area = sum(nesting.ring_area(p) for p in pieces)
        wrong += abs(area - nesting.shape_area(shape)) > 1e-6 * area
check("the pieces add up to the shape", wrong == 0, wrong)

print("true shape")
items = lot(([box(100, 50)], 8))
found, bad = nest(TrueShape, items, [Stock(200, 200)], 0.0, tries=2)
check("parts that fill the sheet to the hair all go on it",
      len(found.sheets) == 1 and not found.left_out and not bad,
      (len(found.sheets), found.left_out, bad))
items = lot(([ell(100, 100, 30)], 2))
found, bad = nest(TrueShape, items, [Stock(135, 135)], 5.0)
check("an L lies in the bay of another, where their boxes would not",
      len(found.sheets) == 1 and not found.left_out and not bad, bad)
items = lot(([disc(100), disc(70)], 1), ([disc(50)], 1))
found, bad = nest(TrueShape, items, [Stock(200.1, 200.1)], 6.0)
check("a small part lies in the hole of a large one",
      not found.left_out and not bad, (found.left_out, bad))
items = lot(([box(300, 40)], 3), turns=(0, 180))
found, bad = nest(TrueShape, items, [Stock(100, 1000), Stock(400, 200)], 2.0)
check("turned only by halves, it takes the sheet the grain allows",
      found.sheets == [1] and not found.left_out and not bad, found.sheets)
items = lot(([box(300, 300)], 5))
found, bad = nest(TrueShape, items, [Stock(620, 620, 1)], 5.0)
check("no more sheets than there are, and what is over is told",
      found.sheets == [0] and len(found.left_out) == 1 and not bad,
      (found.sheets, found.left_out, bad))
items = lot(([ell(300, 200, 60)], 8), ([box(150, 90)], 8), ([disc(45)], 8),
            ([[(0, 0), (160, 0), (0, 120)]], 8))
found, bad = nest(TrueShape, items, [Stock(900, 700)], 7.0, tries=4)
check("a mixed lot is laid out with nothing too close",
      not bad and not found.left_out, bad[:3])
items = lot(([box(100, 100)], 4))
kept = [Placed((0, 0), 0, 150.0, 150.0, 0.0)]
search = TrueShape(items, [Stock(400, 400)], 5.0, kept=kept, opened=[0])
found = search.run(0, tries=2)
found.placed.extend(kept)
check("a part kept where it is is worked round",
      not problems(found, items, [Stock(400, 400)], 5.0)
      and not found.left_out and len(found.placed) == 4, found.placed)
stopped = []
TrueShape(lot(([ell(300, 200, 60)], 40)), [Stock(900, 700)], 7.0).run(
    60.0, cancelled=lambda: stopped.append(1) or len(stopped) > 3)
check("it stops when told", 3 < len(stopped) < 12, len(stopped))

print("straight cuts")


def comes_apart(found, items, stocks, gap):
    """Whether cuts from edge to edge alone free every part."""
    by_key = {i.key: i for i in items}

    def split(boxes):
        if len(boxes) < 2:
            return True
        for axis in (0, 1):
            row = sorted(boxes, key=lambda b: b[axis])
            far = -math.inf
            for k, b in enumerate(row):
                if k and b[axis] >= far + gap - 1e-6:
                    return split(row[:k]) and split(row[k:])
                far = max(far, b[axis + 2])
        return False

    for s in range(len(found.sheets)):
        boxes = []
        for p in found.placed:
            if p.sheet == s:
                q = nesting.turned(np.array(by_key[p.key].rings[0], float),
                                   p.turn) + (p.x, p.y)
                boxes.append((*q.min(axis=0), *q.max(axis=0)))
        if not split(boxes):
            return False
    return True


for seed in range(6):
    rnd = random.Random(seed)
    items = lot(*[([box(rnd.randint(80, 700), rnd.randint(80, 500))],
                   rnd.randint(1, 5)) for _ in range(6)])
    stocks = [Stock(1500, 1000), Stock(1000, 800, 2)]
    found, bad = nest(StraightCuts, items, stocks, 4.0, tries=200,
                      seed=seed)
    if bad or found.left_out or not comes_apart(found, items, stocks, 4.0):
        break
else:
    seed = None
check("every lot comes apart by cuts from edge to edge", seed is None,
      (seed, bad[:2]))
check("and the cuts are given", len(found.cuts) == len(found.sheets)
      and all(found.cuts), found.cuts)

print("a sheet document")
WORK = tempfile.mkdtemp(prefix="ic_nest_")


def part(name, inside, *loops, depth=4.0, bore=0):
    doc = Document()
    drawn = SketchFeature()
    sk = drawn.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
    for loop in loops:
        if isinstance(loop, tuple):
            sk.add_circle(loop[:2], loop[2])
        else:
            for a, b in zip(loop, loop[1:] + loop[:1]):
                sk.add_line(a, b)
    doc.add_feature(drawn)
    body = ExtrudeFeature()
    body.distance = str(depth)
    body.profiles.add(drawn.id, inside)
    doc.add_feature(body)
    if bore:
        middle = SketchFeature()
        middle.sketch = Sketch(STANDARD_PLANES["XY"], "Middle")
        middle.sketch.add_circle((0, 0), bore / 2.0)
        doc.add_feature(middle)
        cut = HoleFeature()
        cut.sketch_id = middle.id
        cut.diameter, cut.depth, cut.through = str(bore), "20", True
        doc.add_feature(cut)
    doc.rebuild()
    return doc.save(os.path.join(WORK, name))


ring = part("Ring", (0, 0), (0, 0, 150), bore=220)
puck = part("Puck", (0, 0), (0, 0, 60))
angle = part("Angle", (30, 30), ell(260, 200, 60))

cam = CamDocument()
cam.sheet_width, cam.sheet_height, cam.margin = "700", "650", "10"
cam.sheet_thickness, cam.tool_diameter = "4", "6"
for path, many in ((ring, 2), (puck, 3), (angle, 5)):
    first = cam.add_part(path)
    cam.set_quantity(first, many)
cam.rebuild()
check("a quantity is that many copies", [len(cam.copies(p)) for p in
      (cam.parts[0], cam.parts[2], cam.parts[5])] == [2, 3, 5]
      and len({p.name for p in cam.parts}) == 10,
      [p.name for p in cam.parts])
cam.set_quantity(cam.parts[-1], 4)
check("and fewer takes the last off", len(cam.parts) == 9)
cam.push_undo()
layout = cam.run_nest(tries=4)
report = cam.rebuild()
check("the nest leaves nothing out", not layout.left_out
      and not cam.left_out())
reports = cam.all_toolpaths()
check("every sheet cuts without a complaint",
      all(r.ok and r.cuts for r in reports),
      [r.errors for r in reports])
check("the parts are shared out over the sheets",
      sum(len(cam.on_sheet(i)) for i in range(len(cam.sheets))) == 9)
check("a part's cuts stay on its sheet", all(
    {c.part_id for c in r.passes} == {p.id for p in cam.on_sheet(i)}
    for i, r in enumerate(reports)))
again = CamDocument()
again.load_dict(cam.to_dict())
check("the sheets are saved with it", again.to_dict() == cam.to_dict()
      and len(again.sheets) == len(cam.sheets))
cam.undo()
check("one undo puts it back", len(cam.sheets) == 1)
check("a plain sheet is written as it always was",
      not {"sheets", "nest"} & set(CamDocument().to_dict()))

print("a part in the hole of another")
cam = CamDocument()
cam.sheet_width = cam.sheet_height = "340"
cam.margin, cam.sheet_thickness, cam.tool_diameter = "10", "4", "6"
big, small = cam.add_part(ring), cam.add_part(puck)
cam.rebuild()
cam.move_part(big.id, (170, 170))
cam.move_part(small.id, (165, 175))
report = cam.rebuild()
check("lying in the hole is no overlap", report.ok, report.errors)
check("and it is cut before the hole round it",
      [c.part_id for c in sorted(report.toolpath.cuts,
                                 key=lambda c: c.order)][0] == small.id,
      [(c.part_id, c.order) for c in report.toolpath.cuts])
cam.move_part(small.id, (125, 170))
check("over the hole's edge it still is one", not cam.rebuild().ok)
plate = cam.add_part(angle)
cam.move_part(big.id, (900, 170))
cam.move_part(small.id, (170, 170))
cam.move_part(plate.id, (170, 170))
check("a round part on top of a square one is one too",
      "Angle:1 and Puck:1 overlap" in " ".join(cam.rebuild().errors)
      or "Puck:1 and Angle:1 overlap" in " ".join(cam.last_report.errors),
      cam.last_report.errors)
cam.remove_part(plate.id)
cam.run_nest(tries=3)
report = cam.rebuild()
check("the nest puts it back in the hole", report.ok
      and len(cam.sheets) == 1 and not cam.left_out(), report.message)

def entities(path):
    with open(path, encoding="ascii") as stream:
        return stream.read().split("2\nENTITIES\n")[1].split("0\nENDSEC")[0]


ordinary = cam.export_all("dxf", os.path.join(WORK, "ordinary.dxf"))
check("ordinary nests have only outlines", "SAW_CUTS" not in entities(ordinary[0]))

print("sizes, straight cuts and files")
cam = CamDocument()
cam.sheet_width, cam.sheet_height, cam.margin = "600", "500", "0"
cam.sheet_thickness, cam.tool_diameter = "4", "3"
cam.nest.mode, cam.nest.count = STRAIGHT_CUTS, "1"
cam.nest.sizes = [["300", "260", "1"]]
cam.set_quantity(cam.add_part(angle), 6)
cam.rebuild()
cam.run_nest(tries=100)
report = cam.rebuild()
check("each size of sheet is used, no more than there are",
      sorted(str(s.size) for s in cam.sheets)
      == ["(300.0, 260.0)", "None"], [s.size for s in cam.sheets])
check("what did not fit is told and not cut",
      cam.left_out() and "did not fit" in report.message
      and all(p.sheet == NO_SHEET for p in cam.left_out()), report.message)
at = next(i for i, s in enumerate(cam.sheets) if s.size)
cam.show_sheet(1 - cam.current)
check("switching without a rebuild exports each sheet's own parts", all(
    {c.part_id for c in r.cuts} == {p.id for p in cam.on_sheet(i)}
    for i, r in enumerate(cam.all_toolpaths())))
cam.show_sheet(at)
check("the stock is the size of the sheet looked at",
      (cam.stock().width, cam.stock().height) == (300.0, 260.0))
other = next(i for i, s in enumerate(cam.sheets) if not s.size)
check("the straight cuts are kept with the sheet",
      bool(cam.sheets[other].cuts))
files = cam.export_all("dxf", os.path.join(WORK, "out.dxf"))
check("each sheet is written to its own file", len(files) == 2
      and all(os.path.isfile(f) for f in files)
      and files[0].endswith("out-1.dxf"), files)
check("and the one looked at has not changed", cam.current == at)
programs = cam.export_all("gcode", os.path.join(WORK, "saw.nc"))
reports = cam.all_toolpaths()
for i, path in enumerate(files):
    toolpaths = reports[i]
    plain = dxf.toolpath_to_dxf(toolpaths, os.path.join(WORK, "plain.dxf"))
    outlines = entities(plain)
    drawing = entities(path)
    check("outlines unchanged", drawing.startswith(outlines))
    lines = dxf.DxfDocument()
    for x0, y0, x1, y1 in cam.sheets[i].cuts:
        lines.line((x0, y0), (x1, y1), "SAW_CUTS")
    check("only this sheet's saw cuts in order",
          drawing[len(outlines):] == "".join(lines.entities))
    with open(programs[i], encoding="ascii") as stream:
        check("no saw cuts in G-code", stream.read() == gcode.plasma(
            toolpaths, cam.cutting_process(), cam.title))
for selected in (1, 0):
    cam.show_sheet(1 - selected)
    cam.rebuild()
    cam.show_sheet(selected)
    for force in (False, True):
        for kind, ext, batch in (("dxf", ".dxf", files), ("gcode", ".nc", programs)):
            target = os.path.join(WORK, "direct" + ext)
            getattr(cam, "export_" + kind)(target, force=force)
            with open(target, "rb") as direct, open(batch[selected], "rb") as expected:
                check("direct %s sheet %d force=%s" % (kind, selected, force),
                      direct.read() == expected.read())
cam.show_sheet(at)
cam.rebuild()
saved = cam.snapshot()
for kind, ext in (("dxf", ".dxf"), ("gcode", ".nc")):
    blocked = os.path.join(WORK, "blocked" + ext)
    first, second = (cam.sheet_file(blocked, i) for i in range(2))
    os.mkdir(second)
    for force in (False, True):
        with open(first, "wb") as stream:
            stream.write(b"sentinel")
        try:
            name = os.path.splitext(blocked)[0] if kind == "dxf" and force else blocked
            cam.export_all(kind, name, force=force)
            check("blocked " + kind, False, "no error")
        except (OSError, fileformat.FileFormatError) as exc:
            with open(first, "rb") as stream:
                check("blocked %s preserves first force=%s" % (kind, force),
                      stream.read() == b"sentinel" and second in str(exc), exc)
    target = os.path.join(WORK, "job" + ext)
    pair = cam.export_all(kind, target)
    check("replace both " + kind, len(pair) == 2 and
          cam.export_all(kind, target) == pair)
    moved = cam.on_sheet(1)
    for placed in moved:
        placed.sheet = NO_SHEET
    with open(pair[0], "ab") as stream:
        stream.write(b"sentinel")
    for action in (lambda: cam.already_there(target),
                   lambda: cam.export_all(kind, target, force=True)):
        try:
            action()
        except fileformat.FileFormatError as exc:
            check("name stale " + kind, pair[1] in str(exc)
                  and "new name" in str(exc))
        else:
            check("reject stale " + kind, False)
    with open(pair[0], "rb") as stream:
        check("no partial write " + kind, stream.read().endswith(b"sentinel"))
    check("fresh " + kind, cam.export_all(kind, os.path.join(WORK, "fresh" + ext))
          == [os.path.join(WORK, "fresh-1" + ext)])
    for placed in moved:
        placed.sheet = 1

cam.load_dict(json.loads(saved))
cam.rebuild()
restored = cam.export_all("dxf", os.path.join(WORK, "restored.dxf"))
check("straight cuts survive reopening", all(
    entities(a) == entities(b) for a, b in zip(restored, files)))
cam.move_part(cam.on_sheet(other)[0].id, (150, 150))
check("moved by hand, its straight cuts no longer hold",
      not cam.sheets[other].cuts)

edited = cam.export_all("dxf", os.path.join(WORK, "edited.dxf"), force=True)
check("no stale saw lines after a move", "SAW_CUTS" not in entities(edited[other]))
check("other sheet retains saw lines", entities(edited[at]) == entities(files[at]))
cam.tool_diameter = "2"
cam.rebuild()
changed = cam.export_all("dxf", os.path.join(WORK, "kerf.dxf"), force=True)
check("no stale saw lines after changing kerf",
      all("SAW_CUTS" not in entities(f) for f in changed))

def reopen(snapshot):
    opened = CamDocument()
    opened.load_dict(json.loads(snapshot))
    opened.rebuild()
    return opened


legacy = json.loads(saved)
for stock in legacy["sheets"]:
    stock.pop("saw_signature", None)
old = reopen(json.dumps(legacy))
legacy_files = old.export_all("dxf", os.path.join(WORK, "legacy.dxf"))
check("unverified old cuts cannot be exported", all(
    "SAW_CUTS" not in entities(f) and "CUT_OUTER" in entities(f)
    for f in legacy_files))

live = reopen(saved)
check("fresh document retains verified cuts", all(s.cuts for s in live.sheets))
# On one copy only the first sheet follows a different, identical part.
mixed = reopen(saved)
twin = part("Twin", (30, 30), ell(260, 200, 60))
for placed in mixed.on_sheet(0):
    placed.ref.path = twin
mixed.rebuild()
check("same geometry at another path is still valid", all(s.cuts for s in mixed.sheets))

part("Angle", (30, 30), ell(240, 190, 60))
live.rebuild()
mixed.rebuild()
check("only sheets using the revised link lose cuts",
      mixed.sheets[0].cuts and not mixed.sheets[1].cuts)
for label, doc in (("live", live), ("reopened", reopen(saved))):
    revised = doc.export_all("dxf", os.path.join(WORK, label + ".dxf"))
    check(label + " changed geometry drops stale cuts and offcuts", all(
        not s.cuts and s.offcut is None for s in doc.sheets))
    check(label + " changed outlines still export without saw lines", all(
        "SAW_CUTS" not in entities(new) and "CUT_OUTER" in entities(new)
        and entities(new) != entities(original).split("0\nLINE\n8\nSAW_CUTS")[0]
        for new, original in zip(revised, files)))

shutil.rmtree(WORK, ignore_errors=True)
print("\nALL PASSED" if not FAILS else "\n%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
