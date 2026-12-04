"""What changed between two versions of a document.

A revision is only useful if you can see what it changed. This compares
two files of the same document, typically a checked-in version and the
file as it is now, and says it in the words a drawing's revision table
would use:

* features added, removed, and changed (and in what), by name;
* parameters whose value moved;
* for a part, the solid itself: size, volume, mass, area, face count;
* for an assembly, components added, removed and moved, and constraints
  added or removed.

Both files are opened and, for parts, rebuilt here, so it works for any two
files, checked in or not.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import fileformat


@dataclass
class Comparison:
    kind: str = ""
    added: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)
    changed: List[str] = field(default_factory=list)
    parameters: List[str] = field(default_factory=list)
    solid: Dict[str, Tuple[float, float]] = field(default_factory=dict)

    @property
    def same(self) -> bool:
        return not (self.added or self.removed or self.changed
                    or self.parameters
                    or any(abs(b - a) > 1e-6 * max(1.0, abs(a))
                           for a, b in self.solid.values()))

    def lines(self) -> List[str]:
        """The comparison as a revision table would say it."""
        if self.same:
            return ["No change."]
        out = []
        out += ["Added: %s" % a for a in self.added]
        out += ["Removed: %s" % r for r in self.removed]
        out += ["Changed: %s" % c for c in self.changed]
        out += ["Parameter %s" % p for p in self.parameters]
        names = {"volume": ("Volume", "mm3"), "mass": ("Mass", "g"),
                 "area": ("Surface area", "mm2"), "faces": ("Faces", ""),
                 "size_x": ("Size X", "mm"), "size_y": ("Size Y", "mm"),
                 "size_z": ("Size Z", "mm")}
        for key, (before, after) in self.solid.items():
            if abs(after - before) <= 1e-6 * max(1.0, abs(before)):
                continue
            label, unit = names.get(key, (key, ""))
            out.append("%s %s -> %s%s (%+.4g)" % (
                label, _num(before), _num(after),
                (" " + unit) if unit else "", after - before))
        return out

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "same": self.same, "added": self.added,
                "removed": self.removed, "changed": self.changed,
                "parameters": self.parameters,
                "solid": {k: {"before": a, "after": b}
                          for k, (a, b) in self.solid.items()},
                "lines": self.lines()}


def _num(value: float) -> str:
    return "%.6g" % value


def _named(items, key_fields=("name", "label")) -> Dict[str, Dict]:
    out = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        name = next((str(item[k]) for k in key_fields if item.get(k)), "")
        name = name or "#%s" % item.get("id", len(out) + 1)
        while name in out:
            name += "'"
        out[name] = item
    return out


_IGNORED = {"id", "suppressed_reason", "error", "cache", "thumbnail",
            "provenance", "roles"}


def _what_changed(a: Dict, b: Dict) -> List[str]:
    """The fields of a feature that differ, by name."""
    keys = sorted((set(a) | set(b)) - _IGNORED)
    return [k for k in keys
            if json.dumps(a.get(k), sort_keys=True, default=str)
            != json.dumps(b.get(k), sort_keys=True, default=str)]


def _parameters(geometry: Dict) -> Dict[str, str]:
    params = geometry.get("parameters") or geometry.get("params") or {}
    out = {}
    if isinstance(params, dict):
        rows = params.get("parameters", params.get("rows", params))
    else:
        rows = params
    if isinstance(rows, dict):
        for name, value in rows.items():
            if isinstance(value, dict):
                value = value.get("expression", value.get("value"))
            out[str(name)] = str(value)
    elif isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("name"):
                out[str(row["name"])] = str(row.get(
                    "expression", row.get("value", "")))
    return out


def _solid_numbers(path: str) -> Dict[str, float]:
    """A part's solid, measured: rebuilt from its file."""
    from . import kernel
    from .document import Document
    doc = Document.load(path)
    doc.rebuild()
    shape = getattr(doc, "shape", None)
    if shape is None or shape.IsNull():
        return {}
    out = {}
    try:
        out["volume"] = float(kernel.volume(shape))
        out["area"] = float(kernel.surface_area(shape))
    except Exception:
        pass
    try:
        density = float(getattr(doc, "density", 0.0) or 0.0)
        if density and "volume" in out:
            out["mass"] = out["volume"] * density / 1000.0
    except Exception:
        pass
    try:
        box = kernel.bounding_box(shape)
        out["size_x"], out["size_y"], out["size_z"] = (
            box[3] - box[0], box[4] - box[1], box[5] - box[2])
    except Exception:
        pass
    try:
        from OCP.TopAbs import TopAbs_FACE
        out["faces"] = float(len(list(kernel.explore(shape, TopAbs_FACE))))
    except Exception:
        pass
    return out


def compare(before: str, after: str, solids: bool = True) -> Comparison:
    """What changed from the file ``before`` to the file ``after``."""
    a = fileformat.read(before)
    b = fileformat.read(after)
    if a.manifest.type != b.manifest.type:
        raise ValueError("%s is a %s and %s a %s" % (
            os.path.basename(before), a.manifest.type,
            os.path.basename(after), b.manifest.type))
    result = Comparison(kind=a.manifest.type)
    ga, gb = a.geometry or {}, b.geometry or {}
    if a.manifest.type == fileformat.ASSEMBLY:
        ca = _named(ga.get("occurrences"), ("name",))
        cb = _named(gb.get("occurrences"), ("name",))
        result.added += ["component %s" % n for n in cb if n not in ca]
        result.removed += ["component %s" % n for n in ca if n not in cb]
        for name in ca:
            if name in cb:
                fields = _what_changed(ca[name], cb[name])
                if fields:
                    result.changed.append("component %s (%s)"
                                          % (name, ", ".join(fields)))
        ka = _named(ga.get("constraints"), ("name",))
        kb = _named(gb.get("constraints"), ("name",))
        result.added += ["constraint %s" % n for n in kb if n not in ka]
        result.removed += ["constraint %s" % n for n in ka if n not in kb]
    else:
        fa = _named(ga.get("features"))
        fb = _named(gb.get("features"))
        result.added += ["feature %s" % n for n in fb if n not in fa]
        result.removed += ["feature %s" % n for n in fa if n not in fb]
        for name in fa:
            if name in fb:
                fields = _what_changed(fa[name], fb[name])
                if fields:
                    result.changed.append("feature %s (%s)"
                                          % (name, ", ".join(fields)))
    pa, pb = _parameters(ga), _parameters(gb)
    for name in sorted(set(pa) | set(pb)):
        if pa.get(name) != pb.get(name):
            result.parameters.append("%s: %s -> %s" % (
                name, pa.get(name, "(none)"), pb.get(name, "(none)")))
    if solids and a.manifest.type == fileformat.PART:
        na, nb = _solid_numbers(before), _solid_numbers(after)
        for key in sorted(set(na) & set(nb)):
            result.solid[key] = (na[key], nb[key])
    return result


def compare_version(path: str, version_id: int,
                    solids: bool = True) -> Comparison:
    """What the file as it is now changed since a checked-in version."""
    from . import history
    h = history.load(path)
    version = h.versions.get(int(version_id))
    if version is None:
        raise ValueError("there is no version %s" % version_id)
    copy = os.path.join(h.store, version.file)
    return compare(copy, path, solids)
