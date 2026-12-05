"""The manufacturing commands' windows: the sheet metal check, the shop,
the bend table and the punch library; and for frames, corners by
intent, the saw cut list, base plates, gussets and welds; for pipes, the
bender check and bend tables, line numbers and spool drawings; for
cables, the wire lengths.

Every command here takes the main window and works on what it has open,
or what is picked in the tree.  The sums are all in core (sheetrules,
punches, framework, piping, cables); these only ask and show.
"""
from __future__ import annotations

import os
from typing import List, Optional, Tuple

from PySide6 import QtCore, QtWidgets

from ..core import frames
from .theme import C


class TextReport(QtWidgets.QDialog):
    """Lines of a report, laid out in tables, to read, copy or save."""

    def __init__(self, parent, title: str, text: str,
                 save_name: str = "", save_filter: str = "Text (*.txt)"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(620, 460)
        self.text = text
        self.save_name, self.save_filter = save_name, save_filter
        layout = QtWidgets.QVBoxLayout(self)
        from .reportview import ReportView
        self.view = ReportView(text, self)
        layout.addWidget(self.view, 1)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Close, self)
        copy = self.buttons.addButton("Copy",
                                      QtWidgets.QDialogButtonBox.ActionRole)
        copy.clicked.connect(
            lambda: QtWidgets.QApplication.clipboard().setText(self.text))
        if save_name:
            save = self.buttons.addButton(
                "Save As...", QtWidgets.QDialogButtonBox.ActionRole)
            save.clicked.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def save(self, path: str = "") -> str:
        if not path:
            path, _ = QtWidgets.QFileDialog.getSaveFileName(
                self, self.windowTitle(), self.save_name, self.save_filter)
        if path:
            with open(path, "w", encoding="utf-8", newline="") as fp:
                fp.write(getattr(self, "save_text", self.text))
        return path


def _show(host, dialog) -> QtWidgets.QDialog:
    host._manufacture_dialog = dialog
    dialog.show()
    dialog.raise_()
    return dialog


def _say(host, text: str, warn: bool = False) -> None:
    host.status_message.setStyleSheet("color: %s;" % C.warn if warn else "")
    host.status_message.setText(text)


# ---------------------------------------------------------- sheet metal

def _sheet_part(host):
    doc = getattr(host, "document", None) if getattr(host, "in_part", False) \
        else None
    if doc is None or getattr(doc, "sheet_metal", None) is None:
        _say(host, "Open a sheet metal part first.", True)
        return None
    return doc


def sheet_check(host) -> Optional[TextReport]:
    from ..core import sheetrules
    doc = _sheet_part(host)
    if doc is None:
        return None
    shop = sheetrules.load_shop()
    found = sheetrules.check(doc, shop)
    marks = {"ok": "OK  ", "note": "NOTE", "warning": "WARN",
             "fault": "FAIL"}
    lines = ["%s  %s" % (marks.get(f.level, f.level), f.text)
             for f in found]
    lines += ["", "Rules: " + "; ".join(
        sheetrules.rules_for(doc.material).lines()),
        "Shop: " + "; ".join(shop.lines())]
    return _show(host, TextReport(host, "Check Sheet", "\n".join(lines)))


def bend_table(host) -> Optional[TextReport]:
    from ..core import sheetmetal, sheetrules
    doc = _sheet_part(host)
    if doc is None:
        return None
    try:
        flat = sheetmetal.flat_pattern(doc)
    except Exception as exc:                            # noqa: BLE001
        _say(host, "It does not unfold: %s" % exc, True)
        return None
    rows = sheetrules.bend_table(flat, sheetrules.rules_for(
        doc.material).k_factor)
    if not rows:
        _say(host, "This part has no bends.")
        return None
    report = TextReport(host, "Bend Table", sheetrules.bend_table_text(rows),
                        "Bend table.csv", "CSV (*.csv)")
    report.save_text = "Bend,Direction,Angle,Radius,Length\n" + "".join(
        "%d,%s,%.2f,%.3f,%.2f\n" % (r.number, r.direction, r.angle,
                                    r.radius, r.length) for r in rows)
    return _show(host, report)


