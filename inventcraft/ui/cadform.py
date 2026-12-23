"""The pieces every InventCraft window is made of, so they read as one
family: the heading with its icon, the field that takes picks and counts
them, a value box, a choice in words, the line that sums up what will be
made, and the row along the bottom with what it does on its button.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from . import icons
from .theme import C
from .widgets import ExpressionEdit, FormRows, SelectionField

SIZE = 28                       # the side of a pick or option button
RED = "#e0463c"


def _drawn(paint, size: int = 20) -> QtGui.QIcon:
    out = QtGui.QIcon()
    for ratio in (1.0, 2.0):
        px = QtGui.QPixmap(int(size * ratio), int(size * ratio))
        px.setDevicePixelRatio(ratio)
        px.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(px)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.scale(size / 20.0, size / 20.0)
        paint(p)
        p.end()
        out.addPixmap(px)
    return out


def arrow_icon(filled: bool, under: str = "", needed: bool = True
               ) -> QtGui.QIcon:
    """The sign on a pick field: a target while it still wants something,
    ticked once it has it.  One that may be left empty is grey."""
    def paint(p):
        warm = QtGui.QColor(under or (C.accent if needed or filled
                                      else C.text_dim))
        p.setPen(QtGui.QPen(warm, 1.7))
        if filled:
            p.setBrush(warm)
            p.drawEllipse(QtCore.QPointF(10, 10), 6.6, 6.6)
            pen = QtGui.QPen(QtGui.QColor(C.panel), 1.9)
            pen.setCapStyle(QtCore.Qt.RoundCap)
            p.setPen(pen)
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in (
                (7, 10.2), (9.2, 12.4), (13.2, 7.8))]))
            return
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawEllipse(QtCore.QPointF(10, 10), 5.2, 5.2)
        for x1, y1, x2, y2 in ((10, 2, 10, 6), (10, 14, 10, 18),
                               (2, 10, 6, 10), (14, 10, 18, 10)):
            p.drawLine(QtCore.QPointF(x1, y1), QtCore.QPointF(x2, y2))
    return _drawn(paint)


def dots_icon(kind: str) -> QtGui.QIcon:
    """The small signs beside a pattern's boxes and on its buttons; one
    not drawn here is an icon file of its own."""
    if kind.startswith("pp_"):
        return icons.icon(kind, 20)
    ink, warm = QtGui.QColor(C.text), QtGui.QColor(C.accent)

    def dot(p, x, y, colour, r=1.9):
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(colour)
        p.drawEllipse(QtCore.QPointF(x, y), r, r)

    def line(p, *xy, colour=ink, width=1.5, dash=False):
        pen = QtGui.QPen(colour, width)
        pen.setCapStyle(QtCore.Qt.RoundCap)
        if dash:
            pen.setDashPattern([2, 2])
        p.setPen(pen)
        p.setBrush(QtCore.Qt.NoBrush)
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(a, b) for a, b in
                                        zip(xy[::2], xy[1::2])]))

    def paint(p):
        if kind == "count":
            for k, x in enumerate((4, 10, 16)):
                dot(p, x, 10, warm if k == 0 else ink)
        elif kind == "count_down":
            for k, y in enumerate((4, 10, 16)):
                dot(p, 10, y, warm if k == 0 else ink)
        elif kind == "count_round":
            for k, (x, y) in enumerate(((10, 3.6), (15.5, 6.8), (15.5, 13.2),
                                        (10, 16.4), (4.5, 13.2),
                                        (4.5, 6.8))):
                dot(p, x, y, warm if k == 0 else ink, 1.7)
        elif kind == "spacing":
            line(p, 4, 4, 4, 16)
            line(p, 16, 4, 16, 16)
            line(p, 5.5, 10, 14.5, 10, colour=warm)
            line(p, 7.5, 8, 5.5, 10, 7.5, 12, colour=warm)
            line(p, 12.5, 8, 14.5, 10, 12.5, 12, colour=warm)
        elif kind == "angle":
            line(p, 3, 7, 10, 17, 17, 7)
            p.setPen(QtGui.QPen(warm, 1.6))
            p.drawArc(QtCore.QRectF(3.4, 3.4, 13.2, 13.2), 25 * 16, 130 * 16)
        elif kind == "flip":
            line(p, 3, 7, 16, 7, colour=warm)
            line(p, 12.5, 3.5, 16, 7, 12.5, 10.5, colour=warm)
            line(p, 17, 14, 4, 14)
            line(p, 7.5, 10.5, 4, 14, 7.5, 17.5)
        elif kind == "middle":
            line(p, 10, 2, 10, 18, dash=True, width=1.2)
            line(p, 3, 10, 17, 10, colour=warm)
            line(p, 6, 7, 3, 10, 6, 13, colour=warm)
            line(p, 14, 7, 17, 10, 14, 13, colour=warm)
        elif kind in ("whole", "centre", "base"):
            p.setPen(QtGui.QPen(ink, 1.3))
            p.setBrush(QtCore.Qt.NoBrush)
            p.drawRect(QtCore.QRectF(3, 3, 14, 14))
            if kind == "whole":
                for x in (6.6, 13.4):
                    for y in (6.6, 13.4):
                        dot(p, x, y, warm, 2.1)
            elif kind == "centre":
                for x, y in ((3, 10), (10, 3), (17, 10), (10, 17), (10, 10)):
                    dot(p, x, y, warm, 2.1)
            else:
                dot(p, 10, 10, warm, 2.4)
                line(p, 10, 5.5, 10, 14.5, width=1.0)
                line(p, 5.5, 10, 14.5, 10, width=1.0)
        elif kind == "equal":
            line(p, 5, 8, 15, 8, width=2)
            line(p, 5, 12.5, 15, 12.5, width=2)
        elif kind == "point":
            dot(p, 5, 10, QtGui.QColor(RED), 3)
            line(p, 9, 10, 17, 10)
            line(p, 13.5, 6.5, 17, 10, 13.5, 13.5)
        elif kind.startswith("chamfer"):
            line(p, 3, 4, 9, 4)
            line(p, 16, 11, 16, 17)
            line(p, 9, 4, 16, 11, colour=warm, width=1.9)
            f = p.font()
            f.setPixelSize(7)
            f.setBold(True)
            p.setFont(f)
            p.setPen(ink)
            a, b = {"chamfer_equal": ("D", "D"), "chamfer_two": ("1", "2"),
                    "chamfer_angle": ("D", "A")}.get(kind, ("", ""))
            p.drawText(QtCore.QPointF(4, 12.5), a)
            p.drawText(QtCore.QPointF(9.5, 17), b)
        elif kind == "dims":
            line(p, 4, 16, 4, 8)
            line(p, 16, 16, 16, 8)
            line(p, 4, 10, 16, 10, colour=warm)
            line(p, 6.5, 8, 4, 10, 6.5, 12, colour=warm)
            line(p, 13.5, 8, 16, 10, 13.5, 12, colour=warm)
        elif kind in ("inscribed", "circumscribed"):
            import math
            r = 7.6 if kind == "inscribed" else 7.6
            p.setPen(QtGui.QPen(ink, 1.4))
            turn = 0 if kind == "inscribed" else 30
            p.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(
                10 + r * math.cos(math.radians(60 * k + turn)),
                10 + r * math.sin(math.radians(60 * k + turn)))
                for k in range(6)]))
            p.setPen(QtGui.QPen(warm, 1.1))
            q = 7.6 if kind == "inscribed" else 6.6
            p.drawEllipse(QtCore.QPointF(10, 10), q, q)
            dot(p, 10, 10, ink, 1.3)
    return _drawn(paint)


class PickRow(SelectionField):
    """A pick field of a form: says what it wants, then what it has, with
    a cross that lets it go."""

    def __init__(self, tip: str = "", under: str = "", parent=None) -> None:
        super().__init__(tip, parent)
        self.clicked = self.button.clicked
        self.button.setFocusPolicy(QtCore.Qt.NoFocus)
        self.button.setToolTip(tip)
        if under:
            self.set_mark(under)

    def isChecked(self) -> bool:
        return self.button.isChecked()

    def setChecked(self, on: bool) -> None:
        self.button.setChecked(on)

    def set_words(self, text: str) -> None:
        """What it has; nothing at all when it still wants something."""
        if text != self.count.text():
            self.count.setText(text)

    def set_filled(self, on: bool) -> None:
        if on != self.filled:
            self.set_words("Picked" if on else "")


class Choice(QtWidgets.QWidget):
    """One of a few, each said in a word, side by side."""

    changed = QtCore.Signal(str)

    def __init__(self, options: Sequence[Tuple], parent=None) -> None:
        super().__init__(parent)
        line = QtWidgets.QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        line.setSpacing(0)
        self._group = QtWidgets.QButtonGroup(self)
        self.buttons: Dict[str, QtWidgets.QPushButton] = {}
        for key, words, *tip in options:
            b = QtWidgets.QPushButton(words)
            b.setObjectName("ChoiceButton")
            b.setCheckable(True)
            b.setAutoDefault(False)
            b.setFocusPolicy(QtCore.Qt.NoFocus)
            b.setToolTip(tip[0] if tip else "")
            b.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            self._group.addButton(b)
            line.addWidget(b, 1)
            self.buttons[key] = b
        next(iter(self.buttons.values())).setChecked(True)

    def value(self) -> str:
        return next(k for k, b in self.buttons.items() if b.isChecked())

    def set_value(self, key: str) -> None:
        if key in self.buttons:
            self.buttons[key].setChecked(True)


def heading(title: str, icon: str, help_text: str = "", *right
            ) -> QtWidgets.QHBoxLayout:
    """The top of every window: its icon, its name, and what helps."""
    out = QtWidgets.QHBoxLayout()
    out.setSpacing(8)
    if icon:
        badge = QtWidgets.QLabel()
        badge.setPixmap(icons.icon(icon, 22).pixmap(22, 22))
        out.addWidget(badge)
    words = QtWidgets.QLabel(title)
    words.setObjectName("PanelTitle")
    out.addWidget(words)
    out.addStretch(1)
    if help_text:
        mark = QtWidgets.QLabel("?")
        mark.setObjectName("PanelHelp")
        mark.setAlignment(QtCore.Qt.AlignCenter)
        mark.setFixedSize(20, 20)
        mark.setToolTip(help_text)
        out.addWidget(mark)
    for w in right:
        out.addWidget(w)
    out.title = words
    return out


class Summary(QtWidgets.QLabel):
    """What will be made, in one line: 12 instances, 60 x 30 mm."""

    def __init__(self) -> None:
        super().__init__("")
        self.setObjectName("Summary")
        self.setWordWrap(True)
        self.hide()

    def say(self, *parts) -> None:
        words = " \u00b7 ".join(str(p) for p in parts if p)
        self.setText("\u2713  " + words if words else "")
        self.setVisible(bool(words))


def counted(n: int, noun: str) -> str:
    return "%d %s%s" % (n, noun, "" if n == 1 else "s") if n else ""


class PickButton(QtWidgets.QToolButton):
    """An arrow that takes picks from the view while it is down."""

    def __init__(self, tip: str = "", under: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("FormButton")
        self.setCheckable(True)
        self.setFixedSize(SIZE, SIZE)
        self.setIconSize(QtCore.QSize(20, 20))
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setToolTip(tip)
        self._under = under
        self._filled = None
        self.set_filled(False)

    def set_filled(self, on: bool) -> None:
        if on != self._filled:
            self._filled = on
            self.setIcon(arrow_icon(on, self._under))

    @property
    def filled(self) -> bool:
        return bool(self._filled)


def option_button(kind: str, tip: str, checkable: bool = True
                  ) -> QtWidgets.QToolButton:
    out = QtWidgets.QToolButton()
    out.setObjectName("FormButton")
    out.setCheckable(checkable)
    out.setFixedSize(SIZE, SIZE)
    out.setIconSize(QtCore.QSize(20, 20))
    out.setIcon(dots_icon(kind))
    out.setToolTip(tip)
    out.setAccessibleName(tip)
    out.setFocusPolicy(QtCore.Qt.NoFocus)
    return out


def sign(kind: str, tip: str = "") -> QtWidgets.QLabel:
    out = QtWidgets.QLabel()
    out.setPixmap(dots_icon(kind).pixmap(20, 20))
    out.setToolTip(tip)
    return out


def dimmed(text: str) -> QtWidgets.QLabel:
    """A label that greys with what it belongs to."""
    out = QtWidgets.QLabel(text)
    out.setStyleSheet("QLabel:disabled { color: %s; }" % C.text_disabled)
    return out


def group(title: str) -> Tuple[QtWidgets.QGroupBox, QtWidgets.QVBoxLayout]:
    box = QtWidgets.QGroupBox(title)
    box.setObjectName("FlatGroup")
    layout = QtWidgets.QVBoxLayout(box)
    layout.setContentsMargins(0, 8, 0, 4)
    layout.setSpacing(6)
    return box, layout


def row(*items, stretch: bool = True) -> QtWidgets.QHBoxLayout:
    out = QtWidgets.QHBoxLayout()
    out.setSpacing(6)
    for item in items:
        if isinstance(item, str):
            item = QtWidgets.QLabel(item)
        if isinstance(item, QtWidgets.QLayout):
            out.addLayout(item)
        elif item is None:
            out.addSpacing(10)
        else:
            out.addWidget(item)
    if stretch:
        out.addStretch(1)
    return out


class SketchValues:
    """What a value box in the sketch reads: the part's parameters and the
    sketch's own dimensions, in the part's units."""

    def __init__(self, editor) -> None:
        self.editor = editor

    def scope(self):
        return self.editor.scope()

    @property
    def units(self) -> str:
        return self.editor.units


def value_box(text: str, params, unit: str = "mm", width: int = 84
              ) -> ExpressionEdit:
    out = ExpressionEdit(text, params, unit, compact=True)
    out.edit.setMinimumWidth(width)
    return out


class SketchForm(QtWidgets.QDialog):
    """A dialog that works on the open sketch, beside it: its arrows take
    what is clicked there, and a dimension clicked goes into the value box
    last used."""

    TITLE = ""
    HELP = ""
    ICON = "select"
    NOUN = "object"
    TOOL = "select"         # the sketch tool that runs under it

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host, self.editor = host, host.editor
        self.values = SketchValues(self.editor)
        self.setWindowTitle(self.TITLE)
        self.setWindowIcon(icons.icon(self.ICON, 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.arrows: Dict[str, PickButton] = {}
        self.role = ""
        self._ended = False
        self.body = QtWidgets.QVBoxLayout(self)
        self.body.setContentsMargins(12, 12, 12, 10)
        self.body.setSpacing(9)
        self.body.setSizeConstraint(QtWidgets.QLayout.SetFixedSize)
        self.head = heading(self.TITLE, self.ICON, self.HELP)
        self.body.addLayout(self.head)
        self.form = FormRows()
        self.form.setMinimumWidth(296)
        self.body.addWidget(self.form)
        self.note = QtWidgets.QLabel("")
        self.note.setProperty("error", True)
        self.note.setWordWrap(True)
        self.note.hide()
        self.summary = Summary()
        self.build()

    # -- what a dialog says -------------------------------------------------

    def build(self) -> None:
        raise NotImplementedError

    def picked(self, role: str, eid, pid, point) -> bool:
        """Something was clicked for an arrow; whether it was of use."""
        return False

    def draw(self, viewport) -> None:
        """The outcome, drawn over the sketch before it is made."""

    def refresh(self) -> None:
        """Bring the buttons up to what has been picked."""

    # roles whose clicks are the sketch's own selecting, box and all
    SELECTS: Tuple[str, ...] = ("geometry",)
    HINTS: Dict[str, str] = {}

    # -- the parts of it ----------------------------------------------------

    def arrow(self, role: str, tip: str, under: str = "") -> PickRow:
        out = PickRow(tip, under)
        out.setAccessibleName(tip)
        out.clicked.connect(lambda _=False, r=role: self.take(r))
        out.cleared.connect(lambda r=role: (self.let_go(r), self.take(r),
                                            self.after_pick()))
        self.arrows[role] = out
        return out

    def let_go(self, role: str) -> None:
        """The cross on a field: what it had is not wanted."""
        if role in self.SELECTS:
            self.editor.clear_selection()

    def line_words(self, eid) -> str:
        s = self.editor.sketch
        if s is None or eid not in s.entities:
            return ""
        return "Line, %s" % self.length(self._size_of(eid))

    def point_words(self, at) -> str:
        from ..core import units as unitlib
        if at is None:
            return ""
        return "%s, %s" % tuple(unitlib.fmt(unitlib.to_unit(
            c, self.editor.units)) for c in at)

    def length(self, mm: float) -> str:
        from ..core import units as unitlib
        return "%s %s" % (unitlib.fmt(unitlib.to_unit(
            mm, self.editor.units)), self.editor.units)

    def value(self, text: str, unit: str = "mm", width: int = 84
              ) -> ExpressionEdit:
        out = value_box(text, self.values, unit, width)
        out.changed.connect(self.show_preview)
        if unit == "mm":
            out.measure = lambda b=out: self._measure(b)
        return out

    def footer(self, *buttons) -> None:
        """What sums it up, and the buttons: (words, slot, whether it is
        the one that does it), that one last."""
        self.body.addWidget(self.note)
        self.body.addWidget(self.summary)
        line = QtWidgets.QHBoxLayout()
        line.setSpacing(6)
        line.addStretch(1)
        for text, slot, main in buttons:
            b = QtWidgets.QPushButton(text)
            b.setMinimumWidth(75)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            if main:
                b.setProperty("primary", True)
                b.setDefault(True)
                self.main_button = b
            line.addWidget(b)
        self.body.addLayout(line)

    # -- picking ------------------------------------------------------------

    def take(self, role: str) -> None:
        """Put one arrow down: the next clicks in the sketch are for it."""
        self.role = role
        self._measuring = None
        for name, button in self.arrows.items():
            button.setChecked(name == role)
        self.editor.hint_changed.emit(self.HINTS.get(role, ""))

    def geometry_ids(self) -> List[int]:
        s = self.editor.sketch
        return [e for e in self.editor.selected_entities
                if s is not None and e in s.entities]

    def how_many(self) -> int:
        return len(self.geometry_ids())

    @property
    def selecting(self) -> bool:
        return self.role in self.SELECTS and self._measuring is None

    _measuring: Optional[ExpressionEdit] = None

    def _measure(self, box: ExpressionEdit) -> None:
        self._measuring = box
        self.editor.hint_changed.emit("Measure: click a line for its length, "
                                      "a circle or an arc for its diameter.")

    def clicked_dimension(self, name: str, angle: bool = False) -> bool:
        """A dimension was clicked: its name goes where a value is being
        typed."""
        box = ExpressionEdit.last_used()
        if box is None or box.window() is not self:
            boxes = [b for b in self.findChildren(ExpressionEdit)
                     if b.isVisible() and b.edit.isEnabled()]
            if not boxes:
                return False
            # a length goes where a length is wanted, an angle likewise
            want = "deg" if angle else "mm"
            box = next((b for b in boxes if b.unit == want), boxes[0])
            box.edit.selectAll()
        box.insert(name)
        return True

    def clicked(self, point, eid, pid) -> bool:
        """A click in the sketch. True when it was for this dialog."""
        if self._measuring is not None:
            box, self._measuring = self._measuring, None
            size = self._size_of(eid)
            if size is not None:
                from ..core import units as unitlib
                box.set_text(unitlib.fmt(unitlib.to_unit(
                    size, self.editor.units)))
            self.take(self.role)
            return True
        if self.selecting or not self.role:
            return False
        if self.picked(self.role, eid, pid, point):
            self.after_pick()
        return True

    def _size_of(self, eid) -> Optional[float]:
        s = self.editor.sketch
        ent = s.entities.get(eid) if eid is not None else None
        if ent is None:
            return None
        if ent.kind in ("circle", "arc"):
            return 2.0 * ent.radius
        import math
        poly = s.entity_polyline(eid, 96)
        return sum(math.dist(a, b) for a, b in zip(poly, poly[1:]))

    def selection_changed(self) -> None:
        self.after_pick()

    def after_pick(self) -> None:
        for name in self.SELECTS:
            if name in self.arrows:
                self.arrows[name].set_words(counted(
                    self.how_many(), self.NOUN))
        self.refresh()
        self.show_preview()

    def show_preview(self) -> None:
        if not self._ended and self.editor.active:
            self.editor._render_preview()

    def say(self, message: str = "") -> None:
        self.note.setText(message)
        self.note.setVisible(bool(message))

    # -- opening and closing ------------------------------------------------

    def open_beside(self) -> None:
        self.editor.take_form(self, self.TOOL)
        self.show()
        view = self.editor.viewport
        self.move(view.mapToGlobal(QtCore.QPoint(18, 18)))
        self.after_pick()

    def end(self) -> None:
        """Close, whatever way: the sketch gets its clicks back."""
        if self._ended:
            return
        self._ended = True
        if self.editor.form is self:
            self.editor.form = None
        self.editor.hint_changed.emit("")
        if self.editor.active:
            self.editor.clear_selection()
            self.editor._render_preview()
        self.hide()
        self.deleteLater()

    def done_(self) -> None:
        self.end()

    def reject(self) -> None:
        self.end()

    def closeEvent(self, event) -> None:
        self.end()
        super().closeEvent(event)


def polylines_shape(lines: Sequence[Sequence[Tuple[float, float, float]]]):
    """Runs of points as one shape, quick to draw however many there are."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
    from OCP.TopoDS import TopoDS_Compound
    from OCP.gp import gp_Pnt
    out, build = TopoDS_Compound(), BRep_Builder()
    build.MakeCompound(out)
    some = False
    for run in lines:
        poly = BRepBuilderAPI_MakePolygon()
        last = None
        for p in run:
            if last is None or max(abs(a - b) for a, b in
                                   zip(last, p)) > 1e-9:
                poly.Add(gp_Pnt(*p))
                last = p
        if poly.IsDone():
            build.Add(out, poly.Wire())
            some = True
    return out if some else None
