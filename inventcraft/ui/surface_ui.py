"""The windows of the surface tools.

One window class: each tool says which rows it has, in the order it needs
them answered, what to pick first, then how, then what comes out.
"""
from __future__ import annotations

from typing import Any, List

from PySide6 import QtWidgets

from ..core import kernel
from ..core import surfacefeatures as sf
from ..core.features import CUT, JOIN, NEW_BODY
from ..core.naming import RefSet
from .dialogs import FeatureDialog

# tool -> (title, icon, its rows).  A row is (field, label, what it is):
# "edge" and "face" are picks on the model, "surfaces" and "surface" whole
# surfaces, "tool" a surface or a plane, "size" and "angle" expressions.
ROWS = {
    sf.PatchFeature: ("Patch", "surface_patch", (
        ("edges", "Edges", "edge"), ("condition", "Continuity", "choice"))),
    sf.StitchFeature: ("Stitch", "surface_stitch", (
        ("surfaces", "Surfaces", "surfaces"),
        ("tolerance", "Largest Gap", "size"),
        ("keep_surface", "Keep it a surface", "flag"))),
    sf.RuledFeature: ("Ruled Surface", "surface_ruled", (
        ("edges", "Edges", "edge"), ("kind", "Direction", "choice"),
        ("axis", "Along", "axis"), ("distance", "Distance", "size"),
        ("angle", "Lean", "angle"), ("flip", "Other side", "flag"))),
    sf.TrimFeature: ("Trim Surface", "surface_trim", (
        ("surface", "Surface", "surface"), ("tool_name", "Cut By", "tool"),
        ("flip", "Keep the other side", "flag"))),
    sf.ExtendFeature: ("Extend Surface", "surface_extend", (
        ("edges", "Edges", "edge"), ("extent", "How Far", "choice"),
        ("distance", "Distance", "size"), ("tool_name", "Up To", "tool"))),
    sf.ThickenFeature: ("Thicken", "surface_thicken", (
        ("surfaces", "Surfaces", "surfaces"), ("faces", "Faces", "face"),
        ("distance", "Thickness", "size"), ("side", "Side", "choice"),
        ("output", "Makes", "choice"), ("operation", "Solid", "joins"))),
    sf.SculptFeature: ("Sculpt", "surface_sculpt", (
        ("surfaces", "Surfaces", "surfaces"),
        ("operation", "Solid", "choice"),
        ("flip", "Cut the other side", "flag"))),
    sf.ReplaceFaceFeature: ("Replace Face", "replace_face", (
        ("faces", "Faces", "face"), ("tool_name", "New Face", "tool"))),
    sf.OpenFaceFeature: ("Remove Face", "surface_open", (
        ("faces", "Faces", "face"),)),
    sf.RepairFeature: ("Repair", "repair_body", (
        ("tolerance", "Largest Gap", "size"),)),
}

HINTS = {
    "edges": "Click an edge to take it, again to leave it out",
    "faces": "Click a face to take it, again to leave it out",
    "surfaces": "Click a surface in the view, or its row in the tree",
    "surface": "Click the surface, or its row in the tree",
    "tool_name": "A plane or another surface",
    "tolerance": "Gaps wider than this are left open",
}


