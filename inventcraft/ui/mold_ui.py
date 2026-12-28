"""The Core/Cavity window: the part, the way the mould opens, what it parts
along and the block round it."""
from __future__ import annotations

from PySide6 import QtWidgets

from ..core import kernel
from ..core.naming import RefSet
from . import icons
from .dialogs import AxisField, FeatureDialog
from .theme import C


class CoreCavityDialog(FeatureDialog):
    LAYOUT = (
        ("Input Geometry", (("Solids", "solids"), ("Opens along", "plane"),
                            ("Parting", "parting"))),
        ("Behavior", (("Shrinkage (%)", "shrinkage"), ("Sides", "side"),
                      ("Above", "above"), ("Below", "below"))),
        ("Output", (("Opening", "opening"), (None, "keep"))),
    )

    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Core/Cavity", "core_cavity", is_new,
                         snapshot)

    def build(self):
        self.solids_row()
        if self.solids is not None:
            self.solids.setToolTip("The part to mould, picked by a face or "
                                   "in the tree")
        self.plane = AxisField(self, ("XY", "XZ", "YZ"), "plane", "plane")
        self.plane.setToolTip("The mould opens square to this plane: the "
                              "cavity lifts off the way it faces, and the "
                              "flip turns that round")
        self.plane.changed.connect(self.preview)
        self.form.add("Opens along", self.plane)
        self.parting = self.plane_combo(self.feature.parting)
        self.parting.blockSignals(True)         # the rest is not there yet
        self.parting.insertItem(0, icons.icon("core_cavity", 15),
                                "Automatic - the part's parting line", "")
        for name in self.doc.quilts_before(self.feature.id):
            self.parting.addItem(icons.icon("surface_trim", 15), name, name)
        self.parting.setCurrentIndex(max(0, self.parting.findData(
            self.feature.parting)))
        self.parting.blockSignals(False)
        self.parting.setToolTip("Where the two halves meet round the part. "
                                "One that is not flat needs a surface that "
                                "follows it out past the block")
        self.form.add("Parting", self.parting)

        self.shrinkage = self.expression(self.feature.shrinkage, "")
        self.shrinkage.setToolTip("How much the plastic shrinks as it "
                                  "cools: the mould is made that much "
                                  "bigger, 2 for 2%")
        self.form.add("Shrinkage (%)", self.shrinkage)
        for key, label, tip in (
                ("side", "Sides", "The block, past the part all round"),
                ("above", "Above", "The cavity's block, past the part"),
                ("below", "Below", "The core's block, past the part")):
            edit = self.expression(getattr(self.feature, key))
            edit.setToolTip(tip)
            setattr(self, key, edit)
            self.form.add(label, edit)
        self.opening = self.expression(self.feature.opening)
        self.opening.setToolTip("Draws the halves this far off the part, to "
                                "see inside; 0 for the mould closed")
        self.form.add("Opening", self.opening)
        self.keep = QtWidgets.QCheckBox("Keep the part")
        self.keep.setToolTip("The moulded part stays, as big as the mould "
                             "makes it")
        self.bind(self.keep)
        self.form.add("", self.keep)

    def _preview(self) -> None:
        super()._preview()
        made = self.feature._made
        if self._closed or made is None or self.feature.error \
                or not self.eye.isChecked():
            return
        # the parting line, and round each hole it closed
        for wires, colour in ((made.loops[:1], C.highlight),
                              (made.loops[1:], C.warn)):
            if wires:
                self.host.viewport.draw_tint(kernel.compound(wires), colour,
                                             False)
        self.host.viewport.redraw()

    def load(self):
        f = self.feature
        self.plane.set_value(f.plane, f.plane_ref, f.flip)
        self.parting.setCurrentIndex(max(0, self.parting.findData(
            f.parting)))
        for key in ("shrinkage", "side", "above", "below", "opening"):
            getattr(self, key).set_text(getattr(f, key))
        self.keep.setChecked(f.keep)

    def store(self):
        f = self.feature
        f.solids = self.picked_solids()
        f.plane = self.plane.name
        f.plane_ref = self.plane.ref or RefSet()
        f.flip = self.plane.flipped
        f.parting = self.parting.currentData() or ""
        for key in ("shrinkage", "side", "above", "below", "opening"):
            setattr(f, key, getattr(self, key).text())
        f.keep = self.keep.isChecked()
