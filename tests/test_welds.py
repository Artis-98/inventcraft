"""Weld beads: real bodies where two parts meet, that follow the joint,
feed the weld symbols and weigh something, and stay off the parts list."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_weld_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox,                # noqa: E402
                             BRepPrimAPI_MakeCylinder)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt                        # noqa: E402

from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import (assembly, bom, content, drawing,   # noqa: E402
                              frames, framework, kernel, welds)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=0.01):
    return abs(a - b) <= tol * abs(b)


def box(x, y, z, a, b, c):
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), a, b, c).Shape()


def cyl(x, y, z, r, h, d=(0, 0, 1)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(*d)),
                                    r, h).Shape()


host = InProcessHost()


def tool(action, **args):
    return host.call("assembly_tool", dict(action=action, **args))


print("the bead itself")
z = welds.leg(3.0)
plate = box(-100, -100, -10, 200, 200, 10)
got, seams = welds.bead(plate, box(-20, -20, 0, 40, 40, 60), 3.0)
check("a block on a plate: all round, corners turned", near(
    kernel.volume(got), 160 * z * z / 2 + math.pi * z ** 3 / 3),
    kernel.volume(got))
check("  closed", welds._closed(seams) and len(seams) == 4)
tube = kernel.boolean(cyl(0, 0, 0, 20, 60), cyl(0, 0, -1, 17, 70), "cut")
got, seams = welds.bead(plate, tube, 3.0)
check("a tube: outside only, no torch gets inside", len(seams) == 1 and near(
    kernel.volume(got), 2 * math.pi * (20 + z / 3) * z * z / 2),
    (len(seams), kernel.volume(got)))
got, seams = welds.bead(box(0, 0, 0, 50, 50, 6), box(50, 0, 0, 50, 50, 6), 3)
check("flush plates: a butt weld", seams and all(
    s.kind == welds.BUTT for s in seams))
check("parts apart: nothing", welds.bead(
    box(0, 0, 0, 9, 9, 9), box(20, 0, 0, 9, 9, 9), 3)[0] is None)
run = cyl(-100, 0, 0, 30, 200, (1, 0, 0))
t0 = time.time()
got, seams = welds.bead(run, kernel.boolean(cyl(0, 0, 0, 20, 80), run,
                                            "cut"), 3.0)
want = 130.2 * 8.0          # the corner opens from 90 to 132 degrees
check("a coped tube: both halves of the saddle", got is not None and near(
    kernel.volume(got), want, 0.12), got and kernel.volume(got))
check("  in good time", time.time() - t0 < 6, time.time() - t0)

print("in an assembly")


def part(name, size):
    doc = host.call("new_document")["doc"]
    made = host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"corner": [0, 0], "size": size[:2]}, "id": "r"}]},
        {"op": "extrude", "name": "Body", "sketch": "$s",
         "distance": size[2]}, {"op": "properties", "material": "Steel, Mild"}]})
    assert made["ok"], made
    path = os.path.join(WORK, name + ".icpart")
    host.call("save_document", {"doc": doc, "path": path})
    return path


base, post = part("Base", (200, 200, 10)), part("Post", (40, 40, 60))
model = assembly.AssemblyDocument()
from inventcraft.core.parts import PartLibrary                   # noqa: E402
model.library = PartLibrary()
a = model.place(base)
b = model.place(post)
b.grounded = True
path = os.path.join(WORK, "Stand.icasm")
model.save(path)
model.rebuild(WORK)
low, high = kernel.bounding_box(a.shape), kernel.bounding_box(b.shape)
b.placement.position = [80.0, 80.0, low[5] - high[2]]
model.rebuild(WORK)
o = welds.add(model, a.id, b.id, 3.0)
model.rebuild(WORK)
row = welds.report(model)[0]
check("the bead report", row["length"] == 160.0 and row["all_round"]
      and near(row["mass_g"], 1520 / 1000 * 7.85), row)
check("on no parts list", [r.quantity for r in bom.rows_for(model, WORK)]
      == [1, 1])
model.save(path)
again = assembly.AssemblyDocument.load(path)
again.library = PartLibrary()
again.rebuild(WORK)
bead = again.occurrences[-1]
check("saved with the assembly", bead.weld["size"] == 3.0
      and bead.shape is not None)
stamp = os.path.getmtime(again.component_path(bead))
again.rebuild(WORK)
check("not laid again for nothing", os.path.getmtime(
    again.component_path(bead)) == stamp)
again.occurrences[1].placement.position[0] = 180.0    # half over the edge
again.rebuild(WORK)
row = welds.report(again)[0]
check("moved to the edge: the bead follows", row["length"] < 160
      and not bead.error, (row, bead.error))
again.occurrences[1].placement.position[0] = 500.0
rep = again.rebuild(WORK)
check("taken away: it says so", bool(bead.error) and rep.warnings,
      rep.warnings)
again.occurrences[1].placement.position[0] = 80.0
again.rebuild(WORK)
check("and back", not bead.error and bead.shape is not None)
welds.set_size(again, bead, 5.0)
check("a thicker bead", near(kernel.volume(bead.shape) /
                             (160 * 25 + math.pi * welds.leg(5) ** 3 / 3), 1))
check("the symbol says it", welds.symbols(again)[0][1].startswith(
    "fillet|a5") and "all_around" in welds.symbols(again)[0][1],
    welds.symbols(again))

print("a frame")
from inventcraft.core.document import Document                   # noqa: E402
from inventcraft.core.features import SketchFeature              # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane          # noqa: E402
skeleton = Document()
f = SketchFeature(name="Tee")
f.sketch = Sketch(SketchPlane((0, 0, 0), (0, 0, 1)), "Tee")
f.sketch.add_line((0, 0), (0, 600))
f.sketch.add_line((0, 300), (400, 300))
skeleton.add_feature(f)
skeleton.rebuild()
sk = skeleton.save(os.path.join(WORK, "Tee skeleton"))
table = assembly.AssemblyDocument()
table.path = os.path.join(WORK, "Tee.icasm")
table.save(table.path)
held = table.place(sk)
sid = next(iter(frames.skeleton_sketches(sk)))
lines = frames.skeleton_sketches(sk)[sid][2]
fd, fo, _p = frames.insert(table, held, sid, list(lines),
                           "din-en-10219-2-square", "40 x 40 x 3")
table.save(table.path)
framework.apply_corners(fd, [m.id for m in fd.frame.members])
fd.save(fd.path)
got = tool("calc", calc="weld_joints", frame=fd.path)
check("every joint welded", len(got["made"]) == 1
      and near(got["welds"][0]["length"], 4 * 28 + 2 * math.pi * 6, 0.1)
      and got["welds"][0]["all_round"], got)
again = tool("calc", calc="weld_joints", frame=fd.path)
check("  once", again["made"] == [])
opened = frames.open_frame(fd.path)
opened.rebuild()
check("one symbol for it", len(welds.symbols(opened)) == 1)

print("over the bridge")
doc = host.call("open_document", {"path": path})["doc"]
got = tool("weld_report", doc=doc)
check("the report", got["length"] == 160.0, got)
tool("weld", doc=doc, component="Weld 1", throat=4)
got = tool("weld_report", doc=doc)
check("a size changed", got["welds"][0]["throat"] == 4.0, got)
model3 = assembly.AssemblyDocument.load(path)
model3.library = PartLibrary()
for w in welds.welds_of(model3):
    model3.remove_occurrence(w.id)
third = os.path.join(WORK, "Third.icasm")
model3.save(third)
doc = host.call("open_document", {"path": third})["doc"]
base_name, post_name = [o.name for o in model3.occurrences[:2]]
got = tool("weld", doc=doc, a=base_name + "/Body.end",
           b=post_name + "/Body.side(r.right)", throat=3)
row = tool("weld_report", doc=doc)
check("two faces named: that one seam", row["length"] == 40.0
      and not row["welds"][0]["all_round"], (got.get("summary"), row))

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
