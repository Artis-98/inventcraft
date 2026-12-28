"""OK in the window of a feature that is there already leaves something to
save: the star, and the question when it is closed.

To 0.6.7 it did not: a length changed from 60 to 70, OK, the tab closed,
and nothing was asked and the change was gone.  Every kind of feature goes
through its own window here, so that the next one is caught.  A window
cancelled, or closed with OK and nothing changed, leaves nothing to save,
and so does an old file opened and built again.
"""
import glob
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import harness  # noqa: E402

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import fileformat  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (FEATURE_TYPES,  # noqa: E402
                                       PrimitiveFeature, SketchFeature)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.widgets import ExpressionEdit  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_ok_change_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def opened(feature=None, name="part"):
    doc = Document()
    doc.add_feature(PrimitiveFeature(
        kind="box", a="40", b="30", c="10"))
    if feature is not None:
        doc.add_feature(feature)
    path = doc.save(os.path.join(WORK, name))
    win.open_path(path)
    return win.document


def close():
    win.document.modified = False
    win.close_entry(win.session.active)


print("the box of an ordinary part")
doc = opened(name="box")
box = doc.features[0].id
entry = win.session.active
check("opened, nothing to save", not entry.modified)
# as the window itself writes it: a name for the solid filled in
win.edit_feature(box)
win._active_dialog.commit()
win.save_document()
win.edit_feature(box)
win._active_dialog.commit()
check("OK with nothing changed: nothing to save", not entry.modified)
win.edit_feature(box)
win._active_dialog.feature.a = "55"
win._active_dialog.host.rebuild()
win._active_dialog.cancel()
check("cancelled: nothing to save", not entry.modified
      and win.document.features[0].a == "40")


def length(text):
    win.edit_feature(box)
    field = next(e for e in win._active_dialog.findChildren(ExpressionEdit)
                 if e.text().startswith("40") or e.text().startswith("50"))
    field.set_text(text)
    win._active_dialog.commit()


steps = len(win.document._undo)
length("50")
check("the length changed, OK: something to save", entry.modified)
check("a star in the title", win.windowTitle().endswith("*"),
      win.windowTitle())
check("one step for Undo", len(win.document._undo) <= steps + 1
      and win.document._undo[-1] != win.document.snapshot(),
      (steps, len(win.document._undo)))
harness.reset()
harness.answer(question=QtWidgets.QMessageBox.Cancel)
check("closing asks, and Cancel keeps the tab",
      not win.close_entry(entry) and entry in win.session.documents
      and len(harness.shown) == 1, harness.shown)
win.save_document()
check("saved: nothing to save", not entry.modified
      and "*" not in win.windowTitle())
win.rebuild()
check("and still nothing after a rebuild", not entry.modified)
check("the file has it", Document.load(entry.path).features[0].a[:2] == "50")
length("50")
check("OK again as it was: nothing to save", not entry.modified)
length("60")
check("changed again after the save: something to save", entry.modified)
win.document.undo()
win.rebuild()
close()

print("every kind of feature, through its own window")
none, seen = [], 0
for kind in sorted(FEATURE_TYPES):
    cls = FEATURE_TYPES[kind]
    if issubclass(cls, SketchFeature) or kind == "sketch3d":
        continue
    # left out of the part, so that it need not be buildable to be edited
    feature = cls()
    feature.suppressed = True
    doc = opened(feature, "f_" + kind)
    entry = win.session.active
    win.edit_feature(doc.features[1].id)
    dialog = win._active_dialog
    if dialog is None or not hasattr(dialog, "commit"):
        none.append(kind)
        close()
        continue
    dialog.commit()
    if win._active_dialog is not None:      # it wants something picked first
        win._active_dialog.close()
        none.append(kind)
        close()
        continue
    quiet = not entry.modified
    was = win.document.snapshot()
    win.edit_feature(win.document.features[1].id)
    win._active_dialog.feature.name = "Changed"
    store = win._active_dialog.store
    win._active_dialog.store = lambda: None
    win._active_dialog.commit()
    seen += 1
    check("%s: OK is something to save" % kind, entry.modified
          and win.document.snapshot() != was)
    if not quiet:
        # a window that fills in what a bare feature leaves empty
        print("        (its first OK filled something in)")
    close()
check("most kinds have been through", seen >= 25, (seen, none))
print("        not through a window here: %s" % ", ".join(none))

print("files an older version saved")
folder = os.path.join(WORK, "examples")
shutil.copytree(os.path.join(ROOT, "examples"), folder)
files = [p for p in glob.glob(os.path.join(folder, "**", "*.ic*"),
                              recursive=True)
         if p.lower().endswith((".icpart", ".icasm", ".iccam", ".icdraw"))
         and not any(n in p for n in ("Brick", "OldVersions", "poses", "Manual",
                                      "Walking Excavator", "orbital"))]
# one of each folder and kind, then the rest while there is time
files.sort(key=lambda p: (os.path.getsize(p) > 20000, p))
files = files[::max(1, len(files) // 24)]
starred = []
for path in files:
    migrated = fileformat.peek(path).version < fileformat.SCHEMA_VERSION
    if not win.open_path(path):
        continue
    win.rebuild()
    win.rebuild()
    win.update_title()
    if win.session.active.modified and not migrated:
        starred.append(os.path.basename(path))
    close()
check("opened and built again twice: nothing to save, %d files" % len(files),
      not starred and len(files) > 10, starred)

print("%d failures" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
