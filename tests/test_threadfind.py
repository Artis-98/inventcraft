"""Threads recognized in STEP files (idea 265): a modelled helix read back
as its size, hand and place, taken off, and made a Thread feature."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.errors import BridgeError                  # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402
from inventcraft.core import fileio, kernel, threadfind, threads   # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_threads_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def imported(steps, name):
    """A part built, written to STEP and brought back with no history."""
    ws = Workspace()
    ops.call(ws, "new_document", {})
    out = ops.call(ws, "build", {"ops": steps})
    assert out["ok"], out["summary"]
    path = os.path.join(WORK, name + ".step")
    ops.call(ws, "export", {"path": path})
    ws = Workspace()
    ops.call(ws, "new_document", {})
    out = ops.call(ws, "build", {"ops": [{"op": "import", "path": path}]})
    assert out["ok"], out["summary"]
    return ws


def thread(size, d, p, **more):
    return dict({"op": "thread", "refs": {"faces": {"kind": "cylinder"}},
                 "designation": size, "diameter": d, "pitch": p,
                 "modelled": True}, **more)


print("a bolt's shank")
ws = imported([
    {"op": "sketch", "id": "s", "entities": [
        {"circle": {"d": 10, "center": [0, 0]}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 25},
    {"op": "chamfer", "distance": 1, "edges": ["$e.end"]},
    thread("M10", 10, 1.5)], "bolt")
entry = ws.get("")
doc = entry.document
rev = entry.revision
got = ops.call(ws, "recognize_threads", {})
check("read as M10, right hand, outside", len(got["threads"]) == 1
      and got["threads"][0]["size"] == "M10"
      and not got["threads"][0]["internal"]
      and not got["threads"][0]["left_hand"]
      and abs(got["threads"][0]["length"] - 24) < 1e-3, got)
check("reading changes nothing", entry.revision == rev
      and len(doc.features) == 1)
got = ops.call(ws, "recognize_threads", {"apply": True})
plain = math.pi * 25 * 24 + math.pi / 3 * (25 + 20 + 16)
# a Mac leaves one more seam
check("the shaft is plain again, to the last tenth",
      abs(kernel.volume(doc.shape) - plain) < 0.1
      and got["faces"][1] in (4, 5), (kernel.volume(doc.shape), plain, got))
mark = doc.features[-1]
check("and carries the thread", mark.type_name == "thread"
      and mark.designation == "M10" and mark.pitch == 1.5
      and len(mark.marks) == 1 and not doc.last_report.errors,
      (got, doc.last_report.errors))
check("asked again, nothing is left to read",
      ops.call(ws, "recognize_threads", {})["threads"] == [])
doc.undo()
doc.rebuild()
check("one undo step", len(doc.features) == 1
      and kernel.volume(doc.shape) < plain - 100, len(doc.features))
doc.redo()
doc.rebuild()
path = os.path.join(WORK, "bolt.icpart")
ops.call(ws, "save_document", {"path": path})
back = ops.open_file(path)
back.rebuild()
check("kept in the file", not back.last_report.errors
      and abs(kernel.volume(back.shape) - plain) < 0.1,
      back.last_report.errors)

print("a tapped block, left hand, with a drilled hole beside it")
ws = imported([
    {"op": "sketch", "id": "s", "entities": [
        {"rect": {"size": [40, 20], "center": [10, 0]}},
        {"circle": {"d": 6.8, "center": [0, 0]}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 12},
    thread("M8", 8, 1.25, left_hand=True),
    {"op": "sketch", "id": "h", "plane": "$e.end", "entities": [
        {"circle": {"d": 4.2, "center": [22, 0]}}]},
    {"op": "extrude", "sketch": "$h", "distance": 12, "operation": "cut",
     "reversed": True}], "nut")
doc = ws.get("").document
got = ops.call(ws, "recognize_threads", {})
check("read as M8 left hand, inside", [
    (t["size"], t["internal"], t["left_hand"]) for t in got["threads"]]
    == [("M8", True, True)], got)
check("the drilled hole is only offered", [
    h["size"] for h in got["likely_tapped"]] == ["M5"], got)
got = ops.call(ws, "recognize_threads", {"apply": True, "holes": [1]})
names = sorted((f.designation, f.left_hand) for f in doc.features
               if f.type_name == "thread")
check("both are threads now", names == [("M5", False), ("M8", True)], names)
check("and the hole is a tap drill's hole", any(
    abs(m.radius - 3.4) < 1e-6 for m in threads.marks_of(doc)),
    threads.marks_of(doc))
try:
    ops.call(ws, "recognize_threads", {"apply": True})
    check("nothing left to turn is said", False)
except BridgeError as exc:
    check("nothing left to turn is said", exc.kind == "BAD_VALUE", exc)

print("other ways a thread is written")


def rod(d, length, p, run, axis=(0, 0, 1), origin=(0, 0, 0), bite=0.0):
    """A rod threaded by its groove; bite is a tip chamfer the thread runs
    through."""
    body = kernel.cylinder(d / 2, length, origin, axis)
    if bite:
        flat = min(kernel.explore(body, kernel.TopAbs_FACE),
                   key=lambda f: kernel.shape_centre(f)[2])
        body = kernel.chamfer(body, kernel.edges(flat), bite)
    full = kernel.volume(body)
    mark = threads.Mark(tuple(origin), tuple(axis), d / 2, run, p)
    for phase in (0.0, 30.0, 90.0, 180.0, 210.0, 120.0, 270.0, 330.0):
        tool = threads.cutter(mark, d, "iso", 0.0, phase)
        cut = kernel.boolean(body, tool, "cut")
        took = full - kernel.volume(cut)
        if 0 < took < 1.02 * kernel.volume(tool):
            return cut, full
    raise AssertionError("no clean rod")


def read(name, shape, full, size):
    found = threadfind.find(shape)
    check("%s is %s" % (name, size), [t.designation for t in found]
          == [size], [t.to_dict() for t in found])
    left = kernel.volume(threadfind.filled(shape, found))
    check("%s made plain" % name, abs(left - full) < 0.1, (left, full))


from OCP.BRepBuilderAPI import BRepBuilderAPI_NurbsConvert         # noqa: E402

k = math.sqrt(1 / 3)
read("a thread at an angle", *rod(6, 14, 1.0, 14, (k, k, k), (5, 6, 7)),
     "M6")
shape, full = rod(8, 30, 1.25, 16, bite=1.0)
read("a thread through a chamfer", shape, full, "M8")
read("every face a spline", BRepBuilderAPI_NurbsConvert(shape, True).Shape(),
     full, "M8")
hole = kernel.cylinder(1.2, 20, (-10, 0, 8), (1, 0, 0))
pinned = kernel.boolean(shape, hole, "cut")
found = threadfind.find(pinned)
check("a cross hole through a thread is seen", len(found) == 1
      and threadfind.crossed(pinned, found[0])
      and not threadfind.crossed(shape, threadfind.find(shape)[0]))
check("a plain rod has none", threadfind.find(
    kernel.cylinder(5, 20)) == [])

print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
