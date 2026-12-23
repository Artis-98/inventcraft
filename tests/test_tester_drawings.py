"""Faults the tester found in drawings: what is on a sheet follows the
part, a section keeps every solid, balloons point at what can be seen."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_tdraw_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
h = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(tool, **args):
    """A command's answer; {"error": why} when it was refused."""
    try:
        return h.call(tool, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def near(a, b, tol=0.01):
    return a is not None and abs(a - b) <= tol


def plane(o, n=(0, 0, 1), x=(1, 0, 0)):
    return {"origin": list(o), "normal": list(n), "x": list(x)}


def circle(x, y, d, name=None):
    return {"circle": {"center": [x, y], "d": d},
            **({"id": name} if name else {})}


def rect(x0, y0, x1, y1):
    return {"rect": {"center": [(x0 + x1) / 2, (y0 + y1) / 2],
                     "size": [x1 - x0, y1 - y0]}}


def sketch(name, on, entities):
    return {"op": "sketch", "id": name, "name": name, "plane": on,
            "entities": entities}


def extrude(name, on, entities, distance, op="join"):
    return [sketch(name + "_s", on, entities),
            {"op": "extrude", "id": name, "name": name,
             "sketch": "$" + name + "_s", "distance": distance,
             "operation": op}]


def new(ops):
    """A part built from ops: (its handle, what build answered)."""
    d = h.call("new_document", {})["doc"]
    return d, call("build", doc=d, ops=ops)


def save(doc, name):
    path = os.path.join(WORK, name)
    h.call("save_document", {"doc": doc, "path": path, "overwrite": True})
    return path


def drawing(source, scale="1:1", orientation="top", at=(160, 190)):
    d = h.call("drawing_create", {"source": source})["doc"]
    r = call("drawing_base_view", doc=d, orientation=orientation,
             scale=scale, at=list(at))
    if "error" in r:
        raise SystemExit(r)
    return d


def notes(d):
    tree = h.call("model_tree", {"doc": d})
    return tree["sheets"][0]["annotations"]


def texts(d, kind):
    return [n["text"] for n in notes(d) if n["kind"] == kind]


def dimension(d, **k):
    return call("drawing_dimension", doc=d, view="View1", **k)


def plate(name, right, holes, dia):
    ops = extrude("Plate", plane((0, 0, 0)), [rect(-100, -50, right, 50)],
                  10) + extrude("Holes", plane((0, 0, 0)),
                                [circle(x, 0, dia) for x in holes], 10,
                                "cut")
    d, r = new(ops)
    return d, save(d, name + ".icpart")


print("dimensions follow the part")
part, path = plate("follow", 100, (-60, 60), 13)
d = drawing(path)
r = dimension(d, kind="linear", between=[[-60, 0], [60, 0]])
check("between two holes, tied at both ends",
      r["dimensions"][0]["anchored"] and "warnings" not in r, r)
dimension(d, kind="linear", between=[[60, 0], [100, 50]], axis="x")
dimension(d, kind="diameter")
r = dimension(d, kind="linear", between=[[-60, 0], [11, 7]], axis="x")
check("one end on nothing is said, not called tied",
      not r["dimensions"][0]["anchored"] and r.get("warnings"), r)
call("drawing_note", doc=d, view="View1", kind="hole_notes")
call("drawing_section_view", doc=d, parent="View1",
     cut={"direction": "vertical", "at": 60}, at=[350, 190])
auto = drawing(path)
call("drawing_tool", doc=auto, action="auto_dimension", view="View1")
table = drawing(path)
call("drawing_tool", doc=table, action="hole_table", view="View1")
check("as drawn", texts(d, "linear")[:2] == ["120", "40"]
      and texts(auto, "ordinate") == ["0", "40", "160", "0", "50"],
      (texts(d, "linear"), texts(auto, "ordinate")))


def change(right, holes, dia):
    call("edit_feature", doc=part, feature="Plate_s", params={
        "entities": [rect(-100, -50, right, 50)]})
    call("edit_feature", doc=part, feature="Holes_s", params={
        "entities": [circle(x, 0, dia) for x in holes]})
    save(part, "follow.icpart")
    for each in (d, auto, table):
        h.call("drawing_render", {"doc": each, "width": 300})


change(140, (-60, 60), 13)
view = [v for v in h.call("model_tree", {"doc": d})["sheets"][0]["views"]
        if v["kind"] == "section"][0]
check("the part 40 longer at one end: 120 stays, 40 is 80",
      texts(d, "linear")[:2] == ["120", "80"], texts(d, "linear"))
check("the section line is still on its hole (60 from the old middle, "
      "40 from the new)", near(view["cut"][0], 40), view["cut"])
change(140, (-60, 40, 100), 17)
check("a hole moved, all made bigger, one more",
      texts(d, "linear")[:2] == ["100", "100"], texts(d, "linear"))
check("the diameter is read and counted again",
      texts(d, "diameter") == ["3x \u230017"], texts(d, "diameter"))
check("so is the hole note", texts(d, "leader")[0].startswith(
    "3x \u00d817 THRU"), texts(d, "leader"))
check("automatic dimensions too", texts(auto, "linear") == ["240", "100"]
      and texts(auto, "ordinate") == ["0", "40", "140", "0", "50"]
      and texts(auto, "leader")[0].startswith("3x \u00d817"),
      (texts(auto, "linear"), texts(auto, "ordinate")))
r = h.call("model_tree", {"doc": table})["sheets"][0]
check("nothing is marked lost", not any(n.get("sick") for n in notes(d)))
again = save(auto, "auto.icdraw")
h.call("close_document", {"doc": auto, "discard": True}) \
    if "close_document" in getattr(h, "tools", ()) else None
from inventcraft.core.drawing import DrawingDocument  # noqa: E402
kept = DrawingDocument.load(again)
check("the ties are kept in the file", all(
    n.tied for n in kept.sheets[0].annotations if n.kind != "note"),
    [(n.kind, n.follow) for n in kept.sheets[0].annotations if not n.tied])
change(140, (-60,), 17)
check("a hole taken away is reported, not guessed at",
      any(n.get("sick") for n in notes(d)), notes(d))


print("a diameter counts holes")
slots, _r = new(extrude("P", plane((0, 0, 0)), [rect(-50, -20, 50, 20)], 5)
                + extrude("S", plane((0, 0, 0)), [{"slot": {
                    "center": [0, 0], "length": 30, "width": 13}}], 5, "cut"))
d = drawing(save(slots, "slots.icpart"))
r = dimension(d, kind="diameter")
check("slot ends are not holes", "error" in r, r)
r = dimension(d, kind="radius")
check("but have a radius", r.get("dimensions")
      and r["dimensions"][0]["value"] == 6.5, r)
before = len(h.call("model_tree", {"doc": d})["sheets"][0].get(
    "parts_lists", []))
r = call("drawing_tool", doc=d, action="hole_table", view="View1")
check("a hole table with no hole to list is refused", "error" in r, r)


print("a section of one solid inside another")
from inventcraft.core import kernel, manual, views  # noqa: E402
from inventcraft.core import drawing as dwg  # noqa: E402



from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.TopoDS import TopoDS_Compound  # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # noqa: E402
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402


def rod(r, z0, z1):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, z0), gp_Dir(
        0, 0, 1)), r, z1 - z0).Shape()


