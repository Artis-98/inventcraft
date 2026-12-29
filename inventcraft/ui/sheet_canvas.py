"""The sheet on screen: pan, zoom, pick and drag.

Paper, not a scene, so this is a plain widget with a QPainter rather than
the 3D viewport.  It owns no geometry: every frame it asks ``sheetpaint`` to
draw the document as it stands, which is the same call the PDF and the
printer make.  What it adds is the part that only makes sense on a screen -
knowing what is under the cursor, and moving it.
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import drawing as dwg
from ..core.drawing import Annotation, DrawingDocument, Sheet, View
from . import sheetpaint
from .theme import C

# how near the cursor has to be, in screen pixels
PICK_PIXELS = 9.0
ZOOM_STEP = 1.15
MIN_SCALE, MAX_SCALE = 0.05, 40.0
# The views are kept as a picture between repaints; off only to compare
LAYER_CACHE = True
# how long after the last pan or zoom the picture is drawn sharp again
LAYER_SETTLE_MS = 140
# what of the document itself a view's picture can depend on
DOC_KEYS = ("units", "standard", "properties", "styles", "params",
            "material", "angle", "scale")



def _segment_distance(p, a, b) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length = dx * dx + dy * dy
    if length < 1e-18:
        return math.hypot(p[0] - a[0], p[1] - a[1])
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy)
                     / length))
    return math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t)

class SheetCanvas(QtWidgets.QWidget):
    """Shows one sheet of a drawing, and lets things on it be moved."""

    selection_changed = QtCore.Signal()
    changed = QtCore.Signal()               # something was moved
    view_activated = QtCore.Signal(int)     # double-clicked
    context_requested = QtCore.Signal(QtCore.QPoint)
    placing_finished = QtCore.Signal()      # right-click or Esc while placing
    delete_requested = QtCore.Signal()      # the Delete key on a selection
    annotation_activated = QtCore.Signal(int)   # a dimension double-clicked
    table_activated = QtCore.Signal(int)        # a table double-clicked
    sketch_activated = QtCore.Signal(int)       # a drawing sketch, likewise
    title_block_activated = QtCore.Signal()     # the title block, likewise
    border_activated = QtCore.Signal()          # the border, likewise
    grip_moved = QtCore.Signal(int, int)        # a dimension's leg, moved
    # a detail's circle moved or resized on its parent: the detail view,
    # and its centre and radius from before, for the undo step
    fence_moved = QtCore.Signal(int, float, float, float, float)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("SheetCanvas")
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAutoFillBackground(True)

        self.doc: Optional[DrawingDocument] = None
        # a sketch being drawn on the sheet: it has the mouse and the keys
        self.sketch_surface = None
        # what is not drawn while it is being edited as a sketch
        self.editing_ids: Sequence[int] = ()
        self.hide_title_block = False
        self.model_properties = None
        self.selected_views: List[int] = []
        self.selected_annotations: List[int] = []

        self._scale = 1.0
        self._pan = [0.0, 0.0]
        self._fitted = False
        self._drag_view: Optional[int] = None
        self._drag_note: Optional[int] = None
        self._drag_table: Optional[int] = None
        self._drag_from: Optional[Tuple[float, float]] = None
        self._origin: Optional[Tuple[float, float]] = None
        self._panning = False
        self._moved = False
        self.before_drag: Optional[str] = None
        self._last_pos = QtCore.QPoint()
        # views being placed with the cursor: the left button places, the
        # right one or Esc stops; see drawing_ui.ViewPlacer
        self.placer = None
        # a selected dimension's legs can be dragged to other points: the
        # grip being dragged, and what finds a point to drop it on
        self._drag_grip: Optional[Tuple[int, int]] = None
        # a selected detail's circle: (view id, "centre" or "edge", what
        # it was before)
        self._drag_fence = None
        self.grip_snap = None

    def set_placer(self, placer) -> None:
        """Hand the mouse to something placing views, or take it back.

        It is asked to ``paint`` itself over the sheet, and told of each
        ``press``, ``move`` and ``release`` in sheet millimetres and in
        pixels; a ``right_click`` it does not want ends it.
        """
        self.placer = placer
        self.setCursor(QtCore.Qt.CrossCursor if placer is not None
                       else QtCore.Qt.ArrowCursor)
        self.update()

    # ------------------------------------------------------------ document

    def set_document(self, doc: Optional[DrawingDocument],
                     keep_view: bool = False) -> None:
        self.doc = doc
        if not keep_view:
            self._fitted = False
        self.selected_views = []
        self.selected_annotations = []
        self.update()

    def sheet(self) -> Optional[Sheet]:
        return self.doc.active() if self.doc is not None else None

    # -------------------------------------------------------------- layout

    def layout(self) -> sheetpaint.Layout:
        sheet = self.sheet()
        if sheet is None:
            return sheetpaint.Layout(1.0, 0.0, 0.0, 297.0)
        width, height = sheet.extent()
        if not self._fitted:
            self.fit()
        base = sheetpaint.fit(width, height, self.width(), self.height())
        return sheetpaint.Layout(
            scale=base.scale * self._scale,
            offset_x=base.offset_x + self._pan[0]
            - (base.scale * (self._scale - 1.0)) * width / 2.0,
            offset_y=base.offset_y + self._pan[1]
            - (base.scale * (self._scale - 1.0)) * height / 2.0,
            height=height)

    def fit(self, animate: bool = False) -> None:
        """The whole sheet in view; gliding there when asked for by hand."""
        glide = getattr(self, "_glide", None)
        if glide is not None:
            glide.stop()
            self._glide = None
        if animate and self._fitted and self.isVisible():
            start_scale, start_pan = self._scale, list(self._pan)
            clock = QtCore.QElapsedTimer()
            clock.start()
            duration = 700.0

            def tick() -> None:
                t = min(1.0, clock.elapsed() / duration)
                e = t * t * (3.0 - 2.0 * t)
                # zoom by ratio, so a big zoom out does not lurch
                self._scale = start_scale * (1.0 / start_scale) ** e
                self._pan = [start_pan[0] * (1.0 - e),
                             start_pan[1] * (1.0 - e)]
                self.update()
                if t >= 1.0:
                    self._glide.stop()
                    self._glide = None

            self._glide = QtCore.QTimer(self)
            self._glide.setInterval(16)
            self._glide.timeout.connect(tick)
            self._glide.start()
            return
        self._scale = 1.0
        self._pan = [0.0, 0.0]
        self._fitted = True
        self.update()

    def zoom(self, factor: float, at: Optional[QtCore.QPoint] = None) -> None:
        before = self.layout()
        anchor = at or QtCore.QPoint(self.width() // 2, self.height() // 2)
        sheet_point = before.to_sheet(anchor.x(), anchor.y())
        self._touch()
        self._scale = max(MIN_SCALE, min(MAX_SCALE, self._scale * factor))
        after = self.layout()
        moved = after.to_device(*sheet_point)
        self._pan[0] += anchor.x() - moved[0]
        self._pan[1] += anchor.y() - moved[1]
        self.update()

    # -------------------------------------------------------------- painting

    def paintEvent(self, event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor(C.window))
        sheet = self.sheet()
        if self.doc is None or sheet is None:
            painter.setPen(QtGui.QColor(C.text_dim))
            painter.drawText(self.rect(), QtCore.Qt.AlignCenter,
                             "No sheet")
            painter.end()
            return
        layout = self.layout()
        common = dict(model_properties=self.model_properties,
                      with_paper=True,
                      selection=self.selected_views
                      + self.selected_annotations,
                      on_screen=True,
                      hidden=list(getattr(self.placer, "hidden", ()) or ())
                      + list(self.editing_ids),
                      title_block=not self.hide_title_block)
        if not LAYER_CACHE:
            sheetpaint.paint(painter, self.doc, sheet, layout, **common)
        else:
            sheetpaint.paint(painter, self.doc, sheet, layout,
                             phase="under", **common)
            moving = self._moving_views(sheet)
            if moving:
                # a view being dragged is drawn live, the rest stays a
                # picture underneath it
                still = dict(common)
                still["hidden"] = list(common["hidden"]) + sorted(moving)
                self._paint_views_layer(painter, sheet, layout, still)
                sheetpaint.paint(painter, self.doc, sheet, layout,
                                 phase="views", only=moving, **common)
            else:
                self._paint_views_layer(painter, sheet, layout, common)
            sheetpaint.paint(painter, self.doc, sheet, layout,
                             phase="over", **common)
        if self.sketch_surface is not None:
            self.sketch_surface.paint(painter, self.layout())
        elif self.placer is not None:
            self.placer.paint(painter, self.layout())
        else:
            self._paint_grips(painter)
            self._paint_guides(painter)
        painter.end()

    # -- the views, kept as a picture ----------------------------------------

    def _layer_key(self, sheet, layout, common):
        """Everything the views' picture depends on, but where it sits."""
        doc = self.doc
        views = []
        skipped = set(common["hidden"])
        for view in sheet.views:
            if view.id in skipped:
                continue
            state = {k: v for k, v in vars(view).items()
                     if k not in ("projection",) and not k.startswith("_")}
            views.append((id(view.projection), repr(sorted(
                state.items(), key=lambda kv: kv[0]))))
        return (id(doc), id(sheet), round(layout.scale, 9),
                self.width(), self.height(), self.devicePixelRatioF(),
                tuple(common["selection"]), tuple(common["hidden"]),
                repr(sorted((k, v) for k, v in vars(doc).items()
                            if k in DOC_KEYS)), tuple(views))

    def _moving_views(self, sheet) -> set:
        """The view being dragged and everything that moves with it."""
        if self._drag_view is None or not self._moved:
            return set()
        moving = {self._drag_view}
        grew = True
        while grew:
            grew = False
            for view in sheet.views:
                if view.parent in moving and view.id not in moving:
                    moving.add(view.id)
                    grew = True
        return moving

    def invalidate_views(self) -> None:
        """Paint the views afresh next time, whatever the key says."""
        self._layer = None
        self.update()

    def _paint_views_layer(self, painter, sheet, layout, common) -> None:
        key = self._layer_key(sheet, layout, common)
        held = getattr(self, "_layer", None)
        if held is not None and held[0] == key[:2] + key[3:] \
                and held[2] == key[2]:
            # the same picture, perhaps panned: put it where it now goes
            image, at = held[3], held[4]
            dx = layout.offset_x - at[0]
            dy = layout.offset_y - at[1]
            painter.drawImage(QtCore.QPointF(dx, dy), image)
            if abs(dx) > 0.5 or abs(dy) > 0.5:
                self._refresh_layer_soon()
            return
        if held is not None and held[0] == key[:2] + key[3:] \
                and self._interacting():
            # zoomed: stretch the old picture for now, draw it sharp
            # once the wheel stops
            image, at, old_scale = held[3], held[4], held[2]
            ratio = layout.scale / (old_scale or 1.0)
            # the sheet point at the old picture's origin is where it
            # lands now, and the picture grows about it
            sx, sy = (0.0 - at[0]) / old_scale, (0.0 - at[1]) / old_scale
            x = layout.offset_x + sx * layout.scale
            y = layout.offset_y + sy * layout.scale
            target = QtCore.QRectF(x, y, image.width() * ratio
                                   / image.devicePixelRatio(),
                                   image.height() * ratio
                                   / image.devicePixelRatio())
            painter.drawImage(target, image)
            self._refresh_layer_soon()
            return
        dpr = self.devicePixelRatioF()
        image = QtGui.QImage(max(1, int(self.width() * dpr)),
                             max(1, int(self.height() * dpr)),
                             QtGui.QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(dpr)
        image.fill(QtCore.Qt.transparent)
        inner = QtGui.QPainter(image)
        sheetpaint.paint(inner, self.doc, sheet, layout, phase="views",
                         **common)
        inner.end()
        self._layer = (key[:2] + key[3:], None, key[2], image,
                       (layout.offset_x, layout.offset_y))
        self._last_change = QtCore.QElapsedTimer()
        painter.drawImage(QtCore.QPointF(0.0, 0.0), image)

    def _interacting(self) -> bool:
        clock = getattr(self, "_touched", None)
        return clock is not None and clock.isValid() \
            and clock.elapsed() < LAYER_SETTLE_MS * 2

    def _touch(self) -> None:
        clock = getattr(self, "_touched", None)
        if clock is None:
            clock = self._touched = QtCore.QElapsedTimer()
        clock.start()

    def _refresh_layer_soon(self) -> None:
        timer = getattr(self, "_layer_timer", None)
        if timer is None:
            timer = self._layer_timer = QtCore.QTimer(self)
            timer.setSingleShot(True)
            timer.setInterval(LAYER_SETTLE_MS)
            timer.timeout.connect(self._layer_settled)
        timer.start()

    def _layer_settled(self) -> None:
        if self._interacting() and self._panning:
            self._refresh_layer_soon()
            return
        self._layer = None
        self.update()

    # -- a dimension's legs ---------------------------------------------------

    GRIP_KINDS = (dwg.LINEAR, dwg.ALIGNED, dwg.ANGULAR, dwg.ORDINATE)

    def _grip_note(self) -> Optional[Annotation]:
        """The one dimension selected, if its legs can be taken hold of."""
        sheet = self.sheet()
        if sheet is None or len(self.selected_annotations) != 1:
            return None
        note = next((a for a in sheet.annotations
                     if a.id == self.selected_annotations[0]), None)
        if note is None or note.kind not in self.GRIP_KINDS \
                or len(note.points) < 2:
            return None
        return note

    def _grips(self):
        note = self._grip_note()
        sheet = self.sheet()
        view = sheet.view(note.view) if note is not None else None
        if view is None:
            return []
        layout = self.layout()
        return [(note, index, QtCore.QPointF(*layout.to_device(
            view.x + dwg.shown(view, p)[0], view.y + dwg.shown(view, p)[1])))
            for index, p in enumerate(note.points)]

    def _paint_grips(self, painter: QtGui.QPainter) -> None:
        painter.save()
        painter.setPen(QtGui.QPen(QtGui.QColor(sheetpaint.SELECTED), 1.0))
        painter.setBrush(QtGui.QColor("#ffffff"))
        for _note, _index, at in self._grips():
            painter.drawRect(QtCore.QRectF(at.x() - 3.5, at.y() - 3.5,
                                           7.0, 7.0))
        for _view, which, at in self._fence_grips():
            if which == "centre":
                painter.drawEllipse(at, 4.5, 4.5)
            else:
                painter.drawRect(QtCore.QRectF(at.x() - 3.5, at.y() - 3.5,
                                               7.0, 7.0))
        painter.restore()

    def _fence_grips(self):
        """The middle and the edge of each selected detail's circle, on
        its parent, as (view, which, device point)."""
        sheet = self.sheet()
        if sheet is None:
            return []
        layout = self.layout()
        out = []
        for view_id in self.selected_views:
            view = sheet.view(view_id)
            if view is None or view.kind != dwg.DETAIL \
                or len(view.centre) < 2:
                continue
            parent = sheet.view(view.parent)
            if parent is None:
                continue
            cx, cy = parent.x + view.centre[0], parent.y + view.centre[1]
            out.append((view, "centre", QtCore.QPointF(
                *layout.to_device(cx, cy))))
            out.append((view, "edge", QtCore.QPointF(
                *layout.to_device(cx + view.radius, cy + view.tall))))
        return out

    def _fence_at(self, pos: QtCore.QPoint):
        for view, which, at in self._fence_grips():
            if abs(at.x() - pos.x()) <= 7 and abs(at.y() - pos.y()) <= 7:
                return view, which
        return None

    def _move_fence(self, pos: QtCore.QPoint) -> None:
        sheet = self.sheet()
        view_id, which, _before = self._drag_fence
        view = sheet.view(view_id) if sheet else None
        parent = sheet.view(view.parent) if view is not None else None
        if parent is None:
            return
        point = self.layout().to_sheet(pos.x(), pos.y())
        local = (point[0] - parent.x, point[1] - parent.y)
        if which == "centre":
            view.centre = [float(local[0]), float(local[1])]
        elif view.tall > 0:
            # a rectangle, by its corner
            view.radius = max(1.0, abs(local[0] - view.centre[0]))
            view.tall = max(1.0, abs(local[1] - view.centre[1]))
        else:
            view.radius = max(1.0, math.hypot(local[0] - view.centre[0],
                                              local[1] - view.centre[1]))
        self._moved = True
        self.update()

    def _grip_at(self, pos: QtCore.QPoint) -> Optional[Tuple[int, int]]:
        for note, index, at in self._grips():
            if abs(at.x() - pos.x()) <= 6 and abs(at.y() - pos.y()) <= 6:
                return (note.id, index)
        return None

    def resizeEvent(self, event: QtGui.QResizeEvent) -> None:
        super().resizeEvent(event)
        self.update()

    # -------------------------------------------------------------- picking

    def view_at(self, x: float, y: float) -> Optional[int]:
        """The topmost view whose lines pass near this screen point."""
        sheet = self.sheet()
        if sheet is None:
            return None
        layout = self.layout()
        point = layout.to_sheet(x, y)
        tolerance = PICK_PIXELS / max(layout.scale, 1e-9)

        best, best_distance = None, tolerance
        for view in reversed(sheet.views):
            local = dwg.unshown(view, (point[0] - view.x, point[1] - view.y))
            projection = view.projection
            if projection is None:
                if abs(local[0]) < 20.0 and abs(local[1]) < 20.0:
                    return view.id
                continue
            box = projection.box
            # a quick reject on the box, so a big sheet stays responsive
            if not (box[0] - tolerance <= local[0] <= box[2] + tolerance
                    and box[1] - tolerance <= local[1] <= box[3] + tolerance):
                continue
            for line in projection.lines:
                for a, b in zip(line.points, line.points[1:]):
                    distance = _point_to_segment(local, a, b)
                    if distance < best_distance:
                        best, best_distance = view.id, distance
        if best is not None:
            return best
        # Nothing drawn right under the cursor: the view whose box it is
        # in, the smallest if several, so a view can be taken hold of
        # anywhere inside it, as in Inventor, not only on its lines
        smallest = None
        for view in sheet.views:
            projection = view.projection
            if projection is None or not projection.box:
                continue
            box = projection.box
            local = (point[0] - view.x, point[1] - view.y)
            if box[0] <= local[0] <= box[2] and box[1] <= local[1] <= box[3]:
                area = (box[2] - box[0]) * (box[3] - box[1])
                if smallest is None or area < smallest[0]:
                    smallest = (area, view.id)
        return smallest[1] if smallest else None

    def annotation_at(self, x: float, y: float) -> Optional[int]:
        sheet = self.sheet()
        if sheet is None:
            return None
        layout = self.layout()
        point = layout.to_sheet(x, y)
        tolerance = PICK_PIXELS / max(layout.scale, 1e-9)
        for note in reversed(sheet.annotations):
            view = sheet.view(note.view)
            if view is None or not note.points:
                continue
            if note.kind in (dwg.CENTRE_MARK, dwg.CENTRELINE):
                # no text to take hold of: picked on its lines (#436)
                local = (point[0] - view.x, point[1] - view.y)
                if note.kind == dwg.CENTRELINE and len(note.points) >= 2:
                    segments = [(note.points[0], note.points[1])]
                else:
                    c = note.points[0]
                    if note.shape == dwg.RING:
                        if abs(math.dist(local, c[:2]) - note.value) \
                                < tolerance * 1.2:
                            return note.id
                        continue
                    reach = max(3.0, note.value or 6.0)
                    segments = [((c[0] - reach, c[1]), (c[0] + reach, c[1])),
                                ((c[0], c[1] - reach), (c[0], c[1] + reach))]
                for a, b in segments:
                    if _segment_distance(local, a, b) < tolerance * 1.2:
                        return note.id
                continue
            if note.kind == dwg.OWN and note.text in self.doc.symbols:
                # taken hold of anywhere on it
                from ..core import symbols
                w, h = symbols.reach(self.doc.symbols[note.text], note.turn,
                                     note.scale or 1.0)
                x0, y0 = dwg.label_at(note)
                if abs(view.x + x0 - point[0]) < w + tolerance * 0.5 \
                        and abs(view.y + y0 - point[1]) < h + tolerance * 0.5:
                    return note.id
                continue
            # taken hold of by its text, wherever that was put
            label = dwg.label_at(dwg.broken_note(
                note, view, 1.0) if view.breaks else note,
                self.doc.styles.get("dimension"))
            where = (view.x + label[0], view.y + label[1])
            if math.hypot(where[0] - point[0],
                          where[1] - point[1]) < tolerance * 2.2:
                return note.id
        return None

    def _move_grip(self, pos: QtCore.QPoint) -> None:
        sheet = self.sheet()
        note_id, index = self._drag_grip
        note = next((a for a in sheet.annotations if a.id == note_id),
                    None) if sheet else None
        view = sheet.view(note.view) if note is not None else None
        if view is None or index >= len(note.points):
            return
        point = self.layout().to_sheet(pos.x(), pos.y())
        landed = self.grip_snap(view.id, point) if self.grip_snap else None
        local = landed if landed is not None else (point[0] - view.x,
                                                   point[1] - view.y)
        if list(local) != list(note.points[index]):
            self._about_to_move()
            note.points[index] = [float(local[0]), float(local[1])]
        self.update()

    def parts_list_at(self, x: float, y: float) -> Optional[int]:
        """The parts list under this screen point, if any.

        Picked on the whole table rather than on its lines: a table is a
        block of text and grabbing it anywhere is what anybody expects.
        """
        sheet = self.sheet()
        if sheet is None:
            return None
        point = self.layout().to_sheet(x, y)
        for table in reversed(sheet.parts_lists
                              + list(getattr(sheet, "revision_tables", []))):
            box = self._table_box(table)
            if (box[0] <= point[0] <= box[2]
                    and box[1] <= point[1] <= box[3]):
                return table.id
        return None

    # -- tables, moved and snapped ------------------------------------------

    # how near, in screen pixels, a table's edge is pulled onto a line
    SNAP_PIXELS = 10.0

    @staticmethod
    def _table(sheet: Sheet, table_id: int):
        """A parts list or a revision table, by id."""
        found = sheet.parts_list(table_id)
        if found is not None:
            return found
        return next((t for t in getattr(sheet, "revision_tables", [])
                     if t.id == table_id), None)

    def _table_box(self, table):
        if isinstance(table, dwg.PartsList):
            return table.box()
        rows = len(getattr(self.doc, "revisions", []) or [])
        return table.box(rows)

    def _snap_lines(self, sheet: Sheet):
        """The lines a table sticks to: the border's frame and the title
        block's sides, as (xs, ys) on the sheet."""
        width, height = sheet.extent()
        border = self.doc.borders.get(sheet.border) if self.doc else None
        frame = border.frame(width, height) if border is not None \
            else (0.0, 0.0, width, height)
        xs, ys = [frame[0], frame[2]], [frame[1], frame[3]]
        block = self.doc.title_blocks.get(sheet.title_block) \
            if self.doc else None
        if block is not None and not self.hide_title_block:
            xs.append(frame[2] - block.width)
            ys.append(frame[1] + block.height)
        return xs, ys

    def _snap_table(self, sheet: Sheet, table) -> List:
        """A table being dragged pulled onto the border or the title block
        when an edge of it comes near one, so it sits exactly in a corner
        or on the block; the guides that show it did."""
        box = self._table_box(table)
        reach = self.SNAP_PIXELS / max(self.layout().scale, 1e-9)
        xs, ys = self._snap_lines(sheet)

        def nearest(edges, lines):
            best = None
            for edge in edges:
                for line in lines:
                    gap = line - edge
                    if abs(gap) <= reach and (best is None
                                              or abs(gap) < abs(best[0])):
                        best = (gap, line)
            return best

        snap_x = nearest((box[0], box[2]), xs)
        snap_y = nearest((box[1], box[3]), ys)
        if snap_x is not None:
            table.x += snap_x[0]
        if snap_y is not None:
            table.y += snap_y[0]
        box = self._table_box(table)
        width, height = sheet.extent()
        guides = []
        if snap_x is not None:
            guides.append(((snap_x[1], 0.0), (snap_x[1], height)))
        if snap_y is not None:
            guides.append(((0.0, snap_y[1]), (width, snap_y[1])))
        return guides

    def keep_on_sheet(self, sheet: Sheet, table) -> None:
        """A table put past the paper's edge brought back onto it; one
        larger than the paper keeps its upper left corner there."""
        box = self._table_box(table)
        width, height = sheet.extent()
        if box[0] < 0.0 or box[2] - box[0] > width:
            table.x -= box[0]
        elif box[2] > width:
            table.x -= box[2] - width
        if box[3] > height or box[3] - box[1] > height:
            table.y -= box[3] - height
        elif box[1] < 0.0:
            table.y -= box[1]

    # --------------------------------------------------------------- mouse

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        self.setFocus()
        pos = event.position().toPoint()
        self._last_pos = pos

        if event.button() in (QtCore.Qt.MiddleButton,):
            self._panning = True
            return
        if self.sketch_surface is not None:
            if event.button() == QtCore.Qt.LeftButton:
                self.sketch_surface.press(event)
            elif event.button() == QtCore.Qt.RightButton:
                self.context_requested.emit(pos)
            return
        if self.placer is not None:
            # placing views: the placer has the mouse
            placer = self.placer
            point = self.layout().to_sheet(pos.x(), pos.y())
            device = QtCore.QPointF(pos)
            if event.button() == QtCore.Qt.LeftButton:
                placer.press(point, device)
            elif event.button() == QtCore.Qt.RightButton:
                if not placer.right_click(point, device):
                    self.placing_finished.emit()
            self.update()
            return
        if event.button() == QtCore.Qt.RightButton:
            self.context_requested.emit(pos)
            return
        if event.button() != QtCore.Qt.LeftButton:
            return

        sheet = self.sheet()
        if sheet is None:
            return
        layout = self.layout()
        fence = self._fence_at(pos)
        if fence is not None:
            # a detail's circle, taken by its middle or its edge
            view, which = fence
            self._drag_fence = (view.id, which,
                                (view.centre[0], view.centre[1],
                                 view.radius, view.tall))
            self._moved = False
            return
        grip = self._grip_at(pos)
        if grip is not None:
            # a leg of the selected dimension, to be dropped on another point
            self._drag_grip = grip
            self._moved = False
            return
        note_id = self.annotation_at(pos.x(), pos.y())
        table_id = None if note_id is not None else self.parts_list_at(
            pos.x(), pos.y())
        view_id = None if (note_id is not None or table_id is not None) \
            else self.view_at(pos.x(), pos.y())

        additive = bool(event.modifiers() & QtCore.Qt.ControlModifier)
        if not additive:
            self.selected_views = []
            self.selected_annotations = []

        if table_id is not None:
            self.selected_annotations.append(table_id)
            table = self._table(sheet, table_id)
            self._drag_table = table_id
            self._origin = (table.x, table.y)
        elif note_id is not None:
            self.selected_annotations.append(note_id)
            note = next(a for a in sheet.annotations if a.id == note_id)
            self._drag_note = note_id
            self._origin = tuple(note.offset[:2])
        elif view_id is not None:
            self.selected_views.append(view_id)
            view = sheet.view(view_id)
            self._drag_view = view_id
            self._origin = (view.x, view.y)
        self._drag_from = layout.to_sheet(pos.x(), pos.y())
        self._moved = False
        self.selection_changed.emit()
        self.update()

    def _about_to_move(self) -> None:
        """Something held is dragged now: the drawing as it was, for the
        undo step the drag becomes when it is let go."""
        if not self._moved:
            self._moved = True
            self.before_drag = self.doc.snapshot()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        pos = event.position().toPoint()
        if self._panning:
            self._touch()
            self._pan[0] += pos.x() - self._last_pos.x()
            self._pan[1] += pos.y() - self._last_pos.y()
            self._last_pos = pos
            self.update()
            return
        self._last_pos = pos
        if self.sketch_surface is not None:
            self.sketch_surface.move(event)
            return

        if self._drag_fence is not None:
            self._move_fence(pos)
            return
        if self._drag_grip is not None:
            self._move_grip(pos)
            return
        if self.placer is not None:
            point = self.layout().to_sheet(pos.x(), pos.y())
            device = QtCore.QPointF(pos)
            held = bool(event.buttons() & QtCore.Qt.LeftButton)
            self.placer.move(point, device, held)
            if self.placer is not None:
                self.setCursor(self.placer.cursor_shape(point, device))
            self.update()
            return
        if self._drag_from is None:
            return
        sheet = self.sheet()
        if sheet is None:
            return
        now = self.layout().to_sheet(pos.x(), pos.y())
        dx = now[0] - self._drag_from[0]
        dy = now[1] - self._drag_from[1]
        if dx or dy:
            self._about_to_move()

        if self._drag_view is not None and self._origin is not None:
            view = sheet.view(self._drag_view)
            if view is not None:
                self._move_view(sheet, view, dx, dy)
                self.update()
        elif self._drag_note is not None and self._origin is not None:
            note = next((a for a in sheet.annotations
                         if a.id == self._drag_note), None)
            if note is not None:
                note.offset = dwg.dragged_offset(note, self._origin, dx, dy)
                held = QtWidgets.QApplication.keyboardModifiers()
                self._guides = [] if held & QtCore.Qt.AltModifier \
                    else self._align_note(sheet, note)
                self.update()
        elif self._drag_table is not None and self._origin is not None:
            table = self._table(sheet, self._drag_table)
            if table is not None:
                table.x = self._origin[0] + dx
                table.y = self._origin[1] + dy
                held = QtWidgets.QApplication.keyboardModifiers()
                self._guides = [] if held & QtCore.Qt.AltModifier \
                    else self._snap_table(sheet, table)
                self.keep_on_sheet(sheet, table)
                self.update()

    # how near, in screen pixels, a label is pulled level with another
    ALIGN_PIXELS = 6.0

    def _label_on_sheet(self, sheet: Sheet, note) -> Optional[Tuple[float,
                                                                    float]]:
        view = sheet.view(note.view)
        if view is None:
            return None
        try:
            at = dwg.label_at(note, self.doc.styles.get("dimension"))
        except Exception:
            return None
        return (view.x + at[0], view.y + at[1])

    def _align_note(self, sheet: Sheet, note) -> List:
        """Pull a label being dragged level with, or in line under, the
        label of another balloon or dimension when it comes within a few
        pixels of it, and the guide lines that say so.  Alt held drags
        freely."""
        if note.kind in (dwg.ALIGNED, dwg.ANGULAR):
            return []
        rows = self._row_snap(sheet, note)
        here = self._label_on_sheet(sheet, note)
        if here is None:
            return rows
        reach = self.ALIGN_PIXELS / max(self.layout().scale, 1e-9)
        best_x = best_y = None
        for other in sheet.annotations:
            if other is note or other.kind in (dwg.CENTRE_MARK,
                                               dwg.CENTRELINE):
                continue
            there = self._label_on_sheet(sheet, other)
            if there is None:
                continue
            gx, gy = abs(there[0] - here[0]), abs(there[1] - here[1])
            if gx < reach and (best_x is None or gx < best_x[0]):
                best_x = (gx, there)
            if gy < reach and (best_y is None or gy < best_y[0]):
                best_y = (gy, there)
        shift = [0.0, 0.0]
        if best_x is not None:
            shift[0] = best_x[1][0] - here[0]
        if best_y is not None:
            shift[1] = best_y[1][1] - here[1]
        if shift == [0.0, 0.0] and best_x is None and best_y is None:
            return rows
        note.offset = [note.offset[0] + shift[0],
                       note.offset[1] + shift[1]] + list(note.offset[2:])
        now = self._label_on_sheet(sheet, note) or here
        guides = []
        if best_x is not None:
            guides.append((best_x[1], (best_x[1][0], now[1])))
        if best_y is not None:
            guides.append((best_y[1], (now[0], best_y[1][1])))
        return rows + guides

    def _row_snap(self, sheet: Sheet, note) -> List:
        """A linear dimension's line pulled onto ISO 129's rows round its
        view: 10 mm off the outline, then every 7 mm.  The guide along
        the row, on the sheet."""
        view = sheet.view(note.view)
        projection = getattr(view, "projection", None) if view else None
        if projection is None or note.kind != dwg.LINEAR:
            return []
        reach = 1.5 * self.ALIGN_PIXELS / max(self.layout().scale, 1e-9) \
            / 6.0
        found = dwg.row_snap(note, projection.box, 1.0,
                             max(reach, 0.8))
        if found is None:
            return []
        (sx, sy), (ga, gb) = found
        note.offset = [note.offset[0] + sx, note.offset[1] + sy] \
            + list(note.offset[2:])
        return [((view.x + ga[0], view.y + ga[1]),
                 (view.x + gb[0], view.y + gb[1]))]

    def _paint_guides(self, painter: QtGui.QPainter) -> None:
        guides = getattr(self, "_guides", None)
        if not guides or (self._drag_note is None
                          and self._drag_table is None):
            return
        layout = self.layout()
        painter.save()
        pen = QtGui.QPen(QtGui.QColor(sheetpaint.SELECTED), 1.0,
                         QtCore.Qt.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        for a, b in guides:
            painter.drawLine(QtCore.QPointF(*layout.to_device(*a)),
                             QtCore.QPointF(*layout.to_device(*b)))
        painter.restore()

    def _move_view(self, sheet: Sheet, view: View,
                   dx: float, dy: float) -> None:
        """Move a view, keeping it in line with whatever it is aligned to.

        A projected view is only meaningful directly beside or under its
        parent: let it wander off the axis and it stops being the view it
        says it is.  So it slides along its one axis, and the parent takes
        its children with it.
        """
        start = self._origin
        if view.kind == dwg.PROJECTED and view.parent:
            parent = sheet.view(view.parent)
            if parent is not None:
                along_x = abs(start[0] - parent.x) >= abs(start[1] - parent.y)
                diagonal = (abs(start[0] - parent.x) > 1e-6
                            and abs(start[1] - parent.y) > 1e-6)
                if not diagonal:
                    if along_x:
                        view.x, view.y = start[0] + dx, parent.y
                    else:
                        view.x, view.y = parent.x, start[1] + dy
                    return
        moved_x, moved_y = start[0] + dx, start[1] + dy
        shift = (moved_x - view.x, moved_y - view.y)
        view.x, view.y = moved_x, moved_y
        for child in _descendants(sheet, view.id):
            child.x += shift[0]
            child.y += shift[1]

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.MiddleButton:
            self._panning = False
            return
        if self.sketch_surface is not None:
            if event.button() == QtCore.Qt.LeftButton:
                self.sketch_surface.release(event)
            return
        if self.placer is not None:
            if event.button() == QtCore.Qt.LeftButton:
                pos = event.position().toPoint()
                self.placer.release(self.layout().to_sheet(pos.x(), pos.y()),
                                    QtCore.QPointF(pos))
                self.update()
            return
        if self._drag_fence is not None:
            (view_id, _which, before), self._drag_fence =                 self._drag_fence, None
            if self._moved:
                self.fence_moved.emit(view_id, *before)
            return
        if self._drag_grip is not None:
            grip, self._drag_grip = self._drag_grip, None
            if self._moved:
                self.grip_moved.emit(*grip)
            return
        # a click that picks something moves nothing, and is not a change
        grabbed = (self._drag_view is not None or self._drag_note is not None
                   or self._drag_table is not None)
        dragged = self._drag_from is not None and grabbed and self._moved
        self._drag_view = None
        self._drag_note = None
        self._drag_table = None
        self._guides = []
        self._drag_from = None
        self._origin = None
        if dragged:
            self.changed.emit()

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent) -> None:
        # the wheel clicked twice fits the sheet, as Inventor's does
        if event.button() == QtCore.Qt.MiddleButton:
            self.fit(animate=True)
            return
        if self.sketch_surface is not None:
            self.sketch_surface.double_click(event)
            return
        if self.placer is not None:
            # the second of two quick clicks is still a click: the cube's
            # arrow pressed four times turns the view four times
            if event.button() == QtCore.Qt.LeftButton:
                pos = event.position().toPoint()
                self.placer.press(self.layout().to_sheet(pos.x(), pos.y()),
                                  QtCore.QPointF(pos))
                self.update()
            return
        pos = event.position().toPoint()
        note_id = self.annotation_at(pos.x(), pos.y())
        if note_id is not None:
            self.annotation_activated.emit(note_id)
            return
        table_id = self.parts_list_at(pos.x(), pos.y())
        if table_id is not None:
            self.table_activated.emit(table_id)
            return
        # a drawing sketch's line, double-clicked, opens it again
        sketch_id = self.sketch_at(pos.x(), pos.y())
        if sketch_id is not None:
            self.sketch_activated.emit(sketch_id)
            return
        view_id = self.view_at(pos.x(), pos.y())
        if view_id is not None:
            self.view_activated.emit(view_id)
            return
        # the title block, or the border round the sheet, opened to edit,
        # as Inventor's are
        sheet = self.sheet()
        if self.doc is None or sheet is None:
            return
        from .titleblock_ui import block_rect
        x, y = self.layout().to_sheet(pos.x(), pos.y())
        rect = block_rect(self.doc, sheet)
        if rect and rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]:
            self.title_block_activated.emit()
            return
        border = self.doc.borders.get(sheet.border)
        if border is not None:
            w, h = sheet.extent()
            fx0, fy0, fx1, fy1 = border.frame(w, h)
            inside_sheet = 0 <= x <= w and 0 <= y <= h
            inside_frame = fx0 + 3 <= x <= fx1 - 3 and fy0 + 3 <= y <= fy1 - 3
            if inside_sheet and not inside_frame:
                self.border_activated.emit()

    def wheelEvent(self, event: QtGui.QWheelEvent) -> None:
        from ..core import prefs as core_prefs
        steps = (event.angleDelta().y() / 120.0
                 * core_prefs.prefs().zoom_speed / 100.0)
        if abs(steps) < 1e-6:
            return
        self.zoom(ZOOM_STEP ** steps, event.position().toPoint())

    def sketch_at(self, x: int, y: int) -> Optional[int]:
        """The drawing sketch with a line under a point of the widget."""
        sheet = self.sheet()
        if sheet is None:
            return None
        layout = self.layout()
        px, py = layout.to_sheet(x, y)
        reach = 6.0 / max(layout.scale, 1e-9)
        for drawn in reversed(sheet.sketches):
            ox, oy = sheet.sketch_origin(drawn)
            pieces, _texts = drawn.drawn()
            for x1, y1, x2, y2 in pieces:
                ax, ay, bx, by = ox + x1, oy + y1, ox + x2, oy + y2
                dx, dy = bx - ax, by - ay
                span = dx * dx + dy * dy
                t = 0.0 if span < 1e-18 else max(0.0, min(1.0, (
                    (px - ax) * dx + (py - ay) * dy) / span))
                if math.hypot(ax + dx * t - px, ay + dy * t - py) < reach:
                    return drawn.id
        # a picture is taken anywhere on it, as a sketch of its own
        for drawn in reversed(sheet.sketches):
            ox, oy = sheet.sketch_origin(drawn)
            for picture in drawn.pictures():
                if picture.contains(px - ox, py - oy):
                    return drawn.id
        return None

    def event(self, event: QtCore.QEvent) -> bool:
        # Tab moves between a sketch's heads-up fields, before Qt spends it
        if (getattr(self, "sketch_surface", None) is not None
                and event.type() == QtCore.QEvent.KeyPress
                and event.key() in (QtCore.Qt.Key_Tab,
                                    QtCore.Qt.Key_Backtab)):
            self.sketch_surface.plane_key_pressed.emit(QtCore.Qt.Key_Tab,
                                                       "\t")
            return True
        return super().event(event)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if self.sketch_surface is not None:
            self.sketch_surface.key(event)
            return
        if event.key() == QtCore.Qt.Key_Escape and self.placer is not None:
            self.placing_finished.emit()
            return
        chosen = self.selected_views or self.selected_annotations
        if event.key() in (QtCore.Qt.Key_Delete, QtCore.Qt.Key_Backspace) \
                and self.placer is None and chosen:
            self.delete_requested.emit()
            return
        if event.key() == QtCore.Qt.Key_Escape:
            self.selected_views = []
            self.selected_annotations = []
            self.selection_changed.emit()
            self.update()
            return
        super().keyPressEvent(event)

    # -------------------------------------------------------------- helpers

    def select(self, view_ids: Sequence[int] = (),
               annotation_ids: Sequence[int] = ()) -> None:
        self.selected_views = list(view_ids)
        self.selected_annotations = list(annotation_ids)
        self.selection_changed.emit()
        self.update()

    def grab_sheet(self) -> QtGui.QPixmap:
        return self.grab()


def _descendants(sheet: Sheet, view_id: int) -> List[View]:
    out: List[View] = []
    queue = [view_id]
    while queue:
        current = queue.pop()
        for child in sheet.children_of(current):
            out.append(child)
            queue.append(child.id)
    return out


def _point_to_segment(point: Sequence[float], a: Sequence[float],
                      b: Sequence[float]) -> float:
    px, py = point[0] - a[0], point[1] - a[1]
    bx, by = b[0] - a[0], b[1] - a[1]
    length = bx * bx + by * by
    if length < 1e-18:
        return math.hypot(px, py)
    t = max(0.0, min(1.0, (px * bx + py * by) / length))
    return math.hypot(px - bx * t, py - by * t)
