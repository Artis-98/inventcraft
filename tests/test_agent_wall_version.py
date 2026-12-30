"""Agent wall creation and replay must agree with the wall revision in the part."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge import ir
from inventcraft.bridge.host import InProcessHost
from inventcraft.core import fileformat, kernel

host = InProcessHost()
sketch = dict(op="sketch", id="s", plane="XY", entities=[
    {"rect": {"center": [0, 0], "size": size}} for size in ([50, 30], [10, 10])])
wall = dict(op="extrude", name="Rim", sketch="$s", distance=10,
            thin=True, thickness=2)


def build(*steps):
    handle = host.call("new_document", {})["doc"]
    answer = host.call("build", dict(doc=handle, ops=list(steps)))
    assert not answer.get("error"), answer
    doc = host.workspace.get(handle).document
    for step in doc.features:
        if step.type_name == "extrude" and step.thin and step.thin_version == 1:
            assert "older version" in str(answer.get("warnings")), answer
    return doc


for revision, volume in [(2, 4000), (1, 14000)]:
    doc = build(sketch, wall if revision == 2 else dict(wall, thin_version=1))
    actual = kernel.volume(doc.shape)
    assert abs(actual - volume) < 1e-6, (revision, actual)
    ops = ir.to_ir(doc)
    assert ops[-1]["thin_version"] == revision, ops[-1]
    copy = build(*ops)
    assert abs(kernel.volume(copy.shape) - volume) < 1e-6
    print("PASS wall creation and replay", revision)

plain = build(sketch, dict(wall, thin=False))
assert "thin_version" not in ir.to_ir(plain)[-1]
changed = build(sketch, dict(wall, thin=False),
                dict(op="edit", feature="Rim", set={"thin": True, "thickness": 2}))
assert abs(kernel.volume(changed.shape) - 4000) < 1e-6
print("PASS turning an ordinary extrusion into a new wall")

fit = build(sketch, dict(wall, thin=False, fit="0.4"))
assert abs(kernel.volume(fit.shape) - 10 * (49.2 * 29.2 - 10.8 ** 2)) < 1e-5
assert ir.to_ir(fit)[-1]["thin_version"] == 2
print("PASS new fitting clearance around a square hole")

folder = tempfile.mkdtemp()
for revision, volume in [(1, 14000), (2, 4000)]:
    doc = build(sketch, dict(wall, thin_version=revision))
    path = doc.save(os.path.join(folder, "revision%d.icpart" % revision))
    expected = fileformat.NEEDS_NEWER if revision == 2 else fileformat.SCHEMA_VERSION
    assert fileformat.peek(path).version == expected
    host = InProcessHost()
    opened = host.call("open_document", {"path": path})
    saved = host.workspace.get(opened["doc"]).document
    assert abs(kernel.volume(saved.shape) - volume) < 1e-6
    assert ("older version" in str(opened.get("warnings"))) == (revision == 1), opened
    again = host.call("open_document", {"path": path})
    assert again.get("warnings") == opened.get("warnings")
    recipe = host.call("read_ir", {"doc": opened["doc"]})["ops"]
    assert recipe[-1]["thin_version"] == revision
    if revision == 1:
        # The operation shape exported by read_ir before versioning.
        recipe[-1].pop("thin_version")
        recipe[-1].pop("wall_changed", None)
        without_names = dict(recipe[-1])
        without_names.pop("param_names", None)
        assert abs(kernel.volume(build(recipe[0], without_names).shape) - volume) < 1e-6
    replayed = build(*recipe)
    assert abs(kernel.volume(replayed.shape) - volume) < 1e-6
    print("PASS file guard, reopen and saved recipe", revision)

simple = build(dict(sketch, entities=sketch["entities"][:1]), wall)
assert fileformat.version_for(fileformat.PART, simple.to_dict()) == fileformat.SCHEMA_VERSION
print("PASS no guard for unchanged profile")
