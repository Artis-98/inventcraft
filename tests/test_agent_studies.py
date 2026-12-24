"""Every kind of study asked for by an agent: the answers against what a
hand works out, and what cannot be said in words."""
import base64
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

harness.needs_mesher()

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_astud_")
SHOTS = os.environ.get("IC_SHOT")
O = ops.OPS
ws = Workspace()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)[:1200]), flush=True)
    if not cond:
        FAILS.append(name)


# a borrowed computer with no graphics card, four tests at once, is slower
# than anybody's own
if os.environ.get("CI"):
    from inventcraft.bridge import simulation_ops
    simulation_ops.LONGEST = 1200.0


def run(doc, **args):
    got = O["simulate"](ws, doc=doc, **args)
    if "png_base64" in got:
        data = base64.b64decode(got.pop("png_base64"))
        if SHOTS:
            with open(os.path.join(SHOTS, "ag_%s.png" % got["kind"]),
                      "wb") as fh:
                fh.write(data)
        got["seen"] = len(data)
    return got


def refused(doc, **args):
    try:
        run(doc, **args)
    except BridgeError as exc:
        return "%s: %s %s" % (exc.kind, exc, getattr(exc, "hints", ""))
    return ""


def part(name, rows, material="Steel, Mild"):
    h = O["new_document"](ws, type="part")["doc"]
    made = O["build"](ws, doc=h, ops=rows)
    assert ws.get(h).document.shape is not None, made
    ws.get(h).document.material = material
    path = os.path.join(WORK, name + ".icpart")
    O["save_document"](ws, doc=h, path=path)
    return h, path


