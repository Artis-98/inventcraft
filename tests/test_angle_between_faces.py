"""An angle between two faces that look at each other says how far open they
are, 25 and not 155; what is kept in the file is what it always was."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp(prefix="ic_open_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
part.rebuild()
path = part.save(os.path.join(folder, "Plate.icpart"))
win = MainWindow()
win.resize(1300, 850)
win.show()
win.new_assembly(prompt=False)
for _ in range(2):
    win.assembly_ui.place_library_file(path)
ui, vp, tree = win.assembly_ui, win.viewport, win.assembly_ui.browser
one, two = win.assembly.occurrences
for o, x in ((one, 0.0), (two, 60.0)):
    o.grounded = False
    o.placement.position = (x, 0.0, 0.0)
ui.rebuild()
vp.fit_all()
QTest.qWait(400)


from inventcraft.core import constraints3d as c3                     # noqa: E402
from inventcraft.core.assembly import AssemblyDocument              # noqa: E402

check("a value and back", c3.opening(c3.from_opening("d1 + 5")) == "d1 + 5")
check("another value is left alone", c3.opening("180 - (a) * (b)") is None
      and c3.opening("155") is None)


def between():
    """The angle between the ways the two faces look, as they stand."""
    c = ui.dialog.constraint if ui.dialog else win.assembly.constraints[-1]
    from inventcraft.core import asmtools
    return asmtools.present_value(win.assembly, c)


def attach(o, up):
    frame = c3.Frame(c3.PLANE, (10.0, 10.0, 20.0 if up else 0.0),
                     (0.0, 0.0, 1.0 if up else -1.0), 0.0, "face")
    from inventcraft.core.assembly import Attachment
    return Attachment(occurrence=o.id, kind="face", ref=None, frame=frame,
                      text="face")


def begin(up_two, turned):
    # what was cancelled put copies of the two in their places
    one, two = win.assembly.occurrences
    two.placement.rotation = [0.0, math.radians(turned), 0.0]
    two.placement.position = [0.0, 0.0, 60.0]
    one.grounded = True
    win.assembly.constraints.clear()
    ui.rebuild()
    ui.constrain("angle")
    QTest.qWait(100)
    d = ui.dialog
    d.raw = {"first": attach(one, True), "second": attach(two, up_two)}
    d._remade()
    QTest.qWait(50)
    return d


def shown(d):
    return round(float(d.offset.text()), 3)


print("as it comes, Inventor's way")
from inventcraft.core import prefs                                  # noqa: E402

check("off until it is asked for", not prefs.prefs().angle_as_opening)
d = begin(False, 25.0)
check("the field says 155", shown(d) == 155.0, d.offset.text())
d.offset.set_text("140")
QTest.qWait(50)
check("140 is 140", abs(between() - 140.0) < 1e-3, between())
check("and kept so", d.constraint.offset == "140", d.constraint.offset)
d.offset.set_text("180 - (40)")
d.commit()
QTest.qWait(100)
held = win.assembly.constraints[-1]
check("what is typed is listed as typed", "180 - (40)" in held.summary(),
      held.summary())
ui.edit_constraint(held.id)
QTest.qWait(100)
check("and read as typed", ui.dialog.offset.text() == "180 - (40)",
      ui.dialog.offset.text())
ui.dialog.cancel()
prefs.prefs().angle_as_opening = True

print("faces that look at each other")
d = begin(False, 25.0)
check("it is an angle", d.constraint.kind == c3.ANGLE, d.constraint.kind)
check("the field says 25", shown(d) == 25.0, d.offset.text())
check("and nothing moved", abs(between() - 155.0) < 1e-3, between())
d.offset.set_text("40")
QTest.qWait(50)
check("40 opens them to 40", abs(between() - 140.0) < 1e-3, between())
d.commit()
QTest.qWait(100)
held = win.assembly.constraints[-1]
check("listed as 40", "40" in held.summary() and "180" not in held.summary(),
      held.summary())
path = os.path.join(folder, "Open.icasm")
win.assembly.save(path)
again = AssemblyDocument.load(path)
again.rebuild()
check("the file opens where it was", abs(
    __import__("inventcraft.core.asmtools", fromlist=["x"]).present_value(
        again, again.constraints[-1]) - 140.0) < 1e-3)
ui.edit_constraint(held.id)
QTest.qWait(100)
check("edited, it says 40 again", shown(ui.dialog) == 40.0,
      ui.dialog.offset.text())
ui.dialog.cancel()

print("lying flat on each other")
d = begin(False, 0.0)
check("nothing open yet", shown(d) == 0.0, d.offset.text())
d.offset.set_text("30")
QTest.qWait(50)
check("30 opens them to 30", abs(between() - 150.0) < 1e-3, between())
d.cancel()

print("faces that look the same way")
d = begin(True, 25.0)
check("25 as before", shown(d) == 25.0 and abs(between() - 25.0) < 1e-3,
      (d.offset.text(), between()))
check("kept as it always was", c3.opening(d.constraint.offset) is None,
      d.constraint.offset)
d.cancel()

print("limits")
d = begin(False, 25.0)
d.limits["high"][0].setChecked(True)
d.limits["high"][1].set_text("40")
d.limits["low"][0].setChecked(True)
d.limits["low"][1].set_text("10")
QTest.qWait(50)
c = d.constraint
check("10 to 40 open is 140 to 170 between the ways they look",
      (c.low, c.high) == ("180 - (40)", "180 - (10)"), (c.low, c.high))
check("and it stays where it is", abs(between() - 155.0) < 1e-3, between())
d.commit()
said = win.assembly.constraints[-1].summary()
check("listed as 10 to 40", said.endswith("between 10 and 40"), said)
ui.edit_constraint(win.assembly.constraints[-1].id)
QTest.qWait(100)
d = ui.dialog
check("edited, the limits read the same",
      (d.limits["low"][1].text(), d.limits["high"][1].text())
      == ("10", "40"), [v.text() for _o, v in d.limits.values()])
d.cancel()

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
