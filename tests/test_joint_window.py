"""The Joint window as a person uses it: a kind by its picture, two clicks
in the view, the part comes over and moves the way the joint lets it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np  # noqa: E402
from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import asmtools, constraints3d as c3  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOT")
WORK = tempfile.mkdtemp(prefix="ic_joint_ui_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=150):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def shot(name, widget=None):
    if not SHOTS:
        return
    settle(200)
    if widget is None:
        win.viewport.grab_image(os.path.join(SHOTS, name + ".png"))
    else:
        widget.grab().save(os.path.join(SHOTS, name + ".png"))


def click(point):
    x, y = win.viewport.project(point)
    at = QtCore.QPoint(int(x), int(y))
    QtTest.QTest.mouseMove(win.viewport, at)
    settle(80)
    QtTest.QTest.mouseClick(win.viewport, QtCore.Qt.LeftButton,
                            QtCore.Qt.NoModifier, at)
    settle(120)


def part(name, colour, *some):
    d = Document()
    for kind, a, b, c, at, op in some:
        f = PrimitiveFeature(kind=kind, a=str(a), b=str(b), c=str(c))
        f.origin = tuple(str(v) for v in at)
        if op:
            f.operation = op
        d.add_feature(f)
    d.rebuild()
    return d.save(os.path.join(WORK, name + ".icpart"))


plate = part("Plate", "", ("box", 120, 70, 10, (0, 0, 0), None),
             ("cylinder", 6, 40, 0, (25, 35, -5), CUT))
arm = part("Arm", "", ("box", 100, 24, 8, (0, 0, 0), None),
           ("cylinder", 6, 40, 0, (12, 12, -5), CUT))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
one, two = asm.place(plate), asm.place(arm)
one.grounded, two.grounded = True, False
two.placement.position = [20.0, 110.0, 30.0]
asm.save(asm.path)

win = MainWindow()
win.resize(1400, 900)
win.show()
win.open_path(asm.path)
settle(700)
ui, doc = win.assembly_ui, win.assembly
one, two = doc.occurrences
win.viewport.set_view("iso")
win.viewport.fit_all()
settle(300)

print("a hinge, in two clicks")
win._shortcut_actions["joint"].trigger()
settle(300)
dialog = win._active_dialog if getattr(win, "_active_dialog", None) \
    else ui.dialog
check("J opens the window, on a hinge", type(dialog).__name__
      == "JointDialog" and dialog.kind.value() == c3.HINGE, dialog)
check("and it says what to click", "round hole" in dialog.status.text(),
      dialog.status.text())
check("nothing to add yet", not dialog.ok_button.isEnabled())
# the rim nearest the eye of each hole's far wall


def rim(centre, r, z):
    """On the wall of the hole, the side that shows from here."""
    away = np.array((-1.0, 1.0)) / np.sqrt(2)
    return (centre[0] + away[0] * r, centre[1] + away[1] * r, z)


click(rim((32, 122), 6, 36.5))
check("the arm's hole is taken", dialog.constraint.a.valid
      and dialog.constraint.a.occurrence == two.id
      and dialog.constraint.a.frame.kind in c3.AXIAL,
      (dialog.constraint.a.occurrence, dialog.constraint.a.frame))
check("and it asks for the other part", "other part" in
      dialog.status.text(), dialog.status.text())
click(rim((25, 35), 6, 8.5))
check("the plate's hole is taken", dialog.constraint.b.valid
      and dialog.constraint.b.occurrence == one.id, dialog.status.text())
check("the arm came over", abs(two.placement.position[0]
                               + 12 - 25) < 40 and
      doc.last_report.ok and dialog.ok_button.isEnabled(),
      (two.placement.position, dialog.status.text()))
fa, fb = (np.array(doc.world_frame(t).origin) for t in (
    dialog.constraint.a, dialog.constraint.b))
check("hole on hole", np.linalg.norm(fa - fb) < 1e-3, (fa, fb))
check("the right way up", two.placement.matrix()[2, 2] > 0.999)
dialog.gap.set_text("-8")
dialog._changed()
settle()
check("a gap lifts it off", two.placement.position[2] > 9,
      two.placement.position)
check("on top of the plate", abs(two.placement.position[2] - 10) < 0.01,
      two.placement.position)
shot("joint_view")
shot("joint_window", dialog)

print("showing how it moves")
stood = (list(two.placement.position), list(two.placement.rotation))
dialog.show_motion()
far = 0.0
for _ in range(60):
    settle(40)
    now = asmtools.present_value(doc, dialog.constraint)
    far = max(far, abs(now))
    if dialog._timer is None:
        break
check("it swings", far > 20, far)
check("and stands where it stood", dialog._timer is None and np.allclose(
    stood[0], two.placement.position) and np.allclose(
        stood[1], two.placement.rotation))

print("held at an angle, then let go again")
dialog.loose.setChecked(False)
settle()
check("held where it was, nothing jumps", abs(float(dialog.offset.text()))
      < 0.01 and np.allclose(stood[0], two.placement.position, atol=1e-3),
      dialog.offset.text())
dialog.offset.set_text("90")
dialog._changed()
settle()
check("90 turns it", abs(asmtools.present_value(doc, dialog.constraint)
                         - 90) < 0.01)
dialog.loose.setChecked(True)
dialog.limits["low"][0].setChecked(True)
dialog.limits["high"][0].setChecked(True)
dialog.limits["low"][1].set_text("-45")
dialog.limits["high"][1].set_text("120")
dialog._changed()
settle()
dialog.commit()
settle(300)
joint = doc.constraints[0]
check("kept with its stops", joint.kind == c3.HINGE and joint.loose
      and joint.low == "-45" and joint.high == "120", joint.to_dict())
names = [i.text(0) for i in ui.browser._iter_items()]
check("in the tree by name", any("Hinge:1" in n for n in names), names)

print("changed afterwards")
ui.edit_constraint(joint.id)
settle(300)
dialog = win._active_dialog if getattr(win, "_active_dialog", None) \
    else ui.dialog
check("the same window opens on it", type(dialog).__name__ == "JointDialog"
      and dialog.windowTitle() == "Edit Joint"
      and dialog.limits["high"][1].text() == "120"
      and not dialog.apply_button.isVisible(), dialog.windowTitle())
dialog.kind.set_value(c3.SLIDER)
dialog._kind_changed(c3.SLIDER)
settle()
check("another kind drops the stops of the old one", joint.kind == c3.SLIDER
      and not joint.low and doc.last_report.ok, joint.to_dict())
dialog.cancel()
settle(300)
joint = doc.constraints[0]
check("cancel puts it back", joint.kind == c3.HINGE and joint.high == "120",
      joint.to_dict())

print("Drive takes it too")
from inventcraft.ui.asm_forms import DriveDialog  # noqa: E402
drive = DriveDialog(ui.tools, joint.id)
check("in degrees, from where it stands", drive.start.unit == "deg"
      and abs(float(drive.start.text())
              - asmtools.present_value(doc, joint)) < 0.01,
      (drive.start.unit, drive.start.text()))
drive.close()

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
