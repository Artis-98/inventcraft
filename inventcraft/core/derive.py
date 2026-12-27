"""Inventor's Derive: another part's body brought into this one.

What a mould starts from.  The block is edited in place in the assembly,
the moulded part beside it is picked, and its body comes in where it
stands there: as a solid of its own, or cut out of the block straight
away, a little bigger for the plastic to shrink.

The body itself is kept in this part's file, so the part opens anywhere.
While the link is on it follows the part it came from: the file, whenever
that was saved again, and in the assembly the part as it is there, moved
or being edited (an AdaptiveLink of kind "derive", see adaptive.py).
Suppressed, the link waits; broken, the body stays and follows nothing.
"""
from __future__ import annotations

import hashlib
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import kernel
from .features import (NEW_BODY, BuildContext, Feature, FeatureError,
                       brep_bytes, read_brep_bytes)

IDENTITY = (1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0, 0.0)
# what the scale leaves where it is: the origin of the part it came from,
# as Inventor's Derive does, or that part's centre of mass
ABOUT = (("origin", "Origin of the part"), ("centre", "Centre of mass"))


def matrix_of(location) -> List[float]:
    """A placement as the twelve numbers a feature keeps."""
    t = location.Transformation()
    return [t.Value(r, c) for r in (1, 2, 3) for c in (1, 2, 3, 4)]


def _location(matrix: Sequence[float]):
    from OCP.TopLoc import TopLoc_Location
    from OCP.gp import gp_Trsf
    turn = gp_Trsf()
    turn.SetValues(*[float(v) for v in matrix])
    return TopLoc_Location(turn)


def _bare(shape):
    """The shape without the triangles it is drawn with, which are half
    of its bytes and differ with how it was last looked at."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepTools import BRepTools
    copy = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepTools.Clean_s(copy)
    return copy


def _measures(shape) -> List[float]:
    """Enough numbers about a body that another with the same ones is the
    same body: how much, where, how it is spread, and of how many faces."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    out = [float(len(kernel.faces(shape))), float(len(kernel.edges(shape)))]
    for of in (BRepGProp.VolumeProperties_s, BRepGProp.SurfaceProperties_s):
        props = GProp_GProps()
        of(shape, props)
        middle, spread = props.CentreOfMass(), props.MatrixOfInertia()
        out += [props.Mass(), middle.X(), middle.Y(), middle.Z()]
        out += [spread.Value(r, c) for r in (1, 2, 3) for c in range(r, 4)]
    return out


def same_body(a, b) -> bool:
    if a is None or b is None:
        return False
    if a.IsSame(b):
        return True
    try:
        one, other = _measures(a), _measures(b)
    except Exception:                                       # noqa: BLE001
        return False
    return all(math.isclose(x, y, rel_tol=1e-7, abs_tol=1e-6)
               for x, y in zip(one, other))


def scaled(shape, factor: float, about: str):
    """The body bigger or smaller, about its part's origin or its own
    centre of mass."""
    if abs(factor - 1.0) <= 1e-12:
        return shape
    return kernel.scale(shape, factor, kernel.volume_and_centre(shape)[1]
                        if about == "centre" else (0.0, 0.0, 0.0))


