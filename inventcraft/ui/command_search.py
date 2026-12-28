"""Find a command by typing: a box on the ribbon that searches every tab's
buttons by name, by what their tips say and by the words people use for
them, and forgives typing: "dical" finds Decal, "filet" Fillet.  Enter
runs the one at the top, on its own tab.

Ctrl+F puts the cursor in it from anywhere.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from .theme import C

# the words people reach for that are not in the command's name or tip
SYNONYMS: Dict[str, Sequence[str]] = {
    "Decal": ("label", "sticker", "logo", "picture", "image", "print on"),
    "Emboss": ("engrave", "text", "lettering", "logo", "raise"),
    "Extrude": ("pad", "pull", "push", "pocket", "cut", "protrude"),
    "Revolve": ("lathe", "turn", "spin"),
    "Hole": ("drill", "tap", "counterbore", "countersink", "bore"),
    "Fillet": ("round", "radius", "blend"),
    "Chamfer": ("bevel", "edge break"),
    "Shell": ("hollow", "wall"),
    "Thread": ("tap", "screw thread"),
    "Bolted Connection": ("screw", "bolt", "nut", "fastener", "washer"),
    "Insert Fasteners": ("screw", "bolt", "fastener"),
    "Bearing": ("ball bearing", "608"),
    "Spur Gears": ("gear", "cog"),
    "Spring": ("compression", "coil spring"),
    "Rectangular Pattern": ("array", "copy", "grid", "repeat"),
    "Circular Pattern": ("array", "polar", "around", "repeat"),
    "Mirror": ("symmetric", "flip"),
    "Measure": ("distance", "length", "angle", "size"),
    "Section View": ("cut view", "cross section", "clip"),
    "Check": ("interference", "collision", "clash", "verify"),
    "Interference": ("collision", "clash", "overlap"),
    "Centre of Gravity": ("cog", "center of gravity", "mass centre",
                          "centroid", "balance"),
    "Parameters": ("variables", "dimensions", "fx", "equations"),
    "Joint Between Bodies": ("box joint", "finger", "tab", "dovetail",
                             "twist", "bayonet", "join plates"),
    "Joint Between Parts": ("box joint", "finger", "tab", "dovetail",
                            "twist", "bayonet", "join plates"),
    "Twist Lock": ("bayonet", "quarter turn"),
    "Snap Fit": ("clip", "hook", "latch"),
    "Lightening": ("weight", "pockets", "holes in plate", "lighten"),
    "Split for Bed": ("too big", "cut in pieces", "printer bed"),
    "Print Check": ("slicer", "overhang", "3mf", "filament", "printable"),
    "Export All": ("step", "stl", "3mf", "export"),
    "Body Colours": ("colour", "color", "multi material", "ams"),
    "Saw Cut List": ("cut list", "bar", "stock"),
    "Insert Frame": ("weldment", "steel", "beam", "tube", "profile"),
    "Joint": ("hinge", "slider", "ball joint", "pivot", "rotate about",
              "rigid", "cylindrical", "planar"),
    "Motion": ("gear", "belt", "rack", "screw", "cam"),
    "Free Move": ("drag", "move part"),
    "Place Component": ("insert", "add part", "open part"),
    "Shaded with Edges": ("display", "render mode", "wireframe"),
    "Application Options": ("settings", "preferences", "theme", "dark mode",
                            "colours", "units", "hotkeys", "shortcuts"),
    "Document Settings": ("units", "settings"),
    "Move Body": ("translate", "rotate body", "position"),
    "Direct": ("push pull", "move face", "direct edit"),
    "Combine": ("boolean", "join", "subtract", "intersect", "union"),
    "Start 2D Sketch": ("draw", "sketch", "2d"),
    "Rib": ("web", "stiffener", "gusset"),
    "Boss": ("screw post", "standoff", "insert post"),
    "Rest": ("pad", "pocket", "landing"),
    "Grill": ("vent", "slots", "living hinge"),
    "Face Pattern": ("honeycomb", "hexagon", "voronoi", "perforate", "grid",
                     "texture"),
    "Lip": ("groove", "case rim", "seal"),
    "Knurl": ("grip", "diamond"),
    "Make Manual": ("instructions", "assembly manual"),
    "Auto Explode": ("explode", "exploded view"),
}


@dataclass
class Command:
    name: str
    tab: str            # the ribbon tab's key
    tab_label: str
    panel: str
    tip: str
    button: QtWidgets.QAbstractButton
    option: str = ""    # a split button's variant

    @property
    def where(self) -> str:
        return "%s > %s" % (self.tab_label, self.panel)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\n", " ")).strip().lower()


def _distance(a: str, b: str) -> int:
    """Edits between two words, a swap of two letters counting as one."""
    if a == b:
        return 0
    rows = [list(range(len(b) + 1))]
    for i in range(1, len(a) + 1):
        row = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            row[j] = min(rows[-1][j] + 1, row[j - 1] + 1,
                         rows[-1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] \
                    and a[i - 2] == b[j - 1]:
                row[j] = min(row[j], rows[-2][j - 2] + 1)
        rows.append(row)
    return rows[-1][-1]


def _allowed(word: str) -> int:
    """How many slips a typed word may have and still count."""
    return 0 if len(word) <= 2 else 1 if len(word) <= 5 else 2


def _word_score(q: str, words: List[str]) -> float:
    """How well one typed word matches the best of ``words``: whole,
    the start of one, inside one, or with a slip or two."""
    best = 0.0
    for w in words:
        if w == q:
            best = max(best, 1.0)
        elif w.startswith(q):
            best = max(best, 0.9)
        elif q in w:
            best = max(best, 0.6)
        else:
            slips = min(_distance(q, w), _distance(q, w[:len(q)]) + 0.5
                        if len(w) > len(q) else 99)
            if slips <= _allowed(q):
                best = max(best, 0.75 - 0.15 * slips)
    return best


def score(query: str, command: Command) -> float:
    """0 for no match; higher is better.  Every typed word has to match
    something: the name counts most, then the words people use, then the
    tip, then the tab and panel it sits on."""
    q = _norm(query)
    if not q:
        return 0.0
    name = _norm(command.name)
    name_words = re.findall(r"[a-z0-9]+", name)
    syn_words = [w for s in SYNONYMS.get(command.name, ())
                 for w in re.findall(r"[a-z0-9]+", s.lower())]
    tip_words = re.findall(r"[a-z0-9]+", command.tip.lower())
    place_words = re.findall(r"[a-z0-9]+", command.where.lower())
    if name == q:
        return 100.0
    # typed run together, or with a slip in it: "snapfit", "spurgear"
    flat_q, flat_name = q.replace(" ", ""), name.replace(" ", "")
    if len(flat_q) >= 4 and " " in name and (
            flat_name.startswith(flat_q)
            or _distance(flat_q, flat_name) <= _allowed(flat_q)):
        return 60.0
    total = 0.0
    if name.startswith(q):
        total += 20.0
    for word in q.split():
        got = max(_word_score(word, name_words) * 10.0,
                  _word_score(word, syn_words) * 7.0,
                  _word_score(word, tip_words) * 4.0 if len(word) > 2
                  else 0.0,
                  _word_score(word, place_words) * 3.0)
        if got <= 0:
            return 0.0
        total += got
    return total


def find(query: str, commands: Sequence[Command], limit: int = 12
         ) -> List[Command]:
    scored = [(score(query, c), i, c) for i, c in enumerate(commands)]
    scored = [t for t in scored if t[0] > 0]
    scored.sort(key=lambda t: (-t[0], t[1]))
    out, seen = [], set()
    for _s, _i, c in scored:
        key = (c.name, c.tab)
        if key in seen:
            continue
        seen.add(key)
        out.append(c)
        if len(out) >= limit:
            break
    return out


def ribbon_commands(ribbon) -> List[Command]:
    """Every button on every tab of the ribbon, and each variant of the
    split buttons."""
    from . import ribbon as rb
    out: List[Command] = []
    for title, tab in ribbon._tabs.items():
        label = ribbon._buttons[title].text() if title in ribbon._buttons \
            else title
        for panel in tab.findChildren(rb.RibbonPanel):
            if panel.title == "User Commands":
                continue                # the same commands over again
            if panel.title == "Return" and title not in ("3D Model",
                                                         "Assemble"):
                continue                # on every tab, and found once
            for b in panel.findChildren(QtWidgets.QToolButton):
                if isinstance(b, rb.FoldButton):
                    continue            # a group, not a command
                for key, (head, tip, _run) in getattr(
                        b, "added", {}).items():
                    out.append(Command(head, title, label, panel.title,
                                       tip, b, key))
                if isinstance(b, rb.RibbonSplitButton):
                    for key, _icon, head, sub, *_w in b.options:
                        out.append(Command(head, title, label, panel.title,
                                           sub, b, key))
                    continue
                text = _norm(b.text()).title() if b.text().isupper() \
                    else re.sub(r"\s+", " ", b.text()).strip()
                if not text:
                    continue
                out.append(Command(text, title, label, panel.title,
                                   b.toolTip() or "", b))
    return out


class _Popup(QtWidgets.QListWidget):
    picked = QtCore.Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(QtCore.Qt.ToolTip | QtCore.Qt.FramelessWindowHint)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setStyleSheet(
            "QListWidget { background: %s; color: %s; border: 1px solid %s;"
            " padding: 3px; outline: 0; }"
            "QListWidget::item { padding: 4px 6px; }"
            "QListWidget::item:selected { background: %s; color: %s; }"
            % (C.panel, C.text, C.border, C.accent_soft, C.text))
        self.itemClicked.connect(lambda it: self.picked.emit(self.row(it)))


class CommandSearch(QtWidgets.QLineEdit):
    """The ribbon's search box.  ``commands`` gives what there is to find;
    ``usable(command)`` says why one cannot run here, or "" when it can;
    ``said`` shows that.

    It folds away behind an arrow, as Inventor's does: ``arrow`` opens it
    and folds it again, and Ctrl+F opens it for the one search."""

    pinned = QtCore.Signal(bool)

    def __init__(self, commands: Callable[[], List[Command]],
                 usable: Optional[Callable[[Command], str]] = None,
                 said: Optional[Callable[[str], None]] = None, parent=None):
        super().__init__(parent)
        self.setObjectName("CommandSearch")
        self.setPlaceholderText("Search commands (Ctrl+F)")
        self.setClearButtonEnabled(True)
        # narrower on a cramped row rather than pushing the pickers off
        self.setMinimumWidth(150)
        self.setMaximumWidth(260)
        self.setSizePolicy(QtWidgets.QSizePolicy.Preferred,
                           QtWidgets.QSizePolicy.Fixed)
        self.addAction(_search_icon(), QtWidgets.QLineEdit.LeadingPosition)
        self._commands = commands
        self._usable = usable or (lambda c: "")
        self._said = said or (lambda text: None)
        self.found: List[Command] = []
        self.popup = _Popup()
        self.popup.picked.connect(self.run)
        self.textEdited.connect(self._refresh)
        self.returnPressed.connect(lambda: self.run(
            max(self.popup.currentRow(), 0)))
        self.kept_open = True
        self.arrow = QtWidgets.QToolButton()
        self.arrow.setObjectName("QuickButton")
        self.arrow.setAutoRaise(True)
        self.arrow.setFixedHeight(22)
        self.arrow.setCursor(QtCore.Qt.PointingHandCursor)
        self.arrow.setFocusPolicy(QtCore.Qt.NoFocus)
        self.arrow.clicked.connect(self._arrow_clicked)
        self._draw_arrow()

    # -- folding --------------------------------------------------------
    def keep_open(self, on: bool) -> None:
        self.kept_open = on
        self.setVisible(on)
        self._draw_arrow()

    def begin(self) -> None:
        """Ready to type in, opened for now if it is folded."""
        self.show()
        self._draw_arrow()
        self.setFocus(QtCore.Qt.ShortcutFocusReason)
        self.selectAll()

    def _arrow_clicked(self) -> None:
        self.keep_open(self.isHidden())
        if self.kept_open:
            self.setFocus(QtCore.Qt.MouseFocusReason)
        else:
            self.popup.hide()
            self.clear()
        self.pinned.emit(self.kept_open)

    def _fold(self) -> None:
        if not self.kept_open and not self.hasFocus():
            self.clear()
            self.hide()
            self._draw_arrow()

    def _draw_arrow(self) -> None:
        shut = self.isHidden()
        icon = _fold_icon(shut)
        self.arrow.setIcon(icon)
        self.arrow.setIconSize(QtCore.QSize(26 if shut else 10, 16))
        self.arrow.setFixedWidth(34 if shut else 16)
        self.arrow.setToolTip("Search commands (Ctrl+F)" if shut
                              else "Fold the search away")

    def sizeHint(self) -> QtCore.QSize:                   # noqa: N802
        hint = super().sizeHint()
        return QtCore.QSize(240, hint.height())

    # -- finding --------------------------------------------------------
    def _refresh(self, text: str = "") -> None:
        text = self.text()
        self.found = find(text, self._commands()) if text.strip() else []
        self.popup.clear()
        if not self.found:
            if text.strip():
                item = QtWidgets.QListWidgetItem("Nothing called that")
                item.setFlags(QtCore.Qt.NoItemFlags)
                self.popup.addItem(item)
                self._place()
            else:
                self.popup.hide()
            return
        for c in self.found:
            why = self._usable(c)
            item = QtWidgets.QListWidgetItem(
                "%s      %s%s" % (c.name, c.where,
                                  ("   (%s)" % why) if why else ""))
            item.setToolTip(c.tip)
            button_icon = c.button.icon()
            if not button_icon.isNull():
                item.setIcon(button_icon)
            if why:
                item.setForeground(QtGui.QColor(C.text_dim))
            self.popup.addItem(item)
        self.popup.setCurrentRow(0)
        self._place()

    def _place(self) -> None:
        rows = max(self.popup.count(), 1)
        width = max(self.width() + 220, 460)
        # measured, so a larger display scale or font shows every row
        row_h = max(self.popup.sizeHintForRow(0), 20)
        height = min(rows, 12) * row_h + 10
        at = self.mapToGlobal(QtCore.QPoint(self.width() - width,
                                            self.height() + 2))
        # on the screen, whatever its size and scale: fewer rows (it
        # scrolls) rather than off the bottom
        screen = (self.screen() or QtGui.QGuiApplication.primaryScreen()
                  ).availableGeometry()
        width = min(width, screen.width())
        x = max(screen.left(), min(at.x(), screen.right() - width + 1))
        room = screen.bottom() - at.y() + 1
        if height > room:
            height = max(row_h + 10, room - (room - 10) % row_h)
        self.popup.setGeometry(x, at.y(), width, height)
        self.popup.show()
        self.popup.raise_()

    # -- running --------------------------------------------------------
    def run(self, row: int = 0) -> bool:
        if not (0 <= row < len(self.found)):
            return False
        c = self.found[row]
        why = self._usable(c)
        self.popup.hide()
        if why:
            self._said("%s: %s." % (c.name, why))
            return False
        self.clear()
        self.clearFocus()
        ribbon = self._ribbon()
        if ribbon is not None:
            ribbon.show_tab(c.tab)
        if c.option:
            c.button._pick(c.option)
        else:
            c.button.click()
        return True

    def _ribbon(self):
        w = self.parent()
        while w is not None and not hasattr(w, "show_tab"):
            w = w.parent()
        return w

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up) and \
                self.popup.isVisible() and self.found:
            row = self.popup.currentRow() + (1 if key == QtCore.Qt.Key_Down
                                             else -1)
            self.popup.setCurrentRow(max(0, min(row, len(self.found) - 1)))
            return
        if key == QtCore.Qt.Key_Escape:
            self.popup.hide()
            self.clear()
            self.clearFocus()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QtGui.QFocusEvent) -> None:  # noqa: N802
        QtCore.QTimer.singleShot(150, self.popup.hide)
        QtCore.QTimer.singleShot(200, self._fold)
        super().focusOutEvent(event)


def _fold_icon(shut: bool) -> QtGui.QIcon:
    """The arrow that opens the search, with its glass, or folds it."""
    pm = QtGui.QPixmap(52 if shut else 20, 32)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor(C.text_dim))
    x, tip = (14, 5) if shut else (5, 14)
    p.drawPolygon(QtGui.QPolygonF([
        QtCore.QPointF(x, 8), QtCore.QPointF(tip, 16),
        QtCore.QPointF(x, 24)]))
    if shut:
        p.drawPixmap(20, 0, _search_icon().pixmap(32, 32))
    p.end()
    return QtGui.QIcon(pm)


def _search_icon() -> QtGui.QIcon:
    """A magnifying glass, drawn: no picture file to go missing."""
    pm = QtGui.QPixmap(32, 32)
    pm.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(pm)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    p.setPen(QtGui.QPen(QtGui.QColor(C.text_dim), 3))
    p.drawEllipse(QtCore.QRectF(6, 6, 15, 15))
    p.drawLine(QtCore.QPointF(19, 19), QtCore.QPointF(26, 26))
    p.end()
    return QtGui.QIcon(pm)
