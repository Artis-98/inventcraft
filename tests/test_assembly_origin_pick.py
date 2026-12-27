"""A placed part's origin planes and axes as constraint references, picked
in the view (GitHub #33), as Inventor does once they are made visible:

* right-click a part's origin plane or axis in the tree, Visible: it stays
  in the view where the part sits, labelled with the part;
* Visible on the part's Origin folder shows all six, and hides them again;
* while a constraint is being made, clicking one in the view picks it,
  the same pick as clicking its row in the tree.
"""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.core.constraints3d import MATE                      # noqa: E402
from inventcraft.ui.main_window import MainWindow                    # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=600):
    clock = QtCore.QElapsedTimer()
    clock.start()
    while clock.elapsed() < ms:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(os.path.join(REPO, "examples", "weld-cart",
                           "Welding Cart.icasm"))
settle(3000)
ctrl = win.assembly_ui
vp = win.viewport
occs = win.assembly.occurrences
a_occ, b_occ = occs[0].id, occs[1].id

print("made visible in the tree")
ctrl.toggle_origin(a_occ, "XY")
ctrl.toggle_origin(b_occ, "Z")
settle()
plane_key, axis_key = "occ:%d:XY" % a_occ, "occ:%d:Z" % b_occ
check("the part's XY plane is in the view", plane_key in vp._plane_display)
check("the other part's Z axis too", axis_key in vp._axis_display)
check("only those", len(vp._plane_display) == 1
      and len(vp._axis_display) == 1,
      (list(vp._plane_display), list(vp._axis_display)))
ais = vp._plane_display[plane_key]
from inventcraft.core import kernel                                   # noqa: E402
centre = kernel.shape_centre(ais.Shape())
origin = occs[0].placement.apply_point((0.0, 0.0, 0.0))
check("where the part sits", max(abs(centre[k] - origin[k])
                                 for k in range(3)) < 1e-6,
      (centre, origin))
ctrl.toggle_origin(a_occ, "")
settle()
check("its Origin folder's Visible hides it again",
      plane_key not in vp._plane_display)
ctrl.toggle_origin(a_occ, "")
settle()
check("and shows all six",
      sum(1 for k in list(vp._plane_display) + list(vp._axis_display)
          if k.startswith("occ:%d:" % a_occ)) == 6)

print("picked in the view for a constraint")
ctrl.constrain(MATE)
settle(800)
dialog = ctrl.dialog
check("constraint dialog open", dialog is not None)


def click(ais_object):
    ctx = vp.context
    ctx.ClearSelected(False)
    ctx.AddOrRemoveSelected(ais_object, True)
    vp.selection_changed.emit()
    settle(300)


click(vp._plane_display["occ:%d:YZ" % a_occ])
ca = dialog.constraint.a
check("clicking the part's YZ plane picks it",
      ca is not None and ca.valid and ca.occurrence == a_occ
      and ca.text == "origin.YZ", getattr(ca, "text", None))
click(vp._axis_display[axis_key])
cb = dialog.constraint.b
check("clicking the other part's Z axis picks that",
      cb is not None and cb.valid and cb.occurrence == b_occ
      and cb.text == "origin.Z", getattr(cb, "text", None))
bare = ctrl.document.occurrence(a_occ)
check("the cart's skeleton has no body to hold", bare.shape is None)
check("and the window says so, instead of giving up on the pick",
      "has no body" in dialog.status.text() and bare.label in
      dialog.status.text() and not dialog.ok_button.isEnabled(),
      dialog.status.text())
dialog.cancel()
settle(300)
check("the shown origins stay after the dialog",
      axis_key in vp._axis_display)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
