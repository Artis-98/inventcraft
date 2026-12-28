"""What the other windows change is there to save too: relationships and
places in an assembly, a sheet to cut, a drawing's sheet and view, a sketch
dimension, a parameter, a material.  Cancelled, or with nothing changed,
there is nothing to save.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel, materials  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.cam import CamDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.drawing import DrawingDocument  # noqa: E402
from inventcraft.core.features import (PrimitiveFeature,  # noqa: E402
                                       SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402
from inventcraft.ui import drawing_ui, export_dialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_windows_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def saved():
    win.save_document()
    return win.session.active


def star():
    return win.session.active.modified and win.windowTitle().endswith("*")


def quiet(name):
    check(name, not win.session.active.modified
          and not win.windowTitle().endswith("*"), win.windowTitle())


doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10",
                                 body_name="Solid1"))
PLATE = doc.save(os.path.join(WORK, "Plate.icpart"))

print("an assembly")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Rig.icasm")
for _ in range(2):
    asm.place(PLATE)
asm.save(asm.path)
win.open_path(asm.path)
ui, asm = win.assembly_ui, win.assembly
one, two = asm.occurrences
ui.constrain()
ui.dialog.cancel()
quiet("a constraint window cancelled")
ui.constrain()
for _ in range(6):
    app.processEvents()                 # its first arrow is pressed then
for o in (one, two):
    top = max(kernel.faces(o.shape), key=lambda f: kernel.shape_centre(f)[2])
    ui.dialog._take(ui.dialog._armed, o.id, asm.attach(o, "face", top))
ui.dialog.commit()
check("a constraint placed", asm.constraints and star())
saved()
quiet("saved")
mate = asm.constraints[0]
ui.edit_constraint(mate.id)
ui.dialog.cancel()
quiet("its window cancelled")
ui.edit_constraint(mate.id)
ui.dialog.commit()
quiet("OK with nothing changed")
ui.edit_constraint(mate.id)
ui.dialog.offset.set_text("7")
ui.dialog.commit()
check("its offset changed, OK", asm.constraints[0].offset.startswith("7")
      and star(), (asm.constraints[0].offset, win.windowTitle()))
saved()
free = asm.occurrences[1]
ui.place_dialog(free.id)
ui.dialog.fields[0].set_text("25")
ui.dialog.commit()
check("a component set down elsewhere, OK", star(), win.windowTitle())
saved()
asm.push_undo()
asm.occurrences[1].placement.position[0] += 1e-10
win.update_title()
quiet("moved by no more than round off")
asm.occurrences[1].placement.position[0] += 0.001
win.update_title()
check("and by a thousandth", star())
saved()

print("Copy Components")
box = win.assembly_ui.tools.copies()
box.cancel()
quiet("its window cancelled")
win.assembly_ui.browser.select_occurrences([asm.occurrences[1].id])
box = win.assembly_ui.tools.copies()
app.processEvents()
if not box.ids:
    box.ids = [asm.occurrences[1].id]
for field, value in zip(box.step, ("0", "0", "60")):
    field.setValue(float(value)) if hasattr(field, "setValue") \
        else field.set_text(value)
box._ok()
check("copied, OK", len(asm.occurrences) > 2 and star(),
      (len(asm.occurrences), win.windowTitle()))
saved()

print("Measure")
win.open_measure()
win.assembly_ui.browser.select_occurrences([asm.occurrences[0].id])
app.processEvents()
win.measure_dialog.close()
quiet("measured, and nothing to save")

print("a sheet to cut")
cam = CamDocument()
cam.save(os.path.join(WORK, "Nest.iccam"))
win.open_path(os.path.join(WORK, "Nest.iccam"))
win.cam_ui.sheet_dialog()
win.cam_ui.dialog.commit()
saved()
win.cam_ui.sheet_dialog()
win.cam_ui.dialog.commit()
quiet("OK with nothing changed")
win.cam_ui.sheet_dialog()
win.cam_ui.dialog.width.set_text("700")
win.cam_ui.dialog._changed()
win.cam_ui.dialog.cancel()
quiet("another width tried, and cancelled")
win.cam_ui.sheet_dialog()
win.cam_ui.dialog.width.set_text("777")
win.cam_ui.dialog.commit()
check("the sheet made wider, OK", win.cam.sheet_width.startswith("777")
      and star(), (win.cam.sheet_width, win.windowTitle()))
saved()

print("a drawing")
sheet = DrawingDocument()
sheet.save(os.path.join(WORK, "Sheet.icdraw"))
win.open_path(os.path.join(WORK, "Sheet.icdraw"))


class Setup(drawing_ui.SheetDialog):
    def exec(self):
        self.size.setCurrentIndex((self.size.currentIndex() + 1)
                                  % self.size.count())
        return QtWidgets.QDialog.Accepted


plain, drawing_ui.SheetDialog = drawing_ui.SheetDialog, Setup
win.drawing_ui.sheet_setup()
drawing_ui.SheetDialog = plain
check("another sheet size, OK", star(), win.windowTitle())
saved()

print("a part")
doc = Document()
sketch = SketchFeature(name="Outline")
sketch.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
sketch.sketch.add_rectangle((0, 0), (40, 30))
doc.add_feature(sketch)
doc.params.add("wide", "40") if hasattr(doc.params, "add") else None
win.open_path(doc.save(os.path.join(WORK, "Drawn.icpart")))
quiet("opened")
win.edit_sketch(win.document.features[0].id)
win.finish_sketch()
saved()                                 # a hand made one gets its origin
win.edit_sketch(win.document.features[0].id)
win.finish_sketch()
quiet("a sketch opened and finished as it was")
win.edit_sketch(win.document.features[0].id)
win.editor.sketch.add_circle((60.0, 0.0), 5.0)
win.finish_sketch()
check("a circle drawn, Finish Sketch", star(), win.windowTitle())
saved()
win.document.set_parameter("wide", "44")
win.rebuild()
check("a parameter changed", star(), win.windowTitle())
saved()
win.new_feature(PrimitiveFeature)
win._active_dialog.cancel()
quiet("a new box cancelled")
win.derive_part(PLATE)
win._active_dialog.cancel()
quiet("Derive cancelled")
win.derive_part(PLATE)
win._active_dialog.commit()
check("a part derived, OK", len(win.document.features) == 2 and star(),
      win.windowTitle())
saved()
win.edit_feature(win.document.features[1].id)
win._active_dialog.commit()
quiet("its window again, OK with nothing changed")
win.edit_feature(win.document.features[1].id)
win._active_dialog.scale.set_text("2")
win._active_dialog.commit()
check("its scale changed, OK", star(), win.windowTitle())
saved()
other = next(n for n in materials.library().materials
             if n != win.document.material)
win.set_material(other)
check("another material", win.document.material == other and star(),
      win.windowTitle())
saved()
quiet("saved")

print("Save As")
answer = ["", ""]
export_dialog.ExportFileDialog.run = lambda self: (
    answer[0], answer[1], export_dialog.ExportOptions())


def save_as(name, kind=""):
    answer[:] = [os.path.join(WORK, name), kind]
    return win.save_document(as_new=True)


def closes_quietly():
    harness.shown.clear()
    return win.close_entry(win.session.active) and not harness.shown


win.document.set_parameter("wide", "48")
win.rebuild()
check("a STEP copy is written, and the part is still to be saved",
      save_as("Copy.step", "step") and star()
      and os.path.exists(answer[0]), win.windowTitle())
was = open(win.document.path, "rb").read()
kept = win.document.snapshot()
old = win.document.path
check("a part under another name", save_as("Other.icpart")
      and win.document.path == answer[0], win.document.path)
quiet("has nothing to save")
check("and the first file is as it was", open(old, "rb").read() == was)
check("it closes without a question", closes_quietly(), harness.shown)
check("and holds the change", Document.load(
    answer[0], build=False).snapshot() == kept)
win.open_path(os.path.join(WORK, "Rig.icasm"))
win.assembly.push_undo()
win.assembly.occurrences[1].placement.position[0] += 5
win.update_title()
check("an assembly moved", star())
check("under another name", save_as("Rig 2.icasm"))
quiet("nothing to save")
check("and it closes without a question", closes_quietly(), harness.shown)

print("%d failures" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
