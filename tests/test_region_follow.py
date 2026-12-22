"""Picked regions found again after a size moves them (idea 237): by the
sketch's curves round them, not by where they were."""
import os
import sys
import tempfile

os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_regions_")
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops                               # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import kernel                              # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


O = ops.OPS


def part(entities, how, ih=20):
    ws = Workspace()
    h = O["new_document"](ws)["doc"]
    got = O["build"](ws, doc=h, ops=[
        {"op": "parameter", "name": "ih", "expression": str(ih)},
        {"op": "sketch", "id": "a", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": [80, 80]}}]},
        {"op": "extrude", "id": "e", "sketch": "$a", "distance": 10},
        {"op": "sketch", "id": "s", "plane": "XY", "entities": entities},
        {"op": "extrude", "id": "c", "sketch": "$s", "distance": 10,
         "operation": "cut", "profiles": how}])
    if got.get("ok") is False:
        raise RuntimeError(got)
    return ws, h, ws.get(h).document


def cut(d):
    return round(64000 - kernel.volume(d.shape), 1)


def errors(d):
    return [f.error for f in d.features if getattr(f, "error", "")]


TWO = [{"rect": {"center": [0, "ih/2+5"], "size": [10, 6]}},
       {"rect": {"center": [0, "-ih/2-5"], "size": [14, 6]}}]
print("two rectangles that move")
for how, want in (("all", 1440), ("outer", 1440), ([0], 840), ([1], 600)):
    ws, h, d = part(TWO, how)
    seen = [cut(d)]
    for v in (30, 50, 12, 20):
        O["build"](ws, doc=h, ops=[
        {"op": "parameter", "name": "ih", "expression": str(v)}])
        seen.append(cut(d))
    check("%s: kept wherever they go" % (how,), seen == [want] * 5
          and not errors(d), (seen, errors(d)))

print("one moved to where the other was")
SWAP = [{"rect": {"center": ["ih", 0], "size": [10, 6]}},
        {"rect": {"center": ["20-ih", 0], "size": [14, 6]}}]
ws, h, d = part(SWAP, [1])
O["build"](ws, doc=h, ops=[
        {"op": "parameter", "name": "ih", "expression": str(0)}])
check("the picked one is followed, not the place", cut(d) == 600, cut(d))

print("regions of crossing curves")
RINGS = [{"circle": {"center": [0, 0], "d": 30}},
         {"circle": {"center": ["ih/2", 0], "d": 10}}]
ws, h, d = part(RINGS, [0], ih=10)
was = cut(d)
O["build"](ws, doc=h, ops=[
        {"op": "parameter", "name": "ih", "expression": str(16)}])
check("the ring round a hole that moves", abs(cut(d) - was) < 0.2,
      (was, cut(d)))

print("saved and opened")
ws, h, d = part(TWO, "all")
f = next(f for f in d.features if f.type_name == "extrude"
         and len(f.profiles) == 2)
saved = f.profiles.to_list()
check("what bounds each is in the file", all(len(e) == 4 and len(e[3]) == 4
                                             for e in saved), saved)
back = type(f.profiles).from_list(saved)
check("and read back", back.bounds == f.profiles.bounds)
old = type(f.profiles).from_list([e[:3] for e in saved])
check("an older file has none, and still reads", len(old) == 2
      and not old.bounds)
f.profiles = old
d.rebuild()
O["build"](ws, doc=h, ops=[
        {"op": "parameter", "name": "ih", "expression": str(44)}])
check("and learns them the first time it is built", cut(d) == 1440
      and not errors(d), (cut(d), errors(d)))

print("a file from before, opened off the disk")
import json                                                      # noqa: E402

from inventcraft.core import document as documents               # noqa: E402

documents.DISK_AFTER = 0.0
ws, h, d = part(TWO, "all")
text = json.loads(json.dumps(d.to_dict()))
for f in text["features"]:
    if f.get("profiles"):
        f["profiles"] = [e[:3] for e in f["profiles"]]


def opened():
    again = documents.Document()
    again.load_dict(json.loads(json.dumps(text)))
    again._built = {}
    again.rebuild()
    return again


opened()
second = opened()
check("the second time nothing is built", not second._built_now,
      second._built_now)
second.params["ih"].expression = "44"
second.rebuild()
check("and a size changed still finds them", cut(second) == 1440
      and not errors(second), (cut(second), errors(second)))

print()
print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
