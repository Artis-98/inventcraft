"""Fillet Weld, Weld All Joints and the Weld Bead Report (core/welds.py).

Fillet Weld works as Inventor's does: the command first, then a face on
one part and a face on the other, the size, and Apply for another one or
OK.  Two components picked before the command are welded on every seam
they make.
"""
from __future__ import annotations

import os
from typing import List, Optional

from PySide6 import QtWidgets

from ..core import welds
from .asm5_ui import _Form, _num
from .manufacture_ui import TextReport, _frame, _say, _show


def _folder(doc) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(doc.path)),
                        welds.FOLDER)


class FilletWeldDialog(_Form):
    def __init__(self, tools, ids=()):
        super().__init__(tools, "Fillet Weld", "welds")
        self.sides: List[Optional[tuple]] = [None, None]
        self.rows = []
        for n in (0, 1):
            button = QtWidgets.QPushButton()
            button.setCheckable(True)
            button.clicked.connect(lambda _c=False, k=n: self.ask(k))
            self.form.addRow("Faces %d" % (n + 1), button)
            self.rows.append(button)
        self.throat = self.line(
            "Throat a (mm)", "", "The bead's throat; empty takes 0.7 of the "
            "thinner wall, 3 mm at least")
        self.throat.setPlaceholderText("from the wall")
        self.all_round = QtWidgets.QCheckBox("Every seam the parts make")
        self.all_round.setToolTip("Weld all round, not only where the two "
                                  "picked faces meet")
        self.all_round.setChecked(True)
        self.form.addRow("", self.all_round)
        more = self.buttons.addButton(QtWidgets.QDialogButtonBox.Apply)
        more.clicked.connect(self.another)
        for n, oid in enumerate(list(ids)[:2]):
            self.sides[n] = (oid, None)
        self.active = 0 if self.sides[0] is None else 1
        self._pick(True)
        self._say_sides()

    # -- picking

    def _pick(self, on: bool) -> None:
        host = self.tools.host
        if on:
            host.view_picker = self.took
            host.viewport.clear_selection()
            host.viewport.set_selection_mode("face")
        else:
            if getattr(host, "view_picker", None) == self.took:
                host.view_picker = None
            host.viewport.set_selection_mode("assembly")

    def ask(self, side: int) -> None:
        self.active = side
        self._say_sides()

    def _say_sides(self) -> None:
        for n, button in enumerate(self.rows):
            held = self.sides[n]
            occ = self.doc.occurrence(held[0]) if held else None
            button.setText((occ.label + (", face" if held[1] else ""))
                           if occ else "Click a face")
            button.setChecked(n == self.active)
        self.buttons.button(QtWidgets.QDialogButtonBox.Ok).setEnabled(
            all(self.sides))

    def took(self) -> None:
        if getattr(self, "_busy", False):
            return
        self._busy = True
        try:
            for oid, shape in \
                    self.tools.host.viewport.selected_component_shapes():
                self.take(oid, shape)
            self.tools.host.viewport.clear_selection()
        finally:
            self._busy = False

    def take(self, oid: int, shape) -> bool:
        """A face picked in the view, for the side being asked for."""
        occ = self.doc.occurrence(oid)
        if occ is None or welds.is_weld(occ):
            return False
        other = self.sides[1 - self.active]
        if other and other[0] == oid:
            self.note.setText("That is on the same part; pick a face of the "
                              "other one.")
            return False
        held = self.doc.attach(occ, "face", occ.unplaced(shape))
        self.sides[self.active] = (oid, held)
        self.note.setText("")
        if self.sides[1 - self.active] is None:
            self.active = 1 - self.active
        self._say_sides()
        return True

    # -- laying it

    def apply(self):
        if not all(self.sides):
            raise ValueError("pick a face on each of the two parts")
        doc = self.doc
        (a, fa), (b, fb) = self.sides
        only = not self.all_round.isChecked()
        doc.push_undo([_folder(doc)] if doc.path else [])
        try:
            made = welds.add(doc, a, b, _num(self.throat.text()),
                             [fa] if only and fa else (),
                             [fb] if only and fb else ())
        except Exception:
            doc.drop_undo()
            raise
        self.tools.solved("%s: a%g, %.0f mm long." % (
            made.name, made.weld["size"], made.weld.get("length", 0.0)))
        return made

    def another(self):
        """Apply: this weld laid, and the dialog ready for the next."""
        try:
            self.result_value = self.apply()
        except ValueError as exc:
            self.note.setText(str(exc)[:1].upper() + str(exc)[1:] + ".")
            return None
        self.sides, self.active = [None, None], 0
        self.note.setText("")
        self._pick(True)
        self._say_sides()
        return self.result_value

    def done(self, result) -> None:
        self._pick(False)
        super().done(result)


