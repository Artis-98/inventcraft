"""Constraints brought in with an assembly: found by where they lie, held
as the parts stand, left out when they do not hold."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_carried_")
os.environ.setdefault("INVENTCRAFT_CONFIG_DIR", os.path.join(WORK, "cfg"))

from inventcraft.core import plugins                          # noqa: E402
from inventcraft.core.assembly import AssemblyDocument        # noqa: E402
from inventcraft.bridge.workspace import Workspace            # noqa: E402

runner = plugins.ImportRunner(None, os.path.join(WORK, "out"))
runner.ws = Workspace()
# 40 x 20 x 10 with a 6 mm hole through it at (10, 10)
block = runner.part("Block", [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"rect": {"corner": [0, 0], "size": [40, 20]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 10, "operation": "new"},
    {"op": "sketch", "id": "h", "plane": "XY",
     "entities": [{"circle": {"center": [10, 10], "d": 6}}]},
    {"op": "extrude", "sketch": "$h", "distance": 10, "operation": "cut"},
], "", {}, "")


def plane(component, origin, normal):
    return {"component": component,
            "plane": {"origin": origin, "normal": normal}}


def axis(component, origin, direction):
    return {"component": component,
            "line": {"origin": origin, "direction": direction}}


UP = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
OVER = [[1, 0, 0], [0, -1, 0], [0, 0, -1]]      # half a turn about X
parts = [
    {"file": block, "name": "Base", "position": [0, 0, 0]},
    # on top of it, holes in line
    {"file": block, "name": "Top", "position": [0, 0, 10],
     "rotation": UP, "grounded": False},
    # upside down, 5 above that one, holes in line
    {"file": block, "name": "Over", "position": [0, 20, 35],
     "rotation": OVER, "grounded": False},
    {"file": block, "name": "Aside", "position": [100, 0, 0],
     "rotation": UP, "grounded": False},
]
wanted = [
    {"kind": "mate", "name": "Faces", "value": 0.0,
     "a": plane(0, [0, 0, 10], [0, 0, 1]),
     "b": plane(1, [0, 0, 0], [0, 0, -1])},
    {"kind": "mate", "name": "Bores", "value": 0.0,
     "a": axis(0, [10, 10, 0], [0, 0, 1]),
     "b": axis(1, [10, 10, 3], [0, 0, -1])},
    {"kind": "flush", "name": "Sides", "value": 0.0,
     "a": plane(0, [0, 0, 0], [-1, 0, 0]),
     "b": plane(1, [0, 5, 0], [-1, 0, 0])},
    # the other program's sign is not this one's
    {"kind": "mate", "name": "Gap", "value": -5.0,
     "a": plane(1, [0, 0, 10], [0, 0, 1]),
     "b": plane(2, [0, 0, 10], [0, 0, 1])},
    {"kind": "insert", "name": "Pin", "value": 5.0,
     "a": {"component": 1, "circle": {"centre": [10, 10, 10],
                                      "normal": [0, 0, 1], "radius": 3}},
     "b": {"component": 2, "circle": {"centre": [10, 10, 10],
                                      "normal": [0, 0, 1], "radius": 3}}},
    {"kind": "angle", "name": "Turned", "value": 180.0,
     "a": {"component": 1, "direction": [0, 0, 1]},
     "b": {"component": 2, "direction": [0, 0, 1]}},
    {"kind": "flush", "name": "Floor", "value": 0.0,
     "a": {"component": -1, "plane": {"origin": [0, 0, 0],
                                      "normal": [0, 0, 1]}},
     "b": plane(3, [0, 0, 0], [0, 0, 1])},
    # 100 apart and not 90, no such face, no such kind
    {"kind": "flush", "name": "Wrong", "value": 90.0,
     "a": plane(0, [0, 0, 0], [-1, 0, 0]),
     "b": plane(3, [0, 0, 0], [-1, 0, 0])},
    {"kind": "mate", "name": "Nowhere", "value": 0.0,
     "a": plane(0, [0, 0, 7], [0, 0, 1]),
     "b": plane(1, [0, 0, 0], [0, 0, -1])},
    {"kind": "symmetry", "name": "Mirror", "value": 0.0,
     "a": plane(0, [0, 0, 0], [-1, 0, 0]),
     "b": plane(1, [0, 0, 0], [-1, 0, 0])},
]
path = runner.assembly("Stack", parts, {}, "", wanted)
doc = AssemblyDocument.load(path)
report = doc.rebuild()
names = [c.name for c in doc.constraints]
assert names == ["Faces", "Bores", "Sides", "Gap", "Pin", "Turned",
                 "Floor"], names
assert report.ok and not [c.error for c in doc.constraints if c.error], \
    (report, [c.error for c in doc.constraints])
at = {o.name.split(":")[0]: o for o in doc.occurrences}
for name, want in (("Base", [0, 0, 0]), ("Top", [0, 0, 10]),
                   ("Over", [0, 20, 35]), ("Aside", [100, 0, 0])):
    got = at[name].placement.position
    assert max(abs(a - b) for a, b in zip(got, want)) < 1e-3, (name, got)
# let go where the constraints hold it; one that lost a constraint is not
assert not at["Over"].grounded and at["Base"].grounded, at["Over"].grounded
assert at["Top"].grounded and at["Aside"].grounded
said = "\n".join(runner.notes)
assert "7 constraint(s) carried over" in said and "Wrong" in said \
    and "Nowhere" in said and "Mirror" in said, said

# and they are real ones: the base pulled up takes the rest along
at["Top"].grounded = False
at["Base"].placement.position[2] = 7.0
doc.rebuild()
assert abs(at["Top"].placement.position[2] - 17) < 1e-2 and \
    abs(at["Over"].placement.position[2] - 42) < 1e-2, \
    [o.placement.position for o in doc.occurrences]

# none asked for: as it always was, all grounded
plain = AssemblyDocument.load(runner.assembly("Plain", parts[:1], {}))
assert all(o.grounded for o in plain.occurrences) and not plain.constraints
print("PASS: constraints carried over, held, and left out where wrong")
