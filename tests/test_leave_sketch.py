"""A document saved or closed with a sketch being edited: the sketch is
finished first, once told to, and the file has the whole part in it.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

from inventcraft.core import prefs                                  # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import ExtrudeFeature                # noqa: E402
from inventcraft.ui import leave_sketch                             # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
app.processEvents()
path = os.path.join(tempfile.mkdtemp(), "part.icpart")
stored = []
prefs.Preferences.save = lambda self, path="": stored.append(
    self.ask_leaving_sketch)
prefs.prefs().ask_leaving_sketch = True
asked = []
answer = {"ok": False, "how": leave_sketch.ALWAYS}


def reply(dialog):
    asked.append(dialog)
    dialog.how_often.setCurrentIndex(
        dialog.how_often.findData(answer["how"]))
    return QtWidgets.QDialog.Accepted if answer["ok"] \
        else QtWidgets.QDialog.Rejected


leave_sketch.LeaveSketchDialog.exec = reply
QtWidgets.QMessageBox.question = staticmethod(
    lambda *a, **k: QtWidgets.QMessageBox.Discard)

win.start_sketch_on_plane("XY")
win.editor.sketch.add_rectangle((0, 0), (20, 10))
win.editor.solve()
win.finish_sketch()
sketch = win.document.features[0]
body = ExtrudeFeature(sketch_id=sketch.id, distance="5")
win.document.add_feature(body)
win.document.rebuild()
win.document.path = path
check("saved with no sketch open, nothing is asked",
      win.save_document() and not asked)

win.edit_sketch(sketch.id)
win.document.modified = True
check("told no, it is not saved and the sketch stays",
      not win.save_document() and len(asked) == 1 and win.editor.active)
answer["ok"] = True
check("told yes, the sketch is finished and it is saved",
      win.save_document() and len(asked) == 2 and not win.editor.active)
again = Document.load(path)
check("with nothing after the sketch left out",
      again.rollback_index is None and len(again.features) == 2,
      again.rollback_index)

win.edit_sketch(sketch.id)
answer.update(ok=False, how=leave_sketch.NEVER)
check("told no, it is not closed either",
      not win.close_entry(win.session.active) and len(win.session) == 1
      and win.editor.active and len(asked) == 3)
check("and how often is kept only with a yes", not stored)
check("nor is the program", not win._confirm_discard()
      and win.editor.active)

answer.update(ok=True, how=leave_sketch.NOT_NOW)
win.save_document()
count = len(asked)
win.edit_sketch(sketch.id)
check("not again this session", win.save_document()
      and len(asked) == count and not win.editor.active and not stored)
leave_sketch.reset()
answer["how"] = leave_sketch.NEVER
win.edit_sketch(sketch.id)
win.save_document()
leave_sketch.reset()
count = len(asked)
win.edit_sketch(sketch.id)
check("never again, kept in the preferences", win.save_document()
      and len(asked) == count and stored == [False], stored)
check("which a file of preferences keeps",
      not prefs.Preferences.from_dict(
          prefs.prefs().to_dict()).ask_leaving_sketch
      and prefs.Preferences.from_dict({}).ask_leaving_sketch)
win.edit_sketch(sketch.id)
check("and closing finishes it by itself",
      win.close_entry(win.session.active) and len(win.session) == 0)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