def fillet_weld(host):
    tools = host.assembly_ui.tools
    if tools.doc is None:
        return None
    if not tools.doc.path:
        _say(host, "Save the assembly first: a weld has a file beside it.",
             True)
        return None
    ids = [i for i in tools.selected()
           if not welds.is_weld(tools.doc.occurrence(i))]
    return tools._open(FilletWeldDialog(tools, ids if len(ids) == 2 else ()))


def weld_joints(host) -> int:
    """A bead at every joint of the frame that has none."""
    from .frames_ui import frame_changed, frame_step
    got = _frame(host)
    if got is None:
        return 0
    frame_doc, oid, _members = got
    frame_doc.library = host.assembly.library
    frame_doc.rebuild()
    frame_step(host.assembly, oid, new_folders=[_folder(frame_doc)])
    made = welds.weld_frame(frame_doc)
    if not made:
        host.assembly.drop_undo()
        _say(host, "Every joint of the frame is welded already.")
        return 0
    frame_doc.save(frame_doc.path)
    frame_changed(host, frame_doc)
    _say(host, "%d weld(s), %.0f mm of bead." % (len(made), sum(
        o.weld.get("length", 0.0) for o in made)))
    return len(made)


def gather(doc) -> List[dict]:
    """The beads of an assembly and of everything in it."""
    rows = welds.report(doc)
    for o in doc.active():
        path = doc.component_path(o)
        if not path or not path.lower().endswith(".icasm"):
            continue
        inner = doc.library.sub_assembly(path, o.state_key)
        if inner is not None:
            rows += [dict(r, name="%s/%s" % (o.label, r["name"]))
                     for r in gather(inner)]
    return rows


def bead_report(host) -> Optional[TextReport]:
    """Every bead's size, length and weight; before there are any in a
    frame, the welds its joints call for."""
    doc = getattr(host, "assembly", None)
    if doc is None:
        return None
    rows = gather(doc)
    if not rows:
        from . import manufacture_ui
        return manufacture_ui.welds(host)
    lines = ["%-18s %-10s %-7s %9s %9s  %s" % (
        "Weld", "Type", "Throat", "Length", "Weight", "Between")]
    for r in rows:
        lines.append("%-18s %-10s a%-6g %6.0f mm %7.1f g  %s%s" % (
            r["name"], "Fillet" if r["kind"] == welds.FILLET else "Butt",
            r["throat"], r["length"], r["mass_g"], " + ".join(r["between"]),
            ", all round" if r["all_round"] else ""))
    lines += ["", "%d weld(s), %.0f mm of bead, %.1f g" % (
        len(rows), sum(r["length"] for r in rows),
        sum(r["mass_g"] for r in rows))]
    dialog = TextReport(host, "Weld Bead Report", "\n".join(lines),
                        "Weld beads.csv", "Spreadsheet (*.csv)")
    dialog.save_text = welds.csv(rows)
    return _show(host, dialog)


def edit_size(host, oid: int, size: Optional[float] = None) -> bool:
    """A bead's throat, asked for from its menu in the browser."""
    doc = host.assembly
    o = doc.occurrence(oid)
    if o is None or not welds.is_weld(o):
        return False
    if size is None:
        size, ok = QtWidgets.QInputDialog.getDouble(
            host, "Edit Weld", "Throat a (mm)", float(o.weld["size"]), 0.5,
            100.0, 2)
        if not ok:
            return False
    doc.push_undo([_folder(doc)])
    try:
        welds.set_size(doc, o, size)
    except ValueError as exc:
        doc.drop_undo()
        _say(host, str(exc), True)
        return False
    host.assembly_ui.tools.solved("%s: a%g." % (o.name, size))
    return True
