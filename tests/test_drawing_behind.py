"""A drawing never shows old lines without a word.

Building a conveyor by hand: the base plate was opened and made longer, the
assembly took it, and the drawing of the assembly went on showing the old
plate with Update greyed out.  A sheet has to notice every change of what
it draws, whoever took it first: a part opened in a tab after the sheet was
drawn, an assembly saved, and files changed while the drawing was closed.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import hlr                                         # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_behind_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=150):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


def width():
    win.drawing_ui.refine_now(120)
    settle(60)
    return round(win.drawing.active().views[0].projection.width, 2)


def drawing_of(path, name):
    win.new_drawing(prompt=False)
    settle()
    win.drawing.path = os.path.join(WORK, name)
    win.save_document()
    d, u = hlr.ORIENTATIONS["front"]
    win.drawing_ui.create_views({"path": path, "scale": 1.0, "name": "Front"},
                                d, u, 120.0, 150.0, [])
    settle()
    win.save_document()
    return win.session.active


def length(entry, value):
    win.activate(entry)
    settle(60)
    win.document.features[0].a = str(value)
    win.document.modified = True
    win.rebuild()
    settle(60)


def close_all():
    for entry in list(win.session.documents):
        entry.document.modified = False
        win.close_key(entry.key)
        settle(40)


part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
part.rebuild()
BLOCK = part.save(os.path.join(WORK, "Block"))
two = AssemblyDocument()
two.path = os.path.join(WORK, "Two.icasm")
two.add_component(BLOCK)
two.add_component(BLOCK)
TWO = two.save(two.path)

print("a part opened after the sheets were drawn, its change taken by the "
      "assembly first")
win.open_path(TWO)
settle()
assembly = win.session.active
sheet = drawing_of(TWO, "Two.icdraw")
alone = drawing_of(BLOCK, "Block.icdraw")
check("both are drawn 40 long", width() == 40.0, width())
win.open_path(BLOCK)
settle()
block = win.session.active
check("opening the part puts neither behind",
      not win.session.is_stale(sheet) and not win.session.is_stale(alone))
length(block, 70)
win.activate(assembly)
settle()
check("the assembly has it, the sheets know they are behind",
      win.session.is_stale(sheet) and win.session.is_stale(alone))
win.activate(sheet)
settle()
check("the drawing of the assembly is 70 long", width() == 70.0, width())
check("and up to date", not win.session.is_stale(sheet)
      and not win.qat_update.isEnabled())
win.activate(alone)
settle()
check("so is the drawing of the part", width() == 70.0, width())

print("a part moved in the assembly")
win.activate(assembly)
settle()
win.assembly.occurrences[-1].placement.position = [100.0, 0.0, 0.0]
win.assembly.modified = True
win.rebuild()
win.save_document()
settle()
check("saved, the sheet is behind", win.session.is_stale(sheet))
check("and not the one of the part", not win.session.is_stale(alone))
win.activate(sheet)
settle()
check("the drawing has it where it is", width() == 170.0, width())
check("and that is all there was", not win.session.is_stale(sheet))

close_all()
print("\n" + ("ALL PASS" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
