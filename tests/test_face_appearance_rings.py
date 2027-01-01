"""Faces one step made about one middle, a flange's rim and the floor of
its boss, each keep their own colour and are found again as themselves."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge.host import InProcessHost              # noqa: E402
from inventcraft.core import kernel, materials, naming         # noqa: E402
from inventcraft.core.document import Document                 # noqa: E402
from inventcraft.core.features import PatternFeature           # noqa: E402

h = InProcessHost()
part = h.call("new_document", {})["doc"]
h.call("build", {"doc": part, "ops": [
    {"op": "sketch", "id": "a", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [120, 70]}}]},
    {"op": "extrude", "sketch": "$a", "distance": 14, "operation": "join"},
    {"op": "sketch", "id": "b", "plane": {
        "origin": [0, 0, 14], "normal": [0, 0, 1], "x": [1, 0, 0]},
     "entities": [{"circle": {"center": [0, 0], "d": 52}},
                  {"circle": {"center": [0, 0], "d": 30}}]},
    {"op": "extrude", "sketch": "$b", "distance": 32, "operation": "join"}]})
path = os.path.join(tempfile.mkdtemp(), "Flange.icpart")
h.call("save_document", {"doc": part, "path": path})

names = list(materials.library().appearances)
RED = next(n for n in names if "Red" in n)
BLUE = next(n for n in names if "Blue" in n)
FLOOR = math.pi * 15 ** 2
RIM = 120 * 70 - math.pi * 26 ** 2


def level(doc):
    """The faces at the plate's top: the floor in the boss, then the rim."""
    return sorted((f for f in kernel.faces(doc.shape)
                   if abs(kernel.shape_centre(f)[2] - 14) < 1e-6),
                  key=kernel.face_area)


def painted(doc):
    return sorted((round(kernel.face_area(f)), look.name)
                  for f, look in doc.painted_faces())


d = Document.load(path)
d.rebuild()
floor, rim = level(d)
assert abs(kernel.face_area(floor) - FLOOR) < 1e-3
assert abs(kernel.face_area(rim) - RIM) < 1e-3

for face, size in ((rim, RIM), (floor, FLOOR)):
    d.set_face_appearance([face], BLUE)
    assert painted(d) == [(round(size), BLUE)], painted(d)
    d.set_face_appearance([face], None)
    assert not painted(d)

d.set_face_appearance([rim], BLUE)
d.set_face_appearance([floor], RED)
both = [(round(FLOOR), RED), (round(RIM), BLUE)]
assert painted(d) == both, painted(d)
d.save(path)
again = Document.load(path)
again.rebuild()
assert painted(again) == both, painted(again)

# copies take the colour of the face they are copies of
again.add_feature(PatternFeature(of="bodies", count1="2", spacing1="200",
                                 bodies=[again.bodies[0].name]))
report = again.rebuild()
assert report.ok, [f.error for f in again.features]
assert painted(again) == sorted(both * 2), painted(again)

# and a step that picked one of them finds that one
for face in level(d):
    ref = naming.ShapeRef.capture(face, "face", 0, d.shape)
    ref.attach_roles(d.shape, face)
    assert ref.roles
    hit = ref.resolve(d.shape)
    assert abs(kernel.face_area(hit) - ref.size) < 1e-6, (ref.size, ref.via)
print("rings passed")