def block(x, y, z):
    return [{"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [x / 2, y / 2], "size": [x, y]}}]},
        {"op": "extrude", "id": "e", "sketch": "$s", "distance": z}]


def face(doc, *normal):
    return O["find_geometry"](ws, doc=doc, what="face", where={
        "normal": list(normal)})["items"][0]["ref"]


beam, _p = part("Beam", block(100, 10, 10))
wall = [{"kind": "fixed", "refs": [face(beam, -1, 0, 0)]}]
tip = face(beam, 1, 0, 0)
E, RHO = 210000.0, 7.85e-9
inertia = 10 ** 4 / 12.0

print("a beam, every way")
got = run(beam, kind="vibration", supports=wall, settings={"modes": 3},
          study="Rings")
hz = 1.8751 ** 2 / (2 * math.pi * 100 ** 2) * math.sqrt(
    E * inertia / (RHO * 100))
check("rings as by hand", abs(got["result"]["frequencies_hz"][0] / hz - 1)
      < 0.04 and got["seen"], (got, hz))
got = run(beam, kind="buckling", study="Gives", supports=wall, loads=[
    {"kind": "force", "refs": [tip], "value": 1000, "direction": "-X"}])
euler = math.pi ** 2 * E * inertia / (4 * 100 ** 2) / 1000
check("buckles as Euler has it", abs(
    got["result"]["buckles_at_times_the_load"][0] / euler - 1) < 0.04,
    (got, euler))
got = run(beam, kind="heat", study="Warm", settings={"still": 0}, loads=[
    {"kind": "temperature", "refs": [face(beam, -1, 0, 0)], "value": 20},
    {"kind": "heat", "refs": [tip], "value": 5}])
r = got["result"]
check("heat goes through it", r["coolest_c"] == 20 and 20 < r["hottest_c"]
      < 150 and r["watts"] == 5, r)
got = run(beam, kind="fatigue", study="Wears", supports=wall, loads=[
    {"kind": "force", "refs": [tip], "value": 300, "direction": "-Z"}],
    settings={"cycle": "back", "times": 1e5, "finish": "rolled"})
few = got["result"]["lasts_times"]
got = run(beam, study="Wears", settings={"finish": "ground"},
          picture_too=False)
check("a better skin lasts longer, the rest kept",
      got["result"]["lasts_times"] > few and got["kind"] == "fatigue",
      (few, got))
got = run(beam, kind="permanent", study="Bends", supports=wall, loads=[
    {"kind": "force", "refs": [tip], "value": 200, "direction": "-Z"}])
check("a small load leaves nothing bent", "springs back"
      in got["result"]["says"][0], got["result"])
got = run(beam, kind="drop", study="Falls", settings={"height": 500},
          supports=[{"kind": "lands", "refs": [tip]}])
check("a drop", got["result"]["highest_stress_mpa"] > 1 and any(
    "hits the floor at 3.1" in s for s in got["result"]["says"]),
    got["result"])
got = run(beam, kind="shape", study="Less", supports=wall, loads=[
    {"kind": "force", "refs": [tip], "value": 300, "direction": "-Z"}],
    settings={"keep": 50}, fineness=0.15)
check("a lighter shape", 40 < got["result"]["left_percent"] < 60
      and got["seen"], got["result"])
kinds = {s["study"]: s["kind"] for s in O["simulate"](
    ws, action="list", doc=beam)["studies"]}
check("all of them kept", kinds == {
    "Rings": "vibration", "Gives": "buckling", "Warm": "heat",
    "Wears": "fatigue", "Bends": "permanent", "Falls": "drop",
    "Less": "shape"}, kinds)

print("wind and water")
got = run(beam, study="Windy", supports=wall, loads=[
    {"kind": "wind", "value": 30, "direction": "+Y", "factor": 1.8}])
q = 0.5 * 1.25 * 30 ** 2 * 1e-6 * 1.8 * 100 * 10
check("the wind pushes as by hand", abs(
    got["result"]["reactions_n"][0]["force"][1] + q) < 0.02 * q, (got, q))

print("contact")
foot, foot_path = part("Foot", block(40, 40, 10))
top, top_path = part("Top", block(40, 40, 10))
asm = O["new_document"](ws, type="assembly")["doc"]
O["place_component"](ws, doc=asm, file=foot_path, name="Foot", grounded=True)
O["place_component"](ws, doc=asm, file=top_path, name="Top", transform={
    "position": [0, 0, 10]})
low, high = [o.name for o in ws.get(asm).document.occurrences]
got = run(asm, kind="contact", settings={"friction": 0.3}, supports=[
    {"kind": "fixed", "refs": ["%s/%s" % (low, face(foot, 0, 0, -1))]}],
    loads=[{"kind": "force", "refs": ["%s/%s" % (high, face(top, 0, 0, 1))],
            "value": 1000}])
check("pressed together, by what pushes", abs(
    got["result"]["joints"][0]["force"] - 1000) < 20, got["result"])

print("air")
box, _p = part("Box", block(104, 64, 44) + [
    {"op": "sketch", "id": "i", "plane": {"origin": [0, 0, 2], "normal": [0, 0, 1]},
     "entities": [{"rect": {"center": [52, 32], "size": [100, 60]}}]},
    {"op": "extrude", "id": "h", "sketch": "$i", "distance": 40,
     "operation": "cut"},
    {"op": "sketch", "id": "o", "plane": {"origin": [0, 0, 42], "normal": [0, 0, 1]},
     "entities": [{"circle": {"center": [20, 32], "d": 20}},
                  {"circle": {"center": [84, 32], "d": 20}}]},
    {"op": "extrude", "id": "c", "sketch": "$o", "distance": 2,
     "operation": "cut"}])


def rim(x):
    return O["find_geometry"](ws, doc=box, what="edge", where={
        "radius": 10, "near": [x, 32, 44], "count": 1})["items"][0]["ref"]


said = refused(box, kind="airflow", loads=[{"kind": "vent", "refs": [
    rim(84)]}])
check("no fan is said, and the study kept", "add a fan" in said
      and "kept" in said, said)
got = run(box, study="Airflow 1", loads=[
    {"kind": "fan", "refs": [rim(20)], "value": 3.6, "unit": "m3/h"},
    {"kind": "vent", "refs": [rim(84)]}], fineness=0.1, show="speed",
    view="front")
r = got["result"]
check("a litre a second through a quarter of one", abs(r["flow"] - 1) < 0.05
      and abs(r["volume"] - 0.24) < 0.01 and got["seen"], got)
got = run(box, study="Airflow 1", show="paths")
check("again without a word, as paths", got["showing"] == "paths"
      and got["seen"] > 3000, got)
check("one kind does not become the other", "give another name" in refused(
    box, study="Airflow 1", kind="stress"))
check("a cut in degrees needs heat", "heat" in refused(
    box, study="Airflow 1", show="heat"))

print("motion")
stand, stand_path = part("Stand", block(60, 60, 10) + [
    {"op": "sketch", "id": "p", "plane": {"origin": [0, 0, 10], "normal": [0, 0, 1]},
     "entities": [{"circle": {"center": [30, 30], "d": 10}}]},
    {"op": "extrude", "id": "pin", "sketch": "$p", "distance": 30}])
rod, rod_path = part("Rod", [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, -100], "size": [20, 220]}},
        {"circle": {"center": [0, 0], "d": 10}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 8}])
