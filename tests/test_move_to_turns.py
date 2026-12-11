"""Move To's turns (GitHub #50): turning about Z and then about Y turns
the part about Z and then about Y, from where it sat, rather than one
turn about a slanted axis; and Cancel puts it back."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui import assembly_ui as aui                            # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


W = tempfile.mkdtemp(prefix="ic_move_to_")
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
d.rebuild()
BOX = d.save(os.path.join(W, "battery"))
asm = AssemblyDocument()
asm.path = os.path.join(W, "Pack.icasm")
asm.save(asm.path)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(400)
win.open_path(asm.path)
settle(300)
ui = win.assembly_ui
ui.place_library_file(BOX)
settle(300)
occ = win.assembly.occurrences[0]
occ.grounded = True


def extents():
    # by id: Cancel puts the assembly back from a copy, so the component
    # held from before is not the one on screen any more
    now = win.assembly.occurrence(occ.id)
    b = kernel.bounding_box(now.placed())
    return tuple(round(b[i + 3] - b[i], 3) for i in range(3))


check("40 x 30 x 10 to start", extents() == (40.0, 30.0, 10.0), extents())
dialog = aui.PlacementDialog(ui, occ)
dialog.show()
settle(100)


def turn(index, degrees):
    dialog.fields[3 + index].set_text(str(degrees))
    dialog._changed()
    settle(60)


turn(2, 90)
check("Z 90: turned flat, 30 x 40 x 10", extents() == (30.0, 40.0, 10.0),
      extents())
turn(1, 90)
check("then Y 90: stood on its side, 10 x 40 x 30",
      extents() == (10.0, 40.0, 30.0), extents())
turn(0, 90)
check("then X 90: 10 x 30 x 40", extents() == (10.0, 30.0, 40.0), extents())
turn(0, 0)
check("X back to 0 undoes just that turn", extents() == (10.0, 40.0, 30.0),
      extents())
dialog.cancel()
settle(100)
check("Cancel puts it back as it was", extents() == (40.0, 30.0, 10.0),
      extents())

print("opened again on a turned part, the boxes start at 0")
occ = win.assembly.occurrence(occ.id)
occ.placement.rotation = [0.0, 0.0, 1.5707963267948966]
dialog = aui.PlacementDialog(ui, occ)
check("all three turns read 0",
      all(abs(f.value()) < 1e-9 for f in dialog.fields[3:]),
      [f.value() for f in dialog.fields[3:]])
dialog.cancel()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
