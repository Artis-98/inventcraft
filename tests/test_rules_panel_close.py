"""The icLogic panel, opened by itself on a file whose code is not yet
allowed, goes when that file is closed and Home is in front, and when a
file with no code comes to the front; opened by hand, it stays."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import rules as core_rules                         # noqa: E402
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


work = tempfile.mkdtemp(prefix="ic_rules_panel_")
coded = Document()
coded.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
coded.rules.add("Grow", "pass").on_open = True
coded.rebuild()
coded_path = coded.save(os.path.join(work, "With rules"))
plain = Document()
plain.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
plain.rebuild()
plain_path = plain.save(os.path.join(work, "Plain"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(300)
win.open_path(coded_path)
settle(500)
check("a file with code not yet allowed opens the panel by itself",
      win.rules_dock.isVisible())
win.open_path(plain_path)
settle(400)
check("a file with no code in front: it goes", not win.rules_dock.isVisible())

win.open_path(coded_path)
settle(400)
win.show_rules()
win.show_start_page()
settle(200)
check("Home in front: it goes", not win.rules_dock.isVisible())

win.open_path(plain_path)
settle(300)
win.show_rules()
win.open_path(coded_path)
settle(300)
win.open_path(plain_path)
settle(300)
check("opened by hand, it stays", win.rules_dock.isVisible())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
