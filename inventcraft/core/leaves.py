"""An assembly seen all the way down: every part in it, those inside its
sub-assemblies too, where each one sits.

A placed sub-assembly is one body to the assembly above it. That is right
for solving and drawing it, and wrong for a check that has to know what
each part is: what it is made of, whether it is a screw. ``flat(doc)`` is
the same assembly with its sub-assemblies opened, for a check to read; it
is never solved, changed or saved.
"""
from __future__ import annotations

import os
from typing import Any, List, Optional, Tuple

from .constraints3d import Placement, rotation_vector


def compose(outer: Placement, inner: Placement) -> Placement:
    """Where ``inner`` is once what holds it is put at ``outer``."""
    turn = outer.matrix() @ inner.matrix()
    return Placement([float(c) for c in outer.apply_point(inner.position)],
                     [float(c) for c in rotation_vector(turn)])


def inverse(p: Placement) -> Placement:
    import numpy as np
    turn = p.matrix().T
    return Placement([float(c) for c in -(turn @ np.asarray(
        p.position, float))], [float(c) for c in rotation_vector(turn)])


class Flat:
    """What a check reads of an assembly, sub-assemblies opened."""

    def __init__(self, doc) -> None:
        self.source = doc
        self.library = doc.library
        self.params = doc.params
        self.occurrences: List[Any] = []
        self.paths = {}
        # which component of the assembly itself each part is in
        self.top = {}
        self._next = -1
        for occ in doc.active():
            self._add(occ, doc, occ.id, occ.placement, occ.label, occ.id,
                      occ.visible, 0)

    def _add(self, occ, holder, oid: int, placement: Placement, label: str,
             top: int, visible: bool, depth: int,
             reference: bool = False) -> None:
        import copy
        reference = reference or occ.reference
        path = holder.component_path(occ)
        # holes cut through it from above are in its body and not in its
        # parts: then the body is what there is
        if (path and path.lower().endswith(".icasm") and depth < 8
                and getattr(occ, "_uncut", None) is None):
            try:
                inner = self.library.sub_assembly(path, occ.state_key)
            except Exception:                           # noqa: BLE001
                inner = None
            if inner is not None and inner.occurrences:
                for child in inner.active():
                    if child.shape is None:
                        continue
                    self._next -= 1
                    self._add(child, inner, self._next,
                              compose(placement, child.placement),
                              "%s/%s" % (label, child.label), top,
                              visible and child.visible, depth + 1,
                              reference)
                return
        leaf = copy.copy(occ)
        leaf.id, leaf.placement, leaf.name = oid, placement.copy(), label
        leaf.visible = visible
        leaf.reference = reference
        self.occurrences.append(leaf)
        self.paths[oid] = path
        self.top[oid] = top

    def active(self) -> List[Any]:
        return self.occurrences

    def occurrence(self, oid: int) -> Optional[Any]:
        return next((o for o in self.occurrences if o.id == oid), None)

    def component_path(self, occ, base: Optional[str] = None
                       ) -> Optional[str]:
        return self.paths.get(occ.id)

    def inside(self, top: int) -> List[Any]:
        """The parts of one component of the assembly itself."""
        return [o for o in self.occurrences if self.top[o.id] == top]


def flat(doc) -> Any:
    """``doc`` with its sub-assemblies opened; itself when it has none."""
    if isinstance(doc, Flat):
        return doc
    if not any((doc.component_path(o) or "").lower().endswith(".icasm")
               for o in doc.active()):
        return doc
    return Flat(doc)
