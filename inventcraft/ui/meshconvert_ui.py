"""The Convert Mesh window."""
from __future__ import annotations

from .dialogs import FeatureDialog


class ConvertMeshDialog(FeatureDialog):
    def __init__(self, host, feature, is_new, snapshot=None):
        super().__init__(host, feature, "Convert Mesh", "convert_mesh",
                         is_new, snapshot)

    def build(self):
        self.tolerance = self.expression(self.feature.tolerance)
        self.tolerance.setToolTip(
            "How far the corners of a hole or post may lie off their circle. "
            "What is not sure keeps its facets")
        self.form.add("Tolerance", self.tolerance)
        self.solids_row()

    def load(self):
        self.tolerance.set_text(self.feature.tolerance)

    def store(self):
        self.feature.tolerance = self.tolerance.text()
        self.feature.solids = self.picked_solids()
