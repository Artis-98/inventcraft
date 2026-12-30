"""A new fit built by an agent must have the same file guard as in the GUI."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge.host import InProcessHost
from inventcraft.core import fileformat, kernel

folder = tempfile.mkdtemp()
host = InProcessHost()
for hole in (True, False):
    sizes = [[50, 30], [10, 10]] if hole else [[50, 30]]
    handle = host.call("new_document", {})["doc"]
    answer = host.call("build", dict(doc=handle, ops=[
        dict(op="sketch", id="s", plane="XY", entities=[
            {"rect": {"center": [0, 0], "size": size}} for size in sizes]),
        dict(op="extrude", sketch="$s", distance=10, fit="0.4")]))
    assert answer.get("ok"), answer
    doc = host.workspace.get(handle).document
    expected = 10 * (49.2 * 29.2 - (10.8 ** 2 if hole else 0))
    assert abs(kernel.volume(doc.shape) - expected) < 1e-5
    path = doc.save(os.path.join(folder, "fit%s.icpart" % hole))
    actual = fileformat.peek(path).version
    assert actual == (fileformat.NEEDS_NEWER if hole else fileformat.SCHEMA_VERSION), actual
    print("PASS fit guard, square hole", hole)
