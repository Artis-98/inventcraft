"""A drawing made from the part or assembly in front, and Open Drawing.

The drawing opens with the model's view on the cursor: a click puts it
down.  Nothing is asked before: the drawing is named after the model and
will be saved beside it.  The one of the same name is then a click away,
from the model, its row in an assembly and the component in the view.
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets                       # noqa: E402

from inventcraft.core import fileformat                                  # noqa: E402
from inventcraft.core.drawing import DrawingDocument                     # noqa: E402
from inventcraft.ui.drawing_ui import BaseViewSession                    # noqa: E402
from inventcraft.ui.main_window import FROM_PART, MainWindow             # noqa: E402
from inventcraft.ui.theme import stylesheet                              # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_from_model_")
Box = QtWidgets.QMessageBox


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1400, 900)
win.show()
app.processEvents()


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def make_box(name, a, b, c):
    win.new_document(prompt=False)
    win.new_primitive("box")
    dialog = win._active_dialog
    dialog.a.set_text(a)
    dialog.b.set_text(b)
    dialog.c.set_text(c)
    dialog.commit()
    pump()
    path = os.path.join(WORK, name + ".icpart")
    win.document.path = path
    win.save_document()
    pump()
    return path


def device(point):
    return QtCore.QPointF(*canvas.layout().to_device(*point))


def send(kind, point, button=QtCore.Qt.NoButton,
         buttons=QtCore.Qt.NoButton):
    at = device(point)
    QtWidgets.QApplication.sendEvent(canvas, QtGui.QMouseEvent(
        kind, at, QtCore.QPointF(canvas.mapToGlobal(at.toPoint())),
        button, buttons, QtCore.Qt.NoModifier))
    pump(1)


def click(point):
    send(QtCore.QEvent.MouseMove, point)
    send(QtCore.QEvent.MouseButtonPress, point, QtCore.Qt.LeftButton,
         QtCore.Qt.LeftButton)
    send(QtCore.QEvent.MouseButtonRelease, point, QtCore.Qt.LeftButton,
         QtCore.Qt.NoButton)


def settle():
    session.projections.wait()
    canvas.repaint()
    pump()


def in_menu(name):
    win._sync_file_menu()
    return win.file_menu.named(name)


def entry(menu, words):
    return next(a for a in menu.actions() if a.text() == words)


print("in a part")
check("nothing to make one from at the start",
      not in_menu(FROM_PART).isEnabled())
part = make_box("Tampa", "60", "40", "20")
paired = os.path.splitext(part)[0] + ".icdraw"
check("the File menu has it", in_menu(FROM_PART).isEnabled())
check("and no drawing to open yet", not in_menu("Open Drawing").isEnabled())
in_menu(FROM_PART).trigger()
pump()
ui, canvas = win.drawing_ui, win.sheet_canvas
doc, sheet = win.drawing, win.drawing.active()
session = ui._placer
check("a drawing, its view being placed, nothing asked",
      win.in_drawing and isinstance(session, BaseViewSession)
      and not doc.path)
check("of that part", session.dialog.path() == os.path.abspath(part))
check("named after it", doc.title == "Tampa", doc.title)
settle()
width, height = sheet.extent()
send(QtCore.QEvent.MouseMove, (width * 0.3, height * 0.6))
check("the view is on the cursor", abs(session.x - width * 0.3) < 0.7
      and abs(session.y - height * 0.6) < 0.7, (session.x, session.y))
click((width * 0.35, height * 0.5))
check("a click puts it down", not session.carried
      and abs(session.x - width * 0.35) < 0.7)
check("and adds no projection", not session.children)
send(QtCore.QEvent.MouseMove, (width * 0.7, height * 0.5))
check("it stays there", abs(session.x - width * 0.35) < 0.7)
click((width * 0.7, height * 0.5))
check("a click beside it adds one now", len(session.children) == 1)
session.commit()
pump()
check("OK makes them", len(sheet.views) == 2, len(sheet.views))
view = sheet.views[0]
check("the part is found from where the drawing will be",
      view.ref.path == "Tampa.icpart"
      and view.ref.resolve(doc.base_dir) == part, view.ref.path)

print("not saved yet")
again = DrawingDocument()
again.load_dict(json.loads(doc.snapshot()))
check("brought back after a crash it still finds the part",
      again.active().views[0].ref.resolve(again.base_dir) == part)
asked = []
get_name = QtWidgets.QFileDialog.getSaveFileName


def save_name(_parent, _title, suggested="", *_more):
    asked.append(suggested)
    return suggested, ""


QtWidgets.QFileDialog.getSaveFileName = staticmethod(save_name)
win.save_document()
pump()
check("saving offers the part's name and folder", [os.path.normcase(
    os.path.abspath(a)) for a in asked] == [os.path.normcase(paired)], asked)
check("it is there", os.path.isfile(paired) and doc.path == paired)
check("where it was meant to be is not kept in the file", "place"
      not in fileformat.read(paired).geometry)
check("opened again it finds the part", not
      DrawingDocument.load(paired).broken_links())

print("Open Drawing")
win.close_entry(win.session.active)
win.open_path(part)
pump()
check("the File menu offers it", in_menu("Open Drawing").isEnabled())
in_menu("Open Drawing").trigger()
pump()
check("it opens", win.in_drawing and win.drawing.path == paired)
opened = win.session.active
win.open_path(part)
count = len(win.session.documents)
win.open_paired_drawing()
pump()
check("open already, it goes to its tab", win.session.active is opened
      and len(win.session.documents) == count)

print("made again")
win.open_path(part)
with harness.answering(question=Box.Yes):
    win.create_drawing()
check("asked, Yes opens the one there is", win.session.active is opened)
win.open_path(part)
with harness.answering(question=Box.Cancel):
    win.create_drawing()
check("Cancel does nothing", win.in_part
      and len(win.session.documents) == count)
with harness.answering(question=Box.No):
    win.create_drawing()
pump()
check("No makes another, by a name of its own",
      win.drawing.title == "Tampa (2)" and not win.drawing.path,
      win.drawing.title)
win.drawing_ui.end_placement()
away = os.path.join(WORK, "Folhas")
os.makedirs(away)
win.drawing_ui.place_base_view(part)
settle()
win.drawing_ui._placer.commit()
pump()
QtWidgets.QFileDialog.getSaveFileName = staticmethod(
    lambda *_a, **_k: (os.path.join(away, "Outra.icdraw"), ""))
win.save_document()
check("saved in another folder it still finds the part",
      win.drawing.active().views[0].ref.path == "../Tampa.icpart"
      and not DrawingDocument.load(win.drawing.path).broken_links(),
      win.drawing.active().views[0].ref.path)

print("in an assembly")
win.new_assembly(prompt=False)
pump()
asm = win.assembly
asm.path = os.path.join(WORK, "Conjunto.icasm")
other = os.path.join(WORK, "Sem desenho.icpart")
with open(part, "rb") as was, open(other, "wb") as now:
    now.write(was.read())
first = asm.place(part)
second = asm.place(other)
win.save_document()
win.assembly_ui.rebuild()
pump()
menus = []


def menu_of(component):
    menus.append(QtWidgets.QMenu())
    win.viewport.menu_component = lambda: component.id
    win.assembly_ui.context_menu(menus[-1])
    return menus[-1]


check("a component with a drawing has it in its menu",
      entry(menu_of(asm.occurrence(first.id)), "Open Drawing").isEnabled())
check("one without has it grey", not entry(
    menu_of(asm.occurrence(second.id)), "Open Drawing").isEnabled())
entry(menu_of(asm.occurrence(first.id)), "Open Drawing").trigger()
pump()
check("it opens from there", win.in_drawing and win.drawing.path == paired)
win.open_path(asm.path)
pump()
action = in_menu(FROM_PART)
check("the File menu speaks of the assembly", action.isEnabled()
      and action.text() == "Create Drawing from Assembly", action.text())
from inventcraft.ui import assembly_browser as ab                   # noqa: E402

show = ab.show_tree_menu
ab.show_tree_menu = lambda m, *_a: menus.append(m)
tree = win.assembly_ui.browser
tree._menu(tree.visualItemRect(tree.topLevelItem(0)).center())
ab.show_tree_menu = show
entry(menus[-1], "Create Drawing from Assembly").trigger()
pump()
check("and the top of its tree makes one", win.in_drawing
      and win.drawing.title == "Conjunto"
      and win.drawing_ui._placer.dialog.path() == asm.path)
win.drawing_ui.end_placement()

QtWidgets.QFileDialog.getSaveFileName = get_name
print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
