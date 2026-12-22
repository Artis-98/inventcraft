"""Pictures on a drawing, as Inventor's Insert Image:

* Insert Image on the Annotate tab puts a picture on the sheet in a sketch
  of its own, solid and logo sized, in the middle of what is on screen;
* the same in the title block, a logo then on every sheet using it;
* both printed with the sheet, kept in the file once, and back when it is
  opened again; a picture taken off every sketch is not saved.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets                    # noqa: E402

from inventcraft.core import drawing as dwg                           # noqa: E402
from inventcraft.ui import sheetpaint                                 # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402
from inventcraft.ui.titleblock_ui import block_rect                   # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_dimages_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(n=30):
    for _ in range(n):
        app.processEvents()


def picture(path, colour, w=200, h=100):
    image = QtGui.QImage(w, h, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(colour))
    image.save(path)
    return path


def rendered(doc, sheet, dpmm=4.0):
    w, h = sheet.extent()
    image = QtGui.QImage(int(w * dpmm), int(h * dpmm),
                         QtGui.QImage.Format_ARGB32)
    image.fill(QtCore.Qt.white)
    painter = QtGui.QPainter(image)
    sheetpaint.paint(painter, doc, sheet, sheetpaint.exact(h, dpmm))
    painter.end()
    return image


def colour_at(image, x, y, h, dpmm=4.0):
    return QtGui.QColor(image.pixel(int(x * dpmm), int((h - y) * dpmm)))


red = picture(os.path.join(WORK, "red.png"), "#ff0000")
blue = picture(os.path.join(WORK, "blue.png"), "#0000ff", 100, 100)

win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_drawing(prompt=False)
pump()
drawing = win.drawing
sheet = drawing.active()
ui = win.drawing_ui
store_before = win.editor.image_store

print("Insert Image on the sheet")
QtWidgets.QFileDialog.getOpenFileName = staticmethod(
    lambda *a, **k: (red, ""))
ui.insert_image()
pump()
check("a sketch of the sheet's own is opened, with the picture picked",
      ui.sheet_sketch_active and len(win.editor.sketch.images) == 1
      and win.editor.selected_images)
pic = next(iter(win.editor.sketch.images.values()))
check("solid, logo sized, its shape kept",
      pic.transparency == 0.0 and abs(pic.width - 40.0) < 1e-9
      and abs(pic.height - 20.0) < 1e-9, (pic.width, pic.height))
check("its bytes kept in the drawing", pic.image in drawing.images)
surface = ui._sheet_sketch["surface"]
check("shown while sketching", len(surface._images) == 1)
pic.x, pic.y = 60.0, 200.0
win.editor._touch()
win.finish_sketch()
pump()
check("Finish Sketch keeps a sketch of nothing but the picture",
      len(sheet.sketches) == 1 and len(sheet.sketches[0].pictures()) == 1)
check("and the editor goes back to the part's pictures",
      win.editor.image_store is store_before)

w, h = sheet.extent()
shot = rendered(drawing, sheet)
inside = colour_at(shot, 60.0, 200.0, h)
outside = colour_at(shot, 60.0 + 25.0, 200.0, h)
check("printed with the sheet, where it was put",
      inside.red() > 200 and inside.green() < 60 and inside.blue() < 60,
      inside.name())
check("and its size", outside.red() > 200 and outside.green() > 200,
      outside.name())
check("double-clicking it opens its sketch again",
      win.drawing_ui.canvas.sketch_at(
          *[int(v) for v in win.drawing_ui.canvas.layout().to_device(
              60.0, 200.0)]) == sheet.sketches[0].id)

print("a logo in the title block")
ui.edit_title_block()
pump()
QtWidgets.QFileDialog.getOpenFileName = staticmethod(
    lambda *a, **k: (blue, ""))
ui.insert_image()
pump()
logo = [p for p in win.editor.sketch.images.values()]
check("Insert Image while in the title block puts it there",
      len(logo) == 1 and len(sheet.sketches) == 1)
block_name = sheet.title_block
logo = logo[0]
logo.x, logo.y = 10.0, 10.0
logo.width = logo.height = 12.0
win.editor._touch()
win.finish_sketch()
pump()
block = drawing.title_blocks[block_name]
check("the block keeps it", len(block.pictures()) == 1)
second = drawing.add_sheet()
drawing.active_sheet = second.id
rect = block_rect(drawing, second)
# off its middle, where a line of the title block crosses it
spot = (rect[0] + block.pictures()[0].x + 2.0,
        rect[1] + block.pictures()[0].y + 2.0)
shot2 = rendered(drawing, second)
found = colour_at(shot2, spot[0], spot[1], second.extent()[1])
check("on every sheet using the block",
      found.blue() > 200 and found.red() < 60, found.name())

print("in the file")
drawing.images["0" * 40] = b"not shown anywhere"
path = os.path.join(WORK, "Pictures.icdraw")
drawing.save(path)
import zipfile
names = zipfile.ZipFile(path).namelist()
pngs = [n for n in names if n.endswith(".png") and "thumbnail" not in n]
check("each picture saved once, the unused one not", len(pngs) == 2, names)
again = dwg.DrawingDocument.load(path)
check("back when opened", set(again.images) == set(drawing.images)
      - {"0" * 40})
sheet_again = again.sheets[0]
shot3 = rendered(again, sheet_again)
back = colour_at(shot3, 60.0, 200.0, h)
check("and printed the same", back.red() > 200 and back.green() < 60,
      back.name())

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
