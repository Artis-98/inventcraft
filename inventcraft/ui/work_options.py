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
        self.curves = {f.id: f.solved for f in doc.curve_features()}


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
        planes = (host._pickable_planes()
                  if "plane" in workgeom.option(kind, mode)[2] else {})
        vp = host.viewport
        vp.clear_selection()
        self.kind, self.mode = kind, mode
        self.refs, self.frames = [], []
        self.target = None              # a UCS being picked again
        vp.set_selection_mode("project")
        if planes:
            vp.show_plane_picker(planes, host._picker_size())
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
        elif kind == "ucs_point":
            ref = {"wpoint": key}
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
        if self.kind == "ucs":
            try:
                workgeom.system(self.frames + [frame])
            except ValueError as exc:
                self._say(str(exc).capitalize() + ".")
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
            UCSFeature, WorkAxisFeature, WorkPlaneFeature, WorkPointFeature)
        host = self.host
        doc = host.document
        kind, mode, refs = self.kind, self.mode, list(self.refs)
        self.frames_made = list(self.frames)
        self.cancel(quiet=True)
        if kind == "ucs":
            if self.target is not None:
                feature, self.target = self.target, None
                doc.push_undo()
                feature.refs = refs
                doc.modified = True
                self._built(feature)
                return
            feature = UCSFeature()
            feature.refs = refs
        elif kind == "plane":
            feature = WorkPlaneFeature()
            feature.mode = mode
            feature.refs = refs
            feature.offset = "0"
            feature.angle = "90" if mode == "line_plane" else "0"
            if mode not in ("midplane", "torus_mid", "three_points"):
                # its offset, or its angle, typed in the plane's own dialog,
                # as a dragged plane asks; Cancel takes it back out
                self._name(feature)
                doc = self.host.document
                snapshot = doc.snapshot()
                doc.push_undo()
                doc.add_feature(feature, self.host._insert_index())
                self.host._open_dialog(feature, is_new=True,
                                       snapshot=snapshot)
                return
        elif kind == "axis":
            feature = WorkAxisFeature()
            feature.mode = "picks"
            feature.pick_mode = mode
            feature.refs = refs
        elif mode == "grounded":
            # where the pick is now, and no longer tied to it
            feature = WorkPointFeature()
            feature.mode = "grounded"
            feature.at = tuple("%g" % round(c, 9)
                               for c in self.frames_made[0].origin)
        else:
            feature = WorkPointFeature()
            feature.pick_mode = mode
            feature.refs = refs
        self._add(feature)

    def _name(self, feature) -> None:
        doc = self.host.document
        base = {"workplane": "Work Plane", "workaxis": "Work Axis",
                "workpoint": "Work Point", "ucs": "UCS"}[feature.type_name]
        taken = {f.name for f in doc.features}
        n = 1
        while "%s%d" % (base, n) in taken:
            n += 1
        feature.name = "%s%d" % (base, n)

    def _add(self, feature) -> None:
        host = self.host
        doc = host.document
        self._name(feature)
        doc.push_undo()
        doc.add_feature(feature)
        self._built(feature)

    def _built(self, feature) -> None:
        host = self.host
        host.rebuild()
        error = getattr(feature, "error", "")
        host.status_message.setStyleSheet("color: %s;" % C.warn if error
                                          else "")
        host.status_message.setText(error or "%s made: %s." % (
            feature.name, feature.summary().split(": ", 1)[-1]))


# the menu's groups, as Inventor separates them
GROUPS = {
    "plane": [["offset", "plane_point", "midplane", "torus_mid"],
              ["line_plane", "three_points", "two_lines"],
              ["tangent_edge", "tangent_point", "tangent_plane"],
              ["line_point", "normal_curve"]],
    "axis": [["on_line", "line_point"],
             ["two_points", "two_planes", "plane_point", "centre"]],
    "point": [["grounded"], ["on_point"],
              ["three_planes", "two_lines", "plane_line"],
              ["centre", "torus_centre"]],
}
TITLES = {"plane": "Plane", "axis": "Axis", "point": "Point"}
MENU_ICON = 32


def option_menu(host, kind: str, starter) -> QtWidgets.QMenu:
    """The drop-down of a Plane, Axis or Point button, as Inventor's: the
    button's own way first, then every option in its group, each with a
    picture big enough to tell them apart."""
    from PySide6 import QtCore
    from . import i18n, icons
    menu = QtWidgets.QMenu(host)
    menu.setObjectName("WorkOptionMenu")
    menu.setStyleSheet(
        "QMenu#WorkOptionMenu { icon-size: %dpx; }"
        "QMenu#WorkOptionMenu::item { padding: 7px 22px 7px 10px; }"
        "QMenu#WorkOptionMenu::icon { padding-left: 8px; }" % MENU_ICON)
    prefix = {"plane": "wp_", "axis": "wa_", "point": "wpt_"}[kind]
    first = menu.addAction(icons.icon(kind, MENU_ICON),
                           i18n.tr(TITLES[kind]))
    first.setToolTip(i18n.tr("Pick, and what is picked says which"))
    first.triggered.connect(lambda _=False: starter(kind, ""))
    texts = {o[0]: o for o in workgeom.OPTIONS[kind]}
    for group in GROUPS[kind]:
        menu.addSeparator()
        for key in group:
            _key, text, _needs, hint = texts[key]
            # a picture of each, rendered (tools/icons/models_work.py)
            action = menu.addAction(icons.icon(prefix + key, MENU_ICON),
                                    i18n.tr(text))
            action.setToolTip(i18n.tr(hint))
            action.triggered.connect(
                lambda _=False, k=key: starter(kind, k))
    menu.setToolTipsVisible(True)
    return menu
