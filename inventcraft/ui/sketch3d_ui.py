"""3D Sketch in the window: the panel with its curves and points, and the
drawing in the view.

A click takes what is under it, a corner, a sketch's point or the end of
another curve, and the point follows that from then on.  Over nothing it
goes along whichever of the three axes from the last point the pointer is
near, and otherwise lands on the drawing plane through the last point.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from PySide6 import QtCore, QtWidgets

from ..core import kernel, sketch3d
from ..core.naming import RefSet
from ..core.sketch import SketchPlane
from . import icons
from .dialogs import FeatureDialog
from .theme import C
from .widgets import ExpressionEdit

AXIS_COLOURS = ("#d9433b", "#4caf50", "#3f7fd9")
AXIS_PIXELS = 11
POINT_PIXELS = 11
CURVE_PIXELS = 8

PLANES = {"XY": ((0, 0, 1), (1, 0, 0)), "XZ": ((0, -1, 0), (1, 0, 0)),
          "YZ": ((1, 0, 0), (0, 1, 0))}

# key, icon, button, tip, and what the status bar says to do
TOOLS = (
    ("line", "line", "Line",
     "Lines from point to point in space; Bend rounds every corner",
     "Click points: a corner or sketch point is followed, an axis is kept "
     "to near it. Tab changes the plane, Enter or Esc ends the line"),
    ("spline", "spline", "Spline",
     "A smooth curve through the points clicked",
     "Click the points it goes through. Enter or Esc ends it"),
    ("arc", "arc", "Arc\nThree Point",
     "An arc: its start, a point on the way, its end",
     "Click its start, a point on the way, and its end"),
    ("helix", "coil", "Helical\nCurve",
     "A helix round an axis, from the point it starts at",
     "Click where it starts, off the axis it goes round"),
    ("include", "project_geometry", "Include\nGeometry",
     "An edge of the part or a curve of a sketch, as it is, and it follows",
     "Click edges or sketch curves"),
    ("meet", "intersect", "Intersection\nCurve",
     "The curve where two faces or planes cross",
     "Click two faces, or planes in the tree"),
    ("project", "sketch3d_project", "Project to\nSurface",
     "A 2D sketch's curve carried along its normal onto a face",
     "Click the sketch curve, then the face it goes onto"),
)
POINTED = ("line", "spline", "arc", "helix")


def curve_at(host, x: int, y: int) -> Optional[Dict[str, Any]]:
    """The curve of a 2D sketch on show under the pointer, as a pick."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    vp, best, at = host.viewport, None, CURVE_PIXELS
    for feature in host.document.sketch_features():
        if feature.suppressed or host.browser.is_sketch_hidden(
                feature.id, host.document):
            continue
        for eid, entity in feature.sketch.entities.items():
            if entity.construction:
                continue
            try:
                edge = kernel._sketch_edge(feature.sketch, eid)
            except Exception:                               # noqa: BLE001
                edge = None
            if edge is None:
                continue
            d = near_edge(vp, BRepAdaptor_Curve(edge), x, y,
                          1 if entity.kind == "line" else 48)[0]
            if d < at:
                at, best = d, {"sketch": feature.id, "entity": eid}
    return best


def near_edge(vp, curve, x, y, steps) -> Tuple[float, float]:
    """How many pixels a curve passes from the pointer, and how far along
    it (0 to 1)."""
    u0, u1 = curve.FirstParameter(), curve.LastParameter()
    best, along, last = 1e9, 0.0, None
    for i in range(steps + 1):
        p = curve.Value(u0 + (u1 - u0) * i / steps)
        here = vp.project((p.X(), p.Y(), p.Z()))
        if last is not None:
            dx, dy = here[0] - last[0], here[1] - last[1]
            span = dx * dx + dy * dy
            t = 0.0 if not span else max(0.0, min(1.0, (
                (x - last[0]) * dx + (y - last[1]) * dy) / span))
            d = math.hypot(x - last[0] - t * dx, y - last[1] - t * dy)
            if d < best:
                best, along = d, (i - 1 + t) / steps
        last = here
    return best, along


