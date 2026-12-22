"""Offset to both sides at once, in the core, for agents and in the window."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_off_")
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                            # noqa: E402

from inventcraft.bridge.errors import BridgeError                # noqa: E402
from inventcraft.bridge.host import InProcessHost                # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b):
    return abs(a - b) < 1e-3


print("agents")
host = InProcessHost()


def ring(side, shape=None, wall=5):
    doc = host.call("new_document", {})["doc"]
    got = host.call("build", {"doc": doc, "ops": [
        {"op": "parameter", "name": "wall", "value": wall},
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            shape or {"rect": {"center": [0, 0], "size": [60, 40]},
                      "id": "r", "construction": side == "both"},
            {"offset": {"of": "r", "distance": "wall", "side": side},
             "id": "i"}]},
        {"op": "extrude", "id": "e", "sketch": "$s", "distance": 1}]})
    if not got["ok"]:
        raise BridgeError(got["error"]["kind"], got["error"]["message"])
    return doc, host.workspace.get(doc).document


def areas(d):
    sk = d.features[0].sketch
    sk.solve()
    out = {}
    xs = lambda ids: [sk.points[p].x for i in ids                # noqa: E731
                      for p in sk.entities[i].points]
    lines = [i for i, e in sk.entities.items() if e.kind == "line"]
    for k in range(0, len(lines), 4):
        x = xs(lines[k:k + 4])
        out[k // 4] = max(x) - min(x)
    return sorted(out.values()), sk


for side, want in (("out", [60, 70]), ("in", [50, 60]),
                   ("both", [50, 60, 70])):
    _doc, d = ring(side)
    got, sk = areas(d)
    check(side, len(got) == len(want) and all(map(near, got, want)), got)
    check("  fully held", sk.dof == 0, sk.dof)
host.call("build", {"doc": _doc, "ops": [
    {"op": "parameter", "name": "wall", "value": 8}]})
got, sk = areas(d)
check("one number moves the two", all(map(near, got, [44, 60, 76])), got)
_doc, d = ring("both", {"circle": {"center": [0, 0], "d": 40}, "id": "r",
                        "construction": True})
radii = sorted(e.radius for e in d.features[0].sketch.entities.values()
               if e.kind == "circle")
check("circles too", all(map(near, radii, [15, 20, 25])), radii)
for wrong, side in ((25, "in"), (25, "both"), (-1, "out")):
    try:
        ring(side, wall=wrong)
        check("refused %s %s" % (wrong, side), False)
    except BridgeError as exc:
        check("refused %s %s" % (wrong, side), exc.kind == "BAD_VALUE", exc)

print("the window")
from inventcraft.ui.main_window import MainWindow                # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.start_sketch_on_plane("XY")
ed = win.editor
s = ed.sketch
box = s.add_rectangle((0, 0), (60, 40))
ed.solve()
ed.set_tool("offset")
menu = win.build_sketch_menu(QtWidgets.QMenu())
both = next((a for a in menu.actions() if a.text() == "Both Sides"), None)
check("Both Sides on the right click", both is not None
      and both.isCheckable() and not both.isChecked())
both.setChecked(True)
before = len(s.entities)
ed._tool_offset((30, 0), QtCore.Qt.NoModifier)
ed._cursor = (30, 5)
ed._render_preview()
ed._tool_offset((30, 5), QtCore.Qt.NoModifier)
check("two loops from one click", len(s.entities) == before + 8,
      len(s.entities) - before)
ed.set_tool("line")
menu = win.build_sketch_menu(QtWidgets.QMenu())
check("only while offsetting", "Both Sides" not in [
    a.text() for a in menu.actions()])

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
