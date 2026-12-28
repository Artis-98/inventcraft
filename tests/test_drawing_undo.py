"""Every change on a drawing is one step: Undo brings back what was there,
Redo what was made of it, by the arrow and by the keys.

Dragging a view, a label or a table left no step: Ctrl+Z after it took back
the change before, and the drag with it.
"""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402

from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg, hlr  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_drawundo_")
BOX = QtWidgets.QMessageBox
Qt = QtCore.Qt
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1400, 900)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra)[:300] if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def pump(n=6):
    for _ in range(n):
        app.processEvents()
        time.sleep(0.002)


def block(name, a, holes=True):
    part = Document()
    part.add_feature(PrimitiveFeature(kind="box", a=a, b="30", c="10",
                                      body_name="Solid1"))
    if holes:
        for at in ("15", "40"):
            part.add_feature(PrimitiveFeature(
                kind="cylinder", a="4", b="10", origin=(at, "15", "0"),
                operation="cut"))
    part.rebuild()
    assert not [f for f in part.features if f.error]
    return part.save(os.path.join(WORK, name))


BLOCK = block("Block", "60")
PIN = block("Pin", "12", False)
rig = AssemblyDocument()
rig.path = os.path.join(WORK, "Rig.icasm")
rig.place(BLOCK)
rig.place(PIN)
rig.occurrences[1].placement.position = [0.0, 0.0, 30.0]
RIG = rig.save(rig.path)

win.new_drawing(prompt=False)
win.drawing.path = os.path.join(WORK, "Sheet.icdraw")
ui, canvas = win.drawing_ui, win.sheet_canvas


def doc():
    return win.drawing


def sheet():
    return win.drawing.active()


def view(i=0):
    return sheet().views[i]


def note(i=-1):
    return sheet().annotations[i]


def differs(a, b, at=""):
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b), key=str)
                for d in differs(a.get(k), b.get(k), "%s.%s" % (at, k))]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b))
                for d in differs(x, y, "%s[%d]" % (at, i))]
    return [] if a == b else ["%s: %s | %s" % (at, str(a)[:60], str(b)[:60])]


def state():
    """All a file would hold, the lines of the views too."""
    ui.refine_now()
    pump()
    held = json.loads(doc().snapshot())
    held.pop("active_sheet", None)
    lines = {}
    for s in doc().sheets:
        for v in s.views:
            p = v.projection
            lines[str(v.id)] = None if p is None else [
                len(p.lines), [round(c, 4) for c in p.box]]
    return {"data": held, "lines": lines}


def keys(key, shift=False):
    QtTest.QTest.keyClick(canvas, key, Qt.ControlModifier
                          | (Qt.ShiftModifier if shift else Qt.NoModifier))
    pump()


def change(name, do, steps=1, hand=None):
    """``do`` once, and back and on again both ways."""
    HAND["do"] = hand
    before, depth = state(), len(doc()._undo)
    do()
    after = state()
    HAND["do"] = None
    if before == after:
        check(name + ": something changed", False)
        return
    took = len(doc()._undo) - depth
    ways = ((win.qat_undo.click, win.qat_redo.click),
            (lambda: keys(Qt.Key_Z), lambda: keys(Qt.Key_Y)))
    wrong = []
    if took != steps:
        wrong.append("%d steps" % took)
    for (back, on), how in zip(ways, ("arrow", "keys")):
        for _ in range(steps):
            back()
            pump()
        gone = differs(before, state())
        if gone:
            wrong.append("undo by %s: %s" % (how, gone[:3]))
        for _ in range(steps):
            on()
            pump()
        gone = differs(after, state())
        if gone:
            wrong.append("redo by %s: %s" % (how, gone[:3]))
    check(name, not wrong, wrong)


HAND = {"do": None}


def answered(self):
    if HAND["do"]:
        HAND["do"](self)
    self.accept()
    return self.result()


QtWidgets.QDialog.exec = answered


def send(kind, at, button=Qt.NoButton, buttons=Qt.NoButton):
    at = QtCore.QPointF(at)
    QtWidgets.QApplication.sendEvent(canvas, QtGui.QMouseEvent(
        kind, at, QtCore.QPointF(canvas.mapToGlobal(at.toPoint())),
        button, buttons, Qt.NoModifier))
    pump(1)


def drag(at, by=(24, 16)):
    """The mouse pressed at a point of the window, moved and let go."""
    at = QtCore.QPointF(*at)
    end = at + QtCore.QPointF(*by)
    send(QtCore.QEvent.MouseButtonPress, at, Qt.LeftButton, Qt.LeftButton)
    for part in (0.5, 1.0):
        send(QtCore.QEvent.MouseMove, at + (end - at) * part, Qt.NoButton,
             Qt.LeftButton)
    send(QtCore.QEvent.MouseButtonRelease, end, Qt.LeftButton)
    pump()


def on_paper(x, y):
    return canvas.layout().to_device(x, y)


def spot(pick):
    """Where on the screen ``pick`` finds something, and what."""
    for y in range(4, canvas.height(), 6):
        for x in range(4, canvas.width(), 6):
            got = pick(x, y)
            if got is not None:
                yield (x, y), got


def grab(ident, table=False):
    for at, got in spot(canvas.parts_list_at if table
                        else canvas.annotation_at):
        if got == ident:
            return at
    raise AssertionError("not on the screen")


def grab_view(ident):
    for at, got in spot(canvas.view_at):
        if got == ident and canvas.annotation_at(*at) is None \
                and canvas.parts_list_at(*at) is None:
            return at
    raise AssertionError("not on the screen")


