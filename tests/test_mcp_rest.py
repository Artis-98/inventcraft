"""The rest of the window's commands, driven the way an agent drives
them: model annotations, sketch pictures, the remaining drawing tools,
the frame and sheet metal tools, a plasma sheet from scratch and icLogic
rules (no window)."""
import os
import struct
import sys
import tempfile
import zlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_mcprest_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
os.environ["INVENTCRAFT_PROFILE_LIBRARY"] = os.path.join(WORK, "profiles")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


h = InProcessHost()


def call(name, args):
    try:
        return h.call(name, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def png(path, w=4, h_=2):
    """A tiny red picture."""
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h_))

    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff))
    with open(path, "wb") as fh:
        fh.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(
            ">IIBBBBB", w, h_, 8, 2, 0, 0, 0)) + chunk(
            b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    return path


# ==========================================================================
print("a plate with a hole: model annotations, a picture on a sketch")
d = h.call("new_document", {})["doc"]
r = call("build", {"doc": d, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [80, 50]}},
        {"circle": {"center": [0, 0], "d": 10}}],
     "images": [{"file": png(os.path.join(WORK, "red.png")),
                 "at": [0, 0], "width": 60}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 6}]})
check("a sketch with a picture to trace over", "error" not in r, r)
tree = h.call("read_ir", {"doc": d})
check("and the picture is kept in the part",
      bool(h.workspace.get(d).document.images))
got = call("model_annotation", {"doc": d, "action": "add",
                                "refs": ["Extrude.end",
                                         "Extrude.start"]})
check("a dimension between two faces on the model", "error" not in got
      and got["annotations"] and abs(got["annotations"][0]["value"] - 6)
      < 1e-6, got)
bores = h.call("find_geometry", {"doc": d, "what": "face",
                                 "where": {"hole": True}})
bore = bores["items"][0]["ref"]
got = call("model_annotation", {"doc": d, "action": "add", "refs": [bore],
                                "hole_note": True})
check("a hole note on the bore", "error" not in got
      and any(a["kind"] == "hole" for a in got.get("annotations", [])),
      got)
first = got["annotations"][0]["id"] if "annotations" in got else 0
got = call("model_annotation", {"doc": d, "action": "edit",
                                "annotation": str(first),
                                "tolerance": "±0.1"})
check("edited: a tolerance", "error" not in got
      and "0.1" in got["annotations"][0]["text"], got)
got = call("model_annotation", {"doc": d, "action": "hide"})
check("hidden, all of them", got.get("visible") is False, got)
call("model_annotation", {"doc": d, "action": "show"})
plate = os.path.join(WORK, "plate.icpart")
h.call("save_document", {"doc": d, "path": plate})

# ==========================================================================
print("the rest of the drawing tools")
dr = h.call("drawing_create", {"source": plate, "size": "A3"})["doc"]
v = h.call("drawing_base_view", {"doc": dr, "orientation": "top"})["view"]
name = v["name"]
for action, args in (
        ("retrieve", {}),
        ("auxiliary", {"angle": 0}),
        ("dimension_set", {"kind": "baseline", "points": [
            [-40, -25], [-5, -25], [40, -25]], "place": [0, -45]}),
        ("dimension_set", {"kind": "ordinate", "points": [
            [-40, -25], [-5, -25], [40, -25]], "place": [0, -45]}),
        ("bisector", {"line_a": [[-40, -25], [40, -25]],
                      "line_b": [[-40, 25], [40, 25]]}),
        ("break_out", {"outline": [[-10, -10], [10, -10], [10, 10],
                                   [-10, 10]], "depth": 3}),
        ("remove_breaks", {}),
        ("sketch", {"entities": [{"line": [[0, 0], [30, 0]]}]}),
        ("sheet", {"do": "setup", "size": "A2"})):
    got = call("drawing_tool", {"doc": dr, "action": action, "view": name,
                                "args": args})
    check("drawing_tool %s" % action, "error" not in got, got)
got = call("drawing_tool", {"doc": dr, "action": "arrange_balloons",
                            "view": name})
check("arrange_balloons says when there are none",
      "balloons" in got.get("error", ""), got)
got = call("drawing_tool", {"doc": dr, "action": "sketch",
                            "args": {"entities": [{"circle": {
                                "center": [20, 20], "d": 10}}]}})
check("a sketch on the sheet itself", "error" not in got, got)

# ==========================================================================
print("sheet metal")
sm = h.call("new_document", {})["doc"]
call("build", {"doc": sm, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [100, 60]}}]},
    {"op": "sheet_face", "sketch": "$s"}]})
call("sheet_rules", {"doc": sm, "thickness": 2})
got = call("sheet_tool", {"doc": sm, "action": "perforation",
                          "args": {"style": "zigzag"}})
check("a bend perforation on the flat", "error" not in got
      and got.get("perforations"), got)
