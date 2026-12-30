"""Agent wall creation and replay must agree with the wall revision in the part."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge import ir
from inventcraft.bridge.host import InProcessHost
from inventcraft.core import kernel

host = InProcessHost()
sketch = dict(op="sketch", id="s", plane="XY", entities=[
    {"rect": {"center": [0, 0], "size": size}} for size in ([50, 30], [10, 10])])
wall = dict(op="extrude", name="Rim", sketch="$s", distance=10,
            thin=True, thickness=2)


def build(*steps):
    handle = host.call("new_document", {})["doc"]
    answer = host.call("build", dict(doc=handle, ops=list(steps)))
    assert not answer.get("error"), answer
    return host.workspace.get(handle).document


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
