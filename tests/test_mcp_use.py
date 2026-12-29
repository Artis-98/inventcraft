"""Agents' tools used from start to finish, and the wrong things agents
do: what was answered "ok" and was not."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_use_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": str(exc)}


def build(doc, *ops, **more):
    return call("build", doc=doc, ops=list(ops), **more)


def sketch(sid, plane, *entities):
    return {"op": "sketch", "id": sid, "plane": plane,
            "entities": list(entities)}


def circle(x, y, d):
    return {"circle": {"center": [x, y], "d": d}}


def plate(*more):
    """An 80 x 50 x 10 plate in a new part, and what else is built on it."""
    doc = call("new_document", type="part")["doc"]
    build(doc, sketch("s", "XY", {"rect": {"center": [0, 0],
                                           "size": [80, 50]}, "id": "r"}),
          {"op": "extrude", "name": "Plate", "sketch": "$s", "distance": 10})
    return doc, (build(doc, *more) if more else None)


def refused(out, *words):
    said = str(out.get("error") or out.get("refused") or "")
    return bool(said) and all(w in said for w in words)


print("true and false written as words")
POINT = sketch("p", "Plate.end", {"point": [5, 5]})
HOLE = {"op": "hole", "name": "Hole", "sketch": "$p", "diameter": 4,
        "depth": 3}
for word, volume in ((False, -37.699), ("false", -37.699),
                     ("False", -37.699), ("true", -125.664)):
    _doc, out = plate(POINT, dict(HOLE, through=word))
    check("through %r" % (word,), out.get("ok")
          and abs(out["delta"]["volume"] - volume) < 0.01, out)
_doc, out = plate(POINT, dict(HOLE, through="no"))
check("another word is refused", refused(out, "true or false"), out)
_doc, out = plate(POINT, dict(HOLE, suppressed="false"))
check("suppressed 'false' is not suppressed",
      out.get("ok") and out["delta"]["volume"] < -1, out)

print("an option word that does not exist")
CUT = {"op": "extrude", "name": "Cut", "sketch": "$c", "distance": 3,
       "operation": "cut"}
SPOT = sketch("c", "XY", circle(5, 5, 4))
for spec in (dict(CUT, extent="through"), dict(CUT, extent="Through All")):
    _doc, out = plate(SPOT, spec)
    check("extent %r is refused, with the words there are" % spec["extent"],
          refused(out, "extent", "through_all"), out)
for word in ("distance", "symmetric", "through_all"):
    _doc, out = plate(SPOT, dict(CUT, extent=word))
    check("extent %r is taken" % word, out.get("ok"), out)
for spec in ({"op": "pattern", "parents": ["Cut"], "mode": "round",
              "count1": 3},
             {"op": "mirror", "parents": ["Cut"], "scope": "feature",
              "plane": "YZ"},
             {"op": "workplane", "base": "XZZ", "offset": 5}):
    _doc, out = plate(SPOT, CUT, spec)
    check("so is a wrong word of a %s" % spec["op"],
          refused(out, spec["op"], "there is no"), out)
_doc, out = plate({"op": "workplane", "id": "w", "base": "XZ", "offset": 5},
                  {"op": "workplane", "base": "$w", "offset": 5},
                  {"op": "workplane", "base": "Work Plane", "offset": 5})
check("a plane that is there is taken, by id and by name", out.get("ok"), out)

print("a dry run of a cut that misses")
AWAY = sketch("c", "XY", circle(300, 5, 4))
_doc, real = plate(AWAY, CUT)
_doc, dry = plate()
dry = build(_doc, AWAY, CUT, dry_run=True)
check("says what the build itself says", real.get("warnings")
      and dry.get("warnings") == real["warnings"]
      and "NO EFFECT" in dry["summary"], dry)
check("and still changes nothing",
      len(call("model_tree", doc=_doc)["features"]) == 2)

print("some of several cuts miss")
OFF = "meet no material"
TWO = sketch("p", "Plate.end", {"point": [5, 5]}, {"point": [300, 5]})
_doc, out = plate(TWO, dict(HOLE, through=True))
said = " ".join(out.get("warnings", []))
check("a hole at two points, one beside the plate", "1 of its 2" in said
      and OFF in said and "300, 5" in said, out)
check("which the summary says too", OFF in out["summary"], out["summary"])
_doc, out = plate(sketch("c", "XY", circle(5, 5, 4), circle(300, 5, 4)), CUT)
check("two circles cut as one", OFF in str(out.get("warnings")), out)
ROW = [sketch("c", "XY", circle(30, 5, 4)), CUT,
       {"op": "pattern", "name": "Row", "parents": ["Cut"], "count1": 4,
        "spacing1": 3, "dir1": "X"}]
_doc, out = plate(*ROW)
check("a row that stays on the plate is not spoken of",
      OFF not in str(out.get("warnings")), out)
out = build(_doc, {"op": "edit", "feature": "Row", "set": {"spacing1": 9}})
check("moved off its edge it is", "Row: 2 of its 3" in str(
    out.get("warnings")), out)
out = build(_doc, {"op": "parameter", "name": "w", "value": 3})
check("said once, not with every later build",
      OFF not in str(out.get("warnings")), out)
_doc, out = plate(sketch("w", "XY", {"rect": {"center": [0, 0],
                                              "size": [30, 30]}}),
                  {"op": "extrude", "name": "Window", "sketch": "$w",
                   "distance": 20, "operation": "cut"},
                  sketch("p", "XY", {"point": [0, 0]}, {"point": [30, 0]}),
                  HOLE)
check("a hole inside a window is found as well",
      "Hole: 1 of its 2" in str(out.get("warnings")), out)

print("a part cut in two")
SLOT = [sketch("c", "XY", {"rect": {"center": [0, 0], "size": [4, 40]}}),
        dict(CUT, name="Slot", distance=20)]
_doc, out = plate(*SLOT)
check("a slot that leaves it whole is not spoken of",
      not out.get("warnings"), out)
tree = [f["name"] for f in call("model_tree", doc=_doc)["features"]]
out = build(_doc, {"op": "edit", "feature": tree[-2], "entities": [
    {"rect": {"center": [0, 0], "size": [4, 60]}}]})
check("one that cuts it through is", "came apart" in str(
    out.get("warnings")) and "came apart" in out["summary"], out)
_doc, out = plate({"op": "split", "plane": "YZ"})
check("a split into two solids is meant", out.get("ok") and "came apart"
      not in str(out.get("warnings")), out)

print("a mistyped parameter")
_doc = call("new_document", type="part")["doc"]
build(_doc, {"op": "parameter", "name": "Thickness", "value": 10},
      sketch("s", "XY", {"rect": {"center": [0, 0], "size": [80, 50]}}),
      {"op": "extrude", "name": "Plate", "sketch": "$s",
       "distance": "Thickness"})
out = call("properties", doc=_doc, parameters={"Thicknes": 6})
check("properties says it made a new one", "did you mean Thickness" in str(
    out.get("warnings")) and out["created_parameters"] == ["Thicknes"], out)
out = build(_doc, {"op": "parameter", "name": "thickness", "value": 6})
check("so does build", "did you mean Thickness" in str(out.get("warnings")),
      out)
out = call("properties", doc=_doc, parameters={"Holes": 4})
check("a new name of its own is not remarked on",
      not out.get("warnings") and out["created_parameters"] == ["Holes"], out)
out = call("properties", doc=_doc, parameters={"Thickness": 6})
check("the right one: the summary gives the new volume",
      "(-16 000)" in out.get("summary", ""), out)
out = call("properties", doc=_doc, parameters={"Thickness": 0})
check("a feature that fails now stands in the summary",
      "FAILED: Plate" in out.get("summary", ""), out)
out = call("properties", doc=_doc, parameters={"Thickness": {"valeu": 9}})
check("a wrong word inside is refused", refused(out, "valeu"), out)
out = call("properties", doc=_doc, remove=["Nothing"])
check("removing what is not there is said",
      "no parameter Nothing" in str(out.get("warnings")), out)
check("reading stays as it was", not {"summary", "warnings"} & set(
    call("properties", doc=_doc)), "")
_doc = call("new_document", type="assembly")["doc"]
call("properties", doc=_doc, parameters={"Distance": 5})
out = call("properties", doc=_doc, parameters={"Distence": 6})
check("in an assembly too", "did you mean Distance" in str(
    out.get("warnings")), out)

print("a section that does not cut")
_doc, _out = plate()
_file = os.path.join(WORK, "plate.icpart")
call("save_document", doc=_doc, path=_file)
_draw = call("drawing_create", source=_file)["doc"]
out = call("drawing_base_view", doc=_draw, source=_file, at=[100, 150],
           orientation="top")
_view = (out.get("view") or {}).get("name")
check("a view to cut", _view, out)
for _cut, _word in (({"direction": "vertical", "at": -200}, "beside"),
                    ({"direction": "horizontal", "at": 200}, "beside"),
                    ({"from": [60, 40], "to": [60, -40]}, "beside"),
                    ({"axis": "x", "offset": 5}, "axis, offset"),
                    ({"at": "middle"}, "middle")):
    out = call("drawing_section_view", doc=_draw, parent=_view, cut=_cut)
    check("refused: %s" % _cut, refused(out, _word), out)
for _cut in ({"direction": "vertical", "at": 39}, {"from": [-50, -30],
                                                   "to": [50, 30]}):
    out = call("drawing_section_view", doc=_draw, parent=_view, cut=_cut,
               dry_run=True)
    check("taken: %s" % _cut, not out.get("refused"), out)

print("a sketch on a face")
_doc, out = plate({"op": "sketch", "id": "u", "plane": "$Plate.start",
                   "entities": [circle(5, 5, 4)]})
_note = " ".join(out.get("notes") or [])
check("the note says which way y runs", "y along [" in _note, out)

print("a constraint driven")
_doc, _out = plate()
_file = os.path.join(WORK, "arm.icpart")
call("save_document", doc=_doc, path=_file)
_asm = call("new_document", type="assembly")["doc"]
call("save_document", doc=_asm, path=os.path.join(WORK, "two.icasm"))
out = call("assemble", doc=_asm, steps=[
    {"place_component": {"file": _file, "name": "A", "grounded": True}},
    {"place_component": {"file": _file, "name": "B", "grounded": True,
                         "transform": {"position": [0, 100, 0]}}},
    {"place_component": {"file": _file, "name": "C",
                         "transform": {"position": [0, 0, 10]}}},
    {"constrain": {"kind": "flush", "a": "A:1/origin.XY",
                   "b": "C:1/origin.XY", "offset": 5}},
    {"constrain": {"kind": "mate", "a": "A:1/origin.Z",
                   "b": "C:1/origin.Z"}},
    {"constrain": {"kind": "angle", "a": "A:1/origin.XZ",
                   "b": "C:1/origin.XZ", "offset": 0, "name": "Turn"}}])
check("an arm that turns", out.get("ok", True) and not out.get("refused"),
      out)
out = call("assembly_tool", doc=_asm, action="drive", constraint="Turn",
           start=0, end=40, steps=2)
_turned = [s["placements"]["C:1"].get("rotate", {}).get("angle", 0)
           for s in out.get("steps", [])]
check("each step says how far it turned", _turned == [0, 20, 40], out)
out = call("assembly_tool", doc=_asm, action="drive", constraint="Turn",
           start=0, end=40, steps=2, collisions=True)
check("stopped at a clash, it says so", len(out["steps"]) == 1 and
      "stopped there" in out.get("summary", ""), out)

print("a cutting sheet")
_doc, _out = plate()
_file = os.path.join(WORK, "blank.icpart")
call("save_document", doc=_doc, path=_file)
_cuts = os.path.join(WORK, "cuts.iccam")
out = call("cam_sheet", action="create", path=_cuts, args={
    "width": 500, "height": "2*200", "thickness": 10, "margin": 0})
check("sizes and a sum are taken", out.get("settings", {}).get(
    "height") == "2*200", out)
for _key, _value in (("width", -5), ("height", 0), ("width", "wide"),
                     ("thickness", "0"), ("margin", -1)):
    out = call("cam_sheet", action="settings", path=_cuts,
               args={_key: _value})
    check("%s %r is refused" % (_key, _value), refused(out, _key), out)
for _count in ("two", 2.5, 0, -1):
    out = call("cam_sheet", action="add_part", path=_cuts,
               args={"file": _file, "count": _count})
    check("count %r is refused" % (_count,), refused(out, "whole number"),
          out)
out = call("cam_sheet", action="add_part", path=_cuts,
           args={"file": _file, "count": 2})
check("two pieces are two", len(out.get("parts", [])) == 2, out)

print("a 3MF of which something stays behind")
import zipfile                                                  # noqa: E402
from inventcraft.core import meshimport                         # noqa: E402
_v = [(x, y, z) for z in (0, 30) for x, y in ((0, 0), (10, 0), (10, 20),
                                              (0, 20))]
_f = [(0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
      (1, 2, 6), (1, 6, 5), (2, 3, 7), (2, 7, 6), (3, 0, 4), (3, 4, 7)]
_file = os.path.join(WORK, "box.3mf")
with zipfile.ZipFile(_file, "w") as _z:
    _z.writestr("3D/3dmodel.model", (
        '<?xml version="1.0"?><model unit="millimeter" xmlns="http://schemas'
        '.microsoft.com/3dmanufacturing/core/2015/02"><resources><object '
        'id="1" type="model"><mesh><vertices>%s</vertices><triangles>%s'
        '</triangles></mesh></object></resources><build><item objectid="1"/>'
        '</build></model>') % (
            "".join('<vertex x="%d" y="%d" z="%d"/>' % p for p in _v),
            "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % t for t in _f)))
IMPORT = {"op": "import", "name": "Box", "path": _file, "operation": "new"}
_doc = call("new_document", type="part")["doc"]
out = build(_doc, IMPORT)
check("a file that comes in whole is not spoken of", out.get("ok")
      and not out.get("warnings"), out)
_read = meshimport.read


def _short_of(path):
    """The reader's count of what it left out, made up."""
    mesh = _read(path)
    mesh.left_out = 2
    return mesh


meshimport.read = _short_of
_doc = call("new_document", type="part")["doc"]
out = build(_doc, IMPORT)
meshimport.read = _read
check("what stays behind is said", "2 objects of box.3mf not imported" in
      str(out.get("warnings")) and "2 objects" in out["summary"], out)

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
