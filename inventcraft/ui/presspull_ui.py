"""Press Pull: take hold of a face and pull.

A press on a face and a drag is the whole of it.  What changes is the
feature that made the face (:mod:`core.presspull`): the extrusion's
distance, the hole's diameter, the dimension in the sketch.  A face nothing
drives gets a Direct Edit; an edge a Fillet; a closed region of a sketch
opens Extrude with it picked.  Pulling the next face takes the last pull as
done, each one an undo step of its own.
"""

from __future__ import annotations

import math
import time
from typing import List, Optional

from PySide6 import QtCore, QtWidgets

from ..core import kernel, presspull, provenance, units as unitlib
from ..core.features import DirectEditFeature, FilletFeature
from ..core.naming import RefSet
from .dialogs import FeatureDialog, _length_value
from .theme import C
from .triad import Triad, _cross, _unit, axis_distance
from .widgets import SelectionField

CLICK = 4               # pixels: less than this is a click, not a pull
SLOW = 0.22             # seconds: a rebuild longer than this waits for the
#                         release, the arrow and the number going ahead


class _Pull:
    """A press on a face or an edge, followed to its release."""

    def __init__(self, dialog: "PressPullDialog", x: int, y: int) -> None:
        self.dialog, self.at = dialog, (x, y)
        self.origin, self.way = dialog.origin, dialog.way
        self.base = dialog.distance.value()
        self.start = self._along(x, y)
        self.pulled = False

    def _along(self, x, y) -> Optional[float]:
        return axis_distance(self.dialog.host.viewport, x, y, self.origin,
                             self.way)

    def move(self, x: int, y: int) -> None:
        if not self.pulled and math.hypot(x - self.at[0],
                                          y - self.at[1]) < CLICK:
            return
        self.pulled = True
        now = self._along(x, y)
        if now is not None and self.start is not None:
            self.dialog.pull_to(self.base + now - self.start)

    def finish(self) -> None:
        if self.pulled:
            self.dialog.pull_done()


class _Region:
    """A press on a sketch's region: Extrude, once let go."""

    def __init__(self, dialog, region) -> None:
        self.dialog, self.region = dialog, region

    def move(self, x: int, y: int) -> None:
        pass

    def finish(self) -> None:
        QtCore.QTimer.singleShot(
            0, lambda: self.dialog.extrude(self.region))


