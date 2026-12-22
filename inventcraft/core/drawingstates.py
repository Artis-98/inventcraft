"""Drawing states: one drawing, several sets of its sheets.

What model states are to a part, these are to a drawing.  The Primary
state is the drawing as it is, and any number of others each remember
which sheets are suppressed: the parts only for the workshop, the
assemblies only for whoever puts it together, everything for the archive.

A suppressed sheet is still in the drawing, greyed in the tree.  It is not
drawn, exported or printed, and it is not counted: with half of fifty
sheets suppressed, the first one left is sheet 1 of 25.

The sheets themselves say what the active state suppresses; a state that
is not active is a list of sheet ids.  A sheet added while one state is
active is there in all of them.
"""

from __future__ import annotations

from typing import Any, Dict, List, Set

PRIMARY = "Primary"

# what a sheet can be told by, for suppressing many at once
ASSEMBLIES = "assemblies"
PARTS = "parts"
OTHERS = "others"


def sheet_kind(sheet: Any) -> str:
    """What a sheet is a drawing of, by the models its views show: an
    assembly's if any is one, a part's, or neither with no views on it."""
    from . import fileformat

    paths = [v.ref.path for v in sheet.views
             if getattr(v, "ref", None) is not None and v.ref.path]
    if any(fileformat.is_assembly(p) for p in paths):
        return ASSEMBLIES
    return PARTS if paths else OTHERS


class DrawingStates:
    """The states a drawing has, and which one it is in."""

    def __init__(self) -> None:
        self.active = PRIMARY
        # every state in order, with the ids of the sheets it suppresses.
        # The active one's are out of date: its sheets have them
        self.states: Dict[str, Set[int]] = {PRIMARY: set()}

    def names(self) -> List[str]:
        return list(self.states)

    def __contains__(self, name: object) -> bool:
        return name in self.states

    def __len__(self) -> int:
        return len(self.states)

    def sync(self, doc: Any) -> None:
        """Note what the active state suppresses, and forget sheets that
        are gone."""
        held = {s.id for s in doc.sheets}
        for name in self.states:
            self.states[name] &= held
        self.states[self.active] = {s.id for s in doc.sheets if s.suppressed}

    def suppressed_in(self, doc: Any, name: str) -> Set[int]:
        self.sync(doc)
        return set(self.states.get(name, ()))

    def unique(self, base: str) -> str:
        if base not in self.states:
            return base
        n = 2
        while "%s %d" % (base, n) in self.states:
            n += 1
        return "%s %d" % (base, n)

    # -- what the user does -------------------------------------------------

    def activate(self, doc: Any, name: str) -> bool:
        """The drawing in this state.  False when it was already, or there
        is no such state."""
        if name not in self.states or name == self.active:
            return False
        self.sync(doc)
        self.active = name
        self._put(doc)
        return True

    def add(self, doc: Any, name: str = "", copy_of: str = "") -> str:
        """A new state, active, suppressing what the active one does, or
        what ``copy_of`` does."""
        self.sync(doc)
        source = copy_of if copy_of in self.states else self.active
        name = (name or "").strip()
        if name and name in self.states:
            raise ValueError("there is already a state called %s" % name)
        if not name:
            n = 1
            while "State%d" % n in self.states:
                n += 1
            name = "State%d" % n
        self.states[name] = set(self.states[source])
        self.active = name
        self._put(doc)
        return name

    def rename(self, old: str, new: str) -> None:
        new = (new or "").strip()
        if old == PRIMARY or old not in self.states:
            raise ValueError("%s cannot be renamed" % old)
        if not new or new == old:
            return
        if new in self.states:
            raise ValueError("there is already a state called %s" % new)
        self.states = {(new if k == old else k): v
                       for k, v in self.states.items()}
        if self.active == old:
            self.active = new

    def remove(self, doc: Any, name: str) -> None:
        if name == PRIMARY or name not in self.states:
            raise ValueError("%s cannot be deleted" % name)
        if self.active == name:
            self.activate(doc, PRIMARY)
        del self.states[name]

    def _put(self, doc: Any) -> None:
        """The active state's list onto the sheets.  Sheets deleted since
        can leave a state with nothing: its first sheet then stays."""
        out = self.states[self.active]
        for sheet in doc.sheets:
            sheet.suppressed = sheet.id in out
        if doc.sheets and all(s.suppressed for s in doc.sheets):
            doc.sheets[0].suppressed = False
        doc.settle_active_sheet()
        doc.modified = True

    # -- file ---------------------------------------------------------------

    def to_dict(self, doc: Any) -> Dict[str, Any]:
        """Nothing for a drawing that has only ever had the one state: its
        sheets say it all."""
        self.sync(doc)
        if len(self.states) == 1:
            return {}
        return {"active": self.active,
                "states": [{"name": k, "suppressed": sorted(v)}
                           for k, v in self.states.items()]}

    def load_dict(self, data: Any) -> None:
        self.__init__()
        data = data if isinstance(data, dict) else {}
        for raw in data.get("states") or []:
            if isinstance(raw, dict) and raw.get("name"):
                self.states[str(raw["name"])] = {
                    int(i) for i in raw.get("suppressed") or []}
        active = str(data.get("active") or PRIMARY)
        self.active = active if active in self.states else PRIMARY
