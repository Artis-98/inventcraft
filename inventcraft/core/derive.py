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

A part with several solids gives the ones chosen, those on show to start
with.  Each is known by the feature that made it, so it is found again
once renamed or once another before it is gone, and one made in that part
later stays out until it is chosen too, as in Inventor.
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


@dataclass
class SourceSolid:
    """One solid of the part a body comes from."""

    name: str                       # as that part knows it
    label: str                      # as it is called on screen
    made: int                       # the feature that made it, 0 not known
    visible: bool
    shape: Any

    def entry(self) -> Dict[str, Any]:
        """What a Derive keeps of a solid chosen."""
        return {"name": self.name, "made": self.made,
                "label": self.label if self.label != self.name else ""}


def solids_of(document) -> List[SourceSolid]:
    """A part's solids, in the order its shape has them."""
    out = []
    for body in document.bodies:
        if not body.valid or document.is_print_area(body.name):
            continue
        out.append(SourceSolid(
            body.name, document.solid_label(body.name), body.made,
            document.body_visible(body.name), body.shape))
    return out


# the solids of the files last asked about: (path, state) -> (stamp, them)
_SOLIDS: Dict[Tuple[str, str], Any] = {}


def source_solids(path: str, state: str = "", live: bool = False
                  ) -> List[SourceSolid]:
    """The solids of the part in a file, or, ``live``, of that part as it
    is open in the window now."""
    from . import frames
    from .document import Document
    if live and not state:
        held = frames._live(path, Document)
        if held is not None and held.bodies:
            return solids_of(held)
    from .parts import part_in_state, stamp_of
    key, at = (_norm(path), state), stamp_of(path)
    held = _SOLIDS.get(key)
    if held is None or held[0] != at:
        document = part_in_state(path, state) if state \
            else Document.load(path)
        if not document.bodies:
            document.rebuild()
        while len(_SOLIDS) >= 8:
            _SOLIDS.pop(next(iter(_SOLIDS)))
        held = _SOLIDS[key] = (at, solids_of(document))
    return held[1]


def starting(solids: Sequence[SourceSolid]) -> List[Dict[str, Any]]:
    """What is chosen of a part just picked: its solids on show, or all of
    them when none is."""
    out = [s.entry() for s in solids if s.visible] \
        or [s.entry() for s in solids]
    if len(solids) == 1:
        out[0]["sole"] = True
    return out