class PressPullDialog(FeatureDialog):
    # the part as it comes out, not what is added and taken over the old one
    shows_result = True

    def __init__(self, host, feature, is_new, snapshot=None):
        self.kind = ""                  # "", "plan", "offset" or "edge"
        self.plan = None
        self.origin = self.way = None
        self._faces: List[object] = []
        self._marks: List[object] = []
        self._pending = False
        self._dragging = False
        self._took = 0.0
        self._triad = None
        super().__init__(host, feature, "Press Pull", "press_pull", is_new,
                         snapshot)
        vp = host.viewport
        self._triad = Triad(vp, self._arrow_moved, self._arrow_done,
                            labels=["", "", ""])
        self._triad.enabled = [False, False, True]
        self._triad.label_colour = "#12161c"
        self._triad.label_height = 20.0
        self._arrow_from = None
        vp.grabber = self._press

    # -- the panel

    def build(self):
        self.picker = SelectionField("Pull a face or an edge")
        self.picker.pick_toggled.connect(
            lambda on: self.host.set_pick_mode("assembly" if on else None))
        self.picker.cleared.connect(self._let_go)
        self.picker.setToolTip("Press on a face and pull it. Ctrl adds "
                               "another face to go with it")
        self.form.add("Selection", self.picker)
        self.distance = self.expression("0")
        self.distance.setToolTip("How far the face goes out of the solid; "
                                 "negative goes in")
        self.form.add("Distance", self.distance)
        self.distance.changed.connect(self._typed)
        self.becomes = self.expression("0")
        self.becomes.setToolTip("The value this changes, as it will be: type "
                                "the size you want")
        self.becomes.changed.connect(self._typed_value)
        self.form.add("New Value", self.becomes)
        self.way_box = QtWidgets.QComboBox()
        self.way_box.addItem("Modify Existing Feature", "auto")
        self.way_box.addItem("New Offset", "offset")
        self.way_box.setToolTip(
            "Change the feature that made the face, or leave it be and move "
            "the face in a step of its own")
        self.way_box.currentIndexChanged.connect(self._way_changed)
        self.form.add("Offset Type", self.way_box)
        self._sync()
        QtCore.QTimer.singleShot(0, self._arm)

    def _arm(self):
        if not self._closed:
            self.picker.set_picking(True)

    def wants_selection(self):
        return "assembly" if self.picker.picking else None

    def _sync(self):
        sized = self.kind == "plan" and self.plan.start != 0.0
        self.form.set_visible(self.becomes, sized)
        self.form.set_visible(self.way_box, self.plan is not None)
        self.picker.set_count(len(self._faces), "edge"
                              if self.kind == "edge" else "face")

    def _set(self, widget, text: str):
        widget.blockSignals(True)
        widget.set_text(text)
        widget.blockSignals(False)

    def _typed(self):
        if self.kind == "plan" and not self._updating:
            self._set(self.becomes, _length_value(
                self.plan.value(self.distance.value())))

    def _typed_value(self):
        if self.kind == "plan" and not self._updating:
            self._set(self.distance, "%.10g" % round(
                self.plan.pull(self.becomes.value(self.plan.start)), 6))

    # -- what is held

    def pulled(self) -> bool:
        return bool(self.kind) and abs(self.distance.value()) > 1e-9

    def take(self, shape, point=None, more: bool = False) -> bool:
        """Hold a face, or an edge, of the part as it is on screen."""
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        base = self.doc.shape
        if base is None:
            return False
        kind = shape.ShapeType()
        if kind == TopAbs_FACE:
            found = presspull.normal_at(shape, point)
            if found is None:
                return False
            if more and self._faces and self.kind != "edge":
                faces = [f for f in self._faces if not f.IsSame(shape)]
                if len(faces) == len(self._faces):
                    faces.append(shape)
                elif not faces:
                    self._let_go()
                    return True
            else:
                faces = [shape]
            self._faces = faces
            self.origin, self.way = found
            self.plan = (presspull.plan_for(self.doc, base, shape, point,
                                            self.feature.id)
                         if len(faces) == 1 else None)
            auto = self.way_box.currentData() == "auto"
            self.kind = "plan" if self.plan is not None and auto else "offset"
            self._become(DirectEditFeature)
            self.feature.mode = "size"
            self.feature.refs = RefSet()
            self.feature.refs.capture_from(base, "face", faces)
        elif kind == TopAbs_EDGE:
            sides = provenance.adjacent_faces(base, shape)
            at = kernel.shape_centre(shape) if point is None else point
            ways = [w[1] for w in (presspull.normal_at(f, at)
                                   for f in sides) if w is not None]
            if not ways:
                return False
            way = [sum(w[i] for w in ways) for i in range(3)]
            if math.sqrt(sum(c * c for c in way)) < 1e-6:
                return False
            self._faces, self.plan, self.kind = [shape], None, "edge"
            self.origin, self.way = tuple(at), _unit(way)
            self._become(FilletFeature)
            self.feature.refs = RefSet()
            self.feature.refs.capture_from(base, "edge", [shape])
        else:
            return False
        self._start_over()
        return True

    def _become(self, cls) -> None:
        """The step this makes, of the kind what is held asks for."""
        if type(self.feature) is cls:
            return
        new = cls()
        new.id = self.feature.id
        new.name = (self.doc.unique_name("Fillet") if cls is FilletFeature
                    else self.doc.unique_name("Press Pull"))
        new.suppressed = True
        self.doc.features[self.doc.index_of(self.feature.id)] = new
        self.feature = new

    def _start_over(self) -> None:
        self._set(self.distance, "0")
        if self.plan is not None:
            self._set(self.becomes, _length_value(self.plan.start))
        self._sync()
        self._mark()
        self._place()
        self._say()

    def _let_go(self) -> None:
        if self.plan is not None:
            self.plan.set(self.doc, 0.0)
        self.kind, self.plan, self._faces = "", None, []
        self._start_over()
        self.preview()

    def _way_changed(self, _index) -> None:
        if self.plan is None or self._updating:
            return
        self.plan.set(self.doc, 0.0)
        self.kind = ("plan" if self.way_box.currentData() == "auto"
                     else "offset")
        self._sync()
        self._typed()
        self.preview()

    # -- the view

    def _under(self, x: int, y: int):
        vp = self.host.viewport
        vp._detect(x, y)
        try:
            if vp.context.HasDetected() and vp.context.HasDetectedShape():
                return vp.context.DetectedShape()
        except Exception:                                   # noqa: BLE001
            pass
        return None

    def _hit(self, x: int, y: int, shape):
        """Where the pointer's ray meets the shape: (depth, point)."""
        ray = self.host.viewport.ray_at(x, y)
        if ray is None or shape is None:
            return None
        hits = kernel.ray_hits(shape, ray[0], ray[1])
        if not hits:
            return None
        depth = min(hits)
        return depth, tuple(ray[0][i] + ray[1][i] * depth for i in range(3))

    def _region(self, x: int, y: int, depth: Optional[float]):
        """The sketch region in sight under the pointer, unless the part is
        in front of it."""
        from .asm_sketch_ui import region_at
        host, ray = self.host, self.host.viewport.ray_at(x, y)
        if ray is None:
            return None
        best = None
        for feature in self.doc.sketch_features():
            if feature.suppressed or host.browser.is_sketch_hidden(
                    feature.id, self.doc):
                continue
            plane = feature.sketch.plane
            at = host.viewport.plane_hit(x, y, plane.origin, plane.normal)
            if at is None:
                continue
            far = sum((at[i] - ray[0][i]) * ray[1][i] for i in range(3))
            if depth is not None and far > depth + 1e-3 * max(1, abs(depth)):
                continue
            if best is not None and far >= best[0]:
                continue
            region = region_at(feature.sketch, *plane.to_2d(at))
            if region is not None:
                best = (far, dict(region, sketch_id=feature.id))
        return best[1] if best else None

    def _press(self, x: int, y: int):
        if self._closed:
            return None
        if self._triad is not None and self._triad._hit(x, y):
            self._arrow_from = None
            return self._triad._grab_at(x, y)
        if not self.picker.picking:
            return None
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
        shape = self._under(x, y)
        kind = shape.ShapeType() if shape is not None else None
        hit = self._hit(x, y, shape if kind == TopAbs_FACE
                        else self.doc.shape)
        region = self._region(x, y, hit[0] if hit else None) \
            if kind != TopAbs_EDGE else None
        if region is not None:
            return _Region(self, region)
        if kind not in (TopAbs_FACE, TopAbs_EDGE):
            return None
        more = bool(QtWidgets.QApplication.keyboardModifiers()
                    & (QtCore.Qt.ControlModifier | QtCore.Qt.ShiftModifier))
        if self.pulled():
            if more:
                return None
            # the last pull is done: the next begins on the part it left
            following = self._next()
            return following._press(x, y) if following is not None else None
        if any(shape.IsSame(f) for f in self._faces) and not more:
            return _Pull(self, x, y)
        point = hit[1] if hit is not None and kind == TopAbs_FACE else None
        if kind == TopAbs_EDGE and hit is not None:
            point = _on_edge(shape, hit[1])
        if not self.take(shape, point, more):
            self.status.setText("That face cannot be pulled")
            return None
        return _Pull(self, x, y) if self._faces and not more else _Still()

    def on_selection(self):
        """A pick that did not come by a press: from another command."""
        if self._in_selection or self.pulled():
            return
        shapes = self.host.viewport.selected_shapes()
        if shapes:
            self._in_selection = True
            try:
                self.take(shapes[-1])
                self.host.viewport.clear_selection()
            finally:
                self._in_selection = False

    def _next(self):
        self.commit()
        if not self._closed:
            return None                     # it would not go: still open
        self.host.press_pull()
        dialog = self.host._active_dialog
        if not isinstance(dialog, PressPullDialog) or dialog is self:
            return None
        dialog._arm()
        return dialog

    def extrude(self, region) -> None:
        """A sketch region was clicked: Extrude, with it picked."""
        from ..core.features import ExtrudeFeature, ProfileSelection
        if self._closed:
            return
        host = self.host
        self.commit()
        if not self._closed:
            return
        chosen = ProfileSelection()
        chosen.add(region["sketch_id"], region["centre"])
        host.new_feature(ExtrudeFeature, profiles=chosen)

    # -- pulling

    def pull_to(self, d: float) -> None:
        d = self._stepped(d)
        self._dragging = True
        self._set(self.distance, _length_value(d) if abs(d) >= 0.005
                  else "0")
        self._typed()
        if self._took > SLOW:
            self._place()
            self._say()
        elif not self._pending:
            self._pending = True
            QtCore.QTimer.singleShot(0, self._catch_up)

    def _stepped(self, d: float) -> float:
        """To a round number of what it changes, no coarser than a pixel of
        the view: it follows the pointer, and nearer in it is finer."""
        vp = self.host.viewport
        pixel = vp.view_span() / max(1, vp.width())
        step = 10.0 ** math.floor(math.log10(max(pixel, 0.01)))
        if self.kind == "plan" and self.plan.start:
            value = round(self.plan.value(d) / step) * step
            return self.plan.pull(value)
        return round(d / step) * step

    def _catch_up(self) -> None:
        self._pending = False
        if not self._closed:
            self.preview()

    def pull_done(self) -> None:
        self._dragging = False
        if not self._closed:
            self.preview()

    def _arrow_moved(self, _kind, _index, amount) -> None:
        if self._arrow_from is None:
            self._arrow_from = self.distance.value()
        self.pull_to(self._arrow_from + amount)

    def _arrow_done(self, _kind, _index, amount) -> None:
        self._arrow_moved(_kind, _index, amount)
        self._arrow_from = None
        self.pull_done()

    def _place(self) -> None:
        if self._triad is None:
            return
        if self._closed or not self.kind:
            self._triad.place(None)
            return
        d = self.distance.value()
        n = self.way
        helper = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
        u = _unit(_cross(helper, n))
        self._triad.labels = ["", "", self._reads()]
        self._triad.place(tuple(self.origin[i] + n[i] * d for i in range(3)),
                          [u, _unit(_cross(n, u)), n])

    def _mark(self) -> None:
        """What is held, lit until it moves."""
        vp = self.host.viewport
        vp.remove_drawn(self._marks)
        self._marks = []
        if self._closed or not self._faces or self.pulled():
            return
        with vp.collecting() as drawn:
            for shape in self._faces:
                vp.draw_ghost(shape, C.sketch_picked, 0.35)
        self._marks = list(drawn)

    def _length(self, mm: float) -> str:
        return unitlib.length_text(mm, self.distance.doc_unit)

    def _reads(self) -> str:
        d = self.distance.value()
        if self.kind == "edge":
            return "R %s" % self._length(abs(d))
        if self.kind == "plan" and self.plan.start:
            return self._length(self.plan.value(d))
        return self._length(d)

    def _say(self) -> None:
        d = self.distance.value()
        if not self.kind:
            text = "Press on a face and pull it"
        elif self.kind == "edge":
            text = "A fillet on this edge, %s" % self._reads()
        elif self.kind == "plan":
            text = "%s: %s" % (self.plan.what[0].upper() + self.plan.what[1:],
                               self._length(self.plan.start or 0.0)
                               if not self.pulled() else "%s to %s" % (
                                   self._length(self.plan.start),
                                   self._length(self.plan.value(d)))
                               if self.plan.start else self._length(d))
        else:
            text = "%s moved %s, a step of its own" % (
                "The face" if len(self._faces) == 1
                else "%d faces" % len(self._faces), self._length(d))
        self.status.setText(text)
        self.status.setStyleSheet("color: %s;" % C.ok)
        self.ok_button.setEnabled(True)

    # -- building it

    def store(self) -> None:
        d = self.distance.value()
        self._problem = ""
        if self.kind == "plan":
            self.feature.suppressed = True
            try:
                self.plan.set(self.doc, d)
            except ValueError as exc:
                self._problem = str(exc)
        elif self.kind == "edge":
            self.feature.suppressed = abs(d) < 1e-9
            self.feature.radius = _length_value(abs(d))
        else:
            self.feature.suppressed = not self.kind or abs(d) < 1e-9
            self.feature.distance = self.distance.text()

    def _preview(self) -> None:
        began = time.perf_counter()
        self.store()
        report = self.host.rebuild(keep_camera=True)
        self._took = time.perf_counter() - began
        self._mark()
        self._place()
        self._say()
        error = self._problem or self.feature.error
        if not error and self.kind == "plan":
            changed = self.doc.feature(self.plan.feature_id)
            error = getattr(changed, "error", "") or ""
        if error or report.errors:
            self.status.setText(error or report.message)
            self.status.setStyleSheet("color: %s;" % (
                C.error if error else C.warn))
            self.ok_button.setEnabled(not error)

    def commit(self) -> None:
        if not self.pulled():
            self.cancel()
            return
        self.store()
        if self._problem or not self.ok_button.isEnabled():
            return
        if self.kind == "plan":
            # nothing new in the tree: the step held ready goes again
            changed = self.plan.feature_id
            self.doc.remove_feature(self.feature.id)
        else:
            changed = self.feature.id
        self._closed = True
        self.host.rebuild(keep_camera=True)
        if self.kind != "plan" and self.feature.error:
            self._closed = False
            self.status.setText(self.feature.error)
            self.status.setStyleSheet("color: %s;" % C.error)
            return
        self.host._rebuilt_on_commit = True
        self.committed.emit(changed)
        self.close()

    def closeEvent(self, event):
        super().closeEvent(event)
        if self._closed and self._triad is not None:
            vp = self.host.viewport
            vp.remove_drawn(self._marks)
            self._marks = []
            if vp.grabber == self._press:
                vp.grabber = self._triad._grab_at
            self._triad.close()
            self._triad = None


class _Still:
    """A press that only added a face: nothing follows the pointer."""

    def move(self, x: int, y: int) -> None:
        pass

    def finish(self) -> None:
        pass


def _on_edge(edge, point):
    """The point of an edge nearest another."""
    from OCP.BRep import BRep_Tool
    from OCP.GeomAPI import GeomAPI_ProjectPointOnCurve
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt
    try:
        curve = BRep_Tool.Curve_s(TopoDS.Edge_s(edge), 0.0, 1.0)
        p = GeomAPI_ProjectPointOnCurve(gp_Pnt(*point), curve).NearestPoint()
        return (p.X(), p.Y(), p.Z())
    except Exception:                                       # noqa: BLE001
        return None