class ShopDialog(QtWidgets.QDialog):
    """The workshop's machines, kept in the settings folder."""

    FIELDS = (("table_x", "Plasma table X", "mm"),
              ("table_y", "Plasma table Y", "mm"),
              ("max_cut", "Thickest cut", "mm"),
              ("kerf", "Torch kerf", "mm"),
              ("brake_length", "Press brake length", "mm, 0 for none"),
              ("brake_max_thickness", "Press brake up to", "mm"))

    def __init__(self, parent=None) -> None:
        from ..core import sheetrules
        super().__init__(parent)
        self.setWindowTitle("Shop")
        self.shop = sheetrules.load_shop()
        form = QtWidgets.QFormLayout(self)
        self.edits = {}
        for key, label, unit in self.FIELDS:
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(0.0, 100000.0)
            box.setDecimals(2)
            box.setSuffix(" " + unit.split(",")[0])
            box.setValue(float(getattr(self.shop, key)))
            if "," in unit:
                box.setToolTip(unit)
            form.addRow(label, box)
            self.edits[key] = box
        self.notes = QtWidgets.QLineEdit(self.shop.notes)
        form.addRow("Notes", self.notes)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def accept(self) -> None:
        from ..core import sheetrules
        for key, box in self.edits.items():
            setattr(self.shop, key, float(box.value()))
        self.shop.notes = self.notes.text()
        sheetrules.save_shop(self.shop)
        super().accept()


def shop(host) -> ShopDialog:
    return _show(host, ShopDialog(host))


