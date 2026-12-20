"""Preview isolation, geometric diagnostics and native pattern rebuilds."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import harness  # noqa: F401

from inventcraft.core.sketch import Sketch
from inventcraft.core.sketch_review import inspect_profile
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.host import InProcessHost

s = Sketch()
s.add_line((0, 0), (5, 5))
s.add_line((0, 5), (5, 0))
s.add_line((0, 5), (5, 0))
s.add_line((0, 1), (2, 1), construction=True)
kinds = [i["kind"] for i in inspect_profile(s)["issues"]]
assert kinds.count("crossing") == 2 and "duplicate" in kinds
s = Sketch()
s.add_arc((0, 0), 10, 0, 1.57)
s.add_line((10.03, 0), (15, 0))
assert len(inspect_profile(s)["fixes"]) == 1
for point in s.points.values():
    point.fixed = True
assert not inspect_profile(s)["fixes"]
s = Sketch()
for x in (0, 0.03, 0.06):
    s.add_line((x, 0), (x * 100, 5))
assert not inspect_profile(s)["fixes"]
s = Sketch()
s.add_line((0, 0), (0.03, 0))
assert not inspect_profile(s)["fixes"]
s.add_line((0.07, 0), (1, 0))
for p in s.points.values():
    p.fixed = True
assert not inspect_profile(s, 0.045)["fixes"]

h = InProcessHost()
doc = h.call("new_document", {})["doc"]


def call(method, **kw):
    return h.call(method, dict(doc=doc, **kw))


def assist(action, **kw):
    return call("part_assist", action=action, **kw)


spec = [
    dict(op="parameter", name="pitch", value=60),
    dict(op="parameter", name="pcd", value=32),
    dict(op="sketch", name="Flange", plane="XY", entities=[
        dict(rect=dict(center=[0, 0], size=[90, 70])),
        dict(circle=dict(d=18)),
        dict(bolt_circle=dict(pcd="pcd", count=6, d=5, start=30), id="ring")]),
    dict(op="extrude", name="Body", sketch="Flange", distance=10),
    dict(op="fillet", name="Corners", radius=7, edges={"along": "z"}),
    dict(op="sketch", name="Mount", plane="XY", entities=[
        dict(hole_grid=dict(columns=2, rows=2, pitch=["pitch", 48]), id="m")]),
    dict(op="hole", sketch="Mount", points=["m.*"], diameter=8, name="Drill"),
]
assert call("build", ops=spec)["ok"]
review = assist("review", limit=2)
assert review["geometry"]["solids"] == 1 and review["geometry"]["faces"] == 21
assert h.call("part_assist", review["resume"])["features"][0]["name"] == "Corners"
trial = assist("compare", feature="Corners", field="radius", values=[70, 5, 6])
bad, first, second = trial["trials"]
assert first["apply"]["feature"] == h.workspace.get(doc).document.features[2].id
assert not bad["ok"] and "apply" not in bad
assert first["after"]["volume"] > second["after"]["volume"]
assert assist("review", limit=2) == review
try:
    h.call("part_assist", dict(first["apply"], values=[70]))
    raise AssertionError("invalid radius committed")
except BridgeError as exc:
    assert exc.kind == "FEATURE_FAILED"
assert assist("review", limit=2) == review
assert h.call("part_assist", first["apply"])["ok"]
assert assist("review")["geometry"] == first["after"]
assert call("properties", parameters={"pitch": 56, "pcd": 34})["rebuild"]["ok"]
flange, _, _, grid, drill = h.workspace.get(doc).document.features
assert flange.sketch.dof == grid.sketch.dof == 0
assert any(abs(p.x - 28) < 1e-5 for p in grid.sketch.points.values())
assert any(abs(p.y - 17) < 1e-5 for p in flange.sketch.points.values())
before = assist("review")
for pattern in [dict(hole_grid=dict(columns=11, rows=10, pitch=[5, 5])),
                dict(bolt_circle=dict(count=4, pcd=0))]:
    assert not call("build", ops=[dict(op="sketch", plane="XY",
                                      entities=[dict(pattern, id="bad")])])["ok"]
    assert assist("review") == before
print("PASS part assist")
