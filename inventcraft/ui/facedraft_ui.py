"""Inventor's Draft window: a fixed plane or fixed edges, the faces that
lean, by how much, and whether to both sides of the plane."""
from __future__ import annotations

from PySide6 import QtCore

from ..core.naming import RefSet
from .dialogs import AxisField, FeatureDialog
from .surface_ui import SurfaceDialog
from .widgets import SegmentedControl


class FaceDraftDialog(FeatureDialog):
    METHODS = [
        ("plane", "plane", "Fixed Plane - the faces turn where the plane "
                           "crosses them, which stays as it is"),
        ("edge", "line", "Fixed Edge - the faces turn about the edges "
                         "picked, which stay where they are"),
    ]
    SIDES = [
        ("one", "dir_default", "One way - the faces lean as one, on both "
                               "sides of the plane"),
        ("both", "dir_symmetric", "Both sides - away from the plane each "
                                  "way, as from a mould's parting line"),
    ]
    LAYOUT = (
        ("Input Geometry", (("Method", "method"), ("Plane", "plane"),
                            ("Faces", "faces"), ("Edges", "edges"))),
        ("Behavior", (("Draft Angle", "angle"), ("Sides", "sides"),
                      ("Other side", "angle2"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Draft", "face_draft", is_new,
                         snapshot)

    # a click adds a face or an edge, another takes it out again
    _refs_row = SurfaceDialog._refs_row

    def build(self):
        self.method = SegmentedControl(self.METHODS)
        self.bind(self.method)
        self.form.add("Method", self.method)
        self.plane = AxisField(self, ("XY", "XZ", "YZ"), "plane", "plane")
        self.plane.setToolTip("What stays as it is; the part is pulled out "
                              "square to it, and the flip turns that round")
        self.plane.changed.connect(self.preview)
        self.form.add("Plane", self.plane)
        self.faces = self._refs_row("faces", "face")
        self.form.add("Faces", self.faces)
        self.edges = self._refs_row("edges", "edge")
        self.form.add("Edges", self.edges)

        self.angle = self.expression(self.feature.angle, "deg")
        self.angle.setToolTip("Takes material away the way the part is "
                              "pulled out; below zero adds it")
        self.form.add("Draft Angle", self.angle)
        self.sides = SegmentedControl(self.SIDES)
        self.bind(self.sides)
        self.form.add("Sides", self.sides)
        self.angle2 = self.expression(self.feature.angle2, "deg")
        self.angle2.setToolTip("The angle on the far side of the plane; "
                               "empty for the same")
        self.form.add("Other side", self.angle2)
        self.method.changed.connect(self._method_changed)
        self.sides.changed.connect(lambda _k: self._sync())
        QtCore.QTimer.singleShot(0, self._arm_first)

    def _arm_first(self) -> None:
        if self._closed or not self.is_new:
            return
        by_edge = self.method.value() == "edge"
        (self.edges if by_edge else self.faces).set_picking(True)

    def _method_changed(self, _method) -> None:
        self._sync()
        self._arm_first()

    def _sync(self) -> None:
        by_edge = self.method.value() == "edge"
        both = not by_edge and self.sides.value() == "both"
        show = self.form.set_visible
        show(self.faces, not by_edge)
        show(self.edges, by_edge)
        show(self.sides, not by_edge)
        show(self.angle2, both)

    def waiting(self) -> bool:
        """Nothing picked yet is not a mistake to report."""
        f = self.feature
        return self.is_new and not len(
            f.edges if f.mode == "edge" else f.faces)

    def load(self):
        f = self.feature
        self.method.set_value(f.mode)
        self.plane.set_value(f.plane, f.plane_ref, f.flip)
        self.faces.set_count(len(f.faces), "face")
        self.edges.set_count(len(f.edges), "edge")
        self.angle.set_text(f.angle)
        self.sides.set_value("both" if f.both else "one")
        self.angle2.set_text(f.angle2)
        self._sync()

    def store(self):
        f = self.feature
        f.mode = self.method.value() or "plane"
        f.plane = self.plane.name
        f.plane_ref = self.plane.ref or RefSet()
        f.flip = self.plane.flipped
        f.angle = self.angle.text()
        f.both = self.sides.value() == "both"
        f.angle2 = self.angle2.text()