class PunchLibraryDialog(QtWidgets.QDialog):
    """The punches: the built-in ones, read only, and your own."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Punch Library")
        self.resize(560, 420)
        layout = QtWidgets.QVBoxLayout(self)
        self.list = QtWidgets.QListWidget()
        layout.addWidget(self.list, 1)
        form = QtWidgets.QFormLayout()
        self.name = QtWidgets.QLineEdit()
        self.shape = QtWidgets.QComboBox()
        from ..core import punches
        for s in punches.SHAPES:
            self.shape.addItem(s.replace("_", " ").capitalize(), s)
        self.a = QtWidgets.QDoubleSpinBox()
        self.b = QtWidgets.QDoubleSpinBox()
        self.c = QtWidgets.QDoubleSpinBox()
        for box in (self.a, self.b, self.c):
            box.setRange(0.0, 1000.0)
            box.setDecimals(2)
            box.setSuffix(" mm")
        form.addRow("Name", self.name)
        form.addRow("Shape", self.shape)
        form.addRow("Size (across, side, length)", self.a)
        form.addRow("Width, flat or small end", self.b)
        form.addRow("Keyhole centres", self.c)
        layout.addLayout(form)
        self.points = []                # an outline punch's shape
        row = QtWidgets.QHBoxLayout()
        sketch = QtWidgets.QPushButton("From a Sketch...")
        sketch.setToolTip("Any shape of your own: a closed shape drawn in "
                          "a sketch of the part open now")
        sketch.clicked.connect(self.from_sketch)
        row.addWidget(sketch)
        add = QtWidgets.QPushButton("Save Punch")
        add.clicked.connect(self.add)
        remove = QtWidgets.QPushButton("Remove Mine")
        remove.clicked.connect(self.remove)
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.accept)
        row.addWidget(close)
        layout.addLayout(row)
        self.message = QtWidgets.QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        from ..core import punches as _p
        where = QtWidgets.QLabel("Your own are kept in %s, beside your own "
                                 "steel profiles." % _p.library_folder())
        where.setProperty("hint", True)
        where.setWordWrap(True)
        layout.addWidget(where)
        self.list.currentItemChanged.connect(self._picked)
        self.fill()

    def from_sketch(self, feature_id: int = 0) -> bool:
        """The punch's shape from a closed shape in a sketch of the part
        open now."""
        from ..core import punches
        host = self.parent()
        doc = getattr(host, "document", None)
        sketches = [f for f in getattr(doc, "sketch_features",
                                       lambda: [])() if not f.suppressed]
        if not sketches:
            self.message.setText("Open a part with the punch's shape drawn "
                                 "in a sketch first.")
            return False
        chosen = next((f for f in sketches if f.id == feature_id), None)
        if chosen is None and len(sketches) == 1:
            chosen = sketches[0]
        if chosen is None:
            names = [f.name for f in sketches]
            name, ok = QtWidgets.QInputDialog.getItem(
                self, "From a Sketch", "Sketch", names, len(names) - 1,
                False)
            if not ok:
                return False
            chosen = sketches[names.index(name)]
        try:
            self.points = punches.outline_from_sketch(chosen.sketch)
        except Exception as exc:                        # noqa: BLE001
            self.message.setText(str(exc).capitalize() + ".")
            return False
        self.shape.setCurrentIndex(self.shape.findData("outline"))
        if not self.name.text().strip():
            self.name.setText(chosen.name)
        xs = [p[0] for p in self.points]
        ys = [p[1] for p in self.points]
        self.message.setText("Outline from %s: %g x %g mm. Name it and Save "
                             "Punch." % (chosen.name, round(max(xs) - min(xs),
                                                           2),
                                         round(max(ys) - min(ys), 2)))
        return True

    def fill(self) -> None:
        from ..core import punches
        mine = {p.name for p in punches.own()}
        self.list.clear()
        for p in punches.library():
            item = QtWidgets.QListWidgetItem("%s   %s%s" % (
                p.name, p.describe(), "   (mine)" if p.name in mine else ""))
            item.setData(QtCore.Qt.UserRole, p.name)
            self.list.addItem(item)

    def _picked(self, item, _old=None) -> None:
        from ..core import punches
        if item is None:
            return
        p = punches.find(item.data(QtCore.Qt.UserRole))
        self.name.setText(p.name)
        self.shape.setCurrentIndex(max(0, self.shape.findData(p.shape)))
        self.a.setValue(p.a)
        self.b.setValue(p.b)
        self.c.setValue(p.c)
        self.points = [list(q) for q in getattr(p, "points", [])]

    def add(self) -> None:
        from ..core import punches
        name = self.name.text().strip()
        if not name:
            self.message.setText("Give it a name.")
            return
        try:
            punches.save(punches.Punch(name, self.shape.currentData(),
                                       self.a.value(), self.b.value(),
                                       self.c.value(),
                                       [list(q) for q in self.points]))
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.message.setText("Saved %s." % name)
        self.fill()

    def remove(self) -> None:
        from ..core import punches
        name = self.name.text().strip()
        if name not in {p.name for p in punches.own()}:
            self.message.setText("Only your own punches can be removed.")
            return
        punches.remove(name)
        self.message.setText("Removed %s." % name)
        self.fill()


def punch_library(host) -> PunchLibraryDialog:
    return _show(host, PunchLibraryDialog(host))


# --------------------------------------------------------------- frames

def _frame(host, need_members: int = 0
           ) -> Optional[Tuple[object, int, List[int]]]:
    """The frame to work on and its picked members: those picked in the
    tree, else a frame picked in the view, else the only frame here and
    every member of it.  With two frames and none picked it asks for a
    click on one in the view, and runs the command again on it."""
    from .frames_ui import frame_ids, load_frame
    if getattr(host, "assembly", None) is None:
        _say(host, "Open an assembly with a frame first.", True)
        return None
    try:
        oid, members = host._tree_frame_members()
    except Exception:                                   # noqa: BLE001
        oid, members = 0, []
    if not oid:
        found = frame_ids(host.assembly)
        try:
            seen = [o for o in host.viewport.selected_components()
                    if o in found]
        except Exception:                               # noqa: BLE001
            seen = []
        if seen:
            oid = seen[0]
        elif len(found) == 1:
            oid = found[0]
        elif not found:
            _say(host, "There is no frame in this assembly.", True)
            return None
        else:
            _ask_for_frame(host, found)
            return None
    frame_doc = load_frame(host.assembly, oid)
    if not members:
        members = [m.id for m in frame_doc.frame.members]
    if len(members) < need_members:
        _say(host, "Pick %d member(s) in the tree first." % need_members,
             True)
        return None
    return frame_doc, oid, list(members)


def _ask_for_frame(host, found) -> None:
    """Two frames or more and none picked: the next click on one in the
    view picks it, and the command that asked runs again."""
    import inspect
    caller = inspect.stack()[2].function
    again = globals().get(caller)

    def took():
        try:
            picked = [o for o in host.viewport.selected_components()
                      if o in found]
        except Exception:                               # noqa: BLE001
            picked = []
        # one click only: a miss hands the view back too
        host.view_picker = None
        if not picked:
            _say(host, "That is not a frame; run the command again.", True)
            return
        if callable(again):
            again(host)

    host.view_picker = took
    _say(host, "Click the frame in the view (or its members in the tree).")


def corners_by_intent(host) -> int:
    from ..core import framework
    from .frames_ui import frame_changed, frame_step
    got = _frame(host)
    if got is None:
        return 0
    frame_doc, oid, members = got
    frame_step(host.assembly, oid)
    made = framework.apply_corners(frame_doc, members)
    frame_changed(host, frame_doc)
    _say(host, "%d joint(s) made: %s" % (len(made), "; ".join(
        j.why for j in made[:4]) + ("..." if len(made) > 4 else ""))
        if made else "No corners to joint among those members.")
    return len(made)


class SawCutDialog(TextReport):
    """The straight members' cut list, nested into stock bars."""

    def __init__(self, host, frame_doc) -> None:
        from ..core import framework
        self.frame_doc = frame_doc
        self.pieces = framework.cut_pieces(frame_doc)
        super().__init__(host, "Saw Cut List", "", "Saw cut list.csv",
                         "CSV (*.csv)")
        row = QtWidgets.QHBoxLayout()
        self.stock = QtWidgets.QDoubleSpinBox()
        self.stock.setRange(100.0, 20000.0)
        self.stock.setValue(6000.0)
        self.stock.setSuffix(" mm bars")
        self.kerf = QtWidgets.QDoubleSpinBox()
        self.kerf.setRange(0.0, 10.0)
        self.kerf.setValue(3.0)
        self.kerf.setSuffix(" mm blade")
        for w in (self.stock, self.kerf):
            w.valueChanged.connect(self.refill)
            row.addWidget(w)
        row.addStretch(1)
        self.layout().insertLayout(0, row)
        self.refill()

    def refill(self) -> None:
        from ..core import framework
        bars = framework.nest(self.pieces, self.stock.value(),
                              self.kerf.value())
        lines = ["%-6s  %-28s %9s  %7s  %7s" % ("Member", "Profile",
                                               "Length", "End A", "End B")]
        for p in self.pieces:
            lines.append("%-6d  %-28s %9.1f  %6.1f°  %6.1f°" % (
                p.member, p.profile[:28], p.length, p.angle_a,
                p.angle_b))
        lines += ["", "Nested:"] + framework.nest_lines(bars)
        self.text = "\n".join(lines)
        self.save_text = framework.nest_csv(bars)
        self.view.setPlainText(self.text)