def space_pick(host, x: int, y: int, skip: int = 0):
    """An end of a 3D sketch's curve, or the curve, under the pointer, as
    the work tools take picks: (kind, ref, shown), or None."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    vp, point, line = host.viewport, None, None
    dp, dl = POINT_PIXELS, CURVE_PIXELS
    for feature in host.document.curve_features():
        if feature.suppressed or feature.id == skip \
                or host.browser.is_sketch_hidden(feature.id, host.document):
            continue
        for solved in feature.solved:
            two = sketch3d.ends(solved)
            for n, (p, _way) in enumerate(two):
                sx, sy = vp.project(p)
                d = math.hypot(sx - x, sy - y)
                if d < dp:
                    dp, point = d, ("point", {
                        "sketch3d": feature.id, "curve": solved["id"],
                        "end": n, "point": True}, p)
            d, along = near_edge(
                vp, BRepAdaptor_Curve(sketch3d.edge_of(solved)), x, y,
                1 if solved["kind"] == "line" else 48)
            if d < dl:
                n = int(along > 0.5)
                dl, line = d, ("line", {
                    "sketch3d": feature.id, "curve": solved["id"],
                    "end": n}, (two[0][0], two[1][0]))
    return point or line


class Sketch3DDialog(FeatureDialog):
    def __init__(self, host, feature, is_new, snapshot=None):
        self.tool = ""
        self.at = -1                    # the curve being worked on
        self.picks: List[Dict[str, Any]] = []
        self.plane = "XY"
        self._drawn: List[Any] = []
        self._filling = False
        super().__init__(host, feature, "3D Sketch", "sketch3d", is_new,
                         snapshot)
        host.viewport.installEventFilter(self)
        self._tab(True)
        if is_new and not feature.curves:
            self.set_tool("line")

    # -- the panel

    def build(self):
        self.curves = QtWidgets.QListWidget()
        self.curves.setMaximumHeight(110)
        self.curves.setToolTip("What the sketch is made of. Pick one to see "
                               "its points; Delete takes it out")
        self.curves.currentRowChanged.connect(self._shown)
        self.form.add("Curves", self.curves)

        self.bend = self.expression("0")
        self.bend.setToolTip("A radius at every corner of the line; 0 for "
                             "sharp ones")
        self.form.add("Bend", self.bend)
        self.pitch = self.expression("10")
        self.form.add("Pitch", self.pitch)
        self.turns = self.expression("5", "ul")
        self.form.add("Revolutions", self.turns)
        self.taper = self.expression("0", "deg")
        self.form.add("Taper", self.taper)
        self.axis = QtWidgets.QComboBox()
        for name in self.doc.axes if hasattr(self.doc, "axes") else "XYZ":
            self.axis.addItem(name, name)
        self.bind(self.axis)
        self.form.add("Axis", self.axis)
        self.closed = QtWidgets.QCheckBox("Closed")
        self.smooth = QtWidgets.QCheckBox("Smooth where it joins")
        self.smooth.setToolTip("Its ends leave the curve they touch without "
                               "a corner")
        self.left = QtWidgets.QCheckBox("Left hand")
        self.flip = QtWidgets.QCheckBox("Reverse direction")
        self.far = QtWidgets.QCheckBox("The far side")
        self.far.setToolTip("Through a tube it lands twice: take the one "
                            "further from the sketch")
        for box in (self.closed, self.smooth, self.left, self.flip,
                    self.far):
            self.bind(box)
            self.form.add("", box)

        self.points = QtWidgets.QTableWidget(0, 4)
        self.points.setHorizontalHeaderLabels(["X", "Y", "Z", "From"])
        head = self.points.horizontalHeader()
        head.setSectionResizeMode(QtWidgets.QHeaderView.Stretch)
        head.setSectionResizeMode(3, QtWidgets.QHeaderView.Fixed)
        self.points.setColumnWidth(3, 118)
        self.setMinimumWidth(430)
        self.points.verticalHeader().setDefaultSectionSize(24)
        self.points.setMinimumHeight(150)
        self.points.setToolTip("Every point: a number, or an equation of "
                               "parameters")
        self.points.itemChanged.connect(self._typed)
        self.form.add("Points", self.points)
        row = QtWidgets.QWidget()
        inside = QtWidgets.QHBoxLayout(row)
        inside.setContentsMargins(0, 0, 0, 0)
        self.add_point = QtWidgets.QPushButton("Add Point")
        self.add_point.setToolTip("One more, 10 along X from the last")
        self.drop_point = QtWidgets.QPushButton("Remove Point")
        self.drop_curve = QtWidgets.QPushButton("Delete Curve")
        for b, go in ((self.add_point, self._add_row),
                      (self.drop_point, self._drop_row),
                      (self.drop_curve, self._drop_curve)):
            b.setAutoDefault(False)
            b.clicked.connect(lambda _=False, g=go: g())
            inside.addWidget(b)
        self.form.add("", row)
        self.plane_box = QtWidgets.QComboBox()
        for key in PLANES:
            self.plane_box.addItem("%s Plane" % key, key)
        self.plane_box.setToolTip("Where a click over nothing lands: this "
                                  "plane, through the last point. Tab, in "
                                  "the view, changes it")
        self.plane_box.currentIndexChanged.connect(self._plane_chosen)
        self.form.add("Draw on", self.plane_box)

    def load(self):
        self.feature.number()
        self._fill(len(self.feature.curves) - 1)

    def curve(self) -> Optional[Dict[str, Any]]:
        made = self.feature.curves
        return made[self.at] if 0 <= self.at < len(made) else None

    def _fill(self, at: int) -> None:
        """The list, with one of them picked, and that one's own rows."""
        self._filling = True
        self.curves.clear()
        for curve in self.feature.curves:
            self.curves.addItem(QtWidgets.QListWidgetItem(
                icons.icon({t[0]: t[1] for t in TOOLS}.get(
                    curve.get("kind"), "line"), 16), "%s %d" % (
                    sketch3d.KINDS.get(curve.get("kind"), "Curve"),
                    curve.get("id") or len(self.curves) + 1)))
        self.curves.setCurrentRow(at)
        self._filling = False
        self._shown(at)

    def _shown(self, at: int) -> None:
        if self._filling:
            return
        self.at = at
        curve = self.curve() or {}
        kind = curve.get("kind", "")
        self._filling, was = True, self._updating
        self._updating = True
        for w, on in ((self.bend, kind == "line"),
                      (self.pitch, kind == "helix"),
                      (self.turns, kind == "helix"),
                      (self.taper, kind == "helix"),
                      (self.axis, kind == "helix"
                       and "axis_ref" not in curve),
                      (self.closed, kind in ("line", "spline")),
                      (self.smooth, kind == "spline"),
                      (self.left, kind == "helix"),
                      (self.flip, kind == "helix"),
                      (self.far, kind == "project"),
                      (self.points, kind in POINTED),
                      (self.add_point, kind in ("line", "spline")),
                      (self.drop_point, kind in ("line", "spline")),
                      (self.drop_curve, bool(kind))):
            (self.form.set_visible if self.form.has(w)
             else lambda x, y: x.setVisible(y))(w, on)
        for key, default in (("bend", "0"), ("pitch", "10"), ("turns", "5"),
                             ("taper", "0")):
            getattr(self, key).set_text(str(curve.get(key) or default))
        self.axis.setCurrentIndex(max(0, self.axis.findData(
            curve.get("axis") or "Z")))
        for key in ("closed", "smooth", "left", "flip", "far"):
            getattr(self, key).setChecked(bool(curve.get(key)))
        rows = curve.get("points") or []
        self.points.setRowCount(len(rows))
        for r, point in enumerate(rows):
            for c, axis in enumerate("xyz"):
                self.points.setItem(r, c, QtWidgets.QTableWidgetItem(
                    str(point.get(axis) or "0")))
            self.points.setCellWidget(r, 3, self._from_box(r, point))
        self._updating, self._filling = was, False

    def _from_box(self, row: int, point) -> QtWidgets.QComboBox:
        box = QtWidgets.QComboBox()
        box.addItem("Origin", "")
        if row:
            box.addItem("Last point", "last")
        ref = point.get("ref")
        if isinstance(ref, dict):
            box.addItem("Sketch point" if "sketch" in ref else
                        "3D sketch" if "sketch3d" in ref else
                        ref["wpoint"] if "wpoint" in ref else
                        "Corner" if "vertex" in ref else "Edge", "ref")
            box.setCurrentIndex(box.count() - 1)
        elif row and point.get("from") == "last":
            box.setCurrentIndex(1)
        box.setToolTip("What X, Y and Z are measured from; the point stays "
                       "where it is when this changes")
        box.currentIndexChanged.connect(
            lambda _i, r=row, b=box: self._rebase(r, b.currentData()))
        return box

    def _rebase(self, row: int, base: str) -> None:
        """Measured from somewhere else, in the same place."""
        curve = self.curve()
        if curve is None or self._filling:
            return
        where = self.places(curve)
        if len(where) <= row:
            return
        point = curve["points"][row]
        zero = where[row - 1] if base == "last" else (0.0, 0.0, 0.0)
        for key in ("ref", "from"):
            point.pop(key, None)
        if base == "last":
            point["from"] = "last"
        for i, axis in enumerate("xyz"):
            point[axis] = "%.10g" % round(where[row][i] - zero[i], 9)
        QtCore.QTimer.singleShot(0, self._again)

    def _again(self) -> None:
        if not self._closed:
            self._shown(self.at)
            self.preview()

    def _typed(self, item) -> None:
        curve = self.curve()
        if self._filling or curve is None or item.column() > 2:
            return
        curve["points"][item.row()]["xyz"[item.column()]] = \
            item.text().strip() or "0"
        self.preview()

    def _add_row(self) -> None:
        curve = self.curve()
        if curve is not None:
            curve["points"].append({"x": "10", "y": "0", "z": "0",
                                    "from": "last"})
            self._again()

    def _drop_row(self) -> None:
        curve = self.curve()
        if curve is None or not curve.get("points"):
            return
        row = self.points.currentRow()
        row = row if row >= 0 else len(curve["points"]) - 1
        where = self.places(curve)
        curve["points"].pop(row)
        if row < len(curve["points"]):
            after = curve["points"][row]
            if after.get("from") == "last" and row + 1 < len(where):
                # the next one was measured from this one: it stays put
                zero = where[row - 1] if row else (0.0, 0.0, 0.0)
                if not row:
                    after.pop("from")
                for i, axis in enumerate("xyz"):
                    after[axis] = "%.10g" % round(
                        where[row + 1][i] - zero[i], 9)
        self._again()

    def _drop_curve(self) -> None:
        if self.curve() is not None:
            self.end_curve()
            self.feature.curves.pop(self.at)
            self._fill(min(self.at, len(self.feature.curves) - 1))
            self.preview()

    def store(self):
        curve = self.curve()
        if curve is None:
            return
        kind = curve.get("kind")
        if kind == "line":
            curve["bend"] = self.bend.text() or "0"
        if kind in ("line", "spline"):
            curve["closed"] = self.closed.isChecked()
        if kind == "spline":
            curve["smooth"] = self.smooth.isChecked()
        if kind == "helix":
            for key in ("pitch", "turns", "taper"):
                curve[key] = getattr(self, key).text()
            curve["left"] = self.left.isChecked()
            curve["flip"] = self.flip.isChecked()
            if "axis_ref" not in curve:
                curve["axis"] = self.axis.currentData()
        if kind == "project":
            curve["far"] = self.far.isChecked()

    def _unfinished(self) -> bool:
        """A curve just begun, with too few points to be one."""
        curve = self.curve()
        return bool(curve and self.tool in POINTED and len(
            curve.get("points") or ()) < {"line": 2, "spline": 2, "arc": 3
                                          }.get(curve.get("kind"), 1))

    def _preview(self) -> None:
        if self._unfinished():
            self.status.setText("")
            self.ok_button.setEnabled(True)
        else:
            super()._preview()
        self._marks()

    # -- tools

    def set_tool(self, key: str) -> None:
        self.end_curve()
        self.tool, self.picks = key, []
        vp = self.host.viewport
        vp.hide_plane_picker()
        for name, button in getattr(self.host, "tools3d", {}).items():
            button.setChecked(name == key)
        self.host.set_pick_mode({"include": "edge", "meet": "face",
                                 "project": "face"}.get(key, "none")
                                if key else None)
        if key == "meet":
            planes = self.host._pickable_planes()
            if planes:
                vp.show_plane_picker(planes, self.host._picker_size())
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            next((t[4] + "." for t in TOOLS if t[0] == key), ""))
        if key in POINTED:
            self.at = -1
            self.curves.blockSignals(True)
            self.curves.setCurrentRow(-1)
            self.curves.blockSignals(False)

    def end_curve(self) -> None:
        """What is being drawn is done; too short to be anything, gone."""
        self._rubber(None)
        if self._unfinished():
            self.feature.curves.pop(self.at)
            self.at = -1
            self._fill(-1)
        elif self.tool in POINTED:
            self.at = -1

    def on_selection(self) -> None:
        pass                            # clicks are taken by the filter

    def on_tree_pick(self, kind: str, key: str) -> bool:
        if self.tool == "meet":
            ref = {"plane": key} if kind == "plane" else None
            if kind == "feature":
                f = self.doc.feature(int(key))
                ref = {"plane": f.name} if f is not None \
                    and f.type_name == "workplane" else None
            if ref:
                self._took(ref)
                return True
        if self.tool in POINTED and kind == "origin_point":
            self._place({"wpoint": "O"}, (0.0, 0.0, 0.0))
            return True
        return False

    def places(self, curve) -> List[Tuple[float, float, float]]:
        """Where a curve's points are, or as many as can be told."""
        from .work_options import _Shim
        ctx = _Shim(self.doc)
        scope = self.doc.parameter_scope()

        def value(text, what):
            from ..core.features import FeatureError
            from ..core.params import ExpressionError, evaluate
            try:
                return evaluate(text, scope)
            except ExpressionError as exc:
                raise FeatureError(str(exc)) from exc
        ctx.evaluate = value
        try:
            return self.feature.points_of(ctx, curve, "It")
        except Exception:                                   # noqa: BLE001
            return []

    def drawing(self) -> Optional[Dict[str, Any]]:
        """The curve the next click adds a point to."""
        curve = self.curve()
        if curve is None or curve.get("kind") != self.tool \
                or curve.get("closed") or len(curve["points"]) >= {
                    "arc": 3, "helix": 1}.get(self.tool, 10000):
            return None
        return curve

    def _last(self) -> Optional[Tuple[float, float, float]]:
        curve = self.drawing()
        if curve is None:
            return None
        found = self.places(curve)
        return found[-1] if found else None

    def where(self, x: int, y: int, picks: bool = True):
        """What a click there means: (place, ref or None, axis or None)."""
        host, vp = self.host, self.host.viewport
        if picks:
            found = space_pick(host, x, y, self.feature.id)
            if found is None or found[0] != "point":
                found = host._plane_geometry_at(x, y)
            if found is not None and found[0] == "point":
                ref = found[1]
                if isinstance(ref, tuple):
                    ref = self._captured(*ref)
                if ref is not None:
                    return tuple(found[2]), ref, None
        last = self._last() or (0.0, 0.0, 0.0)
        ray = vp.ray_at(x, y)
        if ray is None:
            return None
        step = self._step()
        if self._last() is not None:
            best = None
            for i in range(3):
                got = self._along(ray, last, i)
                if got is None:
                    continue
                sx, sy = vp.project(got)
                d = math.hypot(sx - x, sy - y)
                if d < AXIS_PIXELS and (best is None or d < best[0]):
                    best = (d, got, i)
            if best is not None:
                spot = list(last)
                i = best[2]
                spot[i] = round(best[1][i] / step) * step
                return tuple(spot), None, i
        normal, xdir = PLANES[self.plane]
        got = vp.plane_point(x, y, SketchPlane(last, normal, xdir, "3D"))
        if got is None:
            return None
        spot = SketchPlane(last, normal, xdir, "3D").to_3d(*got)
        flat = [i for i in range(3) if normal[i]][0]
        return tuple(last[i] if i == flat else round(spot[i] / step) * step
                     for i in range(3)), None, None

    def _step(self) -> float:
        """A click lands on a round number, rounder zoomed further out."""
        rough = self.host.viewport.view_span() / 200.0
        power = 10.0 ** math.floor(math.log10(max(rough, 1e-6)))
        return next(k * power for k in (1, 2, 5, 10) if k * power >= rough)

    @staticmethod
    def _along(ray, last, i):
        """The point of an axis through ``last`` nearest the view ray."""
        o, d = ray
        w = [last[k] - o[k] for k in range(3)]
        b = d[i]
        dd = sum(c * c for c in d)
        span = dd - b * b
        if span < 1e-4 * dd:
            return None                 # looking along it
        t = (b * sum(w[k] * d[k] for k in range(3)) - dd * w[i]) / span
        return tuple(last[k] + (t if k == i else 0.0) for k in range(3))

    def _captured(self, kind: str, shape) -> Optional[Dict[str, Any]]:
        refs = RefSet()
        try:
            refs.capture_from(self.doc.shape, kind, [shape])
        except Exception:                                   # noqa: BLE001
            return None
        return {kind: refs.refs[0].to_dict()} if refs.refs else None

    def click(self, x: int, y: int) -> None:
        """A click in the view with a tool in hand."""
        if self._closed or not self.tool:
            return
        if self.tool in POINTED:
            found = self.where(x, y)
            if found is not None:
                self._place(found[1], found[0])
            return
        host, vp = self.host, self.host.viewport
        ref = None
        key = vp.picked_plane() if self.tool == "meet" else ""
        if key:
            ref = {"plane": key}
        elif self.tool == "include" or (self.tool == "project"
                                        and not self.picks):
            ref = curve_at(host, x, y)
        if ref is None and not (self.tool == "project" and not self.picks):
            shapes = vp.selected_shapes()
            if shapes:
                ref = self._captured("edge" if self.tool == "include"
                                     else "face", shapes[0])
        vp.clear_selection()
        if ref is None:
            host.status_message.setText("Nothing to take there. " + next(
                t[4] for t in TOOLS if t[0] == self.tool) + ".")
            return
        self._took(ref)

    def _took(self, ref: Dict[str, Any]) -> None:
        """A pick for one of the tools that take geometry."""
        if self.tool == "include":
            self._add({"kind": "include", "ref": ref})
            return
        self.picks.append(ref)
        if len(self.picks) < 2:
            self.host.status_message.setText(
                "Now the other face or plane." if self.tool == "meet"
                else "Now the face it goes onto.")
            return
        a, b = self.picks
        self.picks = []
        self._add({"kind": "meet", "a": a, "b": b} if self.tool == "meet"
                  else {"kind": "project", "ref": a, "face": b,
                        "far": False})

    def _add(self, curve: Dict[str, Any]) -> None:
        self.feature.curves.append(curve)
        self.feature.number()
        self._fill(len(self.feature.curves) - 1)
        self.preview()
        if self.feature.error:
            # what cannot be made is not left to be cleared up
            said = self.feature.error
            self.feature.curves.pop()
            self._fill(len(self.feature.curves) - 1)
            self.preview()
            self.host.status_message.setText(said)

    def _place(self, ref, spot) -> None:
        """One more point of the curve being drawn, or the first."""
        self._rubber(None)
        curve = self.drawing()
        last = self._last()
        if last is not None and math.dist(last, spot) < 1e-7:
            return
        point: Dict[str, Any] = {"x": "0", "y": "0", "z": "0"}
        if ref is not None:
            point["ref"] = ref
        else:
            zero = last or (0.0, 0.0, 0.0)
            if last is not None:
                point["from"] = "last"
            for i, axis in enumerate("xyz"):
                point[axis] = "%.10g" % round(spot[i] - zero[i], 9)
        if curve is None:
            curve = {"kind": self.tool, "points": []}
            if self.tool == "helix":
                curve.update(axis="Z", pitch="10", turns="5", taper="0")
            self.feature.curves.append(curve)
            self.feature.number()
            curve["points"].append(point)
            self._fill(len(self.feature.curves) - 1)
        elif curve["kind"] == "line" and len(curve["points"]) > 2 and \
                math.dist(self.places(curve)[0], spot) < 1e-7:
            # back at the start: it closes, and is done
            curve["closed"] = True
            self._shown(self.at)
            self.preview()
            self.end_curve()
            return
        else:
            curve["points"].append(point)
            self._shown(self.at)
        self.preview()
        if {"arc": 3, "helix": 1}.get(self.tool) == len(curve["points"]):
            at = self.at
            self.end_curve()
            if self.tool == "helix":
                self.set_tool("")
                self._fill(at)          # its pitch and turns, to type

    # -- the view

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        vp = self.host.viewport
        if watched is not vp or self._closed or not self.tool:
            return super().eventFilter(watched, event)
        if kind == QtCore.QEvent.MouseButtonRelease and \
                event.button() == QtCore.Qt.LeftButton:
            pos = event.position().toPoint()
            if not vp._moved_enough(pos) \
                    and vp.button_at(pos.x(), pos.y()) is None \
                    and not vp.over_cube(pos.x(), pos.y()):
                # once the view has done with it
                QtCore.QTimer.singleShot(
                    0, lambda: self.click(pos.x(), pos.y()))
        elif kind == QtCore.QEvent.MouseMove and self.tool in POINTED \
                and event.buttons() == QtCore.Qt.NoButton:
            pos = event.position().toPoint()
            self._rubber((pos.x(), pos.y()))
        elif kind == QtCore.QEvent.KeyPress:
            key = event.key()
            if key in (QtCore.Qt.Key_Escape, QtCore.Qt.Key_Return,
                       QtCore.Qt.Key_Enter):
                self._enough()
                return True
            if key == QtCore.Qt.Key_Tab:
                self.plane_box.setCurrentIndex(
                    (self.plane_box.currentIndex() + 1) % len(PLANES))
                return True
            if key == QtCore.Qt.Key_Backspace:
                self._drop_row()
                return True
        elif kind == QtCore.QEvent.ShortcutOverride and event.key() in (
                QtCore.Qt.Key_Tab, QtCore.Qt.Key_Escape,
                QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            event.accept()
            return True
        return super().eventFilter(watched, event)

    def _enough(self) -> None:
        """Esc or Enter: the curve is done; with none in hand, the tool."""
        if self.tool in POINTED and self.curve() is not None or self.picks:
            at = self.at
            self.end_curve()
            self.picks = []
            self._fill(min(at, len(self.feature.curves) - 1))
            self.at = -1                # the next click starts a new one
        else:
            self.set_tool("")

    def _plane_chosen(self, _i: int) -> None:
        self.plane = self.plane_box.currentData()
        self._rubber(None)

    def _rubber(self, at) -> None:
        """From the last point to where a click would go."""
        vp = self.host.viewport
        vp.remove_drawn(self._drawn)
        self._drawn = []
        if at is not None:
            found = self.where(*at, picks=self._few())
            if found is not None:
                spot, ref, axis = found
                last = self._last()
                colour = AXIS_COLOURS[axis] if axis is not None else (
                    C.warn if ref is not None else C.sketch_picked)
                with vp.collecting() as drawn:
                    if last is not None:
                        vp.draw_edge(last, spot, colour, 2.0)
                    vp.draw_point(spot, colour, 5.0 if ref else 3.5)
                self._drawn = list(drawn)
        vp.redraw()

    def _few(self) -> bool:
        """Whether the part is small enough to look for corners at every
        move of the mouse, and not only at a click."""
        shape = self.doc.shape
        held = getattr(self, "_counted", None)
        if held is None or held[0] is not shape:
            held = self._counted = (shape, shape is None or len(
                kernel.edges(shape)) < 600)
        return held[1]

    def _marks(self) -> None:
        """The points of the curve in hand."""
        curve = self.curve()
        if curve is None or not hasattr(self.host, "viewport"):
            return
        vp = self.host.viewport
        for p in self.places(curve):
            vp.draw_point(p, C.sketch_picked, 4.0)
        vp.redraw()

    # -- the ribbon tab, and going

    def _tab(self, on: bool) -> None:
        from .main_window import TAB_MODEL, TAB_SHEET, TAB_SKETCH3D
        host = self.host
        host.ribbon.set_tab_visible(TAB_SKETCH3D, on)
        host.ribbon.show_tab(TAB_SKETCH3D if on else TAB_SHEET
                             if host._is_sheet_metal() else TAB_MODEL)
        if not on:
            host.ribbon.set_tab_visible(TAB_SKETCH3D, False)

    def commit(self) -> None:
        self.end_curve()
        if not self.feature.curves:
            self.cancel()
            return
        super().commit()

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter) and \
                (self.points.hasFocus() or self.points.isAncestorOf(
                    QtWidgets.QApplication.focusWidget() or self.ok_button)):
            return                      # that was for the box typed in
        if event.key() == QtCore.Qt.Key_Delete and self.curves.hasFocus():
            self._drop_curve()
            return
        if event.key() == QtCore.Qt.Key_Escape and self.tool:
            self._enough()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:
        if self._closed:
            self.host.viewport.removeEventFilter(self)
            self._rubber(None)
            self.host.viewport.hide_plane_picker()
            self._tab(False)
            self.tool = ""
        super().closeEvent(event)


def fill_tab(host, tab) -> None:
    """The 3D Sketch tab, there while one is being drawn."""
    host.tools3d = {}
    panel = tab.add_panel("Draw")

    def press(key):
        dialog = host._active_dialog
        if isinstance(dialog, Sketch3DDialog):
            dialog.set_tool("" if dialog.tool == key else key)
    for key, icon, label, tip, _how in TOOLS:
        if key == "include":
            panel = tab.add_panel("From the Part")
        button = panel.add_big(icon, label, tip, checkable=True)
        button.clicked.connect(lambda _=False, k=key: press(k))
        host.tools3d[key] = button

    def leave():
        dialog = host._active_dialog
        if isinstance(dialog, Sketch3DDialog):
            dialog.commit()
    panel = tab.add_panel("Exit")
    panel.add_big("finish", "Finish\nSketch", "Keep the 3D sketch"
                  ).clicked.connect(leave)
