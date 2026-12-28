"""The plain way, for every kind of document New File offers.

New, one change, Save, close, open: the change is there.  Then Save As under
another name, and that one opens with it too.  The real window and the real
file dialogs: a timer types the name into them, as a user does, and nothing
else is replaced, so an error in Save shows.

A new assembly could not be saved at all: Save asked it for the place a
drawing offers, which is the name of a command of an assembly.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

from PySide6 import QtCore, QtWidgets  # noqa: E402

# the harness answers every dialog without showing it: here the real ones
# are wanted, so they are kept and put back
_box, _file, _dialog = (QtWidgets.QMessageBox, QtWidgets.QFileDialog,
                        QtWidgets.QDialog)
REAL = [(_file, n, getattr(_file, n)) for n in (
    "getSaveFileName", "getOpenFileName", "getOpenFileNames")]
REAL += [(_box, n, getattr(_box, n)) for n in (
    "information", "question", "warning", "critical")]
REAL += [(_dialog, "exec", _dialog.exec)]

import harness  # noqa: E402,F401

for _owner, _name, _real in REAL:
    setattr(_owner, _name, staticmethod(_real) if _owner is not _dialog
            else _real)
for _owner in (_file, _box):
    _owner.exec = _dialog.exec

from inventcraft.core import fileformat  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
QtCore.QCoreApplication.setAttribute(QtCore.Qt.AA_DontUseNativeDialogs, True)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
folder = tempfile.mkdtemp(prefix="ic_first_")
answers = []            # the file each dialog to come is given
surprises = []          # every other window that asked something


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def answer():
    box = app.activeModalWidget()
    if box is None:
        return
    if isinstance(box, QtWidgets.QFileDialog) and answers:
        box.findChild(QtWidgets.QLineEdit).setText(
            os.path.normpath(answers.pop(0)))
        box.accept()
        return
    said = box.text() if isinstance(box, QtWidgets.QMessageBox) else ""
    surprises.append((type(box).__name__, box.windowTitle(), said))
    box.reject()


timer = QtCore.QTimer()
timer.timeout.connect(answer)
timer.start(150)


def settle():
    for _ in range(5):
        app.processEvents()


def at(name):
    return os.path.join(folder, name)


def done(name, act):
    """``act`` went through: no error, no question, no dialog left over."""
    del surprises[:]
    try:
        act()
        settle()
        wrong = ""
    except Exception as exc:                            # noqa: BLE001
        wrong = "%s: %s" % (type(exc).__name__, exc)
    check(name, not wrong and not surprises and not answers,
          (wrong, surprises, answers))
    del answers[:]


def front():
    return win.session.active.document


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(
        os.path.abspath(b))


def add_box():
    win.document.add_feature(PrimitiveFeature(kind="box", a="60", b="40",
                                              c="3"))
    win.rebuild()


def place_part():
    answers.append(at("part one.icpart"))
    win.assembly_ui.place_component()


def cut_part():
    answers.append(at("part one.icpart"))
    win.cam_ui.add_part()


# name, kind of file, the change, and what shows that it is there
WAYS = [
    ("part", fileformat.PART, add_box,
     lambda d: len(d.features) == 1 and d.shape is not None),
    ("sheet metal", fileformat.PART, lambda: win.convert_to_sheet_metal(),
     lambda d: d.sheet_metal is not None),
    ("assembly", fileformat.ASSEMBLY, place_part,
     lambda d: len(d.occurrences) == 1),
    ("drawing", fileformat.DRAWING, lambda: win.drawing_ui.new_sheet(),
     lambda d: len(d.sheets) == 2),
    ("CAM sheet", fileformat.CAM, cut_part, lambda d: len(d.parts) == 1),
]

check("every kind of file has its way here",
      {w[1] for w in WAYS} == set(fileformat.EXTENSIONS),
      sorted(fileformat.EXTENSIONS))

for name, kind, change, there in WAYS:
    print(name)
    ending = fileformat.extension_for(kind)
    one, two = at(name + " one" + ending), at(name + " two" + ending)
    win._start_new(kind)
    settle()
    check("  new, and empty", not there(front()))
    done("  one change", change)
    check("  the change is there", there(front()))

    answers.append(one)
    done("  Save", win.save_document)
    check("  its file is written", os.path.isfile(one), os.listdir(folder))
    done("  closed without a question",
         lambda: win.close_entry(win.session.active))
    done("  opened", lambda: win.open_path(one))
    check("  the change is in it", win.session.active is not None
          and same(front().path or "", one) and there(front()))

    answers.append(two)
    done("  Save As", lambda: win.save_document(as_new=True))
    check("  both files are there", os.path.isfile(one)
          and os.path.isfile(two), os.listdir(folder))
    done("  closed without a question",
         lambda: win.close_entry(win.session.active))
    done("  the second opened", lambda: win.open_path(two))
    check("  the change is in it too", win.session.active is not None
          and same(front().path or "", two) and there(front()))
    if win.session.active is not None:
        win.session.active.document.modified = False
        win.close_entry(win.session.active)
    settle()

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