def saw_cut_list(host) -> Optional[SawCutDialog]:
    got = _frame(host)
    if got is None:
        return None
    return _show(host, SawCutDialog(host, got[0]))


def _place_and_save(host, frame_doc, oid, make) -> Optional[object]:
    from .frames_ui import frame_changed, frame_step
    frame_step(host.assembly, oid)
    try:
        o = make()
    except ValueError as exc:
        _say(host, str(exc), True)
        return None
    frame_doc.save(frame_doc.path)
    frame_changed(host, frame_doc)
    return o


def _foot(frame_doc, members):
    """Where a base plate goes when nothing says: the lowest end of the
    members given, a leg's foot; (member, "start" or "end")."""
    axes = frames.member_axes(frame_doc)
    best = None
    for mid in members:
        if mid not in axes:
            continue
        a, b, _r = axes[mid]
        for end, p in (("start", a), ("end", b)):
            key = (round(float(p[2]), 6), -abs(float(a[2]) - float(b[2])))
            if best is None or key < best[0]:
                best = (key, mid, end)
    return (best[1], best[2]) if best else (members[0], "start")


def _leg_and_rail(frame_doc, members):
    """Two members meeting square at a corner, one standing up: where a
    gusset is wanted, rather than flat in the top's corner."""
    import math as _m
    axes = frames.member_axes(frame_doc)
    pairs = []
    for i, ma in enumerate(members):
        for mb in members[i + 1:]:
            if ma not in axes or mb not in axes:
                continue
            a0, a1, _ra = axes[ma]
            b0, b1, _rb = axes[mb]
            if not any(_m.dist(p, q) < 1e-3 for p in (a0, a1)
                       for q in (b0, b1)):
                continue
            da = [a1[k] - a0[k] for k in range(3)]
            db = [b1[k] - b0[k] for k in range(3)]
            la = _m.sqrt(sum(c * c for c in da)) or 1.0
            lb = _m.sqrt(sum(c * c for c in db)) or 1.0
            square = abs(sum(da[k] * db[k] for k in range(3)) / la / lb)
            upright = max(abs(da[2]) / la, abs(db[2]) / lb)
            pairs.append((square > 0.05, -upright, ma, mb))
    if not pairs:
        return members[0], members[1]
    pairs.sort()
    return pairs[0][2], pairs[0][3]


