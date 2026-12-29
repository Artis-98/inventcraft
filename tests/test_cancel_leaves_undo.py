"""A window opened and cancelled leaves Undo and Redo as they were.

Every command that opens a window kept its step for Ctrl+Z first, so after
Cancel the next Ctrl+Z did nothing, and what could be redone was gone.
Every kind of window of a part is opened here, new and to edit, and
cancelled by its button, Esc, its cross and another command; then the
windows of an assembly and of a CAM sheet.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.constraints3d import MATE                          # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import (                                  # noqa: E402
    ExtrudeFeature, FilletFeature, HoleFeature, ImportFeature, MirrorFeature,
    PrimitiveFeature, ShellFeature, SketchFeature, WorkPlaneFeature)
from inventcraft.core import kernel, unsaved                               # noqa: E402
from inventcraft.core.sketch import STANDARD_PLANES, Sketch              # noqa: E402
from inventcraft.ui import dialogs                                       # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_cancel_undo_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def settle(ms=25):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def stand(doc):
    """What Cancel has to leave alone."""
    return (list(doc._undo), list(doc._redo), doc.modified, doc.snapshot())


def differs(was, now):
    said = []
    if was[0] != now[0]:
        said.append("undo %d, was %d" % (len(now[0]), len(was[0])))
    if was[1] != now[1]:
        said.append("redo %d, was %d" % (len(now[1]), len(was[1])))
    if was[2] != now[2]:
        said.append("modified %s, was %s" % (now[2], was[2]))
    if was[3] != now[3]:
        a, b = json.loads(was[3]), json.loads(now[3])
        said.append("changed: %s" % [k for k in b if a.get(k) != b[k]])
    return ", ".join(said)


def rectangle():
    feature = SketchFeature()
    sketch = Sketch(STANDARD_PLANES["XY"], "Sketch")
    corners = ((60, 0), (90, 0), (90, 20), (60, 20))
    for i in range(4):
        sketch.add_line(corners[i], corners[(i + 1) % 4])
    feature.sketch = sketch
    return feature


def fresh():
    """A part of two sketches and two bodies, with steps to undo and one to
    redo, and nothing to save."""
    win.new_document(prompt=False)
    doc = win.document
    doc.add_feature(PrimitiveFeature(kind="box", a="50", b="40", c="20"))
    doc.add_feature(PrimitiveFeature(kind="cylinder", a="20", b="40"))
    doc.add_feature(rectangle())
    doc.add_feature(rectangle())
    win.rebuild()
    settle()
    doc.path = ""
    for grade in ("Steel", "Aluminium", "Brass"):
        doc.push_undo()
        doc.properties["Grade"] = grade
        win.rebuild()
    win.undo()
    settle()
    return doc


def by_button(dialog):
    dialog.cancel_button.click()


def by_escape(dialog):
    from PySide6 import QtGui
    dialog.keyPressEvent(QtGui.QKeyEvent(
        QtCore.QEvent.KeyPress, QtCore.Qt.Key_Escape,
        QtCore.Qt.NoModifier))


def by_cross(dialog):
    dialog.close()


def by_another(_dialog):
    win.close_dialogs()


WAYS = (by_button, by_escape, by_cross, by_another)

print("every new step of a part, cancelled")
doc = fresh()
check("there is something to undo and to redo",
      len(doc._undo) >= 2 and len(doc._redo) == 1,
      (len(doc._undo), len(doc._redo)))
opened = 0
for n, cls in enumerate(dialogs.DIALOGS):
    was = stand(doc)
    win.new_feature(cls)
    settle()
    dialog = win._active_dialog
    if dialog is None:
        print("        no window by itself for", cls.__name__)
        doc = fresh()
        continue
    opened += 1
    way = WAYS[n % 4]
    way(dialog)
    settle()
    wrong = differs(was, stand(doc))
    check("%s, %s" % (cls.__name__, way.__name__), not wrong, wrong)
    if wrong:
        doc = fresh()
check("many windows were opened", opened >= 25, opened)

print("every kind of step, opened to edit and cancelled")
edited = 0
doc = fresh()
kept = stand(doc)
for n, cls in enumerate(dialogs.DIALOGS):
    try:
        feature = doc.add_feature(cls())
        doc.rebuild()
    except Exception as exc:                             # noqa: BLE001
        print("        not made on its own:", cls.__name__, ascii(exc))
        continue
    # that one is no step of the test's
    doc._settled = doc.snapshot()
    unsaved.note_saved(doc)
    doc.modified = bool(n % 2)
    doc._undo[:], doc._redo[:] = kept[0], kept[1]
    was = stand(doc)
    win.edit_feature(feature.id)
    settle()
    dialog = win._active_dialog
    if dialog is None:
        print("        no window for", cls.__name__)
        continue
    edited += 1
    WAYS[(n + 1) % 4](dialog)
    settle()
    wrong = differs(was, stand(doc))
    check("%s edited, %s" % (cls.__name__, WAYS[(n + 1) % 4].__name__),
          not wrong, wrong)
    doc.remove_feature(feature.id)
check("many were edited", edited >= 25, edited)

print("the commands with a way in of their own")
for name, start in (
        ("Primitive", lambda: win.new_primitive("box")),
        ("Code", win.new_code_feature),
        ("Press Pull", win.press_pull),
        ("Work Plane", lambda: win._plane_from_picks(
            "three_points", [{"point": [0, 0, 0]}, {"point": [9, 0, 0]},
                             {"point": [0, 9, 0]}]))):
    doc = fresh()
    was = stand(doc)
    start()
    settle()
    check("%s opens" % name, win._active_dialog is not None)
    if win._active_dialog is not None:
        win._active_dialog.cancel()
    settle()
    wrong = differs(was, stand(doc))
    check("%s cancelled" % name, not wrong, wrong)

print("a step that has no window")
doc = fresh()
odd = next((f for f in doc.features if type(f) not in dialogs.DIALOGS
            and not isinstance(f, SketchFeature)), None)
if odd is None and ImportFeature not in dialogs.DIALOGS:
    odd = doc.add_feature(ImportFeature(path="none.step"))
    win.rebuild()
    doc._settled = doc.snapshot()
if odd is not None:
    was = stand(doc)
    win.edit_feature(odd.id)
    settle()
    wrong = differs(was, stand(doc))
    check("opened, it leaves no step", not wrong, wrong)

print("what was changed with the window open")
doc = fresh()
doc.params.add("width", "50")
win.rebuild()
was, volume = stand(doc), kernel.volume(doc.shape)
box = doc.features[0].id
win.edit_feature(box)
settle()
dialog = win._active_dialog
doc.feature(box).a = "80"
doc.params.set_expression("width", "77")
win.rebuild()
doc.push_undo()
doc.properties["Grade"] = "Tin"
dialog.cancel()
settle()
wrong = differs(was, stand(doc))
check("the parameter, the size and the rest are back", not wrong, wrong)
check("and the body is", abs(kernel.volume(doc.shape) - volume) < 1e-3)

print("Ctrl+Z after Cancel does something, and so does Ctrl+Y")
doc = fresh()
win.new_feature(FilletFeature)
settle()
win._active_dialog.cancel()
settle()
win.redo()
settle()
check("Ctrl+Y brings back what was undone before the window",
      doc.properties.get("Grade") == "Brass", doc.properties)
win.undo()
win.undo()
settle()
check("two Ctrl+Z take back two changes",
      doc.properties.get("Grade") == "Steel", doc.properties)

print("real steps are never lost")
doc = fresh()
plane = doc.add_feature(WorkPlaneFeature())
win.rebuild()
doc._settled = doc.snapshot()
kept = len(doc._undo)
win._plane_redefine = plane.id
win._plane_from_picks("three_points", [
    {"point": [0, 0, 0]}, {"point": [9, 0, 0]}, {"point": [0, 9, 0]}])
settle()
check("Redefine has moved the plane", doc.feature(
    plane.id).mode == "three_points")
win._active_dialog.cancel()
settle()
check("its window cancelled, the move is still a step",
      len(doc._undo) == kept + 1, (len(doc._undo), kept))
win.undo()
settle()
check("and Ctrl+Z takes it back",
      doc.feature(plane.id).mode != "three_points",
      doc.feature(plane.id).mode)

doc = fresh()
before = len(doc._undo)
win.edit_feature(doc.features[0].id)
settle()
dialog = win._active_dialog
dialog.feature.a = "80"
dialog.load()
dialog.commit()
settle()
check("OK keeps its step", len(doc._undo) == before + 1
      and doc.features[0].a == "80", len(doc._undo))
win.undo()
settle()
check("that goes back to the old size", doc.features[0].a == "50",
      doc.features[0].a)

doc = fresh()
win.new_feature(ShellFeature)
settle()
win._active_dialog.cancel()
settle()
before = len(doc._undo)
doc.params.add("depth", "5")
win.rebuild()
check("a parameter typed in after Cancel has a step of its own",
      len(doc._undo) == before + 1, len(doc._undo))
win.undo()
settle()
check("which takes it out", doc.params.get("depth") is None)

doc = fresh()
doc._undo[:] = [json.dumps({"n": n}) for n in range(doc.UNDO_DEPTH)]
oldest = doc._undo[0]
win.new_feature(ShellFeature)
settle()
win._active_dialog.cancel()
settle()
check("the oldest of a full list is not pushed out",
      len(doc._undo) == doc.UNDO_DEPTH and doc._undo[0] == oldest)

print("one window opened over another")
doc = fresh()
was = stand(doc)
win.new_feature(ShellFeature)
settle()
box = doc.features[0].id
win.edit_feature(box)
settle()
dialog = win._active_dialog
check("the second is on a step that is in the part",
      dialog is not None and dialog.feature is doc.feature(box))
check("the first left nothing", not any(
    isinstance(f, ShellFeature) for f in doc.features))
dialog.cancel()
settle()
wrong = differs(was, stand(doc))
check("cancelled too, all is as it was", not wrong, wrong)
win.edit_feature(box)
settle()
win.new_feature(ExtrudeFeature)
settle()
check("a new one over an old one is in the part",
      win._active_dialog.feature in doc.features)
win._active_dialog.cancel()
settle()
wrong = differs(was, stand(doc))
check("and leaves nothing either", not wrong, wrong)
win.new_feature(ShellFeature)
settle()
win.new_feature(MirrorFeature)
settle()
win._active_dialog.commit()
settle()
check("OK on it makes it", [f.type_name for f in doc.features][-1] == "mirror"
      and doc.last_report.ok, [f.type_name for f in doc.features])

print("the mark for something to save")
doc = fresh()
path = os.path.join(WORK, "Saved")
doc.path = path = doc.save(path)
win._update_title()
check("saved, nothing to save", not win._look_for_changes(doc))
del doc._undo[:]
win.edit_feature(doc.features[0].id)
settle()
win._active_dialog.cancel()
settle()
check("nor after a window is cancelled", not win._look_for_changes(doc)
      and not win.windowTitle().endswith(" *"))
win.edit_feature(doc.features[0].id)
settle()
dialog = win._active_dialog
doc.feature(doc.features[0].id).a = "80"
win.rebuild()
doc.save(path)
dialog.cancel()
settle()
check("saved while it was open, then cancelled: the file has other values, "
      "so there is something to save", win._look_for_changes(doc)
      and win.windowTitle().endswith(" *"))

print("an assembly")


def part(name, size):
    made = Document()
    made.add_feature(PrimitiveFeature(kind="box", a=str(size), b="30",
                                      c="10"))
    made.rebuild()
    return made.save(os.path.join(WORK, name))


PLATE, BLOCK = part("plate", 80), part("block", 30)
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Bench.icasm")
asm.save(asm.path)
win.open_path(asm.path)
settle(500)
ui, asm = win.assembly_ui, win.assembly
asm.add_component(PLATE)
asm.add_component(BLOCK)
ui.rebuild()
for grade in ("One", "Two", "Three"):
    asm.push_undo()
    asm.properties["Grade"] = grade
win.undo()
settle()
moved = asm.occurrences[1].id
for name, start in (("Constraint", lambda: ui.constrain(MATE)),
                    ("Assemble", ui.assemble),
                    ("Joint", ui.joint),
                    ("Move Component", lambda: ui.place_dialog(moved))):
    was = stand(asm)
    start()
    settle()
    check("%s opens" % name, ui.dialog is not None)
    if name == "Move Component":
        ui.dialog.fields[0].set_text("33")
        ui.dialog._changed()
    if ui.dialog is not None:
        ui.dialog.cancel()
    settle()
    wrong = differs(was, stand(asm))
    check("%s cancelled" % name, not wrong, wrong)
win.undo()
settle()
check("Ctrl+Z after them takes back a change",
      asm.properties.get("Grade") == "One", asm.properties)

print("a CAM sheet")
win.new_cam(prompt=False)
settle()
cam = win.cam
cam.path = os.path.join(WORK, "Sheet.iccam")
cam.add_part(PLATE)
win.cam_ui.rebuild()
for wide in (900, 800, 700):
    cam.push_undo()
    cam.sheet_width = str(wide)
win.undo()
settle()
pid = cam.parts[0].id
for name, start in (("Sheet and Tool", win.cam_ui.sheet_dialog),
                    ("Cut Face", lambda: win.cam_ui.cut_face_dialog(pid)),
                    ("Move Part", lambda: win.cam_ui.move_dialog(pid))):
    was = stand(cam)
    start()
    settle()
    check("%s opens" % name, win.cam_ui.dialog is not None)
    if win.cam_ui.dialog is not None:
        win.cam_ui.dialog.cancel()
    settle()
    wrong = differs(was, stand(cam))
    check("%s cancelled" % name, not wrong, wrong)

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
