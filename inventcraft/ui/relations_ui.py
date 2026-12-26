"""The signs of an assembly's constraints and joints, in the view: Show,
Show Sick and Hide All, beside Joint and Constrain on the ribbon."""
from __future__ import annotations

import math
from typing import Any, List, Optional, Sequence, Set, Tuple

from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.gp import gp_Pnt

from ..core import kernel
from .theme import C


class RelationSigns:
    """Which are shown, and their pictures: a sign on each of the two
    picks, and a line from one to the other when they are apart."""

    def __init__(self, ui) -> None:
        self.ui = ui
        self.asking = False             # each component clicked shows its own
        self._shown: Set[int] = set()
        self._doc: Any = None           # whose ids those are
        self._drawn: List[Any] = []

    def shown(self) -> Set[int]:
        if self._doc is not self.ui.document:
            self._doc = self.ui.document
            self._shown = set()
        return self._shown

    # ---------------------------------------------------------- commands

    def ask(self) -> None:
        """Show: those of what is picked, or of what is clicked next."""
        if self.asking:
            self.stop_asking()
            return
        picked = self.ui.selected_occurrences()
        if picked:
            self.of(picked)
        else:
            self.ui.close_dialogs()
            if self.ui.tool is not None:
                self.ui.begin_tool(None)
            self.asking = True
            self._say("Click the components whose constraints to show. "
                      "Esc to stop.")
        self.sync()

    def stop_asking(self) -> None:
        self.asking = False
        self._say("")
        self.sync()

    def picked(self, occurrences: Sequence[int]) -> None:
        """Components clicked in the view, while they are asked for."""
        if self.asking:
            self.of(occurrences)

    def of(self, occurrences: Sequence[int]) -> None:
        doc = self.ui.document
        if doc is None:
            return
        found = {c.id for c in doc.constraints if not c.suppressed
                 and any(c.uses(i) for i in occurrences)}
        if not found and not self.asking:
            self._say("Nothing holds that component yet.")
        self.shown().update(found)
        self.draw()

    def show_sick(self) -> None:
        self.shown().update(self.sick())
        self.draw()

    def hide(self) -> None:
        self.shown().clear()
        self.asking = False
        self._say("")
        self.draw()
        self.sync()

    def sick(self) -> Set[int]:
        doc = self.ui.document
        return {c.id for c in doc.constraints
                if c.error and not c.suppressed} if doc else set()

    def sync(self) -> None:
        """The ribbon's buttons, as things are now."""
        host = self.ui.host
        if hasattr(host, "show_sick_button"):
            host.show_sick_button.setEnabled(bool(self.sick()))
            host.show_relations_button.setChecked(self.asking)

    def _say(self, text: str) -> None:
        self.ui.host.status_message.setStyleSheet("")
        self.ui.host.status_message.setText(text)

    # ---------------------------------------------------------- pictures

    def take_down(self) -> None:
        if not self._drawn:
            return
        vp = self.ui.viewport
        vp.remove_drawn(self._drawn)
        self._drawn = []
        vp.redraw()

    def draw(self) -> None:
        self.take_down()
        from .assembly_ui import KIND_ICONS
        doc = self.ui.document
        # pulled apart, the pictures are not where the picks are
        if doc is None or not self.shown() or self.ui.explode.name:
            return
        spots: List[Tuple[Tuple[float, ...], List[Tuple[str, str]]]] = []
        lines = []
        for c in doc.constraints:
            if c.id not in self._shown or c.suppressed:
                continue
            colour = C.error if c.error else ""
            # the window's signs, not the sketch's the tree borrows
            sign = KIND_ICONS.get(c.kind, c.icon)
            ends = [e for e in (self._at(doc, c.a), self._at(doc, c.b)) if e]
            for end in ends:
                row = next((r for at, r in spots
                            if math.dist(at, end) < 1e-3), None)
                if row is None:
                    spots.append((end, [(sign, colour)]))
                elif not (end is ends[-1] and len(ends) == 2
                          and math.dist(*ends) < 1e-3):
                    row.append((sign, colour))
            if len(ends) == 2 and math.dist(*ends) > 1e-3:
                lines.append((ends, colour or C.text_dim))
        vp = self.ui.viewport
        with vp.collecting() as drawn:
            for (a, b), colour in lines:
                vp.draw_shape(BRepBuilderAPI_MakeEdge(
                    gp_Pnt(*a), gp_Pnt(*b)).Edge(), colour, 1.4,
                    dashed=True, on_top=True)
            for at, row in spots:
                vp.draw_signs(row, at)
        self._drawn = [d for d in drawn if d is not None]
        vp.redraw()

    @staticmethod
    def _at(doc, attachment) -> Optional[Tuple[float, ...]]:
        """Where one pick is; a component's middle when what was picked on
        it is gone, which is when its sign is wanted most."""
        if attachment is None:
            return None
        frame = doc.world_frame(attachment)
        if frame is not None:
            return tuple(float(v) for v in frame.origin)
        o = doc.occurrence(attachment.occurrence)
        placed = o.placed() if o is not None else None
        return tuple(kernel.shape_centre(placed)) if placed is not None \
            else None
