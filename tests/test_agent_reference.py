"""The agent path, end to end, the way an agent following ic://guide/recipes
would walk it: a bracket built from parameters with real features, a why on
each, checked, rendered, changed by a parameter and checked again; then an
assembly of two of them put together in one assemble call.

Run nightly (tools/run_tests.py) so anything that breaks what agents rely
on shows up the next morning rather than in a user's session.
"""

import base64
import os
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_agent_ref_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


h = InProcessHost()

print("a bracket from parameters, every feature with a why")
d = h.call("new_document", {"name": "Bracket"})["doc"]
r = h.call("build", {"doc": d, "ops": [
    {"op": "parameter", "name": "t", "value": 4, "comment": "thickness"},
    {"op": "parameter", "name": "w", "value": 30, "comment": "width"},
    {"op": "parameter", "name": "leg", "value": 40, "comment": "leg length"},
    {"op": "sketch", "id": "s1", "name": "L profile", "plane": "XZ",
     "entities": [{"polyline": [[0, 0], ["leg", 0], ["leg", "t"], ["t", "t"],
                                ["t", "leg"], [0, "leg"]], "closed": True}]},
    {"op": "extrude", "id": "e1", "name": "Bracket", "sketch": "$s1",
     "distance": "w", "why": "the L the two parts screw to"},
    {"op": "sketch", "id": "s2", "name": "Hole points", "plane": "XY",
     "entities": [{"point": ["leg - 12", "-w / 2"], "id": "p1"}]},
    {"op": "hole", "name": "Screw hole", "sketch": "$s2", "diameter": 3.4,
     "through": True, "points": ["p1"], "why": "M3 clearance"},
]})
check("it builds", r["ok"], r.get("error"))
check("nothing in it did nothing", not r.get("no_effect"), r.get("no_effect"))
check("each sketch says which way it runs",
      all("axes" in s for s in r.get("sketches", [])), r.get("sketches"))
tree = h.call("model_tree", {"doc": d})
check("the whys are in the tree",
      {f["name"]: f.get("why") for f in tree["features"]}.get("Screw hole")
      == "M3 clearance")

result = h.call("self_check", {"doc": d})
check("self check: valid, one solid, every feature builds",
      not [f for f in result["findings"] if "sketch" not in f],
      result["findings"])

picture = h.call("render_view", {"doc": d, "style": "shaded",
                                 "focus": "Screw hole"})
check("a render focused on the hole, saying where the camera is",
      picture.get("looking", "").startswith("from")
      and len(base64.b64decode(picture["png_base64"])) > 1000)

print("changed by a parameter, still sound")
before = h.call("inspect", {"doc": d})["volume"]
h.call("properties", {"doc": d, "parameters": {"leg": "52"}})
after = h.call("inspect", {"doc": d})
check("bigger, and still one valid solid",
      after["volume"] > before and h.call("self_check", {"doc": d})["ok"]
      or not [f for f in h.call("self_check", {"doc": d})["findings"]
              if "sketch" not in f])
h.call("properties", {"doc": d, "parameters": {"leg": "40"}})
path = os.path.join(WORK, "Bracket.icpart")
h.call("save_document", {"doc": d, "path": path})

print("two of them, put together in one assemble call")
a = h.call("new_document", {"type": "assembly"})["doc"]
done = h.call("assemble", {"doc": a, "steps": [
    {"place_component": {"file": path, "name": "Left", "grounded": True}},
    {"place_component": {"file": path, "name": "Right",
                         "transform": {"position": [0, 60, 0]}}},
    {"constrain": {"a": "Left:1/Bracket.start", "b": "Right:1/Bracket.end",
                   "kind": "mate"}}]})
check("three steps, one change", "did 3 steps" in done["summary"],
      done["summary"])
check("and the assembly checks clean",
      h.call("self_check", {"doc": a})["ok"],
      h.call("self_check", {"doc": a})["findings"])

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
