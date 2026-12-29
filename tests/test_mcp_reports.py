"""What was reported of agents' tools for 0.6.8, each made again here."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_reports_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": str(exc)}


def new(kind="part"):
    return call("new_document", type=kind)["doc"]


def build(doc, *ops):
    return call("build", doc=doc, ops=list(ops))


def rect(a, b, sid="s"):
    return {"op": "sketch", "id": sid, "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [a, b]}}]}


def circles(sid, plane, *rows):
    return {"op": "sketch", "id": sid, "plane": plane, "entities": [
        {"circle": {"center": [x, y], "diameter": d}} for x, y, d in rows]}


def block(a, b, c):
    return [rect(a, b), {"op": "extrude", "id": "e", "name": "Box",
                         "sketch": "$s", "distance": c}]


def saved(name, *ops):
    doc = new()
    build(doc, *ops)
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=doc, path=path)
    return path


print("which way the offset of a flush goes: Inventor's, along the first pick")
PLATE, BLOCK = saved("plate", *block(40, 40, 5)), \
    saved("block", *block(20, 20, 10))
for kind, first, fixed, high in (
        ("flush", "Block", "Plate", -6.0), ("flush", "Block", "Block", -6.0),
        ("flush", "Plate", "Plate", 6.0), ("flush", "Plate", "Block", 6.0),
        ("mate", "Block", "Plate", 6.0), ("mate", "Plate", "Plate", 6.0)):
    asm = new("assembly")
    for name, path, z in (("Plate", PLATE, 0), ("Block", BLOCK, 30)):
        call("place_component", doc=asm, file=path, name=name,
             grounded=name == fixed, transform={"position": [0, 0, z]})
    a, b = (first, "Plate" if first == "Block" else "Block")
    call("constrain", doc=asm, kind=kind, a=a + ":1/origin.XY",
         b=b + ":1/origin.XY", offset=6)
    at = {o["name"]: o["position"][2]
          for o in call("model_tree", doc=asm)["occurrences"]}
    check("%s, %s picked first, %s fixed" % (kind, first, fixed),
          abs(at["Block:1"] - at["Plate:1"] - high) < 1e-6, at)
from inventcraft.mcp import server, skills                             # noqa: E402

for name, text in (("the tool", server.constrain.__doc__ or ""),
                   ("the guide", skills.shipped()["guides/assemblies.md"])):
    check(name + " says which way", "along a's normal" in " ".join(
        text.split()))

print("a symmetric cut that ends short of the walls says how far it went")
doc = new()
build(doc, {"op": "parameter", "name": "Thickness", "value": 3.175},
      {"op": "parameter", "name": "BendRadius", "value": 3.175},
      rect(160, 100), {"op": "sheet_face", "id": "b", "sketch": "$s"},
      {"op": "flange", "height": 45, "edges": {"edges": {
          "at": "+z", "kind": "line", "along": "x"}}})
CUT = {"op": "extrude", "id": "c", "name": "Holes", "sketch": "$h",
       "operation": "cut", "profiles": "all", "extent": "symmetric"}
out = build(doc, circles("h", "XZ", (-40, 22, 6.5), (40, 22, 6.5)),
            dict(CUT, distance=60))
said = " ".join(out.get("warnings", []))
check("60 is 30 to each side, and that is said",
      "30 mm to each side" in said and "other direction" not in said, said)
out = call("edit_feature", doc=doc, feature="Holes",
           params={"distance": "100"})
check("100 reaches both walls", abs(out["delta"]["volume"] + 421.425) < 0.01
      and not out.get("warnings"), out)
check("the tool says the distance is the whole of it",
      "half to each side" in " ".join((server.BUILD_DOC).split()))

print("no effect: said where nothing happened, and only there")
ROD = [circles("s", "XY", (0, 0, 10)),
       {"op": "extrude", "id": "e", "sketch": "$s", "distance": 30}]
HOLE = [circles("t", "XY", (10, 0, 5)),
        {"op": "extrude", "id": "c", "sketch": "$t", "operation": "cut",
         "extent": "through_all"}]
for name, ops, nothing in (
        ("a bar twisted", block(12, 12, 60) + [
            {"op": "twist", "axis": "Z", "angle": 90}], False),
        ("a bar twisted once round", block(12, 12, 60) + [
            {"op": "twist", "axis": "Z", "angle": 360}], False),
        ("a body moved", block(12, 12, 60) + [{"op": "move", "dx": 20}],
         False),
        ("a cosmetic thread", ROD + [
            {"op": "thread", "refs": {"faces": {"kind": "cylinder"}},
             "pitch": 1.5, "modelled": False}], False),
        ("a cut beside the body", block(12, 12, 60) + [
            circles("t", "XY", (50, 0, 5)),
            {"op": "extrude", "sketch": "$t", "distance": 30,
             "operation": "cut"}], True),
        ("a hole where one is already", block(60, 60, 10) + HOLE + [
            dict(HOLE[1], id="c2")], True),
        ("a body moved by nothing", block(12, 12, 60) + [
            {"op": "move", "dx": 0}], True)):
    out = build(new(), *ops)
    check(name + (": said" if nothing else ": not said"),
          bool(out.get("no_effect")) == nothing and out.get("ok"),
          out.get("summary", out))

print("a cut in one body of a part with several")
TWO = [rect(20, 20, "a"), {"op": "extrude", "sketch": "$a", "distance": 10},
       {"op": "sketch", "id": "b", "plane": "XY", "entities": [
           {"rect": {"center": [30, 0], "size": [20, 20]}}]},
       {"op": "extrude", "sketch": "$b", "distance": 10, "operation": "new"}]
THROUGH = {"op": "extrude", "id": "c", "sketch": "$t", "operation": "cut",
           "extent": "through_all"}
out = build(new(), *TWO, circles("t", "XY", (0, 0, 5)), THROUGH)
check("is made, with nothing to say", out["ok"] and not out.get("warnings"),
      out["summary"])
out = build(new(), *TWO, {"op": "sketch", "id": "t", "plane": "XY",
                          "entities": [{"rect": {"center": [15, 0],
                                                 "size": [40, 5]}}]}, THROUGH)
check("one through both says it cut the first only", out["ok"] and any(
    "passes through Solid2 too" in w for w in out.get("warnings", [])),
    out["summary"])

print("a hinge that prints in place is two bodies, and meant so")
HINGE = {"op": "hinge", "id": "h", "name": "Hinge", "length": 40,
         "knuckles": 5, "diameter": 8, "pin": 2, "leaf": 12, "thickness": 2,
         "clearance": 0.3}


def apart(*ops):
    doc = new()
    build(doc, *ops)
    got = call("self_check", doc=doc)
    return [f for f in got["findings"] if "separate solids" in f], got


found, got = apart(HINGE)
check("the hinge alone passes", not found and got["ok"], got)
check("and it says why", any("Hinge" in p for p in got["passed"]), got)
STRAY = [circles("t", "XY", (0, 80, 5)),
         {"op": "extrude", "sketch": "$t", "distance": 5, "operation": "new"}]
found, got = apart(HINGE, *STRAY)
check("a piece beside it is found", bool(found), got)
found, got = apart(HINGE, {"op": "sketch", "id": "t", "plane": "XY",
                           "entities": [{"rect": {"center": [20, 8],
                                                  "size": [60, 3]}}]},
                   {"op": "extrude", "sketch": "$t", "operation": "cut",
                    "extent": "through_all"})
check("a leaf cut in two is found", bool(found), got)
found, got = apart(*block(20, 20, 5), *STRAY)
check("a part in two pieces is found as ever", bool(found), got)

print("press_pull and the other steps on the tree tell their fields")
pull = call("op_schema", type="press_pull")
check("press_pull has a schema", {"face", "by", "to", "name"} <= set(
    pull.get("properties", ())) and pull.get("required") == ["op", "face"],
    pull)
for step in ("properties", "parameter", "edit", "remove", "move"):
    told = call("op_schema", type=step)
    check("so has %s" % step, told.get("title") == step
          and told.get("properties", {}).get("op") == {"const": step}, told)
check("what is no step is still refused",
      "no op" in call("op_schema", type="pull_press").get("refused", ""))
for row in call("op_schema")["ops"]:
    if "refused" in call("op_schema", type=row["op"]) or "uri" not in row:
        check("every op listed has its schema", False, row)
TOP = {"faces": {"normal": "+z"}}
doc = new()
out = build(doc, *block(60, 40, 20),
            {"op": "press_pull", "face": TOP, "by": 8, "name": "Pull top"})
check("a name is taken", out["ok"], out["summary"])
check("the extrusion keeps its own, and it is said", any(
    "Pull top" in n for n in out["notes"]) and "Box" in [
    f.name for f in host.workspace.get(doc).document.features], out["notes"])
path = os.path.join(WORK, "dumb.step")
call("export", doc=doc, path=path)
doc = new()
out = build(doc, {"op": "import", "path": path},
            {"op": "press_pull", "face": TOP, "by": 3, "name": "Pull top"})
check("where a Direct Edit is added, it has the name", [
    f.name for f in host.workspace.get(doc).document.features
    if f.type_name == "direct"] == ["Pull top"], out["summary"])

print("where a drawing's note stands can be read, and put back")
PLATE4 = saved("plate4", *block(100, 60, 14), circles(
    "h", "XY", (-40, -20, 6.6), (40, -20, 6.6), (-40, 20, 6.6),
    (40, 20, 6.6)), {"op": "extrude", "sketch": "$h", "operation": "cut",
                     "extent": "through_all"},
    circles("m", "XY", (0, 0, 17)), {
        "op": "extrude", "sketch": "$m", "operation": "cut",
        "extent": "through_all"})


def drawn(tool=True):
    """A drawing of the plate from above, dimensioned if asked."""
    d = call("drawing_create", source=PLATE4, size="A3")["doc"]
    call("drawing_base_view", doc=d, orientation="top")
    if tool:
        call("drawing_tool", doc=d, action="auto_dimension", view="View1",
             args={"outer_sizes": True})
    return d


def leaders(d):
    return [a for a in call("model_tree", doc=d)["sheets"][0]["annotations"]
            if a["kind"] == "leader"]


sheet = drawn()
first = leaders(sheet)[0]
check("the tree says where the text and the arrow are",
      len(first.get("offset", [])) == 2 and len(first.get("tip", [])) == 2
      and abs(abs(first["tip"][0]) - 40) < 5, first)
laid = first.get("offset")
out = call("edit_feature", doc=sheet, feature="#%d" % first["id"],
           params={"offset": [0, 0]})
check("a change says what it was before",
      [round(v, 3) for v in out.get("was", {}).get("offset", [])] == laid
      and out.get("annotation", {}).get("offset") == [0, 0], out)
out = call("edit_feature", doc=sheet, feature="#%d" % first["id"],
           params=out.get("was", {}))
check("and that puts it back", leaders(sheet)[0] == first, leaders(sheet)[0])
for wrong in (None, [1], "far", [1, None]):
    out = call("edit_feature", doc=sheet, feature="#%d" % first["id"],
               params={"offset": wrong})
    check("offset %r is refused" % (wrong,), "refused" in out
          and leaders(sheet)[0] == first, out)

print("hole notes asked for again are not written twice")
sheet = drawn()
texts = sorted(a["text"] for a in leaders(sheet))
out = call("drawing_note", doc=sheet, view="View1", kind="hole_notes")
check("the layout's notes are left as they are", out.get("count") == 0
      and sorted(a["text"] for a in leaders(sheet)) == texts
      and len(texts) == 2, (out, texts))
check("and the answer says they are there", "2 already" in out["summary"],
      out["summary"])
call("edit_feature", doc=sheet, feature="#%d" % leaders(sheet)[0]["id"],
     params={"text": "4 holes for the feet"})
out = call("drawing_note", doc=sheet, view="View1", kind="hole_notes")
check("one with words of its own counts too", out.get("count") == 0, out)
call("edit_feature", doc=sheet, feature="#%d" % leaders(sheet)[1]["id"],
     delete=True)
out = call("drawing_note", doc=sheet, view="View1", kind="hole_notes")
check("one that was deleted is written again", out.get("count") == 1
      and "Ø17" in out["annotations"][0]["text"], out)
sheet = drawn(tool=False)
out = call("drawing_note", doc=sheet, view="View1", kind="hole_notes")
check("an empty view gets them all", out.get("count") == 2, out)

print("a side asked for that the drawing's angle does not allow")
sheet = drawn(tool=False)
out = call("drawing_projected_view", doc=sheet, parent="View1",
           shows="front", place="below", scale=0.5)
said = " ".join(out.get("warnings", []))
check("first angle puts the front above, and that is said",
      "first angle" in said and "above View1, not below" in said, out)
out = call("drawing_projected_view", doc=sheet, parent="View1",
           shows="front", place="above", scale=0.5)
check("nothing is said where they agree", "angle" not in " ".join(
    out.get("warnings", [])) and "refused" not in out, out)
out = call("drawing_projected_view", doc=sheet, parent="View1",
           place="below", scale=0.5)
check("a place alone is where it goes", out["view"]["at"][1] < call(
    "model_tree", doc=sheet)["sheets"][0]["views"][0]["at"][1], out)

print("a sheet thicker than the cutting process is meant for")
THICK = saved("thick", *block(100, 60, 12))
CUTS = os.path.join(WORK, "cuts.iccam")
call("cam_sheet", action="create", path=CUTS, args={
    "process": "Plasma, 1 to 3 mm steel", "thickness": 12})
out = call("cam_sheet", action="add_part", path=CUTS, args={"file": THICK})
said = " ".join(out.get("warnings", []))
check("is warned of", "up to 3 mm" in said and "12" in said, out)
check("and is still laid out", len(out["parts"]) == 1
      and not out.get("errors"), out)
from inventcraft.core import gcode                                     # noqa: E402

fits = gcode.for_thickness(12.0).name
out = call("cam_sheet", action="settings", path=CUTS, args={"process": fits})
check("the process for it says nothing", not out.get("warnings"), out)
out = call("cam_sheet", action="settings", path=CUTS, args={"thickness": 6})
check("a part of another thickness is told an agent too",
      "check the stock" in " ".join(out.get("warnings", [])), out)

print("an open line makes a surface, as the schema says")
OPEN = {"op": "sketch", "id": "o", "plane": "XZ", "entities": [
    {"line": [[10, 0], [10, 20]], "id": "l"}]}
for spec, area in (({"op": "extrude", "distance": 5}, 100.0),
                   ({"op": "revolve", "axis": "Z", "angle": 360},
                    400 * 3.14159265)):
    out = build(new(), OPEN, dict(spec, sketch="$o", operation="surface"))
    check("%s of a line" % spec["op"], out["ok"] and abs(
        out["surfaces"][0]["area"] - area) < 0.1, out)
    out = build(new(), OPEN, dict(spec, sketch="$o"))
    check("%s of a line to a solid is refused as before" % spec["op"],
          not out["ok"] and out["error"]["kind"] == "PROFILE_NOT_CLOSED",
          out["summary"])

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
