"""Unsaved work after a crash: a window really killed in the middle of it,
in several states, and what the next window brings back."""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
CHILD = sys.argv[1] if len(sys.argv) > 2 else ""
WORK = sys.argv[2] if CHILD else tempfile.mkdtemp(prefix="ic_recover_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import fileformat, recovery  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

PART = os.path.join(WORK, "Plate.icpart")
OTHER = os.path.join(WORK, "Gone.icpart")
ASM = os.path.join(WORK, "Two.icasm")
FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if str(extra) and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def settle(ms=300):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


def child():
    """A window with unsaved work of every kind, waiting to be killed."""
    app = QtWidgets.QApplication(sys.argv)                  # noqa: F841
    win = MainWindow()
    win.show()
    settle()
    if CHILD == "clean":
        win.open_path(PART)
        win.document.params.get("w").expression = "66"
        win.document.modified = True
        win.recovery.tick()
        print("KEPT %d" % len(os.listdir(win.recovery.keeper.folder)))
        win._closing_for_update = True
        win.close()
        os._exit(0)
    win.open_path(PART)
    win.document.push_undo()
    win.document.params.get("w").expression = "90"
    win.document.modified = True
    win.rebuild()
    win.open_path(OTHER)
    win.document.push_undo()
    win.document.params.get("w").expression = "55"
    win.document.modified = True
    win.rebuild()
    win.open_path(ASM)
    win.assembly.push_undo()
    win.assembly.occurrences[1].placement.position = [0.0, 123.0, 0.0]
    win.assembly.modified = True
    win.assembly_ui.rebuild()
    # and a new part, in the middle of drawing its first sketch
    win.new_document(prompt=False)
    from inventcraft.core.features import SketchFeature
    feature = SketchFeature(id=win.document.new_id(), name="Sketch1")
    win.document.features.append(feature)
    win.edit_sketch(feature.id)
    win.editor.sketch.add_line((0, 0), (31, 0)) if hasattr(
        win.editor.sketch, "add_line") else None
    win.recovery.tick()
    print("READY", flush=True)
    settle(60000)


if CHILD:
    child()
    os._exit(0)

h = InProcessHost()
for path in (PART, OTHER):
    d = h.call("new_document", {})["doc"]
    r = h.call("build", {"doc": d, "ops": [
        {"op": "parameter", "name": "w", "value": 40},
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": ["w", 20]}}]},
        {"op": "extrude", "name": "B", "sketch": "$s", "distance": 5}]})
    h.call("save_document", {"doc": d, "path": path})
a = h.call("new_document", {"type": "assembly"})["doc"]
for i in range(2):
    h.call("place_component", {"doc": a, "file": PART,
                               "transform": {"position": [100 * i, 0, 0]}})
h.call("save_document", {"doc": a, "path": ASM})
on_disk = {p: open(p, "rb").read() for p in (PART, OTHER, ASM)}


def run(kind):
    return subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), kind, WORK],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        encoding="utf-8", errors="replace")


print("closed properly")
out = run("clean").communicate(timeout=120)[0]
check("a copy was kept meanwhile", "KEPT" in out, out[-600:])
check("and nothing is left behind", recovery.left_behind() == [])

print("killed")
p = run("work")
said = []
for line in p.stdout:
    said.append(line)
    if "READY" in line:
        break
check("the window was at work", any("READY" in s for s in said),
      "".join(said)[-1500:])
check("its folder is not taken while it runs", recovery.left_behind() == [])
check("and it is seen to be running", recovery.others_running())
p.kill()
p.wait()
# python here is a starter with the real one under it, which ends a moment
# later, and a good moment on a busy computer
until = time.time() + 30
while recovery.others_running() and time.time() < until:
    time.sleep(0.1)
left = recovery.left_behind()
check("four documents were left", len(left) == 4,
      [(i.title, i.path) for i in left])
check("the saved files are as they were",
      all(open(p, "rb").read() == b for p, b in on_disk.items()))
os.remove(OTHER)

app = QtWidgets.QApplication(sys.argv)
from inventcraft.ui import recovery_ui  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1200, 800)
win.show()
settle()
dialog = recovery_ui.RecoveryDialog(win, win.recovery, left)
check("all are offered, ticked", len(dialog.boxes) == 4
      and all(b.isChecked() for b, _i in dialog.boxes))
if len(sys.argv) > 1:
    dialog.show()
    settle()
    dialog.grab().save(os.path.join(sys.argv[1], "recovery.png"))
dialog._open()
settle(600)
check("nothing was refused", not harness.shown, harness.shown)
docs = {(e.path or "new"): e for e in win.session.documents if e.modified}


def of(path):
    return next((e for p, e in docs.items() if p != "new"
                 and os.path.normcase(os.path.abspath(p))
                 == os.path.normcase(os.path.abspath(path))), None)


one = of(PART)
check("the part is back, not saved yet", one is not None and abs(
    one.document.params.get("w").value - 90) < 1e-6)
if one is not None:
    win.activate(one)
    settle()
    from inventcraft.core import kernel  # noqa: E402
    check("and built", abs(kernel.volume(win.document.shape)
                           - 90 * 20 * 5) < 1e-3)
    win.undo()
    check("undo goes back to the file", abs(
        win.document.params.get("w").value - 40) < 1e-6)
    win.redo()
gone = of(OTHER)
check("one whose file has gone is back too", gone is not None and abs(
    gone.document.params.get("w").value - 55) < 1e-6)
two = of(ASM)
check("the assembly, with its part where it was moved",
      two is not None and abs(two.document.occurrences[1].placement
                              .position[1] - 123.0) < 1e-6
      and two.document.occurrences[1].shape is not None)
new = docs.get("new")
check("the part never saved, with the sketch it was in", new is not None
      and len(new.document.features) == 1
      and len(new.document.features[0].sketch.entities) == 1
      and new.document.rollback_index is None,
      new and [f.to_dict() for f in new.document.features])
check("nothing is offered twice", recovery.left_behind() == [])
check("and this window keeps them now", len(win.recovery.keeper.keys) == 4,
      win.recovery.keeper.keys)
if gone is not None:
    win.save_document(entry=gone)
    check("saved, its copy goes", len(win.recovery.keeper.keys) == 3)
    check("and its file is back", fileformat.peek(OTHER).type == "part")

print("things that are not right")
folder = os.path.join(recovery.home(), "20200101-000000-aaaaaa")
os.makedirs(folder)
with open(os.path.join(folder, "tab-1.json"), "w") as f:
    f.write('{"title": "Half", "pa')
state = win.session.documents[0].document.snapshot()
with open(os.path.join(folder, "tab-2.json"), "w", encoding="utf-8") as f:
    json.dump({"title": "Bad", "path": PART, "type": "part",
               "at": time.time() - 9e6, "tried": 1, "state": state}, f)
left = recovery.left_behind()
check("a copy cut short is passed over", [i.title for i in left] == ["Bad"])
dialog = recovery_ui.RecoveryDialog(win, win.recovery, left)
check("one that failed before, or older than its file, is not ticked",
      not dialog.boxes[0][0].isChecked() and not dialog.open.isEnabled())
harness.answer(question=QtWidgets.QMessageBox.Yes)
dialog._discard()
check("deleted when asked", recovery.left_behind() == [])
win.recovery.finish()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
