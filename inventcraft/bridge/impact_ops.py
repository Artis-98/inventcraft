"""``impact``: what would this change do, asked before it is made (idea
259). The work is core/impact.py's; an assembly's component is told by the
constraints that hold it."""
from __future__ import annotations

from typing import Any, Dict

from ..core import impact as core
from . import ops
from .errors import BridgeError
from .workspace import Entry, Workspace


def _component(entry: Entry, of: Any, remove: bool, suppress: bool
               ) -> Dict[str, Any]:
    from .assembly_ops import find_occurrence
    d = entry.document
    occ = find_occurrence(d, str(of))
    held = []
    for c in d.constraints_on(occ.id):
        others = [d.occurrence(a.occurrence) for a in (c.a, c.b)
                  if a.occurrence != occ.id]
        held.append({"constraint": c.name, "kind": c.kind,
                     "to": [o.name for o in others if o is not None]})
    near = sorted({n for h in held for n in h["to"]})
    out: Dict[str, Any] = {"component": occ.name, "constraints": held,
                           "children": [{"name": n, "how": "constrained"}
                                        for n in near]}
    if remove or suppress:
        only = [n for n in near if all(
            occ.id in (c.a.occurrence, c.b.occurrence)
            for c in d.constraints_on(find_occurrence(d, n).id))]
        out["if_done"] = {
            "constraints_gone" if remove else "constraints_waiting":
                [h["constraint"] for h in held],
            "left_loose": [n for n in only
                           if not find_occurrence(d, n).grounded],
            "summary": "%d constraint(s) go with it" % len(held)}
    return out


@ops.op
def impact(ws: Workspace, of: Any, doc: str = "", to: Any = None,
           remove: bool = False, suppress: bool = False,
           files: bool = False) -> Dict[str, Any]:
    """What hangs on a feature, parameter or component, and what a change
    to it would do. Reads only."""
    entry = ws.get(doc)
    if sum((bool(remove), bool(suppress), to is not None)) > 1:
        raise BridgeError("BAD_VALUE", "one change at a time: to, remove or "
                          "suppress")
    if entry.doc_type == "assembly":
        if to is not None:
            raise BridgeError("BAD_VALUE", "a component can be removed or "
                              "suppressed; ask about to in its part")
        out = _component(entry, of, remove, suppress)
    else:
        d = ops._need_part(entry)
        feature = next((f for f in d.features
                        if f.id == of or f.name == of), None)
        try:
            out = core.relations(d, feature.id if feature else str(of))
        except KeyError:
            raise BridgeError(
                "BAD_REF", "no feature or parameter %r" % of,
                ["Features: %s" % ", ".join(f.name for f in d.features),
                 "Parameters: %s" % (", ".join(d.params.names())
                                     or "none")]) from None
        if to is not None or remove or suppress:
            out["if_done"] = _tried(d, feature, str(of), to, remove)
    if files:
        if not entry.path:
            out["used_in"] = "never saved, so no file uses it"
        else:
            out["used_in"] = core.used_in(entry.path)
    return dict(out, doc=entry.handle, revision=entry.revision)


def _tried(d, feature, name: str, to: Any, remove: bool) -> Dict[str, Any]:
    if feature is None:
        if to is None:
            if name not in d.params:
                raise BridgeError("BAD_VALUE", "%s is a model parameter: it "
                                  "goes with its feature" % name)
            return core.effect(d, lambda copy: copy.params.remove(name))
        from ..core import modelparams

        def change(copy):
            modelparams.set_expression(copy, name, str(to))
        return core.effect(d, change)
    if remove:
        return core.effect(d, lambda copy: copy.remove_feature(feature.id),
                           removed=feature.id)
    if to is None:
        def leave_out(copy):
            copy.feature(feature.id).suppressed = True
        return core.effect(d, leave_out)
    if not isinstance(to, dict):
        raise BridgeError("BAD_VALUE", "to for a feature is its fields: "
                          "{\"distance\": 12}")

    def edit(copy):
        # the same edit build would make, on the copy
        side = Workspace()
        mine = side.add(copy)
        from .build import Build
        job = Build(mine)
        job.run({"op": "edit", "feature": feature.id, "set": dict(to)}, 0)
    return core.effect(d, edit)