pin, nut = rod(6, 0, 60), BRepAlgoAPI_Cut(rod(12, 40, 50),
                                          rod(5.05, 40, 50)).Shape()
both, builder = TopoDS_Compound(), BRep_Builder()
builder.MakeCompound(both)
builder.Add(both, pin)
builder.Add(both, nut)
for at in (0.0, 0.05):
    cut = views.half_space(both, (0, at, 0), (0, 1, 0))
    check("both are there, cut at %g" % at, len(kernel.solids(cut)) == 2
          and (at or near(kernel.volume(cut), (
              kernel.volume(pin) + kernel.volume(nut)) / 2, 0.5)),
          (len(kernel.solids(cut)), kernel.volume(cut)))


print("balloons and weights")
wall, _r = new(extrude("W", plane((0, 0, 0)), [rect(0, 0, 200, 10)], 200))
block, _r = new(extrude("B", plane((0, 0, 0)), [rect(0, 0, 20, 20)], 20))
save(wall, "wall.icpart")
save(block, "block.icpart")
a = h.call("new_document", {"type": "assembly"})["doc"]
save(a, "stand.icasm")


def put(name, at):
    return {"place_component": {"file": os.path.join(WORK, name), "transform":
                                {"position": at}, "grounded": True}}


call("assemble", doc=a, steps=[put("wall.icpart", [0, 0, 0]),
                               put("block.icpart", [20, 50, 160]),
                               put("block.icpart", [150, 0, 200])])
