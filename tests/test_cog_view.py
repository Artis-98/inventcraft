"""View, Centre of Gravity: on, kept, and moving with the part (run
hidden)."""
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

from inventcraft.core import prefs as P  # noqa: E402
win.cog_btn.setChecked(True)
pump(10)
check("the switch is kept", P.prefs().show_cog is True)
check("a CG mark is drawn", len(win._cog_drawn) >= 5)
at = win.cog()
check("at the box's middle", at and abs(at[0] - 30) < 1e-6
      and abs(at[2] - 10) < 1e-6, at)
# a change: the box made taller, the mark follows
f = win.document.features[-1]
f.c = "40"
win.rebuild()
pump(10)
at2 = win.cog()
check("it moves when the part changes", at2 and abs(at2[2] - 20) < 1e-6,
      at2)
check("and is still drawn", len(win._cog_drawn) >= 5)
win.cog_btn.setChecked(False)
pump()
check("off takes it away", not win._cog_drawn
      and P.prefs().show_cog is False)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
