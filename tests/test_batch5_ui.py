"""0.6.0 batch 5 in the window: the library searched by need, Assemble by
Port and Fit, Place Patterned, Stack, Pattern, Mirror, Limits and Drive,
a Motion joint, Representations, a Flexible sub-assembly, the assembly
hole, Cutout For, Holes From, Keep-outs, the features list, a fast
Isolate, the purchase list and Add to Library.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import asmtools, content, fileformat, kernel       # noqa: E402
from inventcraft.core import standard_parts as sp                        # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch5ui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=4):
    for _ in range(n):
        app.processEvents()


def save(doc, name):
    doc.rebuild()
    path = os.path.join(WORK, name + fileformat.extension_for(
        fileformat.PART))
    doc.save(path)
    return path


def plate(name, w, d, t, holes=(), hole=5.0):
    doc = Document()
    content._Part(doc).polygon(
        "Plate", 0.0, [(0, 0), (w, 0), (w, d), (0, d)], t,
        holes=[((x, y), hole) for x, y in holes])
    return save(doc, name)


def pin(name, diameter, length, head=0.0):
    doc = Document()
    b = content._Part(doc)
    b.disc("Pin", 0.0, diameter, length)
    if head:
        b.disc("Head", length, head, 2.0)
    return save(doc, name)


base = plate("Base", 60, 40, 8, [(15, 20), (45, 20)])
peg = pin("Peg", 5.0, 20, head=9.0)

win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.new_assembly(prompt=False)
pump()
asm_path = os.path.join(WORK, "rig.icasm")
# the assembly itself saved, so what is made for it has a folder
win.assembly.path = asm_path
win.assembly.save(asm_path)
ui = win.assembly_ui
tools = ui.tools
doc = ui.document


def place(path):
    o = doc.place(path)
    ui.rebuild()
    pump()
    return o


def pick(*ids):
    """What is picked: a real pick in the view cannot be made on the
    hidden desktop, so the selection the tools read is given."""
    ui.viewport.select_components(list(ids))
    tools.selected = lambda: list(ids)
    pump()


print("the library, searched by need")
from inventcraft.ui.library_dialog import LibraryDialog                  # noqa: E402
dialog = LibraryDialog(win)
hits = dialog.run_search("GT2 pulley 20 teeth 5 mm bore")
check("hits listed in the window", dialog.view.count() == len(hits) > 0)
dialog.view.setCurrentRow(0)
dialog._place_picked()
check("picking one chooses its size", dialog.chosen
      and dialog.chosen["size"] == "20T 5 mm", dialog.chosen)
dialog.close()

print("Assemble by Port, and Fit")
b = place(base)
p = place(peg)
dlg = tools.by_port()
pump()
check("By Port asks for the port to move at once",
      dlg.pick_moving.button.isChecked())
dlg.moving.setCurrentIndex(dlg.moving.findData(p.id))
dlg.target.setCurrentIndex(dlg.target.findData(b.id))
check("matching ports offered before assembly", dlg.suggestions.count() > 1)
dlg._select_pair(1)
check("a suggested pair fills both ports without placing",
      (dlg.moving_port.currentData(), dlg.target_port.currentData())
      == tuple(dlg.suggestions.itemData(1)) and not dlg.doc.constraints)
from inventcraft.core.features import _line_of  # noqa: E402
round_peg = [f for f in kernel.faces(p.placed()) if _line_of(f) is not None]
round_base = [f for f in kernel.faces(b.placed())
              if _line_of(f) is not None]
real = win.viewport.selected_component_shapes
held = []


def once():
    # read once, as a real pick is: clearing it empties the selection
    out = list(held)
    held.clear()
    return out


win.viewport.selected_component_shapes = once
held.append((p.id, round_peg[0]))
dlg.pick_moving.took()
check("the peg and its shaft filled in, then on to where it goes",
      dlg.moving.currentData() == p.id
      and str(dlg.moving_port.currentData()).startswith("Shaft")
      and dlg.pick_target.button.isChecked(),
      (dlg.moving.currentData(), dlg.moving_port.currentData()))
held.append((b.id, round_base[0]))
dlg.pick_target.took()
win.viewport.selected_component_shapes = real
check("the plate and its hole", dlg.target.currentData() == b.id
      and str(dlg.target_port.currentData()).startswith("Bore")
      and not dlg.pick_target.button.isChecked(),
      (dlg.target.currentData(), dlg.target_port.currentData()))
dlg.reject()
pump()
check("the picks handed back", getattr(win, "view_picker", None) is None)
dlg = tools.by_port()
dlg.moving.setCurrentIndex(dlg.moving.findData(p.id))
dlg.target.setCurrentIndex(dlg.target.findData(b.id))
pump()
names = [dlg.moving_port.itemData(i) for i in range(dlg.moving_port.count())]
check("the peg's ports offered", "Shaft 5.1" in names, names)
dlg.moving_port.setCurrentIndex(dlg.moving_port.findData("Shaft 5.1"))
dlg.target_port.setCurrentIndex(dlg.target_port.findData("Bore 5.1"))
dlg._ok()
pump()
top = kernel.bounding_box(p.placed())[5]
check("the head sits on the plate", abs(top - 10.0) < 0.01, top)
q = place(peg)
pick(q.id)
c = tools.fit()
check("Fit puts the second one in the other hole", c is not None
      and c.b.text != "Bore 5.1" or (c and c.b.text == "Bore 5.2"),
      c and c.b.text)

print("Place Patterned and Stack")
ui.delete_occurrences([q.id], undo=False)
ui.rebuild()
pump()
made = tools.place_patterned(p.id)
check("Place Patterned fills the other hole", len(made) == 1)
w = place(plate("Shim", 20, 20, 1.5))
w.placement.position = [100.0, 0.0, 0.0]
dlg = tools.stack(w.id)
dlg.count.setValue(3)
dlg._ok()
pump()
check("Stack makes three", sum(1 for o in doc.occurrences
                               if o.name.startswith("Shim")) == 3)

print("Pattern and Mirror")
pick(w.id)
dlg = tools.pattern()
dlg.count.setText("2")
dlg.spacing.setText("30")
dlg._ok()
pump()
check("a pattern of the shim", len(doc.patterns) == 1
      and doc.patterns[0].places() == 2)
lop = place(plate("Lopsided", 30, 20, 5, [(5, 5)]))
lop.placement.position = [0.0, 60.0, 0.0]
ui.resolve()
pick(lop.id)
dlg = tools.mirror()
dlg._ok()
pump()
check("a mirrored part beside it", any(
    "Mirrored" in o.ref.name for o in doc.occurrences))

print("Limits, Drive and a Joint")
lid = place(plate("Lid", 20, 20, 2))
from inventcraft.core.assembly import AssemblyConstraint, Attachment     # noqa: E402
from inventcraft.core.constraints3d import MATE, PLANE, Frame            # noqa: E402
lift = AssemblyConstraint(
    id=doc.new_id(), kind=MATE, name="Lift",
    a=Attachment(occurrence=lid.id, kind="face",
                 frame=Frame(PLANE, (10, 10, 0), (0, 0, -1))),
    b=Attachment(occurrence=b.id, kind="face",
                 frame=Frame(PLANE, (50, 30, 8), (0, 0, 1))),
    offset="0")
doc.constraints.append(lift)
ui.rebuild()
dlg = tools.limits(lift.id)
dlg.high.setText("12")
dlg._ok()
check("the limit is kept", lift.high == "12")
dlg = tools.drive(lift.id)
dlg.start.setText("0")
dlg.end.setText("30")
dlg.steps.setValue(6)
dlg.play()
heights = [round(st.placements[lid.id].position[2], 3)
           for st in dlg.steps_done]
check("Drive stops at the limit", max(heights) == 20.0, heights)
for _ in range(30):
    pump(2)
ride = AssemblyConstraint(
    id=doc.new_id(), kind=MATE, name="Ride",
    a=Attachment(occurrence=w.id, kind="face",
                 frame=Frame(PLANE, (10, 10, 0), (0, 0, -1))),
    b=Attachment(occurrence=b.id, kind="face",
                 frame=Frame(PLANE, (30, 20, 8), (0, 0, 1))),
    offset="0")
doc.constraints.append(ride)
ui.rebuild()
dlg = tools.motion()
dlg.kind.setCurrentIndex(dlg.kind.findData("gear"))
dlg.driver.setCurrentIndex(dlg.driver.findData(lift.id))
dlg.driven.setCurrentIndex(dlg.driven.findData(ride.id))
dlg.ratio.setText("2")
dlg._ok()
check("a joint between them", len(doc.motions) == 1)

print("Representations")
dlg = tools.representations()
lift.offset = "0"
ui.rebuild()
dlg.new("Shut")
lift.offset = "10"
ui.rebuild()
dlg.new("Open")
dlg.activate("Shut")
check("Shut brings the lid down", lift.offset == "0"
      and abs(lid.placement.position[2] - 8.0) < 1e-6)
dlg.activate("Open")
check("Open lifts it", lift.offset == "10")
dlg.activate(asmtools.MASTER)
dlg.close()

print("assembly features")
lower = place(plate("Lower", 40, 40, 5))
lower.placement.position = [0.0, -80.0, 0.0]
ui.resolve()
v0 = kernel.volume(lower.shape)
pick(lower.id)
dlg = tools.hole()
dlg.diameter.setText("6")
dlg._ok()
pump()
check("the hole through the picked part", kernel.volume(lower.shape)
      < v0 - 100, (v0, kernel.volume(lower.shape)))
pi = place(sp.write_part(sp.spec("board", "Raspberry Pi 4"),
                         os.path.join(WORK, "Library")))
pi.placement.position = [0.0, -80.0, 10.0]
ui.resolve()
pick(pi.id, lower.id)
dlg = tools.holes_from()
check("Holes From offers the second as the target",
      dlg.targets() == [lower.id], dlg.targets())
v1 = kernel.volume(lower.shape)
dlg._ok()
pump()
check("the board's holes in the plate", kernel.volume(lower.shape) < v1)
dlg = tools.keepouts()
found = dlg.check()
check("Keep-outs checks", isinstance(found, list))
n = len(tools.doc.keepouts)
dlg.add()
pump()
zone = tools.doc.keepouts[-1]
check("Add Box puts one in, no corners typed",
      len(tools.doc.keepouts) == n + 1 and dlg.triad.origin is not None)
vp = win.viewport
tri = dlg.triad
lo0 = list(zone["min"])
length = tri._length()
mid = tuple(tri.origin[i] + tri.axes[0][i] * length * 0.6 for i in range(3))
g = vp.grabber(*vp.project(mid))
check("its X arrow grabbed", g is not None and g.kind == "move")
far = tuple(mid[i] + tri.axes[0][i] * 12.0 for i in range(3))
g.move(*vp.project(far))
g.finish()
pump()
check("dragged 12 along X", abs(zone["min"][0] - lo0[0] - 12) < 1.5
      and abs(zone["min"][1] - lo0[1]) < 1e-9, (lo0, zone["min"]))
w0 = zone["max"][0] - zone["min"][0]
corner = tri.corners()[-1]
cx, cy = vp.project(corner)
ox, oy = vp.project(tri.origin)
g = vp.grabber(cx, cy)
check("a corner grabbed", g is not None and g.kind == "scale")
g.move(int(ox + (cx - ox) * 2), int(oy + (cy - oy) * 2))
g.finish()
pump()
check("pulled out twice as far, twice as big",
      abs((zone["max"][0] - zone["min"][0]) / w0 - 2) < 0.2)
check("it has a ring to turn it", tri.turn)
dlg._dropped("turn", 2, 30.0)
pump()
check("turned 30 about Z", abs(zone.get("turn", 0) - 30.0) < 1e-6)
check("the arrows turn with it", abs(tri.axes[0][1] - 0.5) < 1e-6,
      tri.axes[0])
body = [z for n_, w_, z in asmtools.keepouts(tools.doc)
        if n_ == zone["name"]][0]
b = kernel.bounding_box(body)
check("and the box it checks against is turned",
      b[3] - b[0] > zone["max"][0] - zone["min"][0] + 1, b)
dlg.close()
check("the handles go with it", vp.grabber is None
      or getattr(vp.grabber, "__self__", None) is not tri)
dlg = tools.items()
check("the features list shows them", dlg.list.count() >= 3,
      dlg.list.count())
dlg.close()

print("a fast Isolate")
ui.isolate(lid.id)
shown = ui._drawn.keys()
check("only it is drawn", list(shown) == [lid.id], list(shown))
check("and nothing in the assembly changed", all(
    o.visible for o in doc.occurrences))
ui.on_escape()
check("Esc shows everything again", len(ui._drawn) > 1)

print("the purchase list")
shim = Document.load(os.path.join(WORK, "Shim.icpart"))
shim.properties["Vendor"] = "Misumi"
shim.properties["Vendor Part Number"] = "SHIM-20"
shim.save(os.path.join(WORK, "Shim.icpart"))
ui.rebuild()
from inventcraft.ui.bom_ui import BomDialog                               # noqa: E402
bom_dialog = BomDialog(win, win.assembly, win.session,
                       getattr(win.assembly, "library", None))
pump()
count = bom_dialog.export_purchase_list(os.path.join(WORK, "buy.csv"))
check("the shims on the purchase list", count == 1
      and "SHIM-20" in open(os.path.join(WORK, "buy.csv")).read(),
      (count, [(r.part_number, r.quantity, r.extra) for r in
               bom_dialog.rows.get("Parts Only", [])]))
bom_dialog.close()

print("Add to Library")
win.new_document(prompt=False)
pump()
win.new_primitive("box")
dlg = win._active_dialog
dlg.commit()
pump()
part_path = os.path.join(WORK, "Bracket.icpart")
win.document.path = part_path
win.document.save(part_path)
mine = os.path.join(WORK, "Mine")
filed = win.add_to_library(mine, "Brackets", "corner bracket")
check("filed in the library", filed and os.path.exists(filed))
from inventcraft.core import libsearch                                   # noqa: E402
check("and found by need", any(h.path == filed for h in libsearch.search(
    "corner bracket", own=[mine])))

for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:
        pass
win.document.modified = False
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
