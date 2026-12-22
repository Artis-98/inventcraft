"""The agent design tasks score a right answer high and a wrong one low.

Answers are made with the same tools an agent has.
"""
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools", "agent_tasks"))
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_tasks_")

import score                                                     # noqa: E402
import tasks                                                     # noqa: E402
from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import kernel                              # noqa: E402

FAILS = []
OUT = tempfile.mkdtemp(prefix="ic_answers_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("the right answers are sound")
for t in tasks.TASKS:
    s = t.shape()
    ok = kernel.is_valid(s) and len(kernel.solids(s)) == 1
    if t.turn:
        after = t.shape(**{t.turn[0]: t.turn[1]})
        ok = ok and kernel.is_valid(after) \
            and score.likeness(after, s) < 0.99
        ok = ok and t.turn[0] in t.words
    check(t.id, ok)
check("a turned copy is the same", score.likeness(
    kernel.translate(score._turned(tasks.angle(), score._turns()[7]),
                     (5, -80, 3)), tasks.angle()) > 0.9985)


def answer(folder, name, ops, params=()):
    place = os.path.join(OUT, folder, name)
    os.makedirs(place)
    host = InProcessHost()
    doc = host.call("new_document", {})["doc"]
    first = [{"op": "parameter", "name": n, "value": v}
             for n, v in dict(params).items()]
    host.call("build", {"doc": doc, "ops": first + ops})
    host.call("save_document", {"doc": doc, "path": os.path.join(
        place, name + ".icpart")})
    return place


def plate(w, x2):
    return [{"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"corner": [0, 0], "size": [w, 50]}},
        *[{"circle": {"center": [x, y], "d": 6}}
          for x in (10, x2) for y in (10, 40)]]},
        {"op": "extrude", "sketch": "$s", "distance": 8}]


right = answer("a", "plate", plate("W", "W - 10"), {"W": 80})
got = score.score(tasks.BY_ID["plate"], right)
check("the right plate gets it all", got["score"] == 100, got)
stiff = answer("b", "plate", plate("W", 70), {"W": 80})
got = score.score(tasks.BY_ID["plate"], stiff)
check("holes that stay behind lose on the change only",
      got["checks"][-1]["points"] < 20 and got["checks"][1]["points"] == 50,
      got)
none = answer("c", "plate", plate(80, 70))
got = score.score(tasks.BY_ID["plate"], none)
check("no parameter: less again", 60 <= got["score"] <= 75, got)
wrong = answer("d", "plate", [{"op": "box", "size": [80, 50, 30]}])
got = score.score(tasks.BY_ID["plate"], wrong)
check("a block is not a plate", got["score"] < 30, got)
got = score.score(tasks.BY_ID["hub"], tempfile.mkdtemp())
check("nothing saved is nothing", got["score"] == 0, got)

print("an assembly, and a drawing")


def pinned(name, pin=20, height=10, held=True):
    place = os.path.join(OUT, name)
    os.makedirs(place)
    host = InProcessHost()

    def part(file, entities, high):
        doc = host.call("new_document", {})["doc"]
        host.call("build", {"doc": doc, "ops": [
            {"op": "sketch", "id": "s", "plane": "XY", "entities": entities},
            {"op": "extrude", "sketch": "$s", "distance": high}]})
        path = os.path.join(place, file + ".icpart")
        host.call("save_document", {"doc": doc, "path": path})
        return path
    hole = {"circle": {"center": [0, 0], "d": 10}}
    flat = part("plate", [{"rect": {"center": [0, 0], "size": [60, 60]}},
                          hole], 10)
    stick = part("pin", [hole], pin)
    asm = host.call("new_document", {"type": "assembly"})["doc"]
    for file, z in ((flat, 0), (flat, height), (stick, 0)):
        host.call("place_component", {
            "doc": asm, "file": file, "grounded": z == 0 and file == flat
            or held == "fixed", "transform": {"position": [0, 0, z]}})
    if held is True:
        for other, shift in (("plate:2", height), ("pin:1", 0)):
            for plane in ("XY", "XZ", "YZ"):
                host.call("constrain", {
                    "doc": asm, "kind": "flush", "a": "plate:1/origin." + plane,
                    "b": "%s/origin.%s" % (other, plane),
                    "offset": shift if plane == "XY" else 0})
    host.call("save_document", {"doc": asm, "path": os.path.join(
        place, "pinned.icasm")})
    return score.score(tasks.BY_ID["pinned"], place)


