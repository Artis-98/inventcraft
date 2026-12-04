"""The assembly tree's marks (GitHub #34), as Inventor's:

* a grounded component wears a pin on its icon, not the word "grounded";
* a free one has a dot in front: filled when its constraints leave it no
  motion, hollow while it can still move;
* Place Grounded at Origin sets each part on the assembly's origin,
  grounded.
"""
import os
import shutil
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.ui import assembly_browser                           # noqa: E402
from inventcraft.ui.main_window import MainWindow                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_marks_")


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


def rows(tree):
    out = {}
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value():
        item = it.value()
        if item.data(0, assembly_browser.ROLE_KIND) == "occurrence":
            out[item.data(0, assembly_browser.ROLE_ID)] = item
        it += 1
    return out


cart = os.path.join(WORK, "cart")
shutil.copytree(os.path.join(REPO, "examples", "weld-cart"), cart)
win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(os.path.join(cart, "Welding Cart.icasm"))
settle(3000)
asm = win.assembly
tree = win.assembly_ui.browser

print("the marks")
started = time.perf_counter()
tree.refresh()
took = time.perf_counter() - started
check("the tree still fills quickly", took < 1.0, took)
items = rows(tree)
dof = asm.freedom().dof
grounded = [o for o in asm.occurrences if o.grounded]
check("there is a grounded part to look at", bool(grounded))
for o in grounded:
    item = items[o.id]
    check("%s: no word, no dot" % o.label,
          "grounded" not in item.text(0)
          and item.data(0, assembly_browser.ROLE_FREEDOM) in (None, "ground"))
free = [o for o in asm.occurrences if not o.grounded and o.id in dof]
check("there are free parts to look at", bool(free))
for o in free:
    want = "full" if dof[o.id] == 0 else "free"
    check("%s: %s" % (o.label, want),
          items[o.id].data(0, assembly_browser.ROLE_FREEDOM) == want,
          items[o.id].data(0, assembly_browser.ROLE_FREEDOM))

print("a part let go")
loose = free[0]
for c in list(asm.constraints):
    if c.uses(loose.id):
        asm.constraints.remove(c)
win.assembly_ui.rebuild()
settle(800)
item = rows(tree)[loose.id]
check("its dot goes hollow",
      item.data(0, assembly_browser.ROLE_FREEDOM) == "free")
check("and the tip says how free", "6 of 6" in item.toolTip(0),
      item.toolTip(0))

print("Place Grounded at Origin")
part = next(os.path.join(cart, f) for f in sorted(os.listdir(cart))
            if f.endswith(".icpart"))
before = len(asm.occurrences)
QtWidgets.QFileDialog.getOpenFileNames = staticmethod(
    lambda *a, **k: ([part], ""))
win._place_chosen("origin")
settle(1500)
new = asm.occurrences[-1]
check("placed", len(asm.occurrences) == before + 1)
check("on the origin", all(abs(v) < 1e-12 for v in new.placement.position)
      and all(abs(v) < 1e-12 for v in new.placement.rotation),
      new.placement)
check("grounded", new.grounded)
check("with its pin and no dot",
      rows(tree)[new.id].data(0, assembly_browser.ROLE_FREEDOM)
      in (None, "ground"))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