front = hlr.ORIENTATIONS["top"]
print("views")
change("a base view with a projection", lambda: ui.create_views(
    {"path": BLOCK, "scale": 1.0, "name": "Front", "centrelines": False},
    front[0], front[1], 120.0, 150.0, [(120.0, 220.0)]))
change("a projection of it", lambda: ui.create_projected(
    view().id, 220.0, 150.0))
change("a section", lambda: ui.create_section(
    view().id, (-40.0, 0.0), (40.0, 0.0), 120.0, 80.0))
change("its line moved", lambda: ui.recut_section(
    view(3).id, (-40.0, 5.0), (40.0, 5.0)))
change("a detail", lambda: ui.create_detail(
    sheet(), view(), (0.0, 0.0), 8.0, 260.0, 90.0))
change("its circle moved", lambda: (
    setattr(view(4), "centre", [5.0, 0.0]),
    ui._fence_moved(view(4).id, 0.0, 0.0, 8.0, view(4).tall)))
change("an auxiliary view", lambda: ui.create_auxiliary(
    view().id, 60.0, 220.0, 30.0))
change("that one deleted", lambda: ui.delete_view(view(5).id))
change("a crop", lambda: ui.crop_view(
    sheet(), view(1), (-20.0, -10.0, 20.0, 10.0)))
change("a break", lambda: ui._break(sheet(), view(2), 1, -4.0, 4.0))
canvas.select([view(2).id])
change("no break", ui.remove_breaks)
change("a break out", lambda: ui.break_out(
    sheet(), view(1), [(-9, -9), (9, -9), (9, 9), (-9, 9)], 5.0))
change("a view's properties", lambda: ui.view_properties(view().id),
       hand=lambda d: d.name.setText("Seen from above"))
canvas.fit()
pump(20)
change("a view dragged, what hangs on it too",
       lambda: drag(grab_view(view().id)))

print("dimensions, notes and symbols")
change("a dimension", lambda: (canvas.select([view().id]),
                               ui.add_dimension()))
change("a dimension placed with the tool", lambda: ui.place_dimension(
    sheet(), dwg.Annotation(kind=dwg.LINEAR, view=view().id,
                            points=[[-30.0, -15.0], [-30.0, 15.0]],
                            offset=[-12.0, 0.0])))
change("a dimension dragged", lambda: drag(grab(note().id)))
change("its text", lambda: ui.edit_annotation(note().id),
       hand=lambda d: d.words.setText("2x <>"))


def leg():
    """The second leg of the dimension taken to another point."""
    canvas.select([], [note().id])
    v, p = view(), note().points[1]
    x, y = on_paper(v.x + p[0], v.y + p[1])
    drag((x, y), (0, 30))


change("a dimension's leg dragged", leg)
change("all of them", lambda: ui.auto_dimension(view(1).id))
change("a note", lambda: (doc().push_undo(), doc().add_annotation(
    sheet(), dwg.Annotation(kind=dwg.NOTE, view=view().id, text="Deburr",
                            points=[[50.0, 40.0]], offset=[0.0, 0.0])),
    canvas.update()))
change("a note dragged", lambda: drag(grab(note().id)))
change("a surface symbol", lambda: ui.add_symbol(
    sheet(), view(), dwg.SURFACE, (0.0, 15.0), "3.2"))
change("a symbol turned", lambda: ui.turn_symbol(note().id))
change("a symbol flipped", lambda: ui.flip_symbol(note().id))
change("a symbol larger", lambda: ui.size_symbol(note().id, 2.0))
change("a symbol dragged", lambda: drag(grab(note().id)))
change("centre lines", lambda: ui.automated_centrelines(view().id))
change("a label deleted", lambda: (canvas.select([], [note().id]),
                                   ui.delete_selected()))

print("tables")
change("a hole table", lambda: ui.add_hole_table(
    sheet(), view(), (-30.0, -15.0)))
change("a hole table dragged", lambda: drag(grab(
    sheet().parts_lists[-1].id, True), (30, 40)))
change("it deleted", lambda: ui.delete_parts_list(
    sheet().parts_lists[-1].id))


def history(dialog):
    if hasattr(dialog, "add_revision"):
        dialog.add_revision()


change("a revision table", ui.revision_table, hand=history)
change("a revision more", ui.revision_table, hand=history)
change("a revision table dragged", lambda: drag(grab(
    sheet().revision_tables[0].id, True), (-30, 40)))

print("sheets and styles")
change("the sheet's size", ui.sheet_setup,
       hand=lambda d: d.size.setCurrentText("A2"))
change("a sheet's name", lambda: ui._commit_sheet_rename(
    sheet().id, "Plate"))
change("a new sheet", ui.new_sheet)


def styled(dialog):
    style = dialog.styles["dimension"]
    style.text_height = style.text_height + 1.0


change("a style", ui.edit_styles, hand=styled)
harness.answer(question=BOX.Yes)
change("a sheet deleted", ui.delete_sheet)
change("a sheet copied", ui.duplicate_sheet)

print("an assembly on a sheet")
change("a new sheet for it", ui.new_sheet)
change("its view", lambda: ui.create_views(
    {"path": RIG, "scale": 1.0, "name": "Rig"},
    *hlr.ORIENTATIONS["front"], 150.0, 150.0, []))
canvas.select([view().id])
change("balloons", ui.auto_balloon)
change("a balloon dragged", lambda: drag(grab(note().id)))
change("in two columns", lambda: ui.arrange_balloons(view().id))
change("a parts list", ui.add_parts_list)
change("a parts list dragged", lambda: drag(grab(
    sheet().parts_lists[-1].id, True), (-30, -40)))

print("a click is no change")
depth = len(doc()._undo)
drag(grab(note().id), (0, 0))
check("no step", len(doc()._undo) == depth, len(doc()._undo) - depth)

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