got = pinned("good")
check("the pinned plates get it all", got["score"] == 100, got)
got = pinned("sunk", height=8)
check("plates through each other lose", got["score"] <= 75, got)
for name, held in (("loose", False), ("fixed", "fixed")):
    got = pinned(name, held=held)
    check("%s parts are not held by constraints" % name,
          got["score"] == 80, got)

for name, sizes in (("bare", False), ("sized", True)):
    place = answer(name, "drawing", plate("W", "W - 10"), {"W": 80})
    host = InProcessHost()
    part = os.path.join(place, "drawing.icpart")
    doc = host.call("drawing_create", {"source": part, "size": "A4"})["doc"]
    for where, at in (("top", [90, 140]), ("front", [90, 70])):
        host.call("drawing_base_view", {
            "doc": doc, "source": part, "orientation": where, "at": at,
            "name": where, "scale": 1})
        if sizes:
            host.call("drawing_tool", {"doc": doc, "view": where,
                                       "action": "auto_dimension"})
    host.call("save_document", {"doc": doc, "path": os.path.join(
        place, "drawing.icdraw")})
    got = score.score(tasks.BY_ID["drawing"], place)
    check("a drawing %s sizes" % ("with" if sizes else "without"),
          got["score"] == 100 if sizes else got["score"] == 55, got)

print("from the command line")
tool = [sys.executable, os.path.join(ROOT, "tools", "agent_tasks.py")]


def cli(*args):
    p = subprocess.run(tool + list(args), capture_output=True, text=True,
                       encoding="utf-8")
    return p.returncode, p.stdout + p.stderr


copy = os.path.join(OUT, "copy.py")
with open(copy, "w") as f:
    f.write("import shutil, sys, os\nassert 'mounting plate' in sys.argv[2]"
            "\nshutil.copy(os.path.join(sys.argv[1], 'plate.icpart'), '.')\n")
code, text = cli("run", "--only", "plate", "--out", os.path.join(OUT, "run"),
                 "--agent", '"%s" "%s" "%s" "{prompt}"' % (
                     sys.executable, copy, right))
check("run starts the agent and scores it", code == 0 and "100.0" in text,
      text)
code, text = cli("run", "--only", "plate", "--out", os.path.join(OUT, "run"),
                 "--agent", "x")
check("an old answer is never scored as new", code != 0
      and "not empty" in text, text)
cli("score", os.path.join(OUT, "b"))
code, text = cli("compare", os.path.join(OUT, "b"), os.path.join(OUT, "run"))
check("compare says what changed", code == 0 and "+" in text, text)

print("every night")
nights = os.path.join(OUT, "nights")
code, text = cli("nightly", "--out", nights, "--checks", "", "--only",
                 "plate", "--agent", '"%s" "%s" "%s" "{prompt}"' % (
                     sys.executable, copy, right))
check("a good night", code == 0 and "nothing got worse" in text, text)
nothing = os.path.join(OUT, "nothing.py")
with open(nothing, "w") as f:
    f.write("pass\n")
time.sleep(1.1)
code, text = cli("nightly", "--out", nights, "--checks", "no_such_test",
                 "--only", "plate", "--agent", '"%s" "%s"' % (
                     sys.executable, nothing))
check("a worse one says so and ends with 1", code == 1
      and "plate scores 0" in text and "no_such_test fails now" in text,
      text)

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
