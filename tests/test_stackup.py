"""Tolerance Stack-up: what a gap can come out as (idea 97)."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core.stackup import Link, Stack, analyse  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-6):
    return abs(a - b) < tol


print("the sums")
s = Stack("t", [Link("Tray", 1, 60, "±0.2"), Link("Block", -1, 20, "±0.1"),
                Link("Block 2", -1, 39, "±0.1")])
r = analyse(s)
check("nominal", near(r.nominal, 1.0), r.nominal)
check("worst case adds up", near(r.worst[0], 0.6) and near(r.worst[1], 1.4),
      r.worst)
rss = (0.04 + 0.01 + 0.01) ** 0.5
check("statistical is the root of the squares", near(r.likely[0], 1 - rss)
      and near(r.likely[1], 1 + rss), r.likely)
check("down to the tray, two thirds of it", r.shares[0][0] == "Tray"
      and near(r.shares[0][1], 2 / 3), r.shares)
s.low, s.high = 1 - rss, 1 + rss
r = analyse(s)
check("at three sigma 0.27 % miss", near(r.missed, 0.0026998, 1e-6)
      and not r.worst_ok and r.likely_ok, r.missed)
r = analyse(Stack("u", [Link("a", 1, 10, "+0.2/0"), Link("b", -1, 10, "")]))
check("one-sided: the middle moves", near(sum(r.likely) / 2, 0.1)
      and near(r.worst[0], 0) and r.loose == ["b"], r)
r = analyse(Stack("w", [Link("washer", -1, 1, "±0.1", times=4)]))
check("four washers: each on its own", near(r.worst[0], -4.4)
      and near(r.likely[1], -4 + 0.2), r)
r = analyse(Stack("f", [Link("hole", 1, 20, "H7"),
                        Link("shaft", -1, 20, "g6")]))
check("a fit is the same sum", near(r.worst[0], 0.007)
      and near(r.worst[1], 0.041), r.worst)

print("in a part, and in an assembly")
work = tempfile.mkdtemp(prefix="ic_stack_")
ws = Workspace()
O = ops.OPS


def block(name, wide, tol):
    h = O["new_document"](ws, type="part")["doc"]
    O["properties"](ws, doc=h, parameters={"W": {
        "expression": "%g" % wide, "tolerance": tol}},
        props={"PartNumber": name})
    O["build"](ws, doc=h, ops=[
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": ["W", 10]}}]},
        {"op": "extrude", "sketch": "$s", "distance": 10}])
    ws.get(h).document.save(os.path.join(work, name + ".icpart"))
    return h


tray, brick = block("Tray", 60, "±0.2"), block("Brick", 29.5, "±0.1")
got = O["inspect"](ws, doc=tray, analysis={
    "kind": "stackup", "low": 0, "links": [
        {"sign": "+", "param": "W"},
        {"sign": "-", "nominal": 59.9, "tol": "±0.05", "name": "Lid"}]})
got = got["analysis"]
check("a part's own size, its tolerance with it", near(got["nominal"], 0.1)
      and near(got["worst_case"][0], -0.15)
      and got["worst_case_ok"] is False, got)
try:
    O["inspect"](ws, doc=tray, analysis={"kind": "stackup", "links": [
        {"sign": "+", "param": "Nope"}]})
    check("an unknown size is said", False)
except BridgeError as exc:
    check("an unknown size is said", "Nope" in str(exc), exc)
asm = O["new_document"](ws, type="assembly")["doc"]
a = ws.get(asm).document
for n in ("Tray", "Brick", "Brick"):
    a.place(os.path.join(work, n + ".icpart"))
a.rebuild()
got = O["inspect"](ws, doc=asm, analysis={"kind": "stackup", "links": [
    {"sign": "+", "param": "Tray_W"},
    {"sign": "-", "param": "Brick_W", "times": 2}]})["analysis"]
check("the parts' sizes across an assembly", near(got["nominal"], 1.0)
      and near(got["worst_case"][0], 0.6), got)

print("the window")
from inventcraft.ui.main_window import MainWindow  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
path = a.save(os.path.join(work, "Box.icasm"))
win = MainWindow()
win.show()
win.open_path(path)
app.processEvents()
doc = win.active_document
dialog = win.inspect6.stackup()
check("it lists the parts' sizes", "Tray_W" in dialog.sizes
      and dialog.sizes["Brick_W"][1] == "±0.1", dialog.sizes)
for param, sign, times in (("Tray_W", 0, "1"), ("Brick_W", 1, "2")):
    dialog.add_row()
    row = dialog.table.rowCount() - 1
    dialog.table.cellWidget(row, 0).setCurrentIndex(sign)
    size = dialog.table.cellWidget(row, 1)
    size.setCurrentIndex(size.findData(param))
    size.activated.emit(size.currentIndex())
    dialog.table.item(row, 4).setText(times)
dialog.low.setText("0.7")
dialog.high.setText("1.3")
got = dialog.run()
check("worked out as it is filled in", got is not None
      and near(got.nominal, 1.0) and near(got.worst[1], 1.4), got)
check("and kept with the assembly", len(doc.stackups) == 1
      and doc.stackups[0]["links"][1]["param"] == "Brick_W"
      and doc.modified, doc.stackups)
if os.environ.get("IC_SHOT"):
    app.processEvents()
    dialog.grab().save(os.environ["IC_SHOT"])
dialog.kept.setEditText("Side gap")
dialog.run()
check("renamed, not copied", [d["name"] for d in doc.stackups]
      == ["Side gap"], doc.stackups)
dialog.close()
again = type(doc)()
again.load_dict(json.loads(json.dumps(doc.to_dict())))
check("saved in the file", again.stackups == doc.stackups)
dialog = win.inspect6.stackup()
check("open again as it was", dialog.table.rowCount() == 2
      and dialog.kept.currentText() == "Side gap" and dialog.run() is not None)
check("looking changes nothing", len(doc.stackups) == 1)
dialog.delete()
check("deleted", doc.stackups == [])
dialog.close()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
