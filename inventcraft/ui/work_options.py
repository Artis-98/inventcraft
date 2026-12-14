"""Inventor's whole list of ways to make a work plane, axis or point, off
the drop-down on each button (GitHub #59), in a part.

The button itself works as it always did, the picks saying what is meant.
An option off its menu says it up front: the status bar asks for what it
needs in order, a pick that is not that is refused with the reason, and
once it has them all the feature is made.  The geometry is
core/workgeom.py's, the same an assembly's work items use.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6 import QtWidgets

from ..core import workgeom
from ..core.naming import RefSet
from .theme import C


class _Shim:
    """Enough of a build context to read picks against the part as it is."""

    def __init__(self, doc) -> None:
        self.sketches = doc.all_sketches()
        self.planes = doc.planes
        self.axes = doc.axes
        self.points = dict(getattr(doc, "work_points", {}) or {})
        self.points.setdefault("O", (0.0, 0.0, 0.0))
        self.shape = doc.shape


class PartWorkPick:
    def __init__(self, host) -> None:
        self.host = host
        self.kind = ""
        self.mode = ""
        self.refs: List[Dict[str, Any]] = []
        self.frames: List[Any] = []
        self._drawn: List[Any] = []

    @property
    def active(self) -> bool:
        return bool(self.kind)

    # -- start and stop -----------------------------------------------------

    def start(self, kind: str, mode: str) -> None:
        host = self.host
        if not host.in_part:
            return
        if getattr(host, "_plane_tool_active", False):
            host._end_plane_tool()
        host.close_dialogs()
        self.cancel(quiet=True)
        if kind == "point" and mode == "grounded":
            self._grounded()
            return
        vp = host.viewport
        vp.clear_selection()
        self.kind, self.mode = kind, mode
        self.refs, self.frames = [], []
        vp.set_selection_mode("project")
        if "plane" in workgeom.option(kind, mode)[2]:
            vp.show_plane_picker(host.document.planes, host._picker_size())
        self._say()

    def cancel(self, quiet: bool = False) -> bool:
        if not self.active:
            return False
        self.kind = ""
        vp = self.host.viewport
        vp.hide_plane_picker()
        vp.remove_drawn(self._drawn)
        self._drawn = []
        self.host.set_pick_mode(None)
        vp.redraw()
        if not quiet:
            self.host.status_message.setText("Cancelled.")
        return True

    def _say(self, warn: str = "") -> None:
        found = workgeom.option(self.kind, self.mode)
        needs = found[2]
        status = self.host.status_message
        status.setStyleSheet("color: %s;" % C.warn if warn else "")
        nxt = workgeom.NEEDS_LABEL[needs[len(self.frames)]]
        status.setText("%s%s: pick %s.  Esc to cancel." % (
            warn + "  " if warn else "", found[1], nxt))

    # -- picks ----------------------------------------------------------------

    def on_selection(self) -> bool:
        """A click in the view while an option is up: its, always."""
        if not self.active:
            return False
        if getattr(self, "_busy", False):
            # letting go of the pick is a selection change of its own
            return True
        self._busy = True
        try:
            ref = self._ref_at_click()
            self.host.viewport.clear_selection()
            if ref is not None:
                self._take(ref)
        finally:
            self._busy = False
        return True

    def on_tree(self, kind: str, key: str) -> bool:
        """An origin or work plane, axis or point clicked in the tree."""
        if not self.active:
            return False
        doc = self.host.document
        ref = None
        if kind == "plane":
            ref = {"plane": key}
        elif kind == "axis":
            ref = {"axis": key}
        elif kind == "origin_point":
            ref = {"wpoint": "O"}
        elif kind == "feature":
            try:
                made = doc.feature(int(key))
            except (TypeError, ValueError):
                made = None
            name = getattr(made, "name", "")
            kind_ = getattr(made, "type_name", "")
            ref = ({"plane": name} if kind_ == "workplane" else
                   {"axis": name} if kind_ == "workaxis" else
                   {"wpoint": name} if kind_ == "workpoint" else None)
        if ref is None:
            return False
        self._take(ref)
        return True

    def _ref_at_click(self) -> Optional[Dict[str, Any]]:
        host = self.host
        vp = host.viewport
        key = vp.picked_plane()
        if key:
            return {"plane": key}
        pos = getattr(vp, "_press_pos", None)
        found = host._plane_geometry_at(pos.x(), pos.y()) \
            if pos is not None else None
        doc = host.document
        if found is not None:
            what, ref = found[0], found[1]
            if isinstance(ref, dict):
                return ref
            kind, shape = ref                   # ("vertex"/"edge", shape)
            return self._captured(kind, shape)
        picked = vp.selected_shapes()
        if picked and doc.shape is not None:
            from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
            kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge",
                    TopAbs_VERTEX: "vertex"}.get(picked[0].ShapeType())
            if kind:
                return self._captured(kind, picked[0])
        return None

    def _captured(self, kind: str, shape) -> Optional[Dict[str, Any]]:
        refs = RefSet()
        try:
            refs.capture_from(self.host.document.shape, kind, [shape])
        except Exception:                                   # noqa: BLE001
            return None
        return {kind: refs.refs[0].to_dict()} if refs.refs else None

    def _take(self, ref: Dict[str, Any]) -> None:
        from ..core.features import FeatureError, pick_frame
        try:
            frame = pick_frame(_Shim(self.host.document), ref, "It")
        except FeatureError as exc:
            self._say(str(exc).replace("It: ", "").capitalize() + ".")
            return
        if not workgeom.fits(self.kind, self.mode, self.frames + [frame]):
            need = workgeom.option(self.kind, self.mode)[2][len(self.frames)]
            self._say("That is not %s." % workgeom.NEEDS_LABEL[need])
            return
        self.refs.append(ref)
        self.frames.append(frame)
        self._mark(frame)
        if workgeom.complete(self.kind, self.mode, self.frames):
            self._make()
        else:
            self._say()

    def _mark(self, frame) -> None:
        vp = self.host.viewport
        with vp.collecting() as drawn:
            vp.draw_point(frame.origin, C.warn, 5.0)
        self._drawn += list(drawn)
        vp.redraw()

    # -- the feature ----------------------------------------------------------

    def _make(self) -> None:
        from ..core.features import (
            WorkAxisFeature, WorkPlaneFeature, WorkPointFeature)
        host = self.host
        doc = host.document
        kind, mode, refs = self.kind, self.mode, list(self.refs)
        self.cancel(quiet=True)
        if kind == "plane":
            feature = WorkPlaneFeature()
            feature.mode = mode
            feature.refs = refs
            feature.offset = "0"
            feature.angle = "90" if mode == "line_plane" else "0"
        elif kind == "axis":
            feature = WorkAxisFeature()
            feature.mode = "picks"
            feature.pick_mode = mode
            feature.refs = refs
        else:
            feature = WorkPointFeature()
            feature.pick_mode = mode
            feature.refs = refs
        self._add(feature)

    def _grounded(self) -> None:
        from ..core.features import WorkPointFeature
        text, ok = QtWidgets.QInputDialog.getText(
            self.host, "Grounded Point", "X, Y, Z", text="0, 0, 0")
        if not ok:
            return
        values = [v.strip() or "0" for v in text.replace(";", ",")
                  .split(",")][:3]
        values += ["0"] * (3 - len(values))
        feature = WorkPointFeature()
        feature.mode = "grounded"
        feature.at = tuple(values)
        self._add(feature)

    def _add(self, feature) -> None:
        host = self.host
        doc = host.document
        base = {"workplane": "Work Plane", "workaxis": "Work Axis",
                "workpoint": "Work Point"}[feature.type_name]
        taken = {f.name for f in doc.features}
        n = 1
        while "%s%d" % (base, n) in taken:
            n += 1
        feature.name = "%s%d" % (base, n)
        doc.push_undo()
        doc.add_feature(feature)
        host.rebuild()
        error = getattr(feature, "error", "")
        host.status_message.setStyleSheet("color: %s;" % C.warn if error
                                          else "")
        host.status_message.setText(error or "%s made: %s." % (
            feature.name, feature.summary().split(": ", 1)[-1]))


def option_menu(host, kind: str, starter) -> QtWidgets.QMenu:
    """The drop-down of a Plane, Axis or Point button: Inventor's list."""
    from . import i18n
    menu = QtWidgets.QMenu(host)
    for key, text, _needs, hint in workgeom.OPTIONS[kind]:
        action = menu.addAction(i18n.tr(text))
        action.setToolTip(i18n.tr(hint))
        action.triggered.connect(
            lambda _=False, k=key: starter(kind, k))
    if kind == "point":
        menu.addSeparator()
        menu.addAction(i18n.tr("Grounded Point")).triggered.connect(
            lambda: starter(kind, "grounded"))
    menu.setToolTipsVisible(True)
    return menu
