"""A manual's pictograms: the tool and its size, two people for a heavy
part, and care with screws into plastic."""
import base64
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_mtool_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import (assembly, drawing, explode, manual,  # noqa: E402
                              toolicons)
from inventcraft.core import standard_parts as sp                # noqa: E402

FAILS = []
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("the pictures")
for name in toolicons.NAMES:
    got = toolicons.strokes(name)
    points = [p for _k, _w, line in got for p in line]
    check(name + " stays in its square", got and all(
        -0.02 <= v <= 1.02 for p in points for v in p),
        (min(map(min, points)), max(map(max, points))))


def part(name, size, material):
    doc = host.call("new_document")["doc"]
    made = host.call("build", {"doc": doc, "ops": [
        {"op": "primitive", "kind": "box", "a": size[0], "b": size[1],
         "c": size[2]}, {"op": "properties", "material": material}]})
    assert made["ok"], made
    path = os.path.join(WORK, name + ".icpart")
    host.call("save_document", {"doc": doc, "path": path})
    return path


case = part("Case", (300, 200, 40), "PLA")
block = part("Block", (300, 200, 80), "Steel, Mild")      # 37.7 kg
screw = sp.write_part(sp.spec("iso-4762", "M5", 16), WORK)
bolt = sp.write_part(sp.spec("iso-4017", "M8", 20), WORK)

model = assembly.AssemblyDocument()
ids = []
for path, at in ((case, (0, 0, 0)), (screw, (50, 50, 38)),
                 (block, (0, 0, 60)), (bolt, (100, 50, 150))):
    o = model.place(path)
    o.placement.position = list(at)
    ids.append(o.id)
view = explode.ExplodedView("Build")
view.titles = {2: "Screw the case shut with four of these and a rather "
                  "long title that has to make room"}
for k, i in enumerate(ids):
    view.add(explode.Move(step=k + 1, occurrences=[i], distance=60))
model.exploded = [view]
path = os.path.join(WORK, "Model.icasm")
model.save(path)

print("what a step needs")
loaded = assembly.AssemblyDocument.load(path)
from inventcraft.core.parts import PartLibrary                   # noqa: E402
lib = loaded.library = PartLibrary()
loaded.rebuild(WORK)
needs = [manual.step_tools(loaded, loaded.exploded[0], k + 1, lib)
         for k in range(4)]
check("a light case: nothing", needs[0] == [], needs)
check("a screw into plastic: its key, and care", needs[1] == [
    ("hex", "4"), ("gentle", "")], needs)
check("38 kg of steel: two people", needs[2] == [("people", "")], needs)
check("a bolt clear of the plastic: a spanner", needs[3] == [
    ("spanner", "13")], needs)
check("and in words", manual.tool_for(bolt) == "Spanner 13 mm")

print("on the pages")
doc = host.call("open_document", {"path": path})["doc"]
for layout in manual.LAYOUTS:
    target = os.path.join(WORK, layout + ".icdraw")
    got = host.call("manual", {"doc": doc, "path": target,
                               "layout": layout, "style": "pastel"})
    made = drawing.DrawingDocument.load(target)
    icons = [n for s in made.sheets for n in s.annotations
             if n.kind == drawing.TOOL]
    check(layout + " shows all four", sorted(n.text for n in icons) == [
        "gentle", "hex", "people", "spanner"], [n.text for n in icons])
    inside = True
    for s in made.sheets:
        w, h = s.extent()
        for n in s.annotations:
            if n.kind == drawing.TOOL:
                v = s.view(n.view)
                x, y = v.x + n.points[0][0], v.y + n.points[0][1]
                inside &= 5 < x < w - 5 - n.size and 5 < y < h - 5 - n.size
    check("  on the paper", inside)
    # the long title stops short of the pictures beside it
    for s in made.sheets:
        titles = [n for n in s.annotations if "Screw the" in n.text]
        beside = [n for n in s.annotations if n.kind == drawing.TOOL
                  and layout != "booklet"
                  and titles and n.view == titles[0].view]
        if beside:
            ends = titles[0].points[0][0] + 1.75 * max(
                map(len, titles[0].text.split("\n")))
            check("  the title makes room", ends < min(
                n.points[0][0] for n in beside), ends)
    if SHOTS:
        d = host.call("open_document", {"path": target})["doc"]
        for k, s in enumerate(made.sheets):
            r = host.call("drawing_render", {"doc": d, "sheet": s.name})
            with open(os.path.join(SHOTS, "%s%d.png" % (layout, k)),
                      "wb") as f:
                f.write(base64.b64decode(r["png_base64"]))

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
