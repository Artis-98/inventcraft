"""Local Update and the way back into an assembly (GitHub #57): a part
edited in its own tab reaches an assembly that holds it inside a
sub-assembly, and a part saved from somewhere else, not open here, lights
Local Update and comes in with it."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


W = tempfile.mkdtemp(prefix="ic_local_update_")
d = Document()
d.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
d.rebuild()
BOX = d.save(os.path.join(W, "box"))
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
settle(400)
sub = AssemblyDocument()
sub.path = os.path.join(W, "Sub.icasm")
sub.save(sub.path)
win.open_path(sub.path)
settle(300)
win.assembly_ui.place_library_file(BOX)
settle(300)
win.assembly.save(sub.path)
win.close_entry(win.session.active)
settle(200)
top = AssemblyDocument()
top.path = os.path.join(W, "Top.icasm")
top.save(top.path)
win.open_path(top.path)
settle(300)
win.assembly_ui.place_library_file(sub.path)
settle(500)
win.assembly.save(top.path)
top_entry = win.session.active


def length():
    box = kernel.bounding_box(win.assembly.shape)
    return round(box[3] - box[0], 1)


check("the top assembly shows the box", length() == 40.0, length())

print("edited in its own tab, two levels down")
win.open_path(BOX)
settle(400)
f = win.document.features[0]
win.document.push_undo()
f.a = "80"
win.rebuild()
settle(200)
win.document.save(BOX)
win.activate(top_entry)
settle(500)
check("the edit is in the top assembly on the way back", length() == 80.0,
      length())

print("saved from elsewhere, not open here")
part_entry = win.session.by_path(BOX)
win.close_entry(part_entry)
settle(300)
win.activate(top_entry)
settle(300)
check("nothing to update yet", not win.qat_update.isEnabled())
other = Document.load(BOX)
other.features[0].a = "120"
other.rebuild()
time.sleep(1.1)              # a new time on the file, on any file system
other.save(BOX)
win._sync_update_button()
check("Local Update lights up", win.qat_update.isEnabled())
check("and says which file", "box" in win.qat_update.toolTip(),
      win.qat_update.toolTip())
win.local_update()
settle(500)
check("Local Update brings it in", length() == 120.0, length())
check("and goes out again", not win.qat_update.isEnabled())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
