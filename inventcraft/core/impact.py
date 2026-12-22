"""What hangs on what in a part, and what a change would do, worked out
before it is made (idea 259).

Inventor shows a feature's parents and children in its Relationships
window; ``relations`` is that, with why each is one. ``effect`` goes
further: the change is made on a copy, the copy is rebuilt, and what broke,
moved or stayed is told. The part itself is never touched.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import kernel, modelparams
from .params import referenced_names

_ROLE = re.compile(r"^(\d+):")
# fields that name a work feature rather than hold an id
_NAMED = {"plane", "base", "plane_a", "plane_b", "axis", "origin_axis",
          "dir1", "dir2", "axis_name", "plane_name"}


def _strings(value: Any, key: str = "") -> Iterable[Tuple[str, str]]:
    if isinstance(value, str):
        yield key, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(v, str(k))
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v, key)


def parents(doc, feature) -> Dict[int, str]:
    """The features one is built on, by id, and how: "sketch" or "uses"
    (it consumes it), "picks" (a face or edge that one made), "placed on"
    (a work plane or axis by its name)."""
    out: Dict[int, str] = {}
    known = {f.id: f for f in doc.features}
    order = {f.id: n for n, f in enumerate(doc.features)}
    here = order.get(feature.id, len(order))
    try:
        for fid in feature.depends_on():
            if fid in known:
                out[fid] = ("sketch" if known[fid].type_name in
                            ("sketch", "sketch3d") else "uses")
    except Exception:                                   # noqa: BLE001
        pass
    names = {f.name: f.id for f in doc.features}
    for key, text in _strings(feature.to_dict()):
        found = _ROLE.match(text)
        if found:
            fid, how = int(found.group(1)), "picks"
        elif key in _NAMED:
            fid, how = names.get(text.split(":", 1)[-1]), "placed on"
        elif key == "name" and feature.type_name == "sketch" \
                and text != feature.name:
            # the plane a sketch lies on goes by its name
            fid, how = names.get(text), "placed on"
        else:
            continue
        # only what comes before it: an id in a feature's own roles, or of
        # one deleted long ago, is not a parent
        if fid in known and fid != feature.id and order[fid] < here:
            out.setdefault(fid, how)
    return out


def _tree(start: int, edges: Dict[int, Dict[int, str]]
          ) -> List[Tuple[int, str, int]]:
    """Everything reached from start: (id, how, steps away), near first."""
    seen: Dict[int, Tuple[str, int]] = {}
    layer = [start]
    depth = 0
    while layer:
        depth += 1
        nxt = []
        for fid in layer:
            for other, how in edges.get(fid, {}).items():
                if other != start and other not in seen:
                    seen[other] = (how, depth)
                    nxt.append(other)
        layer = nxt
    return [(fid, how, steps) for fid, (how, steps) in seen.items()]


def _parameters_in(feature) -> Set[str]:
    out: Set[str] = set()
    for key, text in _strings(feature.to_dict()):
        if key in ("name", "type", "source", "intent"):
            continue
        try:
            out |= set(referenced_names(text))
        except Exception:                               # noqa: BLE001
            pass
    return out


def relations(doc, name: Any) -> Dict[str, Any]:
    """Parents and children of a feature (by name or id), or what a
    parameter drives and what it is worked out from."""
    feature = doc.feature(name) if isinstance(name, int) else next(
        (f for f in doc.features if f.name == name), None)
    up = {f.id: parents(doc, f) for f in doc.features}
    by_id = {f.id: f for f in doc.features}
    reads = {f.id: _parameters_in(f) for f in doc.features}

    def row(fid, how, steps) -> Dict[str, Any]:
        f = by_id[fid]
        out = {"name": f.name, "type": f.type_name, "how": how}
        if steps > 1:
            out["through"] = steps
        return out
    if feature is not None:
        down: Dict[int, Dict[int, str]] = {}
        for child, held in up.items():
            for parent, how in held.items():
                down.setdefault(parent, {})[child] = how
        table = set(doc.params.names())
        try:
            table |= {m.name for m in modelparams.collect(doc) if m.name}
        except Exception:                               # noqa: BLE001
            pass
        return {"feature": feature.name, "type": feature.type_name,
                "parents": [row(*r) for r in _tree(feature.id, up)],
                "children": [row(*r) for r in _tree(feature.id, down)],
                "parameters": sorted(reads[feature.id] & table)}
    if name not in modelparams.taken_names(doc) and name not in doc.params:
        raise KeyError(name)
    moved = modelparams.dependents(doc, [name])
    mine = {m.feature.id for m in modelparams.collect(doc)
            if m.name in moved}
    drives = [f for f in doc.features
              if f.id in mine or reads[f.id] & moved]
    held = doc.params[name].expression if name in doc.params else getattr(
        modelparams.find(doc, name), "expression", "")
    return {"parameter": name, "expression": str(held),
            "from": sorted(set(referenced_names(str(held)))),
            "parameters": sorted(moved - {name}),
            "children": [{"name": f.name, "type": f.type_name,
                          "how": "reads it"} for f in drives]}


def _copy(doc):
    from .document import Document
    out = Document()
    out.path = getattr(doc, "path", "")
    out.load_dict(json.loads(doc.snapshot()))
    return out


def _state(doc) -> Dict[str, Any]:
    shape = doc.shape
    props = kernel.geometry_properties(shape) if shape is not None \
        and not shape.IsNull() else None
    return {"errors": {fid: msg for fid, msg in doc.last_report.errors},
            "volume": props["volume_mm3"] if props else 0.0,
            "bbox": list(props["bbox"]) if props else None,
            "solids": len(kernel.solids(shape)) if props else 0,
            "warnings": set(doc.last_report.warnings),
            "requirements": {r.get("name"): r.get("text") for r in
                             getattr(doc.last_report, "requirements", None)
                             or [] if not r.get("pass")}}


def effect(doc, change, removed: Optional[int] = None) -> Dict[str, Any]:
    """What ``change(copy)`` would do to the part: which features fail and
    why, which picks are found again by place only, what happens to the
    size, and which requirements stop being met."""
    copy = _copy(doc)
    copy.rebuild()
    before = _state(copy)
    names = {f.id: f.name for f in copy.features}
    change(copy)
    copy.rebuild()
    after = _state(copy)
    breaks = [{"name": names.get(fid, "") or next(
        (f.name for f in copy.features if f.id == fid), str(fid)),
        "error": msg} for fid, msg in after["errors"].items()
        if fid not in before["errors"] and fid != removed]
    out: Dict[str, Any] = {
        "breaks": breaks,
        "volume_mm3": [round(before["volume"], 3), round(after["volume"], 3)],
        "size_mm": [[round(v, 4) for v in s["bbox"]] if s["bbox"] else None
                    for s in (before, after)],
        "solids": [before["solids"], after["solids"]]}
    fixed = [names.get(fid, "") for fid in before["errors"]
             if fid not in after["errors"] and fid != removed]
    if fixed:
        out["mends"] = fixed
    fresh = sorted(after["warnings"] - before["warnings"])
    if fresh:
        out["watch"] = fresh
    failing = [text for name, text in after["requirements"].items()
               if name not in before["requirements"]]
    if failing:
        out["requirements_failing"] = failing
    same = (abs(before["volume"] - after["volume"])
            <= 1e-6 * max(1.0, before["volume"])
            and before["bbox"] == after["bbox"])
    out["summary"] = "%s; %s" % (
        "breaks " + ", ".join(b["name"] for b in breaks) if breaks
        else "nothing breaks",
        "the shape stays as it is" if same else
        "volume %.6g to %.6g mm3" % (before["volume"], after["volume"]))
    return out


def used_in(path: str, folders=None) -> Dict[str, List[str]]:
    """The assemblies, drawings and derived parts that point at a file."""
    from . import designassist
    if not path:
        return {}
    return {k: v for k, v in designassist.used_by(path, folders,
                                                  limit=1500).items() if v}
