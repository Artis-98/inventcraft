"""The first Save of a new document asks where, for every kind.

A drawing knows a place to offer, under a name that is a command of an
assembly: a new assembly could not be saved at all, only an error came.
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
folder = tempfile.mkdtemp(prefix="ic_first_")
asked = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def ask(_parent=None, _title="", start="", _filter="", *_a, **_k):
    if not isinstance(start, str):
        raise TypeError("asked to start at %r" % (start,))
    asked.append(start)
    return os.path.join(folder, "Mine" + os.path.splitext(start)[1]), ""


QtWidgets.QFileDialog.getSaveFileName = staticmethod(ask)


def first(kind, make, ending):
    make()
    for _ in range(5):
        app.processEvents()
    del asked[:]
    try:
        got = win.save_document()
    except Exception as exc:                            # noqa: BLE001
        check("a new %s is saved" % kind, False, exc)
        return
    path = os.path.join(folder, "Mine" + ending)
    check("a new %s is saved" % kind, bool(got) and os.path.isfile(path),
          (got, os.listdir(folder)))
    check("  asked once, with a name to start from", len(asked) == 1
          and asked[0].endswith(ending), asked)
    win.save_document()
    check("  and not again", len(asked) == 1, asked)


def part():
    win.new_document(prompt=False)
    win.document.add_feature(PrimitiveFeature(kind="box", a="6", b="4",
                                              c="2"))
    win.rebuild()


first("part", part, ".icpart")
first("assembly", lambda: win.new_assembly(prompt=False), ".icasm")
first("drawing", lambda: win.new_drawing(prompt=False), ".icdraw")

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
