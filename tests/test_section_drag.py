"""Section View: press on a face and drag into the part, one gesture
(run hidden)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_triad_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import features as F, kernel  # noqa: E402
from inventcraft.core.features import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
win.new_document(prompt=False)
win.new_primitive("box")
d = win._active_dialog
d.a.set_text("60")
d.b.set_text("40")
d.c.set_text("20")
d.commit()
pump()
win.viewport.fit_all()
pump()

vp = win.viewport
vp.set_view("iso")
vp.fit_all()
pump(10)
win.section_btn.setChecked(True)
pump(10)
check("waiting for a face", win._section_pick)
x, y = vp.project((30.0, 20.0, 20.0))       # the top face's middle
g = vp.grabber(x, y)
check("a press on the top face starts the cut", g is not None
      and win._section is not None and not win._section_pick)
check("and the drag at once", getattr(win, "_section_dragging", False))
# drag down the screen: into the part
x2, y2 = vp.project((30.0, 20.0, 12.0))
g.move(x2, y2)
pump()
g.finish()
pump()
off = win.section_bar.offset
check("the cut followed the drag about 8 in", abs(abs(off) - 8.0) < 1.5,
      off)
check("the drag ended", not getattr(win, "_section_dragging", False))
win.section_btn.setChecked(False)
pump()
check("its press handler handed back", getattr(vp.grabber, "__name__", "")
      != "_section_grab")

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
