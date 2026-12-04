"""Design Assistant: where a file is used, and what it uses.

Inventor's Design Assistant answers the two questions that come before
renaming, moving or changing a part: what does it need (its components,
its models, the files it takes geometry from) and what needs it (the
assemblies it is placed in, the drawings that draw it, the parts derived
from it).  Inside a part the same question is asked of its parameters
and features: what reads this one.

``uses`` follows references down; ``used_by`` searches a folder tree for
files that point at this one (the project folder, by default the file's
own folder and its parent).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

from . import fileformat
from .packandgo import references

SEARCHED = (".icpart", ".icasm", ".icdrw", ".iccam", ".pdat", ".adat",
            ".ddat")


def _key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


@dataclass
class Uses:
    path: str
    children: List["Uses"] = field(default_factory=list)
    missing: bool = False

    def lines(self, depth: int = 0) -> List[str]:
        out = ["%s%s%s" % ("    " * depth, os.path.basename(self.path),
                           "   (missing)" if self.missing else "")]
        for c in self.children:
            out += c.lines(depth + 1)
        return out


def uses(path: str, depth: int = 6, _seen=None) -> Uses:
    """What a file needs, all the way down, as a tree."""
    _seen = _seen if _seen is not None else set()
    node = Uses(os.path.abspath(path), missing=not os.path.isfile(path))
    key = _key(path)
    if node.missing or key in _seen or depth <= 0:
        return node
    _seen.add(key)
    for ref in references(path):
        node.children.append(uses(ref, depth - 1, _seen))
    return node


def search_folders(path: str) -> List[str]:
    """Where to look for what uses a file: its folder and the one above
    (a project keeps parts, assemblies and drawings side by side or in
    sibling folders)."""
    here = os.path.dirname(os.path.abspath(path))
    up = os.path.dirname(here)
    return [up] if up and up != here else [here]


def used_by(path: str, folders: Optional[Sequence[str]] = None,
            limit: int = 4000) -> Dict[str, List[str]]:
    """Files under ``folders`` that point at ``path``: by kind, assembly,
    drawing, part (derived from it) or other."""
    want = _key(path)
    found: Dict[str, List[str]] = {"assembly": [], "drawing": [], "part": [],
                                   "other": []}
    seen = 0
    for folder in folders or search_folders(path):
        for dirpath, dirnames, files in os.walk(folder):
            dirnames[:] = [d for d in dirnames
                           if d not in ("OldVersions", ".git", "__pycache__",
                                        "node_modules")]
            for name in files:
                if not name.lower().endswith(SEARCHED):
                    continue
                full = os.path.join(dirpath, name)
                if _key(full) == want:
                    continue
                seen += 1
                if seen > limit:
                    return found
                try:
                    hits = any(_key(r) == want for r in references(full))
                except Exception:                       # noqa: BLE001
                    hits = False
                if not hits:
                    continue
                kind = fileformat.TYPE_BY_EXTENSION.get(
                    os.path.splitext(name)[1].lower(), "")
                kind = {fileformat.ASSEMBLY: "assembly",
                        fileformat.DRAWING: "drawing",
                        fileformat.PART: "part"}.get(kind, "other")
                if full not in found[kind]:
                    found[kind].append(full)
    return found


def parameter_users(doc) -> Dict[str, List[str]]:
    """Inside a part: each parameter, and what reads it (other parameters
    and features)."""
    from . import modelparams
    out: Dict[str, List[str]] = {}
    names = list(doc.params.names())
    try:
        names += [m.name for m in doc.model_parameters() if m.name]
    except Exception:                                   # noqa: BLE001
        pass
    for name in names:
        try:
            out[name] = modelparams.users_of(doc, name)
        except Exception:                               # noqa: BLE001
            out[name] = []
    return out


def feature_users(doc) -> Dict[str, List[str]]:
    """Inside a part: each feature, and the features built on it."""
    by_id = {f.id: f for f in doc.features}
    out: Dict[str, List[str]] = {f.name: [] for f in doc.features}
    for f in doc.features:
        try:
            deps = f.depends_on()
        except Exception:                               # noqa: BLE001
            deps = []
        for d in deps:
            parent = by_id.get(d)
            if parent is not None:
                out.setdefault(parent.name, []).append(f.name)
    return out
