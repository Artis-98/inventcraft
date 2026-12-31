"""A STEP file or a ZIP dropped on an assembly: placed where it is let go
of, kept beside the assembly, and a ZIP that means harm is not believed
(run hidden)."""
import os
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import dropped, fileio, kernel                # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def refused(what):
    try:
        what()
    except dropped.DropError as exc:
        return str(exc)
    return ""


root = tempfile.mkdtemp(prefix="ic_drop_step_")
downloads, work = (os.path.join(root, n) for n in ("downloads", "work"))
os.makedirs(downloads)
os.makedirs(work)


def block(size):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=str(size), b=str(size),
                                     c=str(size)))
    doc.rebuild()
    return doc


step = os.path.join(downloads, "Valve 12.step")
fileio.write_step(block(20).shape, step)
part = block(10).save(os.path.join(downloads, "Own.icpart"))


def packed(name, entries):
    path = os.path.join(downloads, name)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for inside, source in entries:
            if isinstance(source, bytes):
                z.writestr(inside, source)
            else:
                z.write(source, inside)
    return path


# ------------------------------------------------------ what is in a ZIP
good = packed("Supplier.zip", [("cad/Valve 12.step", step),
                               ("cad/Valve 12.igs", b"same part"),
                               ("cad/readme.pdf", b"words"),
                               ("setup.exe", b"MZ")])
out = os.path.join(root, "out")
files = dropped.unpack(good, out)
check("only the CAD files come out", sorted(
    os.path.basename(f) for f in files) == ["Valve 12.igs", "Valve 12.step"]
    and sum(len(f) for _r, _d, f in os.walk(out)) == 2, files)
check("one part, though it is there as STEP and as IGES",
      [os.path.basename(f) for f in dropped.to_place(files)]
      == ["Valve 12.step"])
check("the same ZIP again is the folder there already",
      dropped.unpack(good, out) == files and os.listdir(out) == ["Supplier"])
with open(files[0], "ab") as f:
    f.write(b"x")
check("changed since, it gets a new one", dropped.unpack(good, out) != files
      and sorted(os.listdir(out)) == ["Supplier", "Supplier (2)"])

bad = packed("Bad.zip", [
    ("../../escaped.step", b"x"), ("/abs.step", b"x"),
    ("C:/drive.step", b"x"), ("..\\back.step", b"x"), ("a/../up.step", b"x"),
    ("nul.step", b"x"), ("fine.step:stream.step", b"x")])
there = {os.path.join(r, n) for r, d, f in os.walk(root) for n in d + f}
check("no name leads out of the folder",
      "no part" in refused(lambda: dropped.unpack(bad, out)).lower())
check("  and nothing was written", there == {
    os.path.join(r, n) for r, d, f in os.walk(root) for n in d + f})
check("nothing for us in it", refused(lambda: dropped.unpack(
    packed("Docs.zip", [("a.pdf", b"x")]), out)) != "")
junk = os.path.join(downloads, "Junk.zip")
with open(junk, "wb") as f:
    f.write(b"no zip at all")
check("no ZIP at all", refused(lambda: dropped.unpack(junk, out)) != "")
most, dropped.MOST_BYTES = dropped.MOST_BYTES, 5000
big = packed("Big.zip", [("big.step", b"0" * 100000)])
check("too big by what it says", "big" in refused(
    lambda: dropped.unpack(big, out)))
# one that lies about its size: the directory says 10 bytes
data = open(big, "rb").read()
with open(big, "wb") as f:
    f.write(data.replace((100000).to_bytes(4, "little"),
                         (10).to_bytes(4, "little")))
check("too big though it says otherwise",
      refused(lambda: dropped.unpack(big, out)) != "")
check("  and no half of it is left", not os.path.exists(
    os.path.join(out, "Big")))
dropped.MOST_BYTES = most

# --------------------------------------------------------- on the window
said = []
for kind in ("warning", "information"):
    setattr(QtWidgets.QMessageBox, kind,
            staticmethod(lambda *a, **k: said.append(a[2])))
win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.new_assembly(prompt=False)
pump()
view, ui = win.viewport, win.assembly_ui


def drag(paths, at=None):
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(p) for p in paths])
    at = at if at is not None else view.rect().center()
    enter = QtGui.QDragEnterEvent(at, QtCore.Qt.CopyAction, mime,
                                  QtCore.Qt.LeftButton, QtCore.Qt.NoModifier)
    enter.ignore()
    app.sendEvent(view, enter)
    if enter.isAccepted():
        app.sendEvent(view, QtGui.QDropEvent(
            QtCore.QPointF(at), QtCore.Qt.CopyAction, mime,
            QtCore.Qt.LeftButton, QtCore.Qt.NoModifier))
        pump(20)
    return enter.isAccepted()


home = ui.library_folder
ui.library_folder = lambda: ""
drag([step])
check("nowhere to keep it: it says to save first", said
      and "Save the assembly" in said[-1]
      and not win.assembly.occurrences, said)
ui.library_folder = home
said.clear()
win.assembly.save(os.path.join(work, "Machine.icasm"))
drag([part])
spot = QtCore.QPoint(int(view.width() * 0.7), int(view.height() * 0.35))
check("a STEP file is taken", drag([step], spot)
      and len(win.assembly.occurrences) == 2, said)
b = kernel.bounding_box(win.assembly.occurrences[1].placed())
x, y = view.project(tuple((b[i] + b[i + 3]) / 2.0 for i in range(3)))
check("  and lies where it was let go of",
      abs(x - spot.x()) <= 2 and abs(y - spot.y()) <= 2, (x, y, spot))
check("  its size as in the file", abs(b[3] - b[0] - 20) < 1e-3, b)
library = os.path.join(work, "Library")
check("  kept beside the assembly", sorted(os.listdir(library))
      == ["Valve 12.icpart", "Valve 12.step"], os.listdir(library))
drag([step])
check("again: the same part", sorted(os.listdir(library))
      == ["Valve 12.icpart", "Valve 12.step"]
      and len(win.assembly.occurrences) == 3, os.listdir(library))
win.undo()
pump()
check("one Undo takes one drop back", len(win.assembly.occurrences) == 2)

shutil.rmtree(os.path.join(library))
drag([good])
check("a ZIP is taken, for the part in it", len(
    win.assembly.occurrences) == 3 and os.path.exists(os.path.join(
        library, "Supplier", "cad", "Valve 12.step")), said)
drag([bad])
check("a bad one says why", len(win.assembly.occurrences) == 3
      and "Bad.zip" in said[-1], said)
shutil.rmtree(downloads)
held = Document.load(os.path.join(library, "Valve 12.icpart"))
held.rebuild()
check("the downloads tidied away, the part is still whole",
      held.shape is not None and abs(kernel.volume(held.shape) - 8000) < 1,
      held)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
