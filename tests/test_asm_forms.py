"""The assembly's windows in Inventor's shape: Place Constraint with its
name, limits and preview; Pattern Component and Mirror Components, which take
what they need from the view or the tree; Drive.

Run with:  .venv/Scripts/python.exe tests/test_asm_forms.py
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import asmtools, kernel                       # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.assembly_ui import CreateComponentDialog        # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

failures = []


def check(name, ok, detail=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok else "  (%s)" % (detail,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1200, 800)
win.show()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


folder = tempfile.mkdtemp()


def part(name, kind, a, b, c):
    d = Document()
    d.add_feature(PrimitiveFeature(kind=kind, a=str(a), b=str(b), c=str(c)))
    d.rebuild()
    path = os.path.join(folder, name + ".icpart")
    d.save(path)
    return path


plate = part("Plate", "box", 100, 60, 10)
pin = part("Pin", "cylinder", 10, 40, 0)
win.new_assembly()
pump()
ui, doc = win.assembly_ui, win.assembly
doc.path = os.path.join(folder, "A.icasm")
ids = []
for path, x in ((plate, 0), (pin, 140), (pin, 180)):
    o = doc.place(path)
    o.placement.position = [x, 0, 0]
    ids.append(o.id)
ui.rebuild()
pump()

print("Place Constraint")
ui.constrain("mate")
pump()
d = ui.dialog
check("OK waits for both picks", not d.ok_button.isEnabled())
check("each field says what it wants",
      d.first.button.text() == "First reference"
      and d.second.button.text() == "Second reference")
for kind, shown in (("insert", True), ("tangent", True), ("angle", False)):
    d.kind.set_value(kind)
    d._kind_changed(kind)
    pump()
    check("%s has %s solutions" % (kind, "its" if shown else "no"),
          d.solution_box.isVisible() == shown and not d.solution.isVisible()
          and (not shown or d.ways[kind].isVisible()))
check("an angle takes a third pick", d.axis.isVisible())
d.kind.set_value("insert")
d._kind_changed("insert")
d.ways["insert"]._buttons["1"].click()
check("Aligned is the insert turned over", d.constraint.flip)
d.ways["insert"]._buttons["0"].click()
d.kind.set_value("mate")
d._kind_changed("mate")
d.solution.set_value("flush")
d._solution_changed("flush")
d.predict.setChecked(True)
doc.occurrence(ids[2]).placement.position = [180.0, 0.0, 7.0]
d.arm(d.first)
d.take_origin(ids[0], "XY")
check("the first arrow is filled, the second pressed",
      d.first.filled and d.second.picking)
d.take_origin(ids[2], "XY")
pump()
check("Predict Offset starts from where it is",
      abs(d.offset.value() - 7.0) < 1e-6
      and abs(doc.occurrence(ids[2]).placement.position[2] - 7.0) < 1e-6,
      d.offset.text())
d.fold.click()
pump()
check("the options open to its name", d.name.isVisible())
d.name.setText("Lift")
d.limits["high"][0].setChecked(True)
d.limits["high"][1].set_text("20")
d.commit()
pump()
lift = doc.constraints[-1]
check("name and limit are kept", (lift.name, lift.kind, lift.high, lift.low)
      == ("Lift", "flush", "20", ""), (lift.name, lift.high, lift.low))

print("Preview off")
n = len(doc.constraints)
ui.constrain("mate")
pump()
d = ui.dialog
d.show_it.setChecked(False)
d.take_origin(ids[0], "YZ")
d.take_origin(ids[1], "YZ")
pump()
check("nothing moves before OK", len(doc.constraints) == n
      and doc.occurrence(ids[1]).placement.position[0] == 140
      and d.ok_button.isEnabled())
d.tabs.setCurrentIndex(1)
pump()
check("Motion asks for two constraints first", d.motion is None
      and not d.ok_button.isEnabled())
d.tabs.setCurrentIndex(0)
pump()
check("and back", d.ok_button.isEnabled() and d.motion is None)
d.commit()
pump()
check("OK places it", len(doc.constraints) == n + 1
      and abs(doc.occurrence(ids[1]).placement.position[0]) < 1e-6)
ui.edit_constraint(lift.id)
pump()
d = ui.dialog
check("editing reads it all back", d.name.text() == "Lift"
      and d.limits["high"][0].isChecked()
      and d.limits["high"][1].value() == 20.0
      and not d.limits["low"][0].isChecked())
d.cancel()
pump()
doc.constraints[:] = [lift]
doc.occurrence(ids[1]).placement.position = [140.0, 0.0, 0.0]
ui.rebuild()

print("Pattern Component")
win.viewport.clear_selection()
d = ui.tools.pattern()
pump()
d.sources = []
d.changed()
ok = d.buttons.button(QtWidgets.QDialogButtonBox.Ok)
check("it opens with nothing picked, and OK waits", not ok.isEnabled())
d.take("components")
check("a component from the tree", d.take_component(ids[1])
      and d.sources == [ids[1]] and ok.isEnabled())
d.count.set_text("3")
d.count2.set_text("2")
check("the copies are shown first", len(d.ghosts()) == 5
      and len(doc.patterns) == 0)
edge = next(e for e in kernel.edges(doc.occurrence(ids[0]).placed()))
d.take("direction")
d._shape(ids[0], edge)
check("an edge clicked is the way the columns go, then the rows",
      abs(sum(c * c for c in d.direction.direction()) - 1.0) < 1e-9
      and d.role == "direction2")
d.direction.axes["Y"].click()
d.direction.flip.setChecked(True)
check("flipped", d.direction.direction() == (0.0, -1.0, 0.0),
      d.direction.direction())
d.direction.flip.setChecked(False)
d.direction.axes["X"].click()
d.spacing.set_text("25")
d._ok()
pump()
p = doc.patterns[0]
check("three by two", p.places() == 6 and p.spacing == "25")
check("the view is given back", win.view_picker is None
      and win._active_dialog is None)
items = ui.tools.items()
items.list.setCurrentRow(0)
items.edit()
pump()
d = win._active_dialog
check("a pattern opens again as it was made", d.count.text() == "3"
      and d.spacing.text() == "25" and d.pattern is not None)
d.count.set_text("4")
d._ok()
pump()
check("and changes, not a second one", len(doc.patterns) == 1
      and doc.patterns[0].places() == 8)
doc.undo()
check("undone in one step", doc.patterns[0].places() == 6,
      doc.patterns[0].places())
ui.rebuild()
d = ui.tools.pattern()
d.sources = [ids[2]]
d.set_kind("circ")
d.take("axis")
held = doc.occurrence(ids[1])
wall = next(f for f in kernel.faces(held.placed()) if doc.attach(
    held, "face", held.unplaced(f)).frame.kind == "axis")
d._shape(ids[1], wall)
check("a round face is the axis, where it stands",
      abs(d.axis.direction()[2]) == 1.0
      and abs(d.axis.origin[0] - held.placement.position[0]) < 1e-6,
      (d.axis.direction(), d.axis.origin))
d.angle.set_text("180")
d.count_round.set_text("3")
d._ok()
pump()
check("round an axis", doc.patterns[-1].kind == "circ"
      and doc.patterns[-1].places() == 3)

print("Mirror Components")
d = ui.tools.mirror()
for oid in d.ids:
    d.picked("components", oid, None)
check("clicked again, a component is left out", d.ids == []
      and not d.ready())
d.take("components")
d.take_component(ids[0])
d.take_component(ids[2])
d.set_state(ids[2], "reuse")
check("shown before they are made", len(d.ghosts()) == 2)
d.set_state(ids[0], "none")
d.planes["YZ"].click()
d.at.set_text("-10")
d.ground.setChecked(False)
n = len(doc.occurrences)
d._ok()
pump()
made = doc.occurrences[-1]
check("one reused, one left out", len(doc.occurrences) == n + 1)
check("where the mirror puts it, and free",
      abs(made.placement.position[0]
          - (-20.0 - doc.occurrence(ids[2]).placement.position[0])) < 1e-6
      and not made.grounded, made.placement.position)

print("Drive")
d = ui.tools.drive(lift.id)
pump()
stood = [list(o.placement.position) for o in doc.occurrences]


def placed():
    return [list(o.placement.position) for o in doc.occurrences]


check("OK waits for a drive", not d._ok_button.isEnabled())
check("it opens at what it is now", abs(d.start.value() - lift.value())
      < 1e-6 and abs(d.end.value() - lift.value() - 10) < 1e-6,
      (d.start.text(), lift.offset))
d.start.setText("0")
d.end.setText("30")
d.steps.setValue(6)
d.play_button.click()
check("it stops at the limit and stays open",
      d.steps_done[-1].value == 20.0 and d.isVisible())
d.play_back.click()
check("and runs the other way", d.steps_done[0].value == 20.0
      and d.steps_done[-1].value == 0.0)
d.stop_button.click()
check("Stop stops it", ui.tools._playing is None)
d.to_end.click()
check("Maximum goes to the end", d.at == 20.0 and "20.000" in
      d.position.text() and placed() != stood, d.position.text())
d.step_back.click()
check("and a step back from it", d.at in (15.0, 20.0), d.at)
d.to_start.click()
d.step_on.click()
check("a step on from the start", d.at == 5.0, d.at)
d.fold.setChecked(True)
d.by_amount.setChecked(True)
d.amount.setText("2")
check("an amount instead of a count", d.count() == 15
      and d.amount.isVisibleTo(d.more), d.count())
d.by_total.setChecked(True)
was = lift.offset
d.slider.setValue(500)
check("the timeline goes to the step nearest", d.at in (10.0, 15.0), d.at)
d.reject()
check("Cancel puts it back", placed() == stood and lift.offset == was)
d = ui.tools.drive(lift.id)
d.start.setText("0")
d.end.setText("30")
d.steps.setValue(6)
d.step_on.click()
d._ok()
pump()
check("OK keeps it there", doc.constraint(lift.id).offset == "5"
      and placed() != stood, doc.constraint(lift.id).offset)
win.undo()
pump()
lift = doc.constraint(lift.id)
check("and undo brings it back", lift.offset == was, lift.offset)

print("Create In-Place Component")
d = CreateComponentDialog(win, doc)
check("it stays on the face unless told not to", d.constrain.isChecked()
      and d.path().endswith("Part1.icpart"))
d.reject()
now = asmtools.present_value(doc, lift)
check("what a constraint measures", abs(now - lift.value()) < 1e-6, now)

print("%d FAILED: %s" % (len(failures), failures) if failures
      else "all passed")
sys.stdout.flush()
os._exit(1 if failures else 0)