d = drawing(save(a, "stand.icasm"), "1:2", "front")
r = call("drawing_parts_list", doc=d, columns=["item", "qty", "mass"])
from inventcraft.bridge import drawing_ops  # noqa: E402
rows = r["parts_list"]["rows"]
check("the MASS column is filled in", rows[0]["mass"] == "400.0 g"
      and rows[1]["mass"] == "8.0 g", rows)
kept = DrawingDocument.load(save(d, "stand.icdraw"))
tips = {os.path.basename(n.component): n.points[0]
        for n in kept.sheets[0].annotations if n.kind == dwg.BALLOON}
# a skeleton of sketches in it weighs nothing, and does not leave the rest
# unweighed
bare, _r = new([sketch("s", plane((0, 0, 0)), [rect(0, 0, 50, 50)])])
save(bare, "bare.icpart")
from inventcraft.core import bom  # noqa: E402
from inventcraft.core.parts import PartLibrary  # noqa: E402
call("assemble", doc=a, steps=[put("bare.icpart", [0, 0, 0])])
check("a skeleton does not leave an assembly unweighed", near(
    bom.mass_grams(save(a, "stand.icasm"), PartLibrary()), 416.0, 0.01))
# the front view, 200 wide and 220 high at 1:2: the block that is seen
# stands on top, 150 to 170 along and above 200
x, y = tips["block.icpart"]
check("the balloon goes to the block that is seen",
      24.9 <= x <= 35.1 and y >= 44.9, tips)
hidden = h.call("new_document", {"type": "assembly"})["doc"]
save(hidden, "hidden.icasm")
call("assemble", doc=hidden, steps=[put("wall.icpart", [0, 0, 0]),
                                    put("block.icpart", [20, 50, 160])])
d = drawing(save(hidden, "hidden.icasm"), "1:2", "front")
r = call("drawing_parts_list", doc=d)
check("a part that cannot be seen is named", "block" in str(
    r.get("warnings")), r)


print("a drawing package of a washer, with its detail")
washer, _r = new(extrude("R", plane((0, 0, 0)), [circle(0, 0, 24),
                                                 circle(0, 0, 13)], 2.5))
r = call("drawing_package", source=save(washer, "washer.icpart"),
         folder=os.path.join(WORK, "pkg"), detail=True, formats=["pdf"])
check("is made", r.get("models") and r["models"][0]["status"] == "generated",
      r)


print("the layout check reads the words")
doc = DrawingDocument()
sheet = doc.add_sheet("A3", dwg.LANDSCAPE)


def write(x, y, text):
    note = dwg.Annotation(id=doc.new_id(), kind=dwg.NOTE, view=0,
                          points=[[x, y]], text=text)
    sheet.annotations.append(note)
    return note


write(100, 200, "2x 13 THRU")
second = write(105, 201, "SECTION A-A")
check("one note over another is found", any(
    "SECTION" in str(f) for f in manual.overlaps(doc)), manual.overlaps(doc))
second.points = [[105.0, 215.0]]
check("moved clear, it is not", manual.overlaps(doc) == [],
      manual.overlaps(doc))


print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
