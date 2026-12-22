"""Display Separate Colors: components, parts and bodies told apart by a
colour each, on screen and in an agent's pictures, and nowhere else."""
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
from inventcraft.core import separate  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


many = [separate.colour(n) for n in range(300)]
check("three hundred colours, none twice", len(set(many)) == 300,
      300 - len(set(many)))

work = tempfile.mkdtemp(prefix="ic_sep_")
ws = Workspace()
O = ops.OPS


def part(name, bodies):
    h = O["new_document"](ws, type="part")["doc"]
    steps = []
    for i in range(bodies):
        steps += [{"op": "sketch", "id": "s%d" % i, "plane": "XY",
                   "entities": [{"rect": {"center": [i * 12, 0],
                                          "size": [10, 20]}}]},
                  {"op": "extrude", "sketch": "$s%d" % i,
                   "distance": 10 + 5 * i, "operation": "new"}]
    O["build"](ws, doc=h, ops=steps)
    path = os.path.join(work, name + ".icpart")
    ws.get(h).document.save(path)
    return h, path


hinge, HINGE = part("Hinge", 2)
_b, BLOCK = part("Block", 1)
sub = AssemblyDocument()
for at, p in ((0, HINGE), (40, BLOCK)):
    sub.place(p).placement.position = [at, 0, 0]
sub.rebuild(work)
SUB = sub.save(os.path.join(work, "Sub.icasm"))
asm = AssemblyDocument()
for at, p in ((0, SUB), (60, SUB), (120, HINGE), (160, BLOCK)):
    asm.place(p).placement.position = [at, 40 if p == SUB else 0, 0]
asm.rebuild(work)
TOP = asm.save(os.path.join(work, "Top.icasm"))


def tints(mode):
    got = separate.assembly(asm, mode)
    return [[c for _s, c in separate.flat(o.placed(), got[o.id])]
            for o in asm.occurrences]


print("the six ways: Sub, Sub, Hinge (two bodies), Block")
for mode, pieces, different in (
        ("unique_component", [1, 1, 1, 1], 3), ("component", [1, 1, 1, 1], 4),
        ("unique_part", [2, 2, 1, 1], 2), ("part", [2, 2, 1, 1], 6),
        ("unique_body", [3, 3, 2, 1], 3), ("body", [3, 3, 2, 1], 9)):
    got = tints(mode)
    check("%s: %d colours" % (mode, different),
          [len(g) for g in got] == pieces
          and len({c for g in got for c in g}) == different, got)
got = tints("unique_part")
check("a part is its colour inside a sub-assembly and out",
      got[0] == got[1] == [got[2][0], got[3][0]], got)

print("an agent's picture")
h = O["open_document"](ws, path=TOP)["doc"]
plain = O["render_view"](ws, doc=h, style="shaded")["png_base64"]
lit = O["render_view"](ws, doc=h, separate="body")
check("in those colours, shaded", lit["png_base64"] != plain
      and lit["style"] != "lines")
try:
    O["render_view"](ws, doc=h, separate="rainbow")
    check("an unknown way is said", False)
except BridgeError as exc:
    check("an unknown way is said", "unique_part" in str(exc), exc)

print("the window")
from inventcraft.ui.main_window import MainWindow  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1700, 950)
win.show()
win.open_path(TOP)
app.processEvents()
doc = win.active_document
before = json.dumps(doc.to_dict())
btn = win.separate_btn
win.ribbon.show_tab("View")
app.processEvents()
check("its list is an assembly's", not btn.isHidden()
      and win.separate_part_btn.isHidden() and not btn.isChecked())
btn._pick("body")
app.processEvents()
vp = win.viewport
check("picked: on, and the button down", doc.separate_colours == "body"
      and btn.isChecked() and btn.current == "body")
first = doc.occurrences[0].id
check("painted inside the sub-assembly", isinstance(
    vp._component_looks.get(first), list), vp._component_looks)
if os.environ.get("IC_SHOT"):
    vp.fit_all()
    vp.grab_image(os.environ["IC_SHOT"])
    for m in ("unique_component", "unique_part"):
        win.set_separate_colours(m)
        vp.grab_image(os.environ["IC_SHOT"] + "." + m + ".png")
    win.set_separate_colours("body")
    app.processEvents()
    win.ribbon.grab().save(os.environ["IC_SHOT"] + ".ribbon.png")
btn.click()
check("a click lets it up: their own again", doc.separate_colours == ""
      and not btn.isChecked())
btn.click()
check("and a click puts it back as it was", doc.separate_colours == "body"
      and btn.isChecked())
check("the assembly is not changed by looking", json.dumps(
    doc.to_dict()) == before and not doc.modified)

win.open_path(HINGE)
app.processEvents()
pdoc = win.document
check("in a part: one plain button, up", win.separate_btn.isHidden()
      and not win.separate_part_btn.isHidden()
      and not win.separate_part_btn.isChecked())
pdoc.body_colours[pdoc.bodies[0].name] = "#112233"
win.separate_part_btn.click()
paint = [c for _s, c in win.viewport._paint]
check("a colour a body", len(set(paint)) == 2 and "#112233" not in paint,
      paint)
check("the export keeps its own", pdoc.coloured_bodies()[0][2] == "#112233")
pdoc.set_body_visible(pdoc.bodies[0].name, False)
win.redisplay_body_colours()
check("hiding one leaves the other its colour",
      [c for _s, c in win.viewport._paint] == paint[1:])
win.separate_part_btn.click()
check("off again: the colours it was given", [
    c for _s, c in win.viewport._paint] == ["#112233"], win.viewport._paint)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