class SurfaceDialog(FeatureDialog):
    def __init__(self, host, feature, is_new, snapshot=None):
        self.title, icon, self.rows = ROWS[type(feature)]
        super().__init__(host, feature, self.title, icon, is_new, snapshot)

    # -- the rows ------------------------------------------------------------

    def build(self):
        self.fields = {}
        choices = dict(self.feature.CHOICES)
        for key, label, what in self.rows:
            if what in ("edge", "face"):
                field = self._refs_row(key, what)
            elif what in ("surfaces", "surface"):
                field = self._surfaces_row(key, what == "surface")
            elif what in ("size", "angle"):
                field = self.expression(getattr(self.feature, key),
                                        *(["deg"] if what == "angle" else []))
            elif what == "flag":
                field = QtWidgets.QCheckBox(label)
                self.bind(field)
                label = ""
            else:
                field = QtWidgets.QComboBox()
                for value, text in self._options(what, choices.get(key, ())):
                    field.addItem(text, value)
                self.bind(field)
                field.currentIndexChanged.connect(lambda _i: self._shown())
            if key in HINTS:
                field.setToolTip(HINTS[key])
            self.fields[key] = field
            self.form.add(label, field)
        if isinstance(self.feature, (sf.SculptFeature, sf.RepairFeature,
                                     sf.ThickenFeature)):
            self.solids_row()

    def _options(self, what: str, choices) -> List[Any]:
        if what == "axis":
            return [(name, name) for name in self.doc.axes]
        if what == "joins":
            return [(JOIN, "Join"), (NEW_BODY, "New Solid"), (CUT, "Cut")]
        if what == "tool":
            return ([("", "Pick one")]
                    + [(n, n) for n in self.doc.quilts_before(
                        self.feature.id)]
                    + [(n, n) for n in self.doc.planes])
        return list(choices)

    def _refs_row(self, key: str, noun: str):
        def refs():
            return getattr(self.feature, key)

        def from_view(shapes):
            base = self.host.pick_shape()
            if base is None:
                return
            pool = kernel.edges if noun == "edge" else kernel.faces
            kind = (kernel.TopAbs_EDGE if noun == "edge"
                    else kernel.TopAbs_FACE)
            picked = [s for s in shapes if s.ShapeType() == kind
                      and any(c.IsSame(s) for c in pool(base))]
            fresh = RefSet()
            fresh.capture_from(base, noun, picked)
            for ref in fresh:
                old = next((r for r in refs() if r.same_as(ref)), None)
                if old is not None:
                    refs().refs.remove(old)
                else:
                    refs().add(ref)
            field.set_count(len(refs()), noun)

        def clear():
            setattr(self.feature, key, RefSet())
            field.set_count(0, noun)
            self.preview()

        field = self.pick_field("Select %ss" % noun, noun, noun, from_view)
        field.cleared.connect(clear)
        return field

    def _surfaces_row(self, key: str, single: bool):
        names = self.doc.quilts_before(self.feature.id)
        held = getattr(self.feature, key)
        chosen = [n for n in ([held] if single else held) if n]

        def toggle(name) -> bool:
            if name not in names:
                return False
            if name in chosen:
                chosen.remove(name)
            else:
                if single:
                    chosen.clear()
                chosen.append(name)
            field.set_count(len(chosen), "surface")
            return True

        def from_view(shapes):
            for shape in shapes:
                name = self.doc.quilt_of(shape, self.feature.id)
                if name:
                    toggle(name)

        field = self.pick_field("Select surface" + ("" if single else "s"),
                                "surface", "face", from_view,
                                lambda kind, name: kind == "body"
                                and toggle(str(name)))
        field.cleared.connect(lambda: (chosen.clear(), field.set_count(
            0, "surface"), self.preview()))
        field.chosen, field.toggle = chosen, toggle
        return field

    def _shown(self) -> None:
        """Only the rows that count for what is chosen."""
        def says(key):
            return self.fields[key].currentData()

        show = self.form.set_visible
        if isinstance(self.feature, sf.RuledFeature):
            show(self.fields["axis"], says("kind") == "vector")
        elif isinstance(self.feature, sf.ExtendFeature):
            show(self.fields["distance"], says("extent") == "distance")
            show(self.fields["tool_name"], says("extent") == "to")
        elif isinstance(self.feature, sf.ThickenFeature):
            show(self.fields["operation"], says("output") == "solid")
        elif isinstance(self.feature, sf.SculptFeature):
            show(self.fields["flip"], says("operation") == CUT)

    # -- in and out ----------------------------------------------------------

    def load(self):
        f = self.feature
        first = None
        for key, _label, what in self.rows:
            field, value = self.fields[key], getattr(f, key)
            if what in ("edge", "face"):
                field.set_count(len(value), what)
                first = first or field
            elif what in ("surfaces", "surface"):
                field.set_count(len(field.chosen), "surface")
                first = first or field
            elif what in ("size", "angle"):
                field.set_text(value)
            elif what == "flag":
                field.setChecked(value)
            else:
                at = field.findData(value)
                if at < 0 and value:            # made since, or gone
                    field.addItem(value, value)
                    at = field.count() - 1
                field.setCurrentIndex(max(0, at))
        self._shown()
        if self.is_new and first is not None:
            first.set_picking(True)

    def store(self):
        f = self.feature
        for key, _label, what in self.rows:
            field = self.fields[key]
            if what == "surfaces":
                setattr(f, key, list(field.chosen))
            elif what == "surface":
                setattr(f, key, field.chosen[0] if field.chosen else "")
            elif what in ("size", "angle"):
                setattr(f, key, field.text())
            elif what == "flag":
                setattr(f, key, field.isChecked())
            elif what not in ("edge", "face"):
                setattr(f, key, field.currentData() or "")
        if getattr(self, "solids", None) is not None:
            f.solids = self.picked_solids()


def dialogs():
    return {cls: SurfaceDialog for cls in ROWS}


def add_panel(window, tab) -> None:
    """The Surface panel: what makes one, what changes one, what makes a
    solid of them."""
    panel = tab.add_panel("Surface")
    tips = {
        sf.PatchFeature: "Close an opening with a surface, flat or "
                         "following what is round it",
        sf.StitchFeature: "Join surfaces into one, a solid once nothing is "
                          "open",
        sf.ThickenFeature: "Give surfaces or faces a thickness, or copy "
                           "them at a distance",
        sf.SculptFeature: "Fill the space surfaces shut in, or cut a solid "
                          "with them",
        sf.RuledFeature: "A strip straight out from edges",
        sf.TrimFeature: "Cut a surface off at a plane or another surface",
        sf.ExtendFeature: "Run a surface on past its open edges",
        sf.ReplaceFaceFeature: "Give up faces of a solid for a surface or "
                               "a plane",
        sf.OpenFaceFeature: "Take faces off and leave the gap: a solid "
                            "becomes a surface",
        sf.RepairFeature: "Look the part over and mend broken faces and "
                          "small gaps"}
    for i, (cls, tip) in enumerate(tips.items()):
        title, icon, _rows = ROWS[cls]
        add = panel.add_big if i == 0 else panel.add_small
        add(icon, title, tip).clicked.connect(
            lambda _on=False, c=cls: window.new_feature(c))
