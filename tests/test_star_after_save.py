"""Saved and changed again before the star was looked at: it comes back.

The watch looks three times a second and does nothing while all stands as
it did.  It remembered that the document was marked, not that saving had
taken the star off since, so a change within the same third of a second by
a command that does not write the title never showed one.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win._star_watch.stop()          # looked at by hand, at the worst moments


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def change(size):
    """As a command does that marks its document and no more."""
    box.a = str(size)
    doc.modified = True


def star():
    return win.windowTitle().endswith(" *")


path = os.path.join(tempfile.mkdtemp(prefix="ic_star_"), "Block.icpart")
win.new_document(prompt=False)
app.processEvents()
doc = win.document
box = PrimitiveFeature(kind="box", a="60", b="40", c="12")
doc.add_feature(box)
win.rebuild()
doc.save(path)
win._update_title()
for turn in (1, 2):
    change(60 + 10 * turn)
    win._keep_star_right()
    check("a change is seen, %d" % turn, star(), win.windowTitle())
    doc.save(path)
    win._update_title()
    check("saving takes the star off, %d" % turn, not star(),
          win.windowTitle())
    change(65 + 10 * turn)      # and no look in between
    win._keep_star_right()
    check("changed again at once: it is back, %d" % turn, star(),
          win.windowTitle())
    doc.save(path)
    win._update_title()

doc.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
