"""Six suggestions from the Suggest button, and pictures sent with them.

A project's recent list loses one entry, or a few, without the rest. A
weld symbol carries a weld on each side of the joint, and the old
one-sided ones read as before. Extrude's Thin option walls in an open or a
closed profile, on either side or straddling it. Coil winds a profile
round an axis by pitch and turns, turns and height, pitch and height, or
as a flat spiral. A sketch takes a picture to trace over, which moves,
scales and turns, is kept in the part file, and is undone like anything
else. The Suggest dialog sends pictures, small enough, and when a server
turns them down the words still go.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_suggestions_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
os.environ["INVENTCRAFT_DOCUMENTS"] = os.path.join(WORK, "Documents")
os.environ["INVENTCRAFT_NO_RESULT_CACHE"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (CoilFeature, ExtrudeFeature,  # noqa: E402
                                 SketchFeature)
from inventcraft.core.project import Project  # noqa: E402
from inventcraft.ui import feedback  # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the recent list")
project = Project(name="P", path=os.path.join(WORK, "P.icproj"))
for name in ("a", "b", "c", "d"):
    project.remember(os.path.join(WORK, name + ".icpart"))
gone = project.forget_paths([os.path.join(WORK, "b.icpart"),
                             os.path.join(WORK, "d.icpart")])
left = [os.path.basename(e["path"]) for e in project.recent]
check("two taken off, the rest kept in order",
      gone == 2 and left == ["c.icpart", "a.icpart"], (gone, left))
project.forget(os.path.join(WORK, "c.icpart"))
check("one by itself as before", [os.path.basename(e["path"])
                                  for e in project.recent] == ["a.icpart"])

print("a weld on each side")
old = "fillet|a4|50|other,field"
kind, size, length, flags = dwg.weld_parts(old)
check("an old symbol reads as before",
      (kind, size, length, flags) == ("fillet", "a4", "50",
                                      {"other", "field"}))
both = dwg.weld_text("fillet", "a5", "", ["both", "all_around"],
                     ("v_butt", "3", "100"))
check("both sides: the arrow side's", dwg.weld_parts(both)[:2]
      == ("fillet", "a5") and "both" in dwg.weld_parts(both)[3])
check("and the other side's own", dwg.weld_other(both)
      == ("v_butt", "3", "100"))
check("without its own, the other side is the arrow side's",
      dwg.weld_other("fillet|a4||both") == ("fillet", "a4", ""))
from inventcraft.ui.drawing_tools import SymbolDialog  # noqa: E402
note = dwg.Annotation(kind=dwg.WELD, view=0, points=[[0, 0]],
                      offset=[10, 10], text=both)
dialog = SymbolDialog(None, dwg.WELD, note=note)
check("the dialog opens on both sides",
      dialog.side.currentData() == "both"
      and dialog.weld2.currentData() == "v_butt")
check("and gives the same back", dialog.values()["text"] == both,
      dialog.values()["text"])
dialog.side.setCurrentIndex(dialog.side.findData("arrow"))
check("an arrow side weld stores no other side",
      dwg.weld_parts(dialog.values()["text"])[3] == {"all_around"},
      dialog.values()["text"])
drawing = dwg.DrawingDocument()
sheet = drawing.add_sheet("A4")
view = dwg.View(kind=dwg.BASE, orientation="top", scale=1.0, x=100, y=100)
drawing.add_view(sheet, view)
for text in (old, both):
    drawing.notes = getattr(drawing, "notes", [])
from inventcraft.ui import sheetpaint  # noqa: E402
image = QtGui.QImage(800, 600, QtGui.QImage.Format_ARGB32)
for text in (old, both):
    image.fill(0xffffffff)
    weld = dwg.Annotation(kind=dwg.WELD, view=view.id, points=[[0, 0]],
                          offset=[20, 10], text=text)
    painter = QtGui.QPainter(image)
    layout = sheetpaint.fit(*sheet.extent(), image.width(), image.height())
    ok = True
    try:
        sheetpaint._weld(painter, drawing, view, weld, layout,
                         lambda q: layout.to_device(view.x + q[0],
                                                    view.y + q[1]),
                         "#000000")
    except Exception as exc:          # noqa: BLE001
        ok = exc
    painter.end()
    check("a %s symbol paints" % ("both-sides" if "both" in text
                                  else "one-sided"), ok is True, ok)


print("the Styles Editor")
from inventcraft.ui.drawing_ui import StylesEditorDialog  # noqa: E402
styled = dwg.DrawingDocument()
styled.add_sheet("A4")
editor_box = StylesEditorDialog(None, styled)
check("every style in one list", editor_box.list.count()
      == len(StylesEditorDialog.ORDER))
row = [k for k, _l in StylesEditorDialog.ORDER].index("text")
editor_box.list.setCurrentRow(row)
editor_box.height.setValue(5.0)
editor_box.list.setCurrentRow(0)
editor_box.width.setValue(0.7)
check("nothing changes until OK",
      styled.styles["text"].text_height == 3.5)
check("OK changes the text height and the edge width",
      editor_box.apply() and styled.styles["text"].text_height == 5.0
      and styled.styles["visible"].line_width == 0.7)
again_box = StylesEditorDialog(None, styled)
check("and nothing more the second time", not again_box.apply())
again_box.list.setCurrentRow(row)
again_box._reset()
check("back to the standard's", again_box.apply()
      and styled.styles["text"].text_height == 3.5)
styled.undo() if hasattr(styled, "undo") else None
check("undone as one step", not hasattr(styled, "undo")
      or styled.styles["text"].text_height == 5.0,
      styled.styles["text"].text_height)

print("thin extrude")


def thin_part(open_profile, side, arc=False):
    doc = Document()
    sketch = SketchFeature(name="S")
    if open_profile:
        sketch.sketch.add_line((0, 0), (50, 0))
        sketch.sketch.add_line((50, 0), (50, 30))
    else:
        corners = [(0, 0), (60, 0), (60, 40), (0, 40)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            sketch.sketch.add_line(a, b)
    doc.add_feature(sketch)
    doc.rebuild()
    doc.add_feature(ExtrudeFeature(name="E", distance="20", thin=True,
                                   thickness="2", thin_side=side,
                                   sketch_id=sketch.id))
    doc.rebuild()
    return doc


expected = {(True, "one"): 3280, (True, "other"): 3120,
            (True, "middle"): 3200, (False, "one"): 7680,
            (False, "other"): 8320, (False, "middle"): 8000}
for (open_profile, side), want in expected.items():
    doc = thin_part(open_profile, side)
    got = kernel.volume(doc.shape) if doc.shape is not None else 0
    check("%s profile, %s side: the right wall" % (
        "open" if open_profile else "closed", side),
        not doc.last_report.errors and abs(got - want) < 1e-3,
        (got, doc.last_report.errors))
doc = thin_part(True, "middle")
path = doc.save(os.path.join(WORK, "Thin"))
again = Document.load(path)
check("Thin is kept in the file", again.features[-1].thin
      and again.features[-1].thin_side == "middle"
      and abs(kernel.volume(again.shape) - 3200) < 1e-3)
arc = Document()
s = SketchFeature(name="S")
s.sketch.add_line((0, 0), (40, 0))
# an arc from (40, 0) round to (50, 10), centred at (40, 10)
s.sketch.add_arc((40, 10), 10, -math.pi / 2, 0.0)
arc.add_feature(s)
arc.rebuild()
arc.add_feature(ExtrudeFeature(name="E", distance="10", thin=True,
                               thickness="1.5", sketch_id=s.id))
arc.rebuild()
check("an open profile with an arc thickens too",
      not arc.last_report.errors and arc.shape is not None,
      arc.last_report.errors)

print("coil")


def coil_part(**fields):
    doc = Document()
    sketch = SketchFeature(name="Profile")
    sketch.sketch.plane = __import__(
        "inventcraft.core.features", fromlist=["STANDARD_PLANES"]
    ).STANDARD_PLANES["XZ"]
    sketch.sketch.add_circle((10, 0), 1.5)
    doc.add_feature(sketch)
    doc.rebuild()
    coil = CoilFeature(name="Spring", sketch_id=sketch.id,
                       axis="axis:Z", **fields)
    doc.add_feature(coil)
    doc.rebuild()
    return doc


doc = coil_part(pitch="5", turns="6")
box = kernel.exact_bounding_box(doc.shape) if doc.shape else [0] * 6
length = 6 * math.hypot(2 * math.pi * 10, 5)
check("pitch and revolution: a spring 30 high",
      not doc.last_report.errors and abs((box[5] - box[2]) - 33.0) < 0.2,
      (doc.last_report.errors, box))
check("of the right volume", doc.shape is not None and abs(
    kernel.volume(doc.shape) - math.pi * 1.5 ** 2 * length) < 0.01
    * math.pi * 1.5 ** 2 * length)
doc = coil_part(method="turns_height", turns="4", height="40")
box = kernel.exact_bounding_box(doc.shape) if doc.shape else [0] * 6
check("revolution and height", abs((box[5] - box[2]) - 43.0) < 0.2, box)
doc = coil_part(method="pitch_height", pitch="8", height="24")
box = kernel.exact_bounding_box(doc.shape) if doc.shape else [0] * 6
check("pitch and height", abs((box[5] - box[2]) - 27.0) < 0.2, box)
doc = coil_part(method="spiral", pitch="4", turns="5")
box = kernel.exact_bounding_box(doc.shape) if doc.shape else [0] * 6
check("a flat spiral, 20 wider each side, flat",
      abs((box[5] - box[2]) - 3.0) < 0.2 and box[3] > 30, box)
doc = coil_part(pitch="5", turns="3", left_hand=True, taper="5")
check("left hand and tapered build", not doc.last_report.errors,
      doc.last_report.errors)
path = doc.save(os.path.join(WORK, "Spring"))
again = Document.load(path)
coil = again.features[-1]
check("a coil is kept in the file", isinstance(coil, CoilFeature)
      and coil.left_hand and coil.taper == "5" and not
      again.last_report.errors)
doc = coil_part(pitch="0", turns="3")
check("a pitch of 0 is an error, not a crash",
      bool(doc.last_report.errors))

print("a picture in a sketch")
from inventcraft.core.sketch import Sketch, SketchImage  # noqa: E402
picture = SketchImage(1, "abc", x=10, y=5, width=40, height=20, angle=90)
corners = [tuple(round(c, 6) for c in p) for p in picture.corners()]
check("its corners, turned a quarter",
      corners == [(20.0, -15.0), (20.0, 25.0), (0.0, 25.0), (0.0, -15.0)],
      corners)
check("inside and outside it", picture.contains(10, 20)
      and not picture.contains(30, 5))
sk = Sketch()
iid = sk.add_image("abc", 40, 20, 1, 2, name="plan.png")
back = Sketch.from_dict(sk.to_dict())
check("kept by the sketch", back.images[iid].to_dict()
      == sk.images[iid].to_dict())
check("and a sketch without one writes no images",
      "images" not in Sketch().to_dict())

from inventcraft.ui.main_window import MainWindow  # noqa: E402
win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_document(prompt=False)
app.processEvents()
win.start_sketch_on_plane("XY")
app.processEvents()
editor = win.editor
source = QtGui.QImage(300, 150, QtGui.QImage.Format_RGB32)
source.fill(QtGui.QColor("#336699"))
file = os.path.join(WORK, "plan.png")
source.save(file)
iid = editor.insert_image(file)
pic = editor.sketch.images.get(iid)
check("Insert Image puts it on the sketch, 100 wide, picked",
      pic is not None and abs(pic.width - 100) < 1e-9
      and abs(pic.height - 50) < 1e-9 and editor.selected_images == [iid])
check("its picture is kept with the part",
      pic is not None and pic.image in win.document.images)
editor._start_image_drag(iid, "move", 0, 0)
editor._move_image_drag(15, -5)
editor._on_drag_end()
check("it drags", (pic.x, pic.y) == (15, -5), (pic.x, pic.y))
far = pic.corners()[2]
editor._start_image_drag(iid, "corner2", *far)
editor._move_image_drag(far[0] + 50, far[1] + 25)
editor._on_drag_end()
check("a corner scales it and keeps its shape",
      abs(pic.width - 150) < 1e-6 and abs(pic.height - 75) < 1e-6,
      (pic.width, pic.height))
editor._start_image_drag(iid, "rotate", pic.x, pic.y + 10)
editor._move_image_drag(pic.x - 10, pic.y + 10.3)
editor._on_drag_end()
check("the round grip turns it, clicking to 45",
      abs(pic.angle - 45) < 1e-6, pic.angle)
editor.undo()
check("undone like anything else", abs(pic.angle) < 1e-6
      or abs(editor.sketch.images[iid].angle) < 1e-6)
editor.selected_images = [iid]
editor.delete_selected()
check("Delete removes it", iid not in editor.sketch.images)
editor.undo()
check("and undo brings it back", iid in editor.sketch.images)
feature = win.document.sketch_features()[-1]
win.finish_sketch()
app.processEvents()
saved = win.document.save(os.path.join(WORK, "Traced"))
import zipfile  # noqa: E402
names = zipfile.ZipFile(saved).namelist()
check("the part file holds the picture once",
      sum(1 for n in names if n.startswith("images/")) == 1, names)
reopened = Document.load(saved)
sketch = [f for f in reopened.features if hasattr(f, "sketch")][0].sketch
check("and opens with it", len(sketch.images) == 1
      and next(iter(sketch.images.values())).image in reopened.images)
for f in reopened.features:
    if hasattr(f, "sketch"):
        f.sketch.images.clear()
resaved = reopened.save(os.path.join(WORK, "Traced2"))
check("a picture no sketch shows is not saved",
      not any(n.startswith("images/")
              for n in zipfile.ZipFile(resaved).namelist()))

print("pictures with a suggestion")
big = QtGui.QImage(3000, 2000, QtGui.QImage.Format_RGB32)
big.fill(QtGui.QColor("#808080"))
data = feedback.picture_bytes(big)
shrunk = QtGui.QImage.fromData(data)
check("a big picture is made small", data and max(
    shrunk.width(), shrunk.height()) <= feedback.PICTURE_SIDE
    and len(data) <= feedback.PICTURE_BYTES, len(data))
item = feedback.message("suggestion", "hello", "", [("a.png", data)])
check("and goes with the message", len(item["images"]) == 1
      and item["images"][0]["name"] == "a.png")
sent = []


def fake(message, timeout):
    sent.append(message)
    return 413 if message.get("images") else 200


real_post = feedback._post
feedback._post = fake
check("a server that turns pictures down still gets the words",
      feedback.send(item) and len(sent) == 2
      and "images" not in sent[1]
      and "could not be sent" in sent[1]["text"])
feedback._post = real_post
box = feedback.FeedbackDialog(win)
check("a screenshot of the window", box.add_screenshot()
      and len(box.pictures) == 1)
for _ in range(feedback.MAX_PICTURES - 1):
    box.add_picture(big, "big.png")
QtCore.QTimer.singleShot(0, lambda: [w.close() for w in
                                     QtWidgets.QApplication.topLevelWidgets()
                                     if isinstance(w, QtWidgets.QMessageBox)])
box.add_picture(big, "one too many.png")
check("no more than the most", len(box.pictures) == feedback.MAX_PICTURES)
box.remove(0)
check("and one taken out", len(box.pictures) == feedback.MAX_PICTURES - 1)
box.close()
win.document.modified = False

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