def base_plate(host, end: str = ""):
    """A base plate on the foot of a leg: the member picked in the tree,
    or the lowest end of the frame, its lower end."""
    from ..core import framework
    got = _frame(host, 1)
    if got is None:
        return None
    frame_doc, oid, members = got
    member, foot = _foot(frame_doc, members)
    end = end or foot
    o = _place_and_save(host, frame_doc, oid, lambda: framework.base_plate(
        frame_doc, member, end))
    if o is not None:
        _say(host, "Base plate on the %s of member %d." % (
            "foot" if end == foot else end, member))
    return o


def gusset(host):
    from ..core import framework
    got = _frame(host, 2)
    if got is None:
        return None
    frame_doc, oid, members = got
    if len(members) > 2:
        members = list(_leg_and_rail(frame_doc, members))
    o = _place_and_save(host, frame_doc, oid, lambda: framework.gusset(
        frame_doc, members[0], members[1]))
    if o is not None:
        _say(host, "Gusset between members %d and %d." % tuple(members[:2]))
    return o


def welds(host) -> Optional[TextReport]:
    from ..core import drawing as dwg
    from ..core import framework
    got = _frame(host)
    if got is None:
        return None
    found = framework.weld_points(got[0])
    lines = ["%-12s  %-22s  %s" % ("Members", "Where", "Weld")]
    for w in found:
        kind, size, _len, flags = dwg.weld_parts(w.text())
        lines.append("%-12s  %-22s  %s %s%s" % (
            "%d + %d" % w.members, "%.0f, %.0f, %.0f" % w.at, kind, size,
            ", all round" if "all_around" in flags else ""))
    lines += ["", "On a drawing: Annotate, Weld Symbols, on a view of the "
              "frame."]
    return _show(host, TextReport(host, "Welds", "\n".join(lines)))


# --------------------------------------------------------------- pipes

def _routed(frame_doc, kind: str = "pipe"):
    fd = frame_doc.frame
    geos = frames.member_geometries(fd, frames.skeleton_sketches(
        frames.skeleton_path(frame_doc)), [])
    return [(m, geos[m.id]) for m in fd.members
            if m.id in geos and frames.is_pipe(geos[m.id])
            and geos[m.id].fam.kind == kind]


def pipe_bends(host) -> Optional[TextReport]:
    from ..core import piping
    got = _frame(host)
    if got is None:
        return None
    frame_doc, _oid, members = got
    bender = piping.Bender.load()
    out = ["Bender: %s, least %g x d" % (
        ", ".join("R%g" % d for d in bender.dies) or "any radius",
        bender.min_ratio), ""]
    for m, geo in _routed(frame_doc):
        if m.id not in members:
            continue
        out.append("PIPE %d  %s%s" % (m.id, piping.size_label(geo.dims),
                                      "  line " + m.line_number
                                      if m.line_number else ""))
        problems = piping.check_bends(geo.route, geo.dims["d"], bender)
        out += ["  " + p for p in problems] or ["  The bender can make it"]
        # the points where they are in the model, as the spool drawing
        # lists them, not in the pipe's own axes
        import copy
        route = copy.copy(geo.route)
        pts = piping._member_points(frame_doc, m)
        if pts:
            route.points = pts
        out += ["  " + line for line in
                piping.bend_table_text(route).splitlines()]
        out.append("")
    if len(out) == 2:
        out.append("No pipes picked.")
    return _show(host, TextReport(host, "Pipe Bends", "\n".join(out),
                                  "Bend tables.txt"))