def find_entry(entry: Dict[str, Any], solids: Sequence[SourceSolid]
               ) -> Optional[SourceSolid]:
    """The solid one chosen before is now, or None when it is gone."""
    made = entry.get("made", 0)
    same = [s for s in solids if s.name == entry["name"]]
    if same and (not made or not same[0].made or same[0].made == made):
        return same[0]
    # another took its name, or it has a new one: the numbers move up when
    # a solid before it goes
    # (one feature can make several, the pieces of a split)
    mine = [s for s in solids if made and s.made == made]
    return mine[0] if len(mine) == 1 else None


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
    # brought in from a file: where it stands is a move and a turn, and what
    # the constraints then hold (placing.py), and ``transform`` is not used
    placed: bool = False
    dx: str = "0"
    dy: str = "0"
    dz: str = "0"
    rx: str = "0"
    ry: str = "0"
    rz: str = "0"
    mates: List[Any] = field(default_factory=list)
    # the solids brought in, of a part with several (SourceSolid.entry), and
    # "as", what each is in this part; empty for all there are
    only: List[Dict[str, Any]] = field(default_factory=list)
    _stand: Any = None              # where those put it, last time
    _body: Any = None               # (key, shape)
    _made: Any = None               # (what it was made from, shape)
    _read_at: Any = None            # the source file as last read
    _story: Any = None              # what made each face of the body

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

    def pick(self, shape, solids: Any) -> Tuple[Optional[List[Any]], bool]:
        """The solids of ``shape`` that were chosen, and whether one is
        called something else now.  ``solids`` gives the part's own, asked
        only when there is a choice.  None when that part is not told from
        ``shape``: the assembly has not caught up with it."""
        pieces = kernel.explore(shape, kernel.TopAbs_SOLID)
        if not self.only:
            return pieces, False
        if len(pieces) == 1 and self.only[0].get("sole"):
            # it was the only one and there is only one: that one, even if
            # it was drawn all over again
            self.only[0]["here"] = 1
            return pieces, False
        known = solids()
        counts = [len(kernel.explore(s.shape, kernel.TopAbs_SOLID))
                  for s in known]
        if sum(counts) != len(pieces):
            return None, False
        told = False
        taken: Dict[str, List[Any]] = {}
        found = [find_entry(entry, known) for entry in self.only]
        for i, solid in enumerate(known):
            first = sum(counts[:i])
            taken[solid.name] = pieces[first:first + counts[i]]
        out: List[Any] = []
        for entry, solid in zip(self.only, found):
            entry["here"] = 0
            entry.pop("sole", None)
            if solid is None or solid.name not in taken:
                continue
            now = solid.entry()
            told = told or any(entry.get(k) != now[k] for k in now)
            entry.update(now)
            mine = taken.pop(solid.name)
            entry["here"] = len(mine)
            out += mine
        if not out:
            raise FeatureError("%s: none of the solids chosen is in %s now" % (
                self.name, self.source_name or "the part"))
        return out, told

    def take(self, shape, stored: Dict[str, bytes], path: str = "",
             solids: Any = None) -> bool:
        """Keep ``shape``, in its own part's frame, as the body it brings
        in.  Says whether that is another body than before."""
        told = False
        if solids is not None and self.only:
            chosen, told = self.pick(shape, solids)
            if chosen is None:
                if self.key:
                    return False
                raise FeatureError("%s: update the assembly first, %s has "
                                   "changed" % (self.name, self.source_name))
            shape = kernel.compound(chosen) if chosen else shape
        solids = kernel.explore(shape, kernel.TopAbs_SOLID)
        if not solids:
            raise FeatureError("%s: %s has no solid to derive" % (
                self.name, self.source_name or "the part"))
        shape = solids[0] if len(solids) == 1 else kernel.compound(solids)
        if same_body(self.kept(stored, path), shape):
            return told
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
        from .parts import PartLibrary
        path = self.source_path(ctx.base_dir)
        try:
            at = self._version(path)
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
        self.take(shape, ctx.stored, ctx.path,
                  lambda: source_solids(path, self.state))
        self._remember(shape)
        self._read_at = self._version(path)

    def _version(self, path: str):
        """What was read: the file as it is, in this state, these solids."""
        from .parts import stamp_of
        return (path, self.state, stamp_of(path),
                tuple((e["name"], e.get("made", 0)) for e in self.only))

    def _remember(self, shape) -> None:
        """The body kept here told which feature of its own part made each
        face, so a constraint finds the face however the part changes."""
        from . import provenance
        kept = self._body[1]
        try:
            known = provenance.for_shape(shape)
            if known is not None:
                self._story = known.transfer(kept)
        except Exception:                                   # noqa: BLE001
            self._story = None                  # as for a solid: no harm

    def seen(self, base_dir: str = "") -> None:
        """The body just given is the source's as it is now: its file, not
        saved yet, must not be read over it."""
        path = self.source_path(base_dir)
        try:
            self._read_at = self._version(path)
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
        if self.placed:
            made = self._put(ctx, shape, factor * self.resize)
            self._apply(ctx, made)
            return
        wanted = (self.key, tuple(self.transform), factor, self.about,
                  self.resize)
        if self._made is None or self._made[0] != wanted:
            made = scaled(shape, factor, self.about)
            made = made.Moved(_location(self.transform))
            if abs(self.resize - 1.0) > 1e-12:
                made = kernel.scale(made, self.resize)
            self._made = (wanted, made)
        self._apply(ctx, self._made[1])

    def _put(self, ctx: BuildContext, shape, factor: float):
        """The body as big as it comes in, where its constraints hold it."""
        from . import placing, provenance
        if self._story is not None and self._story.is_for(shape):
            provenance.register(shape, self._story)
        moves, turns = ([ctx.evaluate(getattr(self, k), self.name)
                         for k in keys]
                        for keys in (placing.MOVES, placing.TURNS))
        about = kernel.volume_and_centre(shape)[1] \
            if self.about == "centre" else (0.0, 0.0, 0.0)
        self._stand = placing.stand(
            ctx, self.mates, shape, ctx.everything, factor, about,
            placing.start_of(moves, turns), self.called)
        place = self._stand.placement
        wanted = (self.key, tuple(place.position), tuple(place.rotation),
                  factor, self.about)
        if self._made is None or self._made[0] != wanted:
            self._made = (wanted, scaled(shape, factor, self.about).Moved(
                place.location()))
        if self._stand.wrong:
            raise FeatureError("%s: %s" % (self.name, "; ".join(
                self._stand.wrong)))
        return self._made[1]

    def called(self, c) -> str:
        """A constraint's name, for a message: its type and its place in
        the list."""
        from .constraints3d import KIND_LABELS
        return c.name or "%s %d" % (KIND_LABELS.get(c.kind, c.kind),
                                    self.mates.index(c) + 1)

    def _apply(self, ctx: BuildContext, made) -> None:
        solids = kernel.explore(made, kernel.TopAbs_SOLID)
        if self.only and self.operation == NEW_BODY \
                and sum(e.get("here", 0) for e in self.only) == len(solids):
            self._apply_chosen(ctx, solids)
            return
        if len(solids) > 1 and self.operation == NEW_BODY:
            for n, solid in enumerate(solids, start=1):
                ctx.apply(solid, NEW_BODY, self.id,
                          name="%s %d" % (self.body_name, n)
                          if self.body_name else "")
            return
        ctx.apply(made, self.operation, self.id, name=self.body_name,
                  targets=self.solids)

    def _apply_chosen(self, ctx: BuildContext, solids) -> None:
        """Each by the name it had here before, so whatever works on one
        goes on working on it when another comes in or goes."""
        alone = len(solids) == 1
        left = list(solids)
        for entry in self.only:
            for n in range(entry.get("here", 0)):
                name = entry.get("as", "") if n == 0 else ""
                # "Solid1" is only what the window writes when nobody did
                if alone and self.body_name and (
                        not name or self.body_name != "Solid1"):
                    name = self.body_name
                ctx.apply(left.pop(0), NEW_BODY, self.id,
                          name="" if name and ctx.body(name) else name)
                if n == 0:
                    entry["as"] = ctx.bodies[-1].name

    def label_for(self, name: str) -> str:
        """What the solid ``name`` of this part is called where it comes
        from, when somebody named it there; else ""."""
        if self.operation != NEW_BODY or self.body_name not in (
                "", "Solid1"):
            return ""
        return next((e.get("label", "") for e in self.only
                     if e.get("here") and e.get("as") == name), "")

    # -- what is said and written of it -------------------------------------

    def summary(self) -> str:
        text = "%s: %s" % (self.name, self.source_name or "(none)")
        if self.scale.strip() not in ("", "1"):
            text += ", scaled %s times" % self.scale
        if self.placed and self._stand is not None and not self.error:
            free = self._stand.free
            text += ", fully constrained" if not free else \
                ", %d DOF" % free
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
        if self.only:
            out["only"] = [dict(e) for e in self.only]
        if self.held:
            out["held"] = True
        if abs(self.resize - 1.0) > 1e-12:
            out["resize"] = self.resize
        if self.placed:
            from .placing import MOVES, TURNS, to_list
            out["placed"] = {k: getattr(self, k) for k in MOVES + TURNS}
            out["mates"] = to_list(self.mates)
        return out

    def load_fields(self, data: Dict[str, Any]) -> None:
        self.source = str(data.get("source", "") or "")
        self.source_name = str(data.get("source_name", "") or "")
        self.state = str(data.get("state", "") or "")
        self.held = bool(data.get("held", False))
        self.only = [dict(e) for e in data.get("only") or []
                     if isinstance(e, dict) and e.get("name")]
        self.key = str(data.get("key", "") or "")
        matrix = [float(v) for v in data.get("transform") or []]
        self.transform = matrix if len(matrix) == 12 else list(IDENTITY)
        self.scale = str(data.get("scale", "1") or "1")
        self.about = ("centre" if data.get("about") == "centre"
                      else "origin")
        self.operation = str(data.get("operation", NEW_BODY))
        self.body_name = str(data.get("body_name", "") or "")
        self.resize = float(data.get("resize", 1.0) or 1.0)
        put = data.get("placed")
        self.placed = put is not None
        if self.placed:
            from .placing import MOVES, TURNS, from_list
            for k in MOVES + TURNS:
                setattr(self, k, str(put.get(k, "0") or "0"))
            self.mates = from_list(data.get("mates"))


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
    changed = feature.take(
        body, document.stored, document.path or "",
        lambda: source_solids(path, feature.state, live=True)) or changed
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