@dataclass
class DeriveFeature(Feature):
    """Another part's body, following it."""

    type_name: str = "derive"
    icon: str = "derive"
    name: str = "Derived Part"
    # the part it comes from, written from this part's own folder; empty
    # once the link is broken
    source: str = ""
    source_name: str = ""
    # one of that part's model states, or "" for the one it is saved in
    state: str = ""
    # the link suppressed: still known, not followed
    held: bool = False
    # the body as it last came, in the file under this name, and where it
    # stands in this part
    key: str = ""
    transform: List[float] = field(default_factory=lambda: list(IDENTITY))
    scale: str = "1"
    about: str = "origin"
    operation: str = NEW_BODY
    body_name: str = ""
    # a change of the part's units that kept its numbers (rescale.py)
    resize: float = 1.0
    _body: Any = None               # (key, shape)
    _made: Any = None               # (what it was made from, shape)
    _read_at: Any = None            # the source file as last read

    # -- the body -----------------------------------------------------------

    def kept(self, stored: Dict[str, bytes], path: str = ""):
        """The body as it last came, or None."""
        if not self.key:
            return None
        if self._body is not None and self._body[0] == self.key:
            return self._body[1]
        data = stored.get(self.key)
        if not data and path:
            try:
                from . import fileformat
                data = fileformat.read(path).blobs.get(self.key + ".bbrep")
            except Exception:                               # noqa: BLE001
                data = None
        if not data:
            return None
        stored[self.key] = data
        shape = read_brep_bytes(data)
        self._body = (self.key, shape)
        return shape

    def take(self, shape, stored: Dict[str, bytes], path: str = "") -> bool:
        """Keep ``shape``, in its own part's frame, as the body it brings
        in.  Says whether that is another body than before."""
        solids = kernel.explore(shape, kernel.TopAbs_SOLID)
        if not solids:
            raise FeatureError("%s: %s has no solid to derive" % (
                self.name, self.source_name or "the part"))
        shape = solids[0] if len(solids) == 1 else kernel.compound(solids)
        if same_body(self.kept(stored, path), shape):
            return False
        bare = _bare(shape)
        data = brep_bytes(bare)
        self.key = "derived-" + hashlib.sha256(data).hexdigest()[:20]
        stored[self.key] = data
        self._body = (self.key, bare)
        return True

    def let_go(self) -> None:
        """Break the link: the body stays, and follows nothing."""
        self.source = self.state = ""
        self.held = False

    def stand(self, matrix: Sequence[float]) -> bool:
        """Where it stands in this part.  Says whether that moved it."""
        if all(math.isclose(a, b, abs_tol=1e-7)
               for a, b in zip(self.transform, matrix)):
            return False
        self.transform = [float(v) for v in matrix]
        return True

    def source_path(self, base_dir: str = "") -> str:
        from .fileformat import find_moved
        return find_moved(self.source, base_dir)

    def _follow(self, ctx: BuildContext) -> None:
        """The file it comes from, read again when it was saved again."""
        if not self.source or self.held:
            return
        from . import paramlink
        from .parts import PartLibrary, stamp_of
        path = self.source_path(ctx.base_dir)
        try:
            at = (path, self.state, stamp_of(path))
        except OSError:
            if self.key:
                ctx.log.append("%s: %s is not there, so the body it last had "
                               "is used" % (self.name, os.path.basename(path)))
                return
            raise FeatureError("%s: there is no file %s" % (self.name, path))
        if self.key and at == self._read_at:
            return
        if ctx.path and comes_from(path, ctx.path):
            raise FeatureError("%s: %s is itself made from this part"
                               % (self.name, os.path.basename(path)))
        try:
            shape = PartLibrary().shape(path, state=self.state)
        except Exception as exc:
            raise FeatureError("%s: %s could not be read: %s" % (
                self.name, os.path.basename(path), exc)) from exc
        if shape is None:
            raise FeatureError("%s: %s has no solid to derive" % (
                self.name, os.path.basename(path)))
        self.take(shape, ctx.stored, ctx.path)
        self._read_at = at

    def seen(self, base_dir: str = "") -> None:
        """The body just given is the source's as it is now: its file, not
        saved yet, must not be read over it."""
        from .parts import stamp_of
        path = self.source_path(base_dir)
        try:
            self._read_at = (path, self.state, stamp_of(path))
        except OSError:
            self._read_at = None

    def build(self, ctx: BuildContext) -> None:
        if not self.source and not self.key:
            raise FeatureError("%s: pick the part to derive" % self.name)
        self._follow(ctx)
        shape = self.kept(ctx.stored, ctx.path)
        if shape is None:
            raise FeatureError("%s: its body is not in the file" % self.name)
        factor = ctx.evaluate(self.scale, "%s scale" % self.name)
        if factor <= 0:
            raise FeatureError("%s: the scale must be more than zero"
                               % self.name)
        wanted = (self.key, tuple(self.transform), factor, self.about,
                  self.resize)
        if self._made is None or self._made[0] != wanted:
            made = scaled(shape, factor, self.about)
            made = made.Moved(_location(self.transform))
            if abs(self.resize - 1.0) > 1e-12:
                made = kernel.scale(made, self.resize)
            self._made = (wanted, made)
        made = self._made[1]
        solids = kernel.explore(made, kernel.TopAbs_SOLID)
        if len(solids) > 1 and self.operation == NEW_BODY:
            for n, solid in enumerate(solids, start=1):
                ctx.apply(solid, NEW_BODY, self.id,
                          name="%s %d" % (self.body_name, n)
                          if self.body_name else "")
            return
        ctx.apply(made, self.operation, self.id, name=self.body_name,
                  targets=self.solids)

    # -- what is said and written of it -------------------------------------

    def summary(self) -> str:
        text = "%s: %s" % (self.name, self.source_name or "(none)")
        if self.scale.strip() not in ("", "1"):
            text += ", scaled %s times" % self.scale
        if self.held:
            text += ", link suppressed"
        elif self.key and not self.source:
            text += ", link broken"
        return text

    def field_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "source": self.source, "source_name": self.source_name,
            "key": self.key,
            "transform": [round(float(v), 12) for v in self.transform],
            "scale": self.scale, "about": self.about,
            "operation": self.operation, "body_name": self.body_name}
        if self.state:
            out["state"] = self.state
        if self.held:
            out["held"] = True
        if abs(self.resize - 1.0) > 1e-12:
            out["resize"] = self.resize
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.source = str(data.get("source", "") or "")
        self.source_name = str(data.get("source_name", "") or "")
        self.state = str(data.get("state", "") or "")
        self.held = bool(data.get("held", False))
        self.key = str(data.get("key", "") or "")
        matrix = [float(v) for v in data.get("transform") or []]
        self.transform = matrix if len(matrix) == 12 else list(IDENTITY)
        self.scale = str(data.get("scale", "1") or "1")
        self.about = ("centre" if data.get("about") == "centre"
                      else "origin")
        self.operation = str(data.get("operation", NEW_BODY))
        self.body_name = str(data.get("body_name", "") or "")
        self.resize = float(data.get("resize", 1.0) or 1.0)