class LineNumberDialog(QtWidgets.QDialog):
    def __init__(self, parent, number: str, flow: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("Line Number")
        form = QtWidgets.QFormLayout(self)
        self.number = QtWidgets.QLineEdit(number)
        self.number.setPlaceholderText("100-CW-001")
        self.flow = QtWidgets.QComboBox()
        for data, text in (("", "Not said"), ("forward",
                                              "From its first point"),
                           ("back", "Towards its first point")):
            self.flow.addItem(text, data)
        self.flow.setCurrentIndex(max(0, self.flow.findData(flow)))
        form.addRow("Line number", self.number)
        form.addRow("Flow", self.flow)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


def set_line_number(frame_doc, member_ids, number: str, flow: str) -> int:
    n = 0
    for m in frame_doc.frame.members:
        if m.id in member_ids:
            m.line_number, m.flow = number.strip(), flow
            n += 1
    frame_doc.save(frame_doc.path)
    return n


def line_number(host, number: Optional[str] = None,
                flow: Optional[str] = None) -> int:
    got = _frame(host, 1)
    if got is None:
        return 0
    frame_doc, _oid, members = got
    first = frame_doc.frame.member(members[0])
    if number is None:
        dialog = LineNumberDialog(host, first.line_number, first.flow)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return 0
        number, flow = dialog.number.text(), dialog.flow.currentData()
    n = set_line_number(frame_doc, members, number, flow or "")
    _say(host, "%d pipe(s) on line %s." % (n, number or "(none)"))
    return n


def spool_drawing(host, line: Optional[str] = None,
                  path: str = "") -> Optional[str]:
    from ..core import piping
    got = _frame(host)
    if got is None:
        return None
    frame_doc = got[0]
    lines = piping.lines_of(frame_doc)
    if not lines:
        _say(host, "There are no pipes in this frame.", True)
        return None
    if line is None:
        names = sorted(lines)
        if len(names) == 1:
            line = names[0]
        else:
            label, ok = QtWidgets.QInputDialog.getItem(
                host, "Spool Drawing", "Line", [n or "(no number)"
                                                for n in names], 0, False)
            if not ok:
                return None
            line = "" if label == "(no number)" else label
    if not path:
        base = frame_doc.base_dir or os.path.dirname(frame_doc.path)
        from ..core import fileformat
        path = os.path.join(base, "Spool %s%s" % (
            line or "1", fileformat.extension_for(fileformat.DRAWING)))
    try:
        written = piping.spool_drawing(frame_doc, line, path)
    except Exception as exc:                            # noqa: BLE001
        _say(host, "No spool drawing: %s" % exc, True)
        return None
    if hasattr(host, "open_path"):
        host.open_path(written)
    _say(host, "Spool drawing of line %s written." % (line or "(none)"))
    return written


def wire_lengths(host) -> Optional[TextReport]:
    from ..core import cables
    got = _frame(host)
    if got is None:
        return None
    rows = cables.wire_lengths(got[0])
    if not rows:
        _say(host, "There are no cables in this frame: Insert Frame with a "
             "cable size.", True)
        return None
    report = TextReport(host, "Wire Lengths", cables.wire_text(rows),
                        "Wire lengths.csv", "CSV (*.csv)")
    report.save_text = "Cable,Size,Route mm,Cut mm,Bends\n" + "".join(
        "%d,%s,%.1f,%.1f,%d\n" % (r.member, r.size, r.route, r.cut, r.bends)
        for r in rows)
    return _show(host, report)
