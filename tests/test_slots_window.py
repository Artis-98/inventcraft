"""The window side of ideas 239 to 257: an angle's axis, Drive past 360
and inside a sub-assembly, Bolt to Slot, Heat-Set Insert, Reference and
Fix Together."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402
from inventcraft.core import asmtools, rigid                       # noqa: E402
from inventcraft.ui import asm5_ui, inspect6_ui                    # noqa: E402
from inventcraft.ui.main_window import MainWindow                  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_slotsui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=4):
    for _ in range(n):
        app.processEvents()


ws = Workspace()


def call(which, **kw):
    got = ops.OPS[which](ws, **kw)
    if isinstance(got, dict) and got.get("ok") is False:
        raise RuntimeError(got)
    return got


def part(name, *what):
    h = call("new_document")["doc"]
    call("build", doc=h, ops=list(what))
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=h, path=path)
    return path


arm = part("Arm", {"op": "sketch", "id": "s", "plane": "XY", "entities": [
    {"rect": {"center": [10, 0], "size": [30, 6]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 5})
block = part("Block", {"op": "sketch", "id": "s", "plane": "XY", "entities": [
    {"rect": {"center": [0, 0], "size": [40, 20]}},
    {"circle": {"center": [-12, 0], "d": 4.0}},
    {"circle": {"center": [12, 0], "d": 4.0}}]},
    {"op": "extrude", "sketch": "$s", "distance": 12})

# a hinge in a file of its own, and one placed in the assembly above
h = call("new_document", type="assembly")["doc"]
for _ in range(2):
    call("place_component", doc=h, file=arm)
d = ws.get(h).document
a, b = [o.name for o in d.occurrences]
call("constrain", doc=h, kind="mate", a=b + "/origin.Z", b=a + "/origin.Z")
call("constrain", doc=h, kind="flush", a=b + "/origin.XY", b=a + "/origin.XY")
call("constrain", doc=h, kind="angle", a=b + "/origin.XZ", b=a + "/origin.XZ",
     angle=40, name="Turn")
hinge = os.path.join(WORK, "Hinge.icasm")
call("save_document", doc=h, path=hinge)

win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.open_path(hinge)
pump()
ui, asm = win.assembly_ui, win.assembly
turn = next(c for c in asm.constraints if c.name == "Turn")

print("an angle's axis")
ui.edit_constraint(turn.id) if hasattr(ui, "edit_constraint") else None
pump()
dlg = ui.dialog
check("one with no axis is an Undirected Angle", dlg._turns() == "undirected"
      and not dlg.axis.isVisible())
dlg.turning.set_value("vector")
dlg.turning.changed.emit("vector")
pump()
check("a reference vector asks what it turns about", dlg.axis.isVisible()
      and dlg.axis.picking and not dlg.ok_button.isEnabled())
dlg.arm(dlg.axis)
dlg.take_origin(asm.occurrences[0].id, "Y")
pump()
check("an axis not square to the face is refused", not turn.about
      and "square" in dlg.status.text(), dlg.status.text())
dlg.arm(dlg.axis)
dlg.take_origin(asm.occurrences[0].id, "Z")
pump()
check("the hinge's own is taken", turn.about is not None
      and abs(abs(turn.about[2]) - 1) < 1e-6, (turn.about,
                                               dlg.status.text()))
was = asm.occurrences[1].placement.matrix().copy()
check("and taking it moves nothing", abs(abs(math.degrees(math.atan2(
    was[1, 0], was[0, 0]))) - 40) < 0.01, was)
check("and it starts from the angle it is at", abs(abs(float(
    dlg.offset.text())) - 40) < 0.01, dlg.offset.text())
dlg.offset.set_text("%g" % (float(dlg.offset.text()) + 180))
dlg._changed()
pump()
now = asm.occurrences[1].placement.matrix()
rel = was.T @ now
check("180 more is half a turn on, not the same angle again", abs(rel[0, 0] + 1) < 1e-4,
      (now, turn.offset, turn.about, dlg.status.text()))
dlg._clear_axis()
check("and it can be cleared", turn.about is None)
dlg.cancel()
pump()
turn = next(c for c in asm.constraints if c.name == "Turn")
check("Cancel puts it back as it was", turn.about is None
      and turn.offset == "40", (turn.about, turn.offset))

print("Drive past 360")
tools = ui.tools if hasattr(ui, "tools") else win.asm5
drive = asm5_ui.DriveDialog(tools, turn.id)
drive.start.setText("0")
drive.end.setText("720")
drive.steps.setValue(48)
steps = drive.apply()
spin, last = 0.0, None
for st in steps:
    m = st.placements[asm.occurrences[1].id].matrix() if hasattr(
        st, "placements") else None
    at = math.atan2(m[1, 0], m[0, 0])
    if last is not None:
        spin += (at - last + math.pi) % (2 * math.pi) - math.pi
    last = at
check("two turns, all one way", abs(abs(math.degrees(spin)) - 720) < 0.1,
      math.degrees(spin))
check("the constraint is left as it was", turn.about is None
      and turn.offset == "40")
pump()

mover = asm.occurrences[1]
home = tuple(mover.placement.rotation)
tools.play(steps[:20])
while tuple(mover.placement.rotation) == home:
    pump()
tools.play(steps[:2])
check("a second drive starts from where the parts belong",
      tools._playing is not None and tuple(mover.placement.rotation) == home)
while tools._playing is not None:
    pump()
check("and leaves them there", tuple(mover.placement.rotation) == home)
tools.play(steps[:20])
while tuple(mover.placement.rotation) == home:
    pump()
mover.placement.position = [1.0, 2.0, 3.0]
while tools._playing is not None:
    pump()
check("a part moved while it plays stays where it was put",
      list(mover.placement.position) == [1.0, 2.0, 3.0])
mover.placement.position = [0.0, 0.0, 0.0]
ui.rebuild()

print("inside a sub-assembly")
win.new_assembly(prompt=False)
pump()
ui, asm = win.assembly_ui, win.assembly
asm.path = os.path.join(WORK, "Machine.icasm")
sub = asm.place(hinge)
rail = asm.place(__import__(
    "inventcraft.core.standard_parts", fromlist=["x"]).write_part(
    __import__("inventcraft.core.standard_parts", fromlist=["x"]).spec(
        "slot-extrusion", "2020", 200.0), WORK))
rail.placement.position = [0.0, 100.0, 0.0]
rail.grounded = sub.grounded = True
plate = asm.place(part("Plate", {"op": "sketch", "id": "s", "plane": "XY",
                                 "entities": [
    {"rect": {"center": [0, 0], "size": [50, 20]}},
    {"circle": {"center": [-15, 0], "d": 5.5}},
    {"circle": {"center": [15, 0], "d": 5.5}}]},
    {"op": "extrude", "sketch": "$s", "distance": 4}))
base = asm.place(block)
base.placement.position = [0.0, -100.0, 0.0]
ui.rebuild()
asm.save(asm.path)
pump()
tools = ui.tools if hasattr(ui, "tools") else win.asm5
drive = asm5_ui.DriveDialog(tools)
at = drive.which.findText("%s / Turn" % sub.label)
check("the hinge's angle is on the list", at >= 0)
drive.which.setCurrentIndex(at)
steps = drive.apply()
check("and drives", len(steps) == 31 and not sub.flexible, sub.flexible)
pump()

print("Bolt to Slot")
from inventcraft.core import slots                                 # noqa: E402
face = slots.slots_in(asm, rail)[0]
hole = next(p for p in asmtools.ports_of(asm, plate) if p.kind == "bore"
            and p.direction[2] < 0)
asmtools.connect(asm, plate.id, hole.name, rail.id, face.name + "@60")
ui.rebuild()
box = inspect6_ui.SlotBoltDialog(win, plate.id)
check("the rail is the one offered", box.rail.count() == 1)
box.part.setCurrentIndex(0)
box.picker.button.setChecked(True)
pump()
shapes = [(plate.id, None)]
real, win.viewport.selected_component_shapes = (
    win.viewport.selected_component_shapes, lambda: shapes)
win.view_picker()
win.viewport.selected_component_shapes = real
check("the plate is picked in the view", box.part.currentData() == plate.id
      and not box.picker.button.isChecked() and win.view_picker is None)
n = len(asm.occurrences)
ready = box.preview()
made = box.apply()
check("a screw and a nut in each hole over the slot", ready and made
      and len(asm.occurrences) == n + 2 * ready, (ready, len(
          asm.occurrences) - n))
pump()

print("Heat-Set Insert")
box = inspect6_ui.HeatInsertDialog(win, base.id)
check("its holes are listed", box.port.count() == 4, box.port.count())
box.every.setChecked(True)
box.size.setCurrentIndex(box.size.findData("M3"))
n = len(asm.occurrences)
made = box.apply()
check("two inserts", made and len(asm.occurrences) == n + 2,
      box.windowTitle())
pump()

print("Reference and Fix Together")
ui.toggle_reference(base.id)
check("reference on", asm.occurrence(base.id).reference)
ui.toggle_reference(base.id)
check("and off", not asm.occurrence(base.id).reference)
ui.selected_occurrences = lambda: [plate.id, base.id]
ui.fix_together(base.id)
check("two fixed together", rigid.group_of(asm, base.id) is not None)
ui.fix_together(base.id)
check("and let go", rigid.group_of(asm, base.id) is None)

if len(sys.argv) > 1:
    win.viewport.fit()
    pump(20)
    win.grab().save(sys.argv[1])
for entry in list(win.session.documents):
    entry.document.modified = False
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