def comes_from(path: str, part: str) -> bool:
    """Whether the file ``path`` is ``part``, or is made from it."""
    from . import paramlink
    want = paramlink._key(part)
    return any(paramlink._key(p) == want
               for p in [path] + paramlink.chain(path))


def derived(doc) -> List[DeriveFeature]:
    """Its bodies that follow another part's file."""
    return [f for f in getattr(doc, "features", ())
            if getattr(f, "type_name", "") == "derive" and f.source]


def from_occurrence(feature: DeriveFeature, document, source, target,
                    path: str) -> bool:
    """``feature`` in ``document``, the part ``target`` places, brought up
    to date with ``source``, the part at ``path``, as both stand in their
    assembly.  Says whether anything changed."""
    from .fileformat import relative_path
    base = (os.path.dirname(os.path.abspath(document.path))
            if document.path else "")
    changed = False
    written = relative_path(path, base) if base else os.path.abspath(path)
    if not feature.source or _norm(feature.source_path(base)) != _norm(path):
        feature.source = written
        feature.source_name = os.path.splitext(os.path.basename(path))[0]
        changed = True
    if feature.state != (source.state_key or ""):
        feature.state = source.state_key or ""
        changed = True
    body = source._uncut if source._uncut is not None else source.shape
    changed = feature.take(body, document.stored,
                           document.path or "") or changed
    there = target.placement.location().Inverted().Multiplied(
        source.placement.location())
    changed = feature.stand(matrix_of(there)) or changed
    feature.seen(base)
    return changed


def refusal(assembly, source, target, live=None) -> str:
    """Why ``target``'s part cannot take ``source``'s body, or "".
    ``live`` is the source's document when it is open, its links not all
    in the file yet."""
    path, own = assembly.component_path(source), \
        assembly.component_path(target)
    if not path or not path.lower().endswith(".icpart") \
            or source.shape is None:
        return "Only another part can be derived, not an assembly."
    if _norm(path) == _norm(own or ""):
        return "%s and %s are the same part." % (source.label, target.label)
    if comes_from(path, own) or live is not None and any(
            comes_from(f.source_path(os.path.dirname(path)), own)
            for f in derived(live)):
        return "%s is itself made from this part." % source.label
    return ""


def combine(assembly, document, target, sources, operation: str,
            scale: str = "1", about: str = "origin") -> List[Any]:
    """Each of ``sources`` cut out of ``target``'s part, open as
    ``document``, joined to it or kept only where they meet: a Derive for
    each, tied through the assembly.  All of them, or none and the reason
    raised.  Returns (link, feature) pairs."""
    before = set(f.id for f in document.features)
    links = list(assembly.adaptive)
    out: List[Any] = []
    try:
        for source in sources:
            path = assembly.component_path(source)
            made = DeriveFeature(operation=operation, scale=scale,
                                 about=about)
            from_occurrence(made, document, source, target, path)
            made.name = made.source_name
            document.add_feature(made)
            out.append((assembly.add_adaptive(
                target.id, made.id, 0, source.id, {}, kind="derive"), made))
        document.rebuild()
        failed = next((m.error for _k, m in out if m.error), "")
        if failed:
            raise ValueError(failed)
    except Exception:
        for feature in list(document.features):
            if feature.id not in before:
                document.remove_feature(feature.id)
        assembly.adaptive = links
        document.rebuild()
        raise
    document.modified = True
    return out


def _norm(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


DERIVE_FEATURES: Tuple[type, ...] = (DeriveFeature,)


def _register() -> None:
    from . import features
    for cls in DERIVE_FEATURES:
        features.FEATURE_TYPES.setdefault(cls.type_name, cls)


_register()
