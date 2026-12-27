"""Combine straight in the assembly: one component takes the shape of
others, cut out of it, joined to it or kept only where they meet.

The short way to what Derive does with the part edited in place.  What it
makes is that same Derive, in the part's own tree: edited, suppressed or
deleted there, and following the other component through the assembly.
"""
from __future__ import annotations

from typing import Any, List, Sequence, Tuple

from PySide6 import QtWidgets

from ..core import derive
from ..core.features import (
    CUT, INTERSECT, JOIN, OPERATION_HINTS, OPERATION_LABELS,
)
from .asm_forms import PickForm
from .cadform import row
from .widgets import SegmentedControl


class AssemblyCombineDialog(PickForm):
    HINTS = {
        "base": "Click the component to change.",
        "tools": "Click the components to combine with it; click one again "
                 "to leave it out."}

    def __init__(self, tools, ids: Sequence[int] = ()):
        super().__init__(tools, "Combine", "combine")
        self.base = 0
        self.ids: List[int] = []
        self.base_name, self.names = QtWidgets.QLabel(), QtWidgets.QLabel()
        self.names.setWordWrap(True)
        self.names.setMinimumWidth(230)
        self.form.addRow("Base", row(self.arrow(
            "base", "The component that takes the result"), self.base_name))
        self.form.addRow("Toolbodies", row(self.arrow(
            "tools", "The components combined with the base"), self.names))
        from .dialogs import OP_ICONS
        self.operation = SegmentedControl(
            [(op, OP_ICONS[op], "%s - %s" % (OPERATION_LABELS[op],
                                             OPERATION_HINTS[op]))
             for op in (JOIN, CUT, INTERSECT)])
        self.operation.set_value(CUT)
        self.operation.changed.connect(lambda _k: self.changed())
        self.form.addRow("Operation", self.operation)
        self.scale = self.value("1", "", "1.02 for a part that shrinks 2 "
                                "percent as it cools. A parameter will do")
        self.scale.changed.connect(self.changed)
        self.form.addRow("Scale factor", self.scale)
        self.about = QtWidgets.QComboBox()
        for key, label in derive.ABOUT:
            self.about.addItem(label, key)
        self.about.setToolTip("The point the scale leaves where it is")
        self.about.currentIndexChanged.connect(lambda _i: self.changed())
        self.form.addRow("Scale about", self.about)
        self.note.setText(
            "The base's own file is changed, everywhere it is used: a "
            "Derive in its tree, which follows the other component. Cutout "
            "For cuts in this assembly alone.")
        good = [i for i in ids if self._usable(i)]
        if good:
            self.base = good[0]
            self.ids = good[1:]
        self.take("tools" if self.base else "base")
        self.changed()

    def _usable(self, oid: int) -> bool:
        occ = self.doc.occurrence(oid)
        path = self.doc.component_path(occ) if occ is not None else None
        return bool(path) and path.lower().endswith(".icpart")

    def picked(self, role: str, oid: int, _frame) -> None:
        if not oid:
            return
        if not self._usable(oid):
            self.tools.say("Only parts can be combined, not an assembly.")
            return
        if role == "base":
            self.base = oid
            if oid in self.ids:
                self.ids.remove(oid)
            self.take("tools")
        elif oid in self.ids:
            self.ids.remove(oid)
        elif oid != self.base:
            self.ids.append(oid)

    def take_component(self, oid: int) -> bool:
        if not self.role:
            return False
        self.picked(self.role, oid, None)
        self.changed()
        return True

    def ready(self) -> bool:
        base = self.doc.occurrence(self.base)
        self.base_name.setText(base.label if base else "Click a component")
        names = [self.doc.occurrence(i).label for i in self.ids]
        self.names.setText(", ".join(names) or "Click the components")
        self.arrows["base"].set_filled(base is not None)
        self.arrows["tools"].set_filled(bool(names))
        return bool(base and names and self._factor() > 0)

    def _factor(self) -> float:
        try:
            return float(self.scale.value())
        except (TypeError, ValueError):
            return 0.0

    def ghosts(self) -> List[Any]:
        """What will be used, as big as it will be."""
        out = []
        for oid in self.ids:
            occ = self.doc.occurrence(oid)
            if occ.shape is not None:
                out.append(derive.scaled(
                    occ.shape, self._factor(), self.about.currentData()
                ).Moved(occ.placement.location()))
        return out

    def apply(self) -> List[Any]:
        return self.tools.combine_parts(
            self.base, self.ids, self.operation.value(),
            "%.10g" % self._factor(), self.about.currentData())


class Combined:
    """What Combine made in the parts, so the assembly's Undo and Redo take
    it out of them and put it back."""

    def __init__(self) -> None:
        self.made: List[Tuple[Any, int, Any, Any]] = []

    def add(self, assembly, link, document, feature) -> None:
        self.made.append((assembly, link.id, document, feature))

    def follow(self, assembly) -> bool:
        """After the assembly's Undo or Redo.  Says whether a part changed."""
        # a link's number is given again once it is undone, so the feature
        # it ties says which one it is
        links = {(k.id, k.feature) for k in assembly.adaptive}
        changed = []
        for doc, link, part, feature in self.made:
            if doc is not assembly:
                continue
            held = part.feature(feature.id)
            tied = (link, feature.id) in links
            if not tied and held is not None and held.source:
                part.remove_feature(feature.id)
            elif tied and held is None:
                part.add_feature(feature)
            else:
                continue
            part.modified = True
            if part not in changed:
                changed.append(part)
        for part in changed:
            part.rebuild()
        return bool(changed)