asm = O["new_document"](ws, type="assembly")["doc"]
O["place_component"](ws, doc=asm, file=stand_path, name="Stand",
                     grounded=True)
O["place_component"](ws, doc=asm, file=rod_path, name="Rod", transform={
    "position": [30, 30, 12], "euler": [0, 0, 5]})
low, high = [o.name for o in ws.get(asm).document.occurrences]


def round_face(doc, x, y):
    return O["find_geometry"](ws, doc=doc, what="face", where={
        "radius": 5, "near": [x, y, 20], "count": 1})["items"][0]["ref"]


O["constrain"](ws, doc=asm, kind="hinge",
               a="%s/%s" % (low, round_face(stand, 30, 30)),
               b="%s/%s" % (high, round_face(rod, 0, 0)))
got = run(asm, kind="motion", gravity="-Y", settings={"length": 3})
r = got["result"]
print("   ", *r["says"], sep="\n    ")
# a slab hung by a hole: its own turning, and its weight away from the hole
area, hole = 20 * 220.0, math.pi * 25
far = area * 100 / (area - hole)
about = (area * ((20 ** 2 + 220 ** 2) / 12 + 100 ** 2)
         - hole * 25 / 2) / (area - hole)
want = 2 * math.pi * math.sqrt(about / (9810 * far))
each = [float(s.split("every ")[1].split(" ")[0]) for s in r["says"]
        if "every " in s]
check("a pendulum swings as by hand", each and abs(each[0] / want - 1)
      < 0.01, (r["says"], want))
check("where it is, moment by moment", len(r["track"]) == 1
      and r["track"][0]["part"].startswith("Rod")
      and len(r["track"][0]["middle"]) == 11, r["track"])
got = run(asm, gravity=False, settings={"length": 1}, loads=[{
    "kind": "motor", "refs": ["%s/%s" % (high, round_face(rod, 0, 0))],
    "value": 30}])
check("a motor turns it", abs(got["result"]["track"][0]["turning_rpm"][-1]
                              - 30) < 0.5, got["result"])

print("refused, in words")
for words, args in (
        ("floor", {"settings": {"height": 3}}),
        ("grippy", {"settings": {"surface": "wet"}}),
        ("two ends", {"loads": [{"kind": "spring", "value": 1, "refs": [
            "%s/%s" % (high, round_face(rod, 0, 0))]}]}),
        ("no mesh", {"fineness": 2}), ("numbers", {"show": "mises"})):
    said = refused(asm, **args)
    check(words, words in said, said)
check("motion of a part", "assembly" in refused(beam, kind="motion"))
check("a kind there is not", "vibration" in refused(beam, kind="noise"))
check("heat takes no force", "temperature" in refused(
    beam, study="Warm", loads=[{"kind": "force", "refs": [tip],
                                "value": 1}]))
check("a wind that blows no way", "which way" in refused(
    beam, study="Windy", loads=[{"kind": "wind", "value": 3}]))

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