got = call("sheet_tool", {"doc": sm, "action": "shop",
                          "args": {"brake_length": 1250}})
check("the shop's press brake set", got.get("shop", {}).get(
    "brake_length") == 1250.0, got)
got = call("sheet_tool", {"doc": sm, "action": "convert_to_standard"})
check("converted back to a standard part", "error" not in got, got)
got = call("sheet_tool", {"doc": sm, "action": "perforations"})
check("and it is no longer sheet metal", "not sheet metal" in
      got.get("error", ""), got)

# ==========================================================================
print("a plasma sheet from scratch")
sheet = os.path.join(WORK, "cut.iccam")
got = call("cam_sheet", {"action": "create", "path": sheet,
                         "args": {"width": 1000, "height": 2000,
                                  "thickness": 6}})
check("a sheet made", os.path.exists(sheet), got)
got = call("cam_sheet", {"action": "add_part", "path": sheet,
                         "args": {"file": plate, "count": 3}})
check("three plates on it", len(got.get("parts", [])) == 3, got)
got = call("cam_sheet", {"action": "move", "path": sheet, "args": {
    "part": got["parts"][0]["name"], "position": [500, 1500],
    "rotation": 90}})
check("one moved by hand", got.get("parts", [{}])[0].get("rotation")
      == 90.0, got)
got = call("cam_sheet", {"action": "arrange", "path": sheet})
check("laid out again", "error" not in got, got)
out = os.path.join(WORK, "cut.dxf")
got = call("cam_sheet", {"action": "dxf", "path": sheet,
                         "args": {"out": out}})
check("its DXF written", os.path.exists(out), got)

# ==========================================================================
print("frames")
fam = {"id": "my-flat-bar", "name": "Flat bar (mine)", "kind": "flat",
       "columns": ["b", "t"], "rows": [["40 x 5", 40, 5]]}
got = call("frame_tool", {"action": "profile_add", "args": {"family": fam}})
check("a profile family of your own", os.path.exists(got.get("saved", ""))
      and got.get("sizes") == ["40 x 5"], got)
SK = os.path.join(WORK, "Skel.icpart")
s = h.call("new_document", {})["doc"]
call("build", {"doc": s, "ops": [
    {"op": "sketch", "name": "Rail", "plane": "XY", "entities": [
        {"rect": {"corner": [0, 0], "size": [600, 400]}}]}]})
h.call("save_document", {"doc": s, "path": SK})
asm = h.call("new_document", {"type": "assembly"})["doc"]
h.call("save_document", {"doc": asm, "path": os.path.join(WORK,
                                                          "frame.icasm")})
h.call("place_component", {"doc": asm, "file": SK})
got = call("frame_insert", {"doc": asm, "skeleton": "Skel",
                            "sketch": "Rail",
                            "profile": "din-en-10219-2-square",
                            "size": "30 x 30 x 2"})
members = [m["id"] for m in got.get("members", [])]
check("a frame to work on", len(members) == 4, got)
got = call("frame_tool", {"doc": asm, "action": "change", "args": {
    "members": members[:1], "size": "40 x 40 x 3"}})
check("Change Frame: one member bigger", "error" not in got, got)
got = call("frame_tool", {"doc": asm, "action": "line_number", "args": {
    "members": members[:2], "number": "L-101"}})
check("a line number on two members", "error" not in got, got)
got = call("frame_tool", {"doc": asm, "action": "pipe_corners"})
check("pipe corners listed (none in a square tube frame)",
      got.get("corners") == [], got)

# ==========================================================================
print("icLogic rules")
call("properties", {"doc": d, "parameters": {"w": 80}})
got = call("rules", {"doc": d, "action": "add", "name": "Wide",
                     "source": "params.w = params.w + 20",
                     "on_rebuild": False})
check("a rule added", "error" not in got and got.get("rule", {}).get(
    "name") == "Wide", got)
got = call("rules", {"doc": d, "action": "list"})
check("and listed, saying whether its code is allowed",
      got.get("rules") and "trusted" in got["rules"][0], got)
got = call("rules", {"doc": d, "action": "run", "rule": "Wide"})
check("run, or said to wait for the user", "ran" in got, got)
if not got.get("ran"):
    # the user allows it, as the app's prompt does
    from inventcraft.core import rules as core_rules
    core_rules.trust_code("params.w = params.w + 20")
    got = call("rules", {"doc": d, "action": "run", "rule": "Wide"})
    check("allowed, it runs", got.get("ran") is True, got)
if got.get("ran"):
    w = next(p for p in h.call("properties", {"doc": d})["parameters"]
             if p["name"] == "w")
    check("and it did what it says: w is 100", abs(float(w["value"]) - 100)
          < 1e-6, w)
got = call("rules", {"doc": d, "action": "remove", "rule": "Wide"})
check("removed", got.get("removed") == "Wide", got)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
