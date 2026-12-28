"""The windows of a drawing and of the studies: OK with nothing changed
leaves nothing to save, OK with something changed puts the star on,
and Cancel leaves everything as it was.
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core import studio  # noqa: E402
from inventcraft.core.studio import Action  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402
from inventcraft.simulation import airflow, motion  # noqa: E402
from inventcraft.simulation import study as core  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_ok_")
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


def star_soon():
    end = time.time() + 5
    while not titled() and time.time() < end:
        pump()
    return titled()


def pump(n=6):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.003)


def titled():
    return win.windowTitle().endswith("*")


def saved():
    win.save_document()
    pump()
    assert not win.session.active.modified and not titled()
    return win.session.active.document.snapshot()


# a window that waits for its answer: what is done in it, then OK or Cancel
HAND = {"do": None, "ok": True}


def answered(self):
    if HAND["do"]:
        HAND["do"](self)
    (self.accept if HAND["ok"] else self.reject)()
    return self.result()


QtWidgets.QDialog.exec = answered


def window(name, opens, change=None, ok=None):
    """One window: OK as it is, a change and Cancel, a change and OK.
    ``ok`` presses OK in one that does not wait for its answer."""
    def go(do, yes):
        HAND.update(do=do, ok=yes)
        made = opens()
        if ok is not None:
            if do:
                do(made)
            ok(made, yes)
        pump()
    was = saved()
    go(None, True)
    now = win.session.active.document.snapshot()
    check(name + ": OK as it is leaves no star",
          not win.session.active.document.modified and not titled(),
          (win.session.active.document.modified, titled(), now == was))
    if change is None:
        return
    was = saved()
    go(change, False)
    check(name + ": changed and cancelled, as it was",
          win.session.active.document.snapshot() == was and not titled(),
          (win.session.active.document.snapshot() == was, titled()))
    was = saved()
    go(change, True)
    check(name + ": changed, OK, and the star",
          win.session.active.document.snapshot() != was
          and win.session.active.document.modified and star_soon(),
          (win.session.active.document.snapshot() != was,
           win.session.active.document.modified, titled()))


doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="80", b="40", c="10"))
for x in ("20", "60"):
    hole = PrimitiveFeature(kind="cylinder", a="4", b="20")
    hole.origin, hole.operation = [x, "20", "-5"], CUT
    doc.add_feature(hole)
PLATE = doc.save(os.path.join(WORK, "Plate.icpart"))
rig = AssemblyDocument()
rig.path = os.path.join(WORK, "Rig.icasm")
for _ in range(2):
    rig.place(PLATE)
rig.occurrences[1].placement.position = [0.0, 0.0, 40.0]
RIG = rig.save(rig.path)

print("a drawing")
win.new_drawing(prompt=False)
pump()
win.drawing.path = os.path.join(WORK, "Sheet.icdraw")
win.save_document()
ui, doc = win.drawing_ui, win.drawing
sheet = doc.active()
base = ui.create_views({"path": RIG, "scale": 1.0, "display": "hidden"},
                       [0.0, 0.0, 1.0], [0.0, 1.0, 0.0], 150.0, 150.0,
                       [[150.0, 230.0]])
pump(40)
sheet = doc.active()
base = sheet.views[0]
one = ui.place_dimension(sheet, dwg.Annotation(
    kind=dwg.LINEAR, view=base.id, points=[[-40.0, -20.0], [40.0, -20.0]],
    offset=[0.0, -12.0]))
note = doc.add_annotation(sheet, dwg.Annotation(
    kind=dwg.NOTE, view=base.id, points=[[0.0, 40.0]], text="By hand"))
mark = ui.add_symbol(sheet, base, dwg.SYMBOLS[0], (40.0, 0.0), text="A")
ui.add_parts_list()
pump(20)
parts = sheet.parts_lists[0]
free = dwg.PartsList.of_cells(["Part", "From"], [["Screw", "Shop"]],
                              title="Free")
doc.add_parts_list(sheet, free)
ui.revision_table()
ui.edit_annotation(note.id)             # as its own window writes one


def by_name(**values):
    def do(dialog):
        for key, value in values.items():
            w = getattr(dialog, key)
            if isinstance(w, QtWidgets.QComboBox):
                w.setCurrentIndex((w.currentIndex() + 1) % w.count())
            elif isinstance(w, QtWidgets.QAbstractButton):
                w.setChecked(not w.isChecked())
            elif isinstance(w, QtWidgets.QLineEdit):
                w.setText(value)
            else:
                w.setValue(value)
    return do


window("Edit Sheet", ui.sheet_setup, by_name(size=0))
window("a dimension", lambda: ui.edit_annotation(one.id),
       by_name(words="2x <>"))
window("a note", lambda: ui.edit_annotation(note.id),
       lambda d: d.edit.setPlainText("Another"))
window("a symbol", lambda: ui.edit_annotation(mark.id),
       by_name(all_round=0))
window("a view", lambda: ui.view_properties(sheet.views[1].id),
       lambda d: d.own_scale.setChecked(not d.own_scale.isChecked()))
window("the parts list", lambda: ui.parts_list_properties(parts.id),
       by_name(title="Made of"))
window("a table", lambda: ui.parts_list_properties(free.id),
       by_name(title="Bought"))
window("the revision table", ui.revision_table,
       lambda d: d.add_revision())
window("the border", ui.edit_border, by_name(margin=14.0))


def iso(dialog):
    dialog.standard.setCurrentText("ISO")
    dialog.use_standard()


HAND.update(do=iso, ok=True)
ui.edit_styles()
doc.standard = "ANSI"
window("the styles, only another projection", ui.edit_styles, iso)
check("and it is first angle again", doc.standard == "ISO", doc.standard)
saved()
ui.edit_view(base.id)
pump(30)
box = ui._placer.dialog
box.place_requested.emit()
pump(30)
check("the base view's window: OK as it is leaves no star", not titled())
for what, press in (("turned", lambda: ui.turn_symbol(mark.id)),
                    ("flipped", lambda: ui.flip_symbol(mark.id)),
                    ("made bigger", lambda: ui.size_symbol(mark.id, 1.25))):
    saved()
    press()
    check("a symbol %s: the star too" % what, star_soon())
saved()
ui.rebuild(force=True)
pump()
check("drawn again: nothing to save", not titled())

print("a study")


def accept(dialog, yes):
    (dialog.accept if yes else dialog.reject)()


def studies(go, kind, point, item_change, settings):
    assert go.enter()
    pump()
    d = go.add(kind)
    win.viewport.set_view("iso")
    win.viewport.fit_all()
    pump(40)
    x, y = win.viewport.project(point)
    at = QtCore.QPoint(int(x), int(y))
    QtTest.QTest.mouseMove(win.viewport, at)
    pump(10)
    QtTest.QTest.mouseClick(win.viewport, QtCore.Qt.LeftButton,
                            QtCore.Qt.NoModifier, at)
    pump(10)
    check(kind + " put on", not d.problem(), d.problem())
    d.accept()
    pump()
    saved()
    item = go.study.items[0].id
    window(kind, lambda: go.edit(item), item_change, accept)
    window(kind + ", the settings", go.settings, settings)
    go.leave()


win.open_path(PLATE)
studies(win.simulation, core.FORCE, (40, 20, 10),
        by_name(name="Pull"), by_name(fine=2.5))
studies(win.airflow, airflow.WARM, (40, 20, 10), by_name(name="Warm"), by_name(air="31"))
win.open_path(RIG)
studies(win.motion, motion.PUSH, (40, 20, 50),
        by_name(name="Shove"), by_name(drop="12"))

print("an animation")
film = win.studio
assert film.enter()
film.new()
film.keep_undo()
film.animation.actions.append(Action(
    id=1, kind=studio.FADE, components=[win.assembly.occurrences[1].id],
    finish="50"))
film.edited()
window("a fade", lambda: film.edit(1), lambda d: d.end_value.setText("20"),
       lambda d, yes: d._ok() if yes else d.reject())
saved()
film.set_repeat(not film.animation.repeat)
check("played over and over: the star too", star_soon())
print("%d failures" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
