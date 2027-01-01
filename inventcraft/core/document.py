"""The document: a parameter table plus an ordered feature tree.

Rebuilding is all-or-nothing per feature - a feature that throws is marked
with an error and skipped, and the rest of the tree still builds on whatever
body existed before it.  That is deliberate: a model with one broken fillet
should still show you the other twelve features, not a blank screen.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import time
import dataclasses
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from OCP.TopoDS import TopoDS_Shape

from . import comments, sections, undostep
from . import (fileformat, kernel, materials, modelparams, modelstates,
               naming, prefs, unsaved)
from .requirements import RequirementSet
from .rules import RuleSet
from .viewsetup import ViewSetup
from .features import (
    FEATURE_TYPES, STANDARD_AXES, Body, BuildContext, CodeFeature, Feature,
    FeatureError, ImportFeature, SketchFeature,
)
from .params import referenced_names
from .fileformat import FileFormatError, UnsupportedVersionError
from .params import ParameterTable
from .sketch import STANDARD_PLANES, Sketch

FILE_VERSION = fileformat.SCHEMA_VERSION
FILE_EXTENSION = fileformat.EXTENSIONS[fileformat.PART]

# Rebuilds reuse what did not change; INVENTCRAFT_FULL_REBUILD builds everything
# every time, for comparing the two or for the day this turns out wrong.
REUSE_RESULTS = not os.environ.get("INVENTCRAFT_FULL_REBUILD")
# results kept per feature: this rebuild's and the one before, which is
# what makes an undo or a redo straight after an edit free
KEEP_RESULTS = 2

# Set by the window: a function that rebuilds a document in a worker and
# waits for it without freezing, returning its report, or None to have it
# done here after all. Left unset, as in every script and test, everything
# is built here.
REMOTE: Optional[Callable[["Document"], Optional["RebuildReport"]]] = None
# a rebuild expected to take longer than this goes to a worker
REMOTE_AFTER = 0.3
# what a feature never built here is guessed to cost
UNKNOWN_COST = 0.05
# how many worker results' shapes a document holds on to, by name
REMOTE_KEEP = 4
# Set by the window, as REMOTE is: how to wait for a worker without the
# window going dead. Left unset, waiting simply blocks.
WAIT: Optional[Callable[[Any], Any]] = None


def measure_everywhere(shape: Optional[TopoDS_Shape]) -> None:
    """Have the workers measure a big body's pieces, if there are workers."""
    if shape is None or shape.IsNull():
        return
    try:
        from . import workers
        workers.measure(shape, WAIT)
    except Exception:
        pass


def _fingerprint(*parts: Any) -> str:
    import hashlib

    digest = hashlib.sha1()
    for part in parts:
        digest.update(repr(part).encode("utf-8", "replace"))
        digest.update(b"\x00")
    return digest.hexdigest()


def _unpack(result: Dict[str, Any]) -> List[TopoDS_Shape]:
    """The shapes a worker packed into one file, in order; the file goes."""
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Iterator

    pack = result.get("pack")
    if not pack:
        return []
    whole = TopoDS_Shape()
    try:
        BinTools.Read_s(whole, pack)
    finally:
        try:
            os.remove(pack)
        except OSError:
            pass
    out: List[TopoDS_Shape] = []
    children = TopoDS_Iterator(whole)
    while children.More():
        out.append(children.Value())
        children.Next()
    return out


def shape_names(document: "Document") -> Dict[int, list]:
    """Every shape a rebuild made, named for what made it.

    The name is the fingerprint of the tree up to the first feature that
    held the shape, with the body and the piece it is. Anything building
    the same tree, a worker or the window, arrives at the same names, so a
    piece the window already has is never sent to it again, whichever
    core built it, and what is on screen of it stays drawn.
    """
    named: Dict[int, list] = {}
    limit = (len(document.features) if document.rollback_index is None
             else document.rollback_index)
    for feature in document.features[:limit]:
        entries = document._built.get(feature.id)
        if not entries:
            continue
        # this rebuild's result comes first, the one kept from before after
        chain, built = entries[0]
        for body, shape in built.bodies:
            if shape is None or shape.IsNull():
                continue
            add_name(named, shape, _fingerprint(chain, body))
            parts = kernel.pieces(shape)
            if len(parts) > 1:
                for index, part in enumerate(parts):
                    add_name(named, part, _fingerprint(chain, body, index))
    return named


def add_name(named: Dict[int, list], shape: TopoDS_Shape, name: str) -> None:
    """Name a shape, unless it has a name already: the first one stands."""
    bucket = named.setdefault(hash(shape), [])
    if not any(held.IsEqual(shape) for held, _n in bucket):
        bucket.append((shape, name))


def name_of(named: Dict[int, list], shape: TopoDS_Shape) -> Optional[str]:
    for held, name in named.get(hash(shape), ()):
        if held.IsEqual(shape):
            return name
    return None


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)


def _reads(feature: Feature, scope: Dict[str, float],
           data: Optional[Dict[str, Any]] = None) -> List[str]:
    """The parameters a feature's build reads, by name."""
    if isinstance(feature, CodeFeature):
        return sorted(scope)
    return [name for name in _named(feature.to_dict() if data is None
                                    else data) if name in scope]


def _named(data: Dict[str, Any], text: str = "") -> Tuple[str, ...]:
    """Every name in a feature's expressions, sorted.

    Every feature is asked on every rebuild and hardly any has changed, so
    the answer is kept by the definition's text, which settles it."""
    key = hashlib.blake2b((text or json.dumps(
        data, sort_keys=True, default=str)).encode("utf-8", "replace"),
        digest_size=16).digest()
    held = _NAMED.get(key)
    if held is None:
        found = set()
        for item in _strings(data):
            if len(item) <= 200 and item.strip():
                found.update(referenced_names(item))
        held = tuple(sorted(found))
        if len(_NAMED) >= 20000:
            _NAMED.clear()
        _NAMED[key] = held
    return held


_NAMED: Dict[bytes, Tuple[str, ...]] = {}


def _definition(feature: Feature, scope: Dict[str, float],
                base_dir: str = "") -> str:
    """Everything a feature's build reads, as one string.

    Its own definition, and the value of every parameter it names. A code
    feature can read any parameter, so it is given all of them. An import
    reads a file, so the file's size and time are part of it.
    """
    data = feature.to_dict()
    if isinstance(feature, SketchFeature):
        data.pop("names", None)     # what an agent calls things builds nothing
    text = json.dumps(data, sort_keys=True, default=str)
    names = sorted(scope) if isinstance(feature, CodeFeature) else \
        [name for name in _named(data, text) if name in scope]
    values = [(name, scope.get(name)) for name in names]
    extra: Any = None
    if isinstance(feature, ImportFeature) and feature.path:
        try:
            stat = os.stat(feature.resolved(base_dir))
            extra = (stat.st_size, stat.st_mtime_ns)
        except OSError:
            extra = "missing"
        if feature.mirror_of:
            # its body comes from the part it mirrors: without that here,
            # a finished shape kept from before came back as if it were new
            extra = (extra, feature.original_stamp(base_dir))
    if feature.type_name == "derive" and feature.source and not feature.held:
        from .parts import stamp_of
        try:
            extra = stamp_of(feature.source_path(base_dir))
        except OSError:
            extra = "missing"
    if isinstance(feature, CodeFeature):
        # allowed on its own or not: trusting it later must build it again
        from .rules import code_trusted
        extra = ("code trusted", code_trusted(feature.source))
    if feature.type_name == "extrude" and feature.thin_version == 1 \
            and (feature.thin or feature.fit not in ("0", "")):
        # a body 0.6.9 kept in the file is not taken as it is: it would
        # come without the word that its wall or fit was built differently
        extra = "compared with an older wall"
    return text + repr(values) + repr(extra)


# A finished part's results kept on disk, so it opens without building.
RESULTS_ON_DISK = not os.environ.get("INVENTCRAFT_NO_RESULT_CACHE")
# below this a part builds quicker than its results are read back
DISK_AFTER = 0.25


def _disk_key(chain: str) -> str:
    import hashlib
    # 2: with the names of each body's faces
    text = "results-v2|" + chain
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _results_to_disk(chain: str, ctx: "BuildContext") -> None:
    """The bodies, sketches, planes and axes a finished build left, kept
    under the tree's fingerprint.  Nothing raised: a cache that cannot
    write is only a slower open next time."""
    from . import bodycache
    try:
        key = _disk_key(chain)
        if bodycache.has(key):
            return
        info, whole = _results_info(ctx)
        if whole is None:
            return
        side = bodycache._file_for(key)[:-4] + ".json"
        os.makedirs(os.path.dirname(side), exist_ok=True)
        scratch = bodycache._scratch(side)
        with open(scratch, "w", encoding="utf-8") as handle:
            json.dump(info, handle)
        os.replace(scratch, side)
        bodycache.store(key, whole)
    except Exception:
        pass


def _results_info(ctx) -> Tuple[Dict[str, Any], Optional[TopoDS_Shape]]:
    """What a finished build left, as JSON and one shape; no shape when
    it left no body."""
    bodies = [b for b in ctx.bodies if b.shape is not None
              and not b.shape.IsNull()]
    quilts = [b for b in ctx.quilts if b.valid]
    if not bodies + quilts:
        return {}, None
    from . import provenance
    info = {"names": [b.name for b in bodies + quilts],
            # which feature made each face, or a reference to one would
            # have only its place to find it by
            "roles": [provenance.dump(b.shape) for b in bodies + quilts],
            # and what is known of its size, slow to work out on a spline
            "sizes": [kernel.sizes_known(b.shape) for b in bodies + quilts],
            "made": [b.made for b in bodies + quilts],
            "quilts": len(quilts),
            "sketches": {str(k): v.to_dict()
                         for k, v in ctx.sketches.items()},
            "planes": {str(k): v.to_dict()
                       for k, v in ctx.planes.items()},
            "axes": {str(k): v.to_dict() for k, v in ctx.axes.items()},
            "points": {str(k): list(v) for k, v in
                       getattr(ctx, "points", {}).items() if k != "O"},
            "curves": {str(k): v for k, v in ctx.curves.items()},
            "log": list(ctx.log)}
    return info, kernel.compound([b.shape for b in bodies + quilts])


def _results_from_disk(chain: str, ctx: "BuildContext") -> bool:
    from . import bodycache
    key = _disk_key(chain)
    side = bodycache._file_for(key)[:-4] + ".json"
    if not os.path.exists(side):
        return False
    try:
        with open(side, encoding="utf-8") as handle:
            info = json.load(handle)
        whole = bodycache.load(key)
        return whole is not None and _take_results(info, whole, ctx)
    except Exception:
        return False


def _take_results(info: Dict[str, Any], whole: TopoDS_Shape,
                  ctx: "BuildContext") -> bool:
    """What `_results_info` gave, put back as if it had just been built."""
    from OCP.TopoDS import TopoDS_Iterator
    from .features import WorkAxis
    from .sketch import Sketch, SketchPlane
    try:
        shapes = []
        it = TopoDS_Iterator(whole)
        while it.More():
            shapes.append(it.Value())
            it.Next()
        names = info.get("names") or []
        if len(shapes) != len(names):
            return False
        held = [Body(name, shape) for name, shape in zip(names, shapes)]
        from . import provenance
        for body, roles in zip(held, info.get("roles") or []):
            body.tags = provenance.restore(body.shape, roles)
        for body, made in zip(held, info.get("made") or []):
            body.made = int(made)
        for body, sizes in zip(held, info.get("sizes") or []):
            kernel.sizes_given(body.shape, sizes)
        solids = len(held) - int(info.get("quilts") or 0)
        ctx.bodies, ctx.quilts = held[:solids], held[solids:]
        ctx.sketches = {int(k): Sketch.from_dict(v)
                        for k, v in (info.get("sketches") or {}).items()}
        ctx.planes = {k: SketchPlane.from_dict(v)
                      for k, v in (info.get("planes") or {}).items()}
        ctx.axes = {k: WorkAxis.from_dict(v)
                    for k, v in (info.get("axes") or {}).items()}
        ctx.curves = {int(k): v
                      for k, v in (info.get("curves") or {}).items()}
        ctx.points.update({k: tuple(v) for k, v in
                           (info.get("points") or {}).items()})
        ctx.log = list(info.get("log") or [])
        return True
    except Exception:
        return False


def learn_regions(ctx: "BuildContext", features) -> None:
    """What bounds each picked region, for features that were not built to
    learn it (their results came off the disk): so the first size changed
    finds the regions it moves."""
    from .features import FeatureError, resolve_profile
    for f in features:
        picked = getattr(f, "profiles", None)
        if f.suppressed or not picked or len(picked.bounds) >= len(picked):
            continue
        try:
            resolve_profile(ctx, picked, f.name)
        except (FeatureError, kernel.KernelError, AttributeError):
            continue


class _Footprint:
    """Which bodies one feature read and changed as it built.

    Read is what its references were found on; changed is a body whose
    shape is not the one it had before, or that came or went.  Only
    watched with two bodies or more, where it can matter.
    """

    def __init__(self, ctx: BuildContext) -> None:
        from . import naming
        self.before = [(b.name, b.shape) for b in ctx.bodies]
        self.reads: set = set()
        self._naming = naming
        self._ctx = ctx
        self._maps: Dict[str, Any] = {}
        self._watching = len(ctx.live) >= 2
        if self._watching:
            naming.ON_RESOLVE = self._found

    def _found(self, sub) -> None:
        if sub is None:
            return
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        from OCP.TopExp import TopExp
        from OCP.TopTools import TopTools_IndexedMapOfShape
        for body in self._ctx.live:
            held = self._maps.get(body.name)
            if held is None or held[0] is not body.shape:
                found = TopTools_IndexedMapOfShape()
                for kind in (TopAbs_FACE, TopAbs_EDGE, TopAbs_VERTEX):
                    TopExp.MapShapes_s(body.shape, kind, found)
                held = self._maps[body.name] = (body.shape, found)
            if held[1].Contains(sub):
                self.reads.add(body.name)
                return

    def stop(self) -> None:
        if self._watching and self._naming.ON_RESOLVE == self._found:
            self._naming.ON_RESOLVE = None

    def _new(self, ctx: BuildContext) -> List[Any]:
        old = [shape for _n, shape in self.before]
        return [b for b in ctx.bodies
                if not any(b.shape is s for s in old)
                and b.name not in {n for n, _s in self.before}]

    def rename(self, ctx: BuildContext, names: List[str]) -> None:
        """The bodies this feature made named as the whole build named
        them, so a later feature finds them by those names."""
        for body, name in zip(self._new(ctx), names):
            for fid, held in list(ctx.tool_bodies.items()):
                if held == body.name:
                    ctx.tool_bodies[fid] = name
            body.name = name

    def result(self, ctx: BuildContext) -> Tuple[List[str], List[str],
                                                 List[str]]:
        before = dict(self.before)
        after = {b.name: b.shape for b in ctx.bodies}
        writes = set()
        for name, shape in after.items():
            old = before.get(name)
            if old is None or old is not shape:
                writes.add(name)
        writes.update(n for n in before if n not in after)
        made = [b.name for b in ctx.bodies if b.name not in before]
        return (sorted(self.reads), sorted(writes), made)


# Worth a quick look first: a rebuild expected to take at least this long
PREVIEW_FROM = 0.8
# a body group cheaper than this is not worth a core of its own
GROUP_MIN = 0.1
# fillets and chamfers left out of a quick look when they are at least
# this share of what the rebuild will take
ROUGH_SHARE = 0.4


def _suppressing(data: Dict[str, Any], keep=None, drop=None
                 ) -> Dict[str, Any]:
    """A document's data with features left out: all but ``keep``, or
    those in ``drop``."""
    out = dict(data)
    features = []
    for entry in data.get("features", []):
        fid = entry.get("id")
        if (keep is not None and fid not in keep) or \
            (drop is not None and fid in drop):
            entry = dict(entry, suppressed=True)
        features.append(entry)
    out["features"] = features
    return out


def body_groups(document: "Document", most: int):
    """The features of each set of bodies that build without the others,
    as lists of feature ids, and the features every set needs (sketches
    and planes that read no body); or None when the part is not like that.

    Worked out from what each feature read and changed the last time it
    was built: a feature's bodies are the ones it read or changed and the
    ones the features it is built from read, and bodies a feature ties
    together are one set.
    """
    if document.rollback_index is not None:
        return None
    from .surfacefeatures import any_surface
    if any_surface(document.features):
        return None                     # the marks tell of solids alone
    marks = document._footprints
    parent: Dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    touched: Dict[int, set] = {}
    live = [f for f in document.features if not f.suppressed]
    for feature in live:
        held = marks.get(feature.id)
        if held is None:
            return None
        reads, writes, made = held
        bodies = set(reads) | set(writes) | set(made)
        for dep in feature.depends_on():
            bodies |= touched.get(dep, set())
        touched[feature.id] = bodies
        names = sorted(bodies)
        for name in names[1:]:
            a, b = find(names[0]), find(name)
            if a != b:
                parent[b] = a
        for name in names[:1]:
            find(name)
    roots: Dict[str, List[int]] = {}
    shared: List[int] = []
    for feature in live:
        bodies = touched[feature.id]
        if not bodies:
            shared.append(feature.id)
            continue
        roots.setdefault(find(next(iter(bodies))), []).append(feature.id)
    costs = document._costs

    def cost(ids):
        return sum(costs.get(i, 0.0) for i in ids)

    sets = sorted(roots.values(), key=cost, reverse=True)
    if len(sets) < 2 or cost(sets[1]) < GROUP_MIN or most < 2:
        return None
    # as many groups as there are cores to spare, the dearest first, each
    # set to the cheapest group so far
    bins: List[List[int]] = [[] for _ in range(min(most, len(sets)))]
    for ids in sets:
        min(bins, key=cost).extend(ids)
    bins = [b for b in bins if b]
    if len(bins) < 2:
        return None
    return bins, shared


class _Built:
    """What the rebuild held after one feature: enough to carry on from."""

    __slots__ = ("bodies", "sketches", "planes", "axes", "points", "tools",
                 "edge_ops", "tool_bodies", "curves", "log", "error", "tags",
                 "tool_tags", "quilts", "made", "fits")

    @classmethod
    def take(cls, ctx: BuildContext, error: str) -> "_Built":
        built = cls()
        # the bodies by name and shape, not the Body objects: a later
        # feature changes a body in place, and this has to stay as it was
        built.bodies = [(b.name, b.shape) for b in ctx.bodies]
        built.made = {b.name: b.made for b in ctx.bodies}
        built.quilts = [(b.name, b.shape, b.tags) for b in ctx.quilts]
        # which feature made which face, beside the shape it is for
        built.tags = {b.name: b.tags for b in ctx.bodies
                      if b.tags is not None}
        built.tool_tags = dict(ctx.tool_tags)
        built.sketches = dict(ctx.sketches)
        built.planes = dict(ctx.planes)
        built.axes = dict(ctx.axes)
        built.points = dict(getattr(ctx, "points", {}))
        built.tools = dict(ctx.tools)
        built.edge_ops = dict(ctx.edge_ops)
        built.tool_bodies = dict(ctx.tool_bodies)
        built.curves = dict(ctx.curves)
        built.log = list(ctx.log)
        built.error = error
        built.fits = None       # the size offered with that error, if any
        return built

    def restore(self, ctx: BuildContext,
                live: Optional[Dict[int, Any]] = None) -> None:
        ctx.bodies = [Body(name, shape, self.tags.get(name),
                           self.made.get(name, 0))
                      for name, shape in self.bodies]
        ctx.quilts = [Body(*held) for held in self.quilts]
        ctx.tool_tags = dict(self.tool_tags)
        ctx.settle()
        # A sketch is a live object that every build solves in place, and
        # the feature that owns it is not always the object this was kept
        # from (undo and a state change load the part again). What was
        # kept can therefore hold another state's solution: a diameter 8
        # solved over a result that was made at 6. The sketch a feature
        # holds now matches the fingerprint that was found (its solved
        # geometry is part of the fingerprint), so that is the one handed
        # on, and a later feature that has to build reads it.
        ctx.sketches = dict(self.sketches)
        if live:
            for sid in ctx.sketches:
                if sid in live:
                    ctx.sketches[sid] = live[sid]
        ctx.planes = dict(self.planes)
        ctx.axes = dict(self.axes)
        ctx.points = dict(getattr(self, "points", {}) or {"O": (0.0, 0.0,
                                                                0.0)})
        ctx.tools = dict(self.tools)
        ctx.edge_ops = dict(self.edge_ops)
        ctx.tool_bodies = dict(self.tool_bodies)
        ctx.curves = dict(self.curves)
        ctx.log = list(self.log)


@dataclass
class RebuildReport:
    ok: bool = True
    errors: List[Tuple[int, str]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration: float = 0.0
    feature_count: int = 0
    # each requirement of the document as this rebuild left it
    requirements: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def message(self) -> str:
        if self.errors:
            return "%d feature(s) failed - %s" % (len(self.errors),
                                                  self.errors[0][1])
        if self.warnings:
            return self.warnings[0]
        return "Rebuilt %d feature(s) in %.0f ms" % (self.feature_count,
                                                     self.duration * 1000)


class Document:
    """One part file."""

    def __init__(self) -> None:
        # the last parameter scope worked out, and from what; see
        # modelparams.evaluate_document
        self._param_cache: Dict[str, Any] = {}
        self.params = ParameterTable()
        # user parameters are worked out together with the model ones
        self.params.bind(self._resolve_parameters)
        self.features: List[Feature] = []
        self.shape: Optional[TopoDS_Shape] = None
        # a part may hold more than one solid; ``shape`` is all of them
        # together, which is what everything downstream still wants
        self.bodies: List[Any] = []
        # its surfaces, each a Body whose shape shuts nothing in; they are
        # drawn and picked, and have no mass
        self.quilts: List[Any] = []
        self.planes: Dict[str, Any] = dict(STANDARD_PLANES)
        self.axes: Dict[str, Any] = dict(STANDARD_AXES)
        # the part's work points by name, from the last rebuild (GitHub #59)
        self.work_points: Dict[str, Any] = {}
        self.path: str = ""
        # planes the user has switched off in the browser, by name; the three
        # origin planes start visible on a new part
        self.hidden_planes: set = set()
        # solid bodies put out of sight from the tree, by name; saved with
        # the part, as Inventor keeps them
        self.hidden_bodies: set = set()
        # sketches hidden or shown by hand, by feature id: kept in the part,
        # as Inventor keeps them, so an assembly shows what the part does
        self.hidden_sketches: set = set()
        self.shown_sketches: set = set()
        # hidden sketches whose construction lines stay on show
        self.shown_construction: set = set()
        # What a solid is called on screen, by the name the part knows it
        # by.  Features, visibility and everything else hold the solid by
        # that name, which never changes, so renaming one breaks nothing
        # that uses it (asked for on Reddit: in Inventor it does).
        self.solid_labels: Dict[str, str] = {}
        # section views kept by name (core/sections.py)
        self.section_views: Dict[str, Any] = {}
        # Inventor's named entities: a face, edge or corner given a name,
        # held by its reference so it is found again after every rebuild.
        # Rules read them by name, and assembly constraints follow a name
        # into the part rather than a face that may since have moved.
        self.named_entities: Dict[str, Any] = {}
        # dimensions and hole notes on the model itself (annotations.py)
        self.annotations: List[Any] = []
        self.annotations_visible = True
        # a standard part from Place from Library: which family, size and
        # length it was made as (standard_parts.py), for Change Size
        self.standard_part: Dict[str, Any] = {}
        # once a body exists the origin planes have done their job, so they
        # are put away automatically - but only ever once, so a user who
        # turns them back on keeps them
        self.origin_autohidden = False
        self.units = "mm"
        self.doc_type = fileformat.PART
        self.created = fileformat.now()
        self.material = "Generic"
        # Title, PartNumber, Designer, Description, Revision, Company: what
        # a title block and a parts list ask of a part.  A new one is
        # stamped with whoever is at the keyboard; a loaded one keeps
        # whatever its file says, because who drew it is a fact about the
        # part and not about the machine it was opened on.
        self.properties: Dict[str, str] = prefs.prefs().stamp({})
        # icLogic: rules belonging to this document.  They never run until
        # the document is trusted, and trust is not something a file can
        # carry in from somewhere else.
        self.rules = RuleSet()
        # what the part has to be, checked on every rebuild; see
        # core/requirements.py
        self.requirements = RequirementSet()
        # Primary, and any other variations of this part; see modelstates
        self.model_states = modelstates.ModelStates()
        # "" means "whatever the material comes in", which is what somebody
        # means when they pick a material and nothing else.  Setting it is
        # an override, and it changes not one gram.
        self.appearance = ""
        # a colour of its own per solid, by body name ("#c0392b"): a
        # multi-material print's filaments, and the colours a STEP or 3MF
        # carries out
        self.body_colours: Dict[str, str] = {}
        # what a solid is to the slicer, by name (printareas): an infill
        # area, a support blocker, or plastic with an infill of its own
        self.print_areas: Dict[str, Dict[str, Any]] = {}
        # tolerance stack-ups worked out on this part (core/stackup.py)
        self.stackups: List[Dict[str, Any]] = []
        # static studies, see simulation/study.py
        self.studies: List[Dict[str, Any]] = []
        # what people say about it, pinned to its faces (core/comments.py)
        self.comments: List[Any] = []
        # an appearance of its own per solid, by body name, textures and
        # all: what Save Copy As Part keeps of each component's look
        self.body_appearances: Dict[str, str] = {}
        self.face_appearances = []
        # appearances this file came with (materials.carried)
        self.own_looks: Dict[str, Any] = {}
        # geometry kept inside this file, by key: the bodies of Stored Body
        # features (binary BREP bytes)
        self.stored: Dict[str, bytes] = {}
        # the places this part connects that it names itself, "shaft",
        # "mount": see ports.py.  Others are found on the body.
        self.ports: List[Any] = []
        # room a cable or a connector needs, kept clear in an assembly:
        # {"name", "min": [x, y, z], "max": [x, y, z]} in the part's own
        # coordinates (asmtools.keepout_clashes)
        self.keepouts: List[Dict[str, Any]] = []
        # tolerances by parameter name, user or model: "±0.1", "H7"
        self.tolerances: Dict[str, str] = {}
        # which face is Front, and where Home is: Inventor keeps both in
        # the document, so a part opens the way it was set up
        self.view = ViewSetup()
        # Sheet Metal Defaults, for a part converted to sheet metal; None
        # for an ordinary part.  See core/sheetmetal.py
        self.sheet_metal = None
        # 3D milling setups, as dicts (core/cam3d.Setup): kept with the
        # part, so they go wherever it goes
        self.machining: List[Dict[str, Any]] = []
        self._density_override = None
        self.modified = False
        self.rollback_index: Optional[int] = None
        self._next_id = 1
        self._undo: List[str] = []
        self._redo: List[str] = []
        self.last_report = RebuildReport()
        # what each feature built last time, and from what; see rebuild()
        self._built: Dict[int, List[Tuple[str, "_Built"]]] = {}
        # how long each feature took to build, last time it was built, which
        # is how a rebuild knows in advance whether it will be slow
        self._costs: Dict[int, float] = {}
        self._built_now: List[int] = []
        # a rebuild done in a worker: see rebuild() and apply_remote()
        import uuid
        self.remote_key = uuid.uuid4().hex
        self._remote_shapes: Dict[str, TopoDS_Shape] = {}
        self._remote_recent: List[List[str]] = []
        # pictures shown on sketches, PNG bytes by hash; see add_image
        self.images: Dict[str, bytes] = {}
        # which bodies each feature read and changed when it last built,
        # and the bodies it made, by name: (reads, writes, made).  What
        # says which bodies can be previewed apart; see preview_requests()
        self._footprints: Dict[int, Tuple[List[str], List[str],
                                          List[str]]] = {}
        # a worker building some of the bodies names the ones it makes as
        # the whole build did: feature id -> names
        self._forced_names: Dict[int, List[str]] = {}
        # rebuilds of nearby parameter values done on spare cores while a
        # icLogic form is open; see ahead.BuildAhead
        self.ahead = None
        # what came off the disk without the regions' bounds: learned from
        # when something is about to change, not on every open
        self._unlearned: Optional[BuildContext] = None
        self._chain: Optional[str] = None
        # the finished shape its file came with, until it is asked for
        self._finished: Optional[bytes] = None
        # what its 3D sketches solved to; None when a worker built it
        self._curves: Optional[Dict[int, Any]] = {}
        self._applied_chain: Optional[str] = None
        self._named_for: Optional[str] = None
        self._rebuilding = False
        self._again = False
        self._sketch_cache: Dict[int, Sketch] = {}
        # set when the document came from an older schema, so the UI can say so
        self.migrated_from: Optional[int] = None
        self.thumbnail: Optional[bytes] = None

    # -- identity -----------------------------------------------------------

    @property
    def title(self) -> str:
        if self.path:
            return os.path.splitext(os.path.basename(self.path))[0]
        # what whoever made it called it, until it has a file
        return getattr(self, "called", "") or "Part%d" % getattr(
            self, "untitled", 1)

    def new_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    def unique_name(self, base: str) -> str:
        existing = {f.name for f in self.features}
        if base not in existing:
            return base
        i = 1
        while "%s%d" % (base, i) in existing:
            i += 1
        return "%s%d" % (base, i)

    # -- feature management -------------------------------------------------

    def add_feature(self, feature: Feature, index: Optional[int] = None) -> Feature:
        feature.id = feature.id or self.new_id()
        feature.name = self.unique_name(feature.name)
        # a new feature always lands above the End of Part, so it is built
        # and seen, never parked below the marker where nothing happens
        rolled = self.rollback_index
        if index is None and rolled is not None:
            index = rolled
        if index is None:
            self.features.append(feature)
        else:
            self.features.insert(index, feature)
            if rolled is not None and index <= rolled:
                self.rollback_index = rolled + 1
        modelparams.assign_names(self)
        self.modified = True
        return feature

    def preview_parts(self, feature_id: int) -> Optional[Dict[str, Any]]:
        """What a feature dialog's preview shows, from the last rebuild.

        The bodies just before the feature and just after it, by name, and
        the tool it applied with its operation, if it applied one.  None
        when the rebuild kept nothing to tell them apart by.
        """
        index = self.index_of(feature_id)
        held = self._built.get(feature_id)
        if index < 0 or not held:
            return None
        after = held[0][1]
        before: List[Tuple[str, Any]] = []
        quilts: List[Tuple[str, Any]] = []
        for earlier in reversed(self.features[:index]):
            if earlier.suppressed:
                continue
            kept = self._built.get(earlier.id)
            if not kept:
                return None
            before = list(kept[0][1].bodies)
            quilts = [q[:2] for q in kept[0][1].quilts]
            break
        return {"before": [(n, s) for n, s in before if kernel.is_valid(s)],
                "after": [(n, s) for n, s in after.bodies
                          if kernel.is_valid(s)],
                "quilts_before": quilts,
                "quilts_after": [q[:2] for q in after.quilts],
                "tool": after.tools.get(feature_id)}

    def _state_before(self, feature_id: Optional[int]):
        """What the last rebuild kept just before a feature: its bodies,
        tools and the rest, or None when nothing was kept."""
        index = (self.index_of(feature_id) if feature_id is not None
                 else len(self.features))
        if index < 0:
            index = len(self.features)
        for earlier in reversed(self.features[:index]):
            held = self._built.get(earlier.id)
            if held:
                return held[0][1]
        return None

    def solid_of(self, shape, before_id: Optional[int] = None
                 ) -> Optional[str]:
        """Which solid a picked face, edge or point belongs to, by name."""
        state = self._state_before(before_id)
        bodies = (state.bodies if state is not None
                  else [(b.name, b.shape) for b in self.bodies])
        for kind in (kernel.solids, kernel.faces, kernel.edges):
            for name, body in bodies:
                if not kernel.is_valid(body):
                    continue
                try:
                    if any(candidate.IsSame(shape)
                           for candidate in kind(body)):
                        return name
                except Exception:
                    continue
        # Not one of theirs: picked off what the feature itself made, a
        # half of a solid a Split on screen has already cut. Whichever
        # solid its corners and middle lie on is the one it came from.
        try:
            probes = [kernel.vertex_point(v) for v in kernel.vertices(shape)]
            probes.append(kernel.centre_of_mass(shape))
        except Exception:
            return None
        best, score = None, 0
        for name, body in bodies:
            if not kernel.is_valid(body):
                continue
            hits = sum(1 for p in probes
                       if kernel.distance_to_point(body, p) < 1e-5
                       or kernel.point_inside(body, p))
            if hits > score:
                best, score = name, hits
        return best

    def _quilts_before(self, before_id: Optional[int]):
        state = self._state_before(before_id)
        return ([q[:2] for q in state.quilts] if state is not None
                else [(q.name, q.shape) for q in self.quilts])

    def quilts_before(self, feature_id: Optional[int]) -> List[str]:
        """The surfaces there are just before a feature, by name."""
        return [n for n, s in self._quilts_before(feature_id)
                if kernel.is_valid(s)]

    def quilt_of(self, shape, before_id: Optional[int] = None
                 ) -> Optional[str]:
        """Which surface a picked face or edge belongs to, by name."""
        for name, held in self._quilts_before(before_id):
            for pool in (kernel.faces, kernel.edges):
                if any(c.IsSame(shape) for c in pool(held)):
                    return name
        return None

    def solid_shapes(self, names, before_id: Optional[int] = None) -> list:
        """The solids by those names as they are just before a feature."""
        state = self._state_before(before_id)
        bodies = (state.bodies if state is not None
                  else [(b.name, b.shape) for b in self.bodies])
        wanted = set(names)
        return [body for name, body in bodies if name in wanted]

    def feature_of_face(self, face, before_id: Optional[int] = None
                        ) -> Optional[int]:
        """The feature that made a picked face, the latest one that could
        have: the face lies on the solid that feature added or cut away.

        How a click on the model picks a feature, as it does in Inventor.
        Fillets and chamfers leave no such solid, so they are picked in the
        tree instead.
        """
        state = self._state_before(before_id)
        if state is None:
            return None
        point = kernel.point_on_face(face)
        if point is None:
            return None
        found = None
        for feature_id, entry in state.tools.items():
            tool = entry[0] if isinstance(entry, tuple) else entry
            if not kernel.is_valid(tool):
                continue
            if kernel.distance_to_point(tool, point) < 1e-4:
                if found is None or (self.index_of(feature_id)
                                     > self.index_of(found)):
                    found = feature_id
        return found

    def feature_faces(self, feature_id: int) -> list:
        """The faces of the finished part that a feature made: those its
        added or cut away solid lies on, where no later feature's does.
        How a feature hovered in the model tree lights up on the model, as
        it does in Inventor (GitHub #31).  Worked out once per rebuild."""
        shape = self.visible_shape() if hasattr(self, "visible_shape") \
            else self.shape
        if shape is None:
            return []
        key = (id(shape), id(self._built))
        cache = getattr(self, "_face_owner_cache", None)
        if cache is None or cache[0] != key:
            owners = {}
            state = self._state_before(None)
            tools = []
            if state is not None:
                for fid, entry in state.tools.items():
                    tool = entry[0] if isinstance(entry, tuple) else entry
                    if tool is not None and kernel.is_valid(tool):
                        tools.append((self.index_of(fid), fid, tool))
            tools.sort(key=lambda x: -x[0])          # the latest first
            # A face the part still has exactly as a feature's solid made
            # it is that feature's, found at once.  An imported mesh is
            # all such faces, tens of thousands of them, and measuring
            # each against every solid instead took minutes, the window
            # frozen the first time the pointer crossed it.
            made = {}
            for _i, fid, tool in tools:
                for face in kernel.faces(tool):
                    made.setdefault(hash(face), []).append((face, fid))
            from . import provenance
            bodies = [b.shape for b in getattr(self, "bodies", [])
                      if b.shape is not None] or [shape]
            # past this many faces left to place by measuring, they are
            # left unplaced rather than the window held up
            budget = 3000
            for body in bodies:
                for face in kernel.faces(body):
                    same = next((fid for other, fid in made.get(
                        hash(face), []) if other.IsSame(face)), None)
                    if same is not None:
                        owners.setdefault(same, []).append(face)
                        continue
                    # the roles the rebuild gave it name the features that
                    # made it: the latest of them is its owner
                    fids = []
                    for role in provenance.roles_of(body, face):
                        try:
                            fids.append(provenance.split_role(role)[0])
                        except ValueError:
                            pass
                    fids = [f for f in fids if self.index_of(f) >= 0]
                    if fids:
                        owner = max(fids, key=self.index_of)
                        owners.setdefault(owner, []).append(face)
                        continue
                    # else the solid it added or cut away that it lies on
                    budget -= 1
                    if budget < 0:
                        continue
                    point = kernel.point_on_face(face)
                    if point is None:
                        continue
                    found = None
                    for _i, fid, tool in tools:
                        if kernel.distance_to_point(tool, point) < 1e-4:
                            found = fid
                            break
                    if found is None:
                        # else the feature from which on the part's
                        # surface has passed through it: a flange's wall
                        found = self._surface_since(point)
                    if found is not None:
                        owners.setdefault(found, []).append(face)
            cache = (key, owners)
            self._face_owner_cache = cache
        return list(cache[1].get(feature_id, []))

    def feature_owning(self, face) -> Optional[int]:
        """The feature that made a face of the finished part (see
        feature_faces), or None."""
        if face is None:
            return None
        if getattr(self, "_face_owner_cache", None) is None:
            self.feature_faces(-1)
        else:
            self.feature_faces(-1)       # brought up to date if stale
        for fid, faces in self._face_owner_cache[1].items():
            if any(f.IsSame(face) for f in faces):
                return fid
        return None

    def _surface_since(self, point) -> Optional[int]:
        """The feature from which on the part's surface has passed through
        ``point``, after every feature since: the one that made it."""
        skins = getattr(self, "_skins", None)
        if skins is None or skins[0] is not self._built:
            listed = []
            for feature in self.features:
                held = self._built.get(feature.id)
                if not held:
                    continue
                faces = []
                for _name, body in held[0][1].bodies:
                    if body is not None and kernel.is_valid(body):
                        faces.extend(kernel.faces(body))
                listed.append((feature.id, kernel.compound(faces)
                               if faces else None))
            skins = (self._built, listed)
            self._skins = skins
        owner = None
        for fid, skin in reversed(skins[1]):
            if skin is None or kernel.distance_to_point(skin, point) > 1e-4:
                break
            owner = fid
        return owner

    # -- named entities -------------------------------------------------

    NAME_KINDS = {"face": "face", "edge": "edge", "vertex": "vertex"}

    def assign_name(self, name: str, shape) -> None:
        """Assign Name: call a face, edge or corner of the part ``name``.
        A name already in use moves to the new one, as in Inventor."""
        from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
        from .naming import RefSet
        import re
        name = name.strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_ .-]*$", name):
            raise ValueError("a name starts with a letter and holds "
                             "letters, digits, spaces, dots and dashes")
        kind = {TopAbs_FACE: "face", TopAbs_EDGE: "edge",
                TopAbs_VERTEX: "vertex"}.get(shape.ShapeType())
        if kind is None:
            raise ValueError("only a face, an edge or a corner takes a name")
        if self.shape is None:
            raise ValueError("there is no body yet")
        refs = RefSet()
        refs.capture_from(self.shape, kind, [shape])
        if not len(refs):
            raise ValueError("that is not part of the body")
        for other, held in list(self.named_entities.items()):
            if other != name and held.resolve_all(self.shape)[0] and \
                    held.resolve_all(self.shape)[0][0].IsSame(shape):
                del self.named_entities[other]       # one name each
        self.named_entities[name] = refs
        self.modified = True

    def remove_name(self, name: str) -> None:
        if self.named_entities.pop(name, None) is not None:
            self.modified = True

    def named(self, name: str):
        """The face, edge or corner called ``name``, as the body is now;
        None when it is gone."""
        refs = self.named_entities.get(name)
        if refs is None or self.shape is None:
            return None
        found = refs.resolve_all(self.shape)[0]
        return found[0] if found else None

    def name_of(self, shape) -> str:
        """The name given to this face, edge or corner, or ""."""
        if shape is None:
            return ""
        for name in self.named_entities:
            found = self.named(name)
            if found is not None and found.IsSame(shape):
                return name
        return ""

    def sketch_consumers(self) -> Dict[int, int]:
        """sketch feature id -> the first feature that uses it."""
        sketch_ids = {f.id for f in self.sketch_features()
                      + self.curve_features()}
        out: Dict[int, int] = {}
        for feature in self.features:
            if feature.id in sketch_ids:
                continue
            for dependency in feature.depends_on():
                if dependency in sketch_ids and dependency not in out:
                    out[dependency] = feature.id
        return out

    def sketch_visible(self, feature_id: int) -> bool:
        """Whether a sketch shows: hidden or shown by hand, or else shown
        unless a feature used it (and it is not shared)."""
        if feature_id in self.hidden_sketches:
            return False
        if feature_id in self.shown_sketches:
            return True
        feature = self.feature(feature_id)
        if feature is None:
            return False
        if feature_id not in self.sketch_consumers():
            return True
        if getattr(feature, "shared", False):
            return True
        sketch_ids = {f.id for f in self.sketch_features()
                      + self.curve_features()}
        users = sum(1 for f in self.features
                    if f.id not in sketch_ids and feature_id in f.depends_on())
        return users > 1

    def visible_sketches(self) -> List[Any]:
        """The sketch features that show, in the part and wherever it is
        placed."""
        return [f for f in self.sketch_features()
                if not f.suppressed and self.sketch_visible(f.id)]

    def _screw_key(self) -> str:
        """What the material does to a screw's hole: a filament's own
        allowance, and none in a metal. "" with no such hole."""
        from .holes import SCREW_TYPES
        if not any(getattr(f, "hole_type", "") in SCREW_TYPES
                   for f in self.features):
            return ""
        made_of = materials.library().material(self.material)
        return "%g|%s" % (getattr(made_of, "hole_offset", 0.0),
                          made_of.category == "Metal")

    def _sheet_key(self) -> str:
        """What of Sheet Metal Defaults a feature's result depends on that
        is not in the feature: the K-factor."""
        sheet = getattr(self, "sheet_metal", None)
        if sheet is None:
            return ""
        gap = self._sheet_gap()
        return sheet.k_factor if gap is None \
            else "%s|%.9g" % (sheet.k_factor, gap)

    def _sheet_gap(self) -> Optional[float]:
        """The rules' corner gap, where it is not the sheet's thickness."""
        from .params import ExpressionError, evaluate
        sheet = getattr(self, "sheet_metal", None)
        if sheet is None or sheet.gap.strip() in ("", "Thickness"):
            return None
        try:
            return max(0.0, float(evaluate(sheet.gap,
                                           self.parameter_scope())))
        except (ExpressionError, ValueError):
            return None

    def solid_label(self, name: str) -> str:
        """What a solid is called on screen: the name it was given here,
        or, derived, in the part it comes from."""
        if name in self.solid_labels:
            return self.solid_labels[name]
        for f in self.features:
            if f.type_name == "derive" and not f.suppressed:
                label = f.label_for(name)
                if label and label not in self.solid_labels.values() \
                        and all(b.name != label for b in self.bodies):
                    return label
        return name

    def rename_solid(self, name: str, label: str) -> None:
        """Rename a solid on screen.  The part goes on knowing it by the
        name it was made with, so every feature that works on it, its
        visibility and anything else that holds it carry on as they were.
        """
        label = label.strip()
        if not label:
            raise ValueError("a solid needs a name")
        shown = {self.solid_label(b.name): b.name for b in self.bodies}
        if label in shown and shown[label] != name:
            raise ValueError("there is already a solid called %s" % label)
        others = {b.name for b in self.bodies} - {name}
        if label in others:
            raise ValueError("there is already a solid called %s" % label)
        if label == name:
            self.solid_labels.pop(name, None)
        else:
            self.solid_labels[name] = label
        self.modified = True

    def bodies_before(self, feature_id: int) -> List[str]:
        """The solids there are just before a feature, by name, in order.

        What a feature's Solids choice and a body pattern offer: the
        bodies it could work on, not ones made further down the tree.
        Read from what the last rebuild kept of the feature before it.
        """
        index = self.index_of(feature_id)
        if index < 0:
            return [b.name for b in self.bodies if b.valid]
        for earlier in reversed(self.features[:index]):
            held = self._built.get(earlier.id)
            if held:
                return [name for name, shape in held[0][1].bodies
                        if kernel.is_valid(shape)]
            if not earlier.suppressed:
                break
        if index == 0:
            return []
        # nothing kept to read it from: what the part has now will do
        return [b.name for b in self.bodies if b.valid]

    # -- parameters ---------------------------------------------------------

    def _resolve_parameters(self) -> Dict[str, float]:
        """Work out every parameter, user and model, in one go.

        The user parameters' values and errors are written back onto them,
        so the table and the rules read the same answer the rebuild uses.
        """
        scope, errors, _model = modelparams.evaluate_document(
            self, self._param_cache)
        for param in self.params:
            param.error = errors.get(param.name, "")
            param.value = 0.0 if param.error else scope.get(param.name, 0.0)
        return scope

    def parameter_scope(self) -> Dict[str, float]:
        """Every parameter's value by name: what an expression can read."""
        return self._resolve_parameters()

    def model_parameters(self) -> List["modelparams.ModelParam"]:
        """Every dimension and feature value, named and worked out."""
        return modelparams.evaluate_document(self, self._param_cache)[2]

    def parameter_view(self) -> "modelparams.ParameterView":
        return modelparams.ParameterView(self)

    def set_parameter(self, name: str, expression: str) -> None:
        """Write an expression into any parameter, user or model."""
        modelparams.set_expression(self, name, expression)
        # the user parameters' values and errors may read it
        self.params.evaluate_all()
        self.modified = True

    def rename_parameter(self, old: str, new: str) -> None:
        modelparams.rename(self, old, new)
        if old in self.tolerances:
            self.tolerances[new] = self.tolerances.pop(old)
        self.params.evaluate_all()
        self.modified = True

    def set_tolerance(self, name: str, text: str) -> None:
        """A parameter's tolerance: "±0.1", "+0.2/-0.1", "H7"; "" none.
        Checked against its value, so a class it has no number for is
        refused here, not on a drawing later."""
        from . import tolerance
        text = str(text or "").strip()
        if not text:
            self.tolerances.pop(name, None)
            self.modified = True
            return
        value = self.parameter_scope().get(name)
        if value is None:
            raise ValueError("there is no parameter called %r" % name)
        tolerance.parse(text, abs(value) or 1.0)
        self.tolerances[name] = text
        self.modified = True

    def tolerance_limits(self, name: str):
        """A parameter's smallest and largest size, its tolerance on its
        value; both the value when it has none."""
        from . import tolerance
        value = self.parameter_scope().get(name)
        if value is None:
            raise ValueError("there is no parameter called %r" % name)
        return tolerance.limits(value, self.tolerances.get(name, ""))

    def remove_feature(self, feature_id: int) -> None:
        index = self.index_of(feature_id)
        self.features = [f for f in self.features if f.id != feature_id]
        # the marker stays under the same feature it was under
        if (self.rollback_index is not None
                and 0 <= index < self.rollback_index):
            self.rollback_index -= 1
        # drop references from patterns / mirrors that pointed at it
        for f in self.features:
            parents = getattr(f, "parents", None)
            if isinstance(parents, list) and feature_id in parents:
                parents.remove(feature_id)
        self.modified = True

    def feature(self, feature_id: int) -> Optional[Feature]:
        for f in self.features:
            if f.id == feature_id:
                return f
        return None

    def index_of(self, feature_id: int) -> int:
        for i, f in enumerate(self.features):
            if f.id == feature_id:
                return i
        return -1

    def move_feature(self, feature_id: int, delta: int) -> bool:
        i = self.index_of(feature_id)
        if i < 0:
            return False
        j = max(0, min(len(self.features) - 1, i + delta))
        if i == j:
            return False
        self.features.insert(j, self.features.pop(i))
        self.modified = True
        return True

    def move_blocked(self, feature_id: int, delta: int) -> str:
        """Why a feature cannot go ``delta`` places along the tree, or ""
        when it can: it may not go above anything it is made from, nor
        below anything made from it (GitHub #54)."""
        i = self.index_of(feature_id)
        if i < 0:
            return "it is not in the tree"
        j = max(0, min(len(self.features) - 1, i + delta))
        moved = self.features[i]
        try:
            needs = set(moved.depends_on())
        except Exception:                                   # noqa: BLE001
            needs = set()
        if j < i:
            passed = self.features[j:i]
            for other in passed:
                if other.id in needs:
                    return "%s is made from %s, so it stays below it" % (
                        moved.name, other.name)
        elif j > i:
            passed = self.features[i + 1:j + 1]
            for other in passed:
                try:
                    if feature_id in other.depends_on():
                        return "%s is made from %s, so %s stays above " \
                               "it" % (other.name, moved.name, moved.name)
                except Exception:                           # noqa: BLE001
                    continue
        return ""

    def curve_features(self) -> List[Any]:
        """The 3D sketches."""
        return [f for f in self.features if f.type_name == "sketch3d"]

    def sketch_features(self) -> List[SketchFeature]:
        return [f for f in self.features if isinstance(f, SketchFeature)]

    def sketch(self, feature_id: int) -> Optional[Sketch]:
        f = self.feature(feature_id)
        return f.sketch if isinstance(f, SketchFeature) else None

    def wall_dependents(self, step):
        """Later picks may belong to a changed body even without a direct link."""
        if step.thin_version != 1 or not (step.thin or step.fit not in ("0", "")):
            return []
        at = next((i for i, f in enumerate(self.features) if f is step), None)
        if at is None or self._wall_stays(step, at):
            return []
        return [f for f in self.features[at + 1:] if naming.has_picks(f.to_dict())]

    def _wall_stays(self, step, at) -> bool:
        """Whether the last build found this older wall or fit the same as
        it is made now: then no pick on it moves. A step that was not
        built, or failed, is not known to."""
        report = self.last_report
        if (report is None or at >= report.feature_count or step.error
                or step.suppressed or step.suppress_if):
            return False
        # Names may contain ": ". Ignore only warnings positively
        # attributed to another feature, never a matching name prefix.
        others = {f.name for f in self.features if f.name != step.name}
        return not any("was built differently by an older version" in w
                       and w.rpartition(": This ")[0] not in others
                       for w in report.warnings)

    def _wall_warnings(self, report):
        for step in self.features:
            if step.check_wall:
                message = "%s: Check this step: the wall before it was rebuilt" % step.name
                if message not in report.warnings:
                    report.warnings.append(message)

    def upgrade_wall(self, step):
        # Called before the first preview, while the old picks are still intact.
        for later in self.wall_dependents(step):
            later.check_wall = True
        step.thin_version = 2

    def dependents_of(self, feature_id: int) -> List[Feature]:
        """Features that would break if ``feature_id`` disappeared."""
        return [f for f in self.features if feature_id in f.depends_on()]

    # -- rebuild ------------------------------------------------------------

    def rebuild(self) -> RebuildReport:
        """Bring the body up to date with the tree, and check the
        requirements against what it became."""
        from . import paramlink
        paramlink.refresh(self)
        report = self._rebuild_tree()
        self._wall_warnings(report)
        if self.face_appearances:
            from . import facepaint
            for name in facepaint.resolve(self)[1]:
                message = "Face not found for appearance: %s" % name
                if message not in report.warnings:
                    report.warnings.append(message)
        for problem in paramlink.problems(self):
            if problem not in report.warnings:
                report.warnings.append(problem)
        if getattr(self, "_checking", False):
            # a requirement's reference being resolved rebuilt the part
            # (to read a sketch, say): that is not a new check
            return report
        if self.requirements:
            from . import requirements
            self._checking = True
            try:
                report.requirements = requirements.check(self)
            except Exception as exc:                        # noqa: BLE001
                report.requirements = [{"name": "?", "pass": False,
                                        "text": "requirements: %s" % exc}]
            finally:
                self._checking = False
            # a rebuild inside the check left its own report behind
            self.last_report = report
        else:
            report.requirements = []
        return report

    def _suppressed_by_rule(self, feature, ctx) -> bool:
        """Whether a feature's suppress_if holds for the parameters now. A
        condition that cannot be worked out leaves the feature in, and says
        so on it."""
        rule = getattr(feature, "suppress_if", "")
        if not rule:
            return False
        try:
            return bool(ctx.evaluate(rule, "%s suppress if" % feature.name))
        except Exception as exc:                     # noqa: BLE001
            feature.error = "suppress if %r: %s" % (rule, exc)
            return False

    def _rebuild_tree(self) -> RebuildReport:
        """Bring the body up to date with the tree.

        Where the work is done depends on how much of it there is. A
        rebuild that will take a moment is done here, as it always was. One
        that will take longer is handed to a worker when the window has
        installed one (REMOTE), and the window goes on drawing, orbiting
        and taking slider drags while it waits. Asked for again while that
        is under way, which a slider does, the request is remembered and
        answered once with whatever the tree is by then, rather than
        queued up behind itself.
        """
        if self._rebuilding:
            self._again = True
            return self.last_report
        # every dimension and every feature value gets its own name before
        # anything reads one, however the feature arrived
        modelparams.assign_names(self)
        while True:
            walked = None
            if self._applied_chain is not None and REUSE_RESULTS:
                walked = self._walk()
                if walked[0] == self._applied_chain:
                    # What a worker last sent is still the answer: all that
                    # changed since is something no feature reads, like the
                    # description a rule writes after every rebuild. Built
                    # here instead, it would be built from nothing.
                    return self._unchanged()
            ahead = self.ahead if REUSE_RESULTS else None
            if ahead is not None:
                # built already, on a core with nothing else to do, because
                # a slider was heading this way
                report = ahead.take(self)
                if report is not None:
                    return report
            remote = REMOTE
            report = None
            if remote is not None and REUSE_RESULTS:
                # On a cold multi-body build that can fan out across multiple
                # workers in parallel, run _rebuild_here() (which uses WAIT to
                # keep the UI live while fanning out across all workers) rather
                # than shipping the whole tree to a single serial worker.
                use_parallel_here = False
                if (not self._built
                        and os.environ.get("INVENTCRAFT_NO_WORKERS") != "1"):
                    from . import compute, workers
                    if workers.is_enabled():
                        lim = (len(self.features)
                               if self.rollback_index is None
                               else self.rollback_index)
                        if compute.independent_body_branches(self, lim) is not None:
                            use_parallel_here = True
                if not use_parallel_here:
                    cost = (walked or self._walk())[1]
                    if cost >= REMOTE_AFTER or (ahead is not None
                                                and ahead.holds(self)):
                        self._again = False
                        self._rebuilding = True
                        try:
                            report = remote(self)
                        except Exception:
                            report = None
                        finally:
                            self._rebuilding = False
            if report is None:
                # Built here, but guarded all the same: a build here can
                # wait for a worker too, a file being translated say, with
                # the window live, and a slider moved meanwhile must not
                # start a second build inside this one.
                self._again = False
                self._rebuilding = True
                try:
                    report = self._rebuild_here()
                finally:
                    self._rebuilding = False
            if not self._again:
                return report
            # something changed while it built: build that too

    def estimate(self) -> float:
        """Roughly how long the next rebuild will take, in seconds.

        The features whose results will be put back cost nothing; the first
        that will not, and everything after it, cost what they took last
        time. A feature never built here yet is guessed small.
        """
        return self._walk()[1]

    def as_built(self) -> bool:
        """Whether what is held is what the tree, and the files it reads,
        would build to now."""
        return self._walk()[0] in (self._chain, self._applied_chain)

    def _walk(self) -> Tuple[Optional[str], float]:
        """The fingerprint of the whole tree as it stands, and the estimate."""
        try:
            scope = self.parameter_scope()
        except Exception:
            return None, 0.0
        from .rules import document_trusted
        base_dir = (os.path.dirname(os.path.abspath(self.path))
                    if self.path else "")
        # the K-factor goes into every sheet metal bend, and lives
        # outside the features, so it starts the chain
        chain = _fingerprint("start", document_trusted(self),
                             self._sheet_key(), self._screw_key())
        limit = (len(self.features) if self.rollback_index is None
                 else self.rollback_index)
        missed = False
        cost = 0.0
        # a feature never built here costs more on a bigger body: a cut
        # through fifteen thousand faces is not a cut through fifty; the
        # faces are counted only when there is such a feature
        unknown = None
        for i, feature in enumerate(self.features[:limit]):
            if feature.suppressed:
                chain = _fingerprint(chain, "suppressed", feature.id)
                continue
            key = _fingerprint(chain, _definition(feature, scope, base_dir))
            if not missed and not any(
                    k == key for k, _b in self._built.get(feature.id, ())):
                missed = True
            if missed:
                if feature.id not in self._costs:
                    if unknown is None:
                        unknown = UNKNOWN_COST + self._weight() * 0.5 / 10000.0
                    # Unbuilt heavy geometry ops (lofts, combines, sweeps,
                    # shells, fillets) cost far more than a datum plane; give
                    # them realistic weights so cold loads offload instead of
                    # freezing the GUI main thread.
                    ftype = getattr(feature, "type_name", "")
                    heavy_guess = {
                        "combine": 0.50,
                        "loft": 0.25,
                        "sweep": 0.25,
                        "shell": 0.20,
                        "fillet": 0.15,
                        "chamfer": 0.10,
                    }.get(ftype, unknown)
                    cost += max(unknown, heavy_guess)
                else:
                    cost += self._costs[feature.id]
            chain = key
        return chain, cost

    def _unchanged(self) -> RebuildReport:
        """The report of a rebuild that had nothing to do."""
        last = self.last_report
        report = RebuildReport(ok=last.ok, errors=list(last.errors),
                               warnings=list(last.warnings), duration=0.0,
                               feature_count=last.feature_count)
        self.last_report = report
        return report

    def change_cost(self, names) -> float:
        """Roughly how long a rebuild takes after these parameters change.

        Everything from the first feature that reads one of them, or reads
        a parameter worked out from one of them, to the end of the tree, at
        what each took last time it was built.
        """
        try:
            scope = self.parameter_scope()
        except Exception:
            return 0.0
        moved = modelparams.dependents(self, names)
        limit = (len(self.features) if self.rollback_index is None
                 else self.rollback_index)
        cost = 0.0
        reached = False
        for feature in self.features[:limit]:
            if feature.suppressed:
                continue
            if not reached:
                reached = bool(moved.intersection(_reads(feature, scope)))
            if reached:
                cost += self._costs.get(feature.id, UNKNOWN_COST)
        return cost

    def _weight(self) -> int:
        """How many faces the body has, measured once per body."""
        shape = self.shape
        if shape is None or shape.IsNull():
            return 0
        held = getattr(self, "_weighed", None)
        if held is not None and held[0].IsEqual(shape):
            return held[1]
        count = len(kernel.faces(shape))
        self._weighed = (shape, count)
        return count

    def _rebuild_here(self) -> RebuildReport:
        start = time.perf_counter()
        self._built_now = []

        ctx = BuildContext(self.parameter_scope())
        # code features run only on a document somebody has trusted, and
        # the file itself has no say in that
        from .rules import document_trusted
        ctx.code_allowed = document_trusted(self)
        ctx.base_dir = (os.path.dirname(os.path.abspath(self.path))
                        if self.path else "")
        ctx.stored = self.stored
        ctx.path = self.path or ""
        try:
            from .materials import library as _materials
            made_of = _materials().material(self.material)
            offset = getattr(made_of, "hole_offset", 0.0)
            ctx.metal = getattr(made_of, "category", "") == "Metal"
            if offset:
                ctx.print_allowance = float(offset)
        except Exception:                               # noqa: BLE001
            pass
        if self.sheet_metal is not None:
            from .params import ExpressionError, evaluate
            try:
                ctx.k_factor = float(evaluate(self.sheet_metal.k_factor,
                                              ctx.scope))
            except (ExpressionError, ValueError):
                pass
            ctx.sheet_gap = self._sheet_gap()
        report = RebuildReport()

        # what <Model.Mass> and the like in this part's sketch text read:
        # the part as built so far, measured once per body
        document = self
        measured: Dict[int, Dict[str, str]] = {}

        def text_values() -> Dict[str, str]:
            shape = ctx.shape
            key = id(shape)
            if key not in measured:
                from .views import model_properties
                measured.clear()
                measured[key] = model_properties(document.path or "", shape,
                                                 document)
            return measured[key]

        kernel.set_text_values(text_values)

        limit = (len(self.features) if self.rollback_index is None
                 else self.rollback_index)

        # Every feature's result is kept with a fingerprint of what made
        # it: the feature as defined, the parameters it reads, and the
        # fingerprint of everything before it. A feature whose fingerprint
        # matches is not built again, its result is put back. So a sketch
        # drawn at the end of a long tree costs the sketch, not the tree,
        # and a hole drilled through a big import is drilled once rather
        # than after every command. The first feature that did change, and
        # everything after it, builds as it always has.
        scope = ctx.scope
        chain = _fingerprint("start", ctx.code_allowed, self._sheet_key(),
                             self._screw_key())
        reuse = REUSE_RESULTS
        live_sketches = {f.id: f.sketch for f in self.features
                         if isinstance(f, SketchFeature)}
        kept: Dict[int, List[Tuple[str, "_Built"]]] = {}

        # A part opened again finds what it was the last time it was built
        # just like this, on disk, and does not build at all: the bodies,
        # its solved sketches, its planes and axes, under the fingerprint
        # of the whole tree.  Only on the first build of a document here,
        # and only a whole tree; after that, edits build as they always do.
        restored = False
        asked = ""
        # a code feature's output is not in the file, so a part with one
        # is built, to have it
        if reuse and not self._built and limit == len(self.features) \
                and RESULTS_ON_DISK and not any(
                    isinstance(f, CodeFeature) for f in self.features):
            final = chain
            for feature in self.features:
                if feature.suppressed:
                    final = _fingerprint(final, "suppressed", feature.id)
                else:
                    final = _fingerprint(final, _definition(
                        feature, scope, ctx.base_dir))
            asked = final
            brought, self._finished = self._finished, None
            if not _results_from_disk(final, ctx):
                from . import finished
                got = finished.unpack(brought, _disk_key(final))
                restored = got is not None and _take_results(
                    got[0], got[1], ctx)
            else:
                restored = True
            if restored:
                chain = final
                self._unlearned = ctx
        if not restored:
            self._learn()

        parallel_done: set = set()
        if (not restored and not self._built and limit > 0
                and os.environ.get("INVENTCRAFT_NO_WORKERS") != "1"):
            from . import compute, workers
            if workers.is_enabled():
                plan = compute.independent_body_branches(self, limit)
                if plan is not None:
                    branches, covered = plan
                    if compute.rebuild_branches_parallel(
                            self, ctx, branches, report, wait=WAIT):
                        parallel_done = covered

        for i, feature in enumerate(self.features):
            if feature.id in parallel_done:
                if reuse and i < limit:
                    chain = _fingerprint(chain, _definition(
                        feature, scope, ctx.base_dir))
                continue
            feature.error = ""
            if restored:
                # the bodies came off the disk without building, but a
                # feature that is only seen (a decal) still has to work
                # out what it draws, or it is missing from the view
                if getattr(feature, "view_only", False) and i < limit                         and not feature.suppressed:
                    try:
                        feature.build(ctx)
                    except Exception as exc:            # noqa: BLE001
                        feature.error = str(exc)
                        report.errors.append((feature.id, feature.error))
                continue
            if i >= limit:
                continue
            if feature.suppressed or self._suppressed_by_rule(feature, ctx):
                ctx.suppressed_ids.add(feature.id)
                chain = _fingerprint(chain, "suppressed", feature.id)
                continue
            if reuse:
                key = _fingerprint(chain, _definition(feature, scope,
                                                      ctx.base_dir))
                held = next((b for k, b in self._built.get(feature.id, ())
                             if k == key), None)
                if held is not None:
                    held.restore(ctx, live_sketches)
                    feature.error = held.error
                    if held.fits is not None:
                        feature.largest, feature.largest_sure = held.fits
                    if held.error:
                        report.errors.append((feature.id, held.error))
                    chain = key
                    kept.setdefault(feature.id, []).append((key, held))
                    continue
            began = time.perf_counter()
            watch = _Footprint(ctx)
            there = {b.name for b in ctx.bodies}
            naming.drain_notes()
            try:
                if feature.check_wall:
                    token = naming.VERIFY_PICKS.set(True)
                    try:
                        feature.build(ctx)
                    finally:
                        naming.VERIFY_PICKS.reset(token)
                else:
                    feature.build(ctx)
            except (FeatureError, kernel.KernelError) as exc:
                feature.error = str(exc)
                if "not done" in feature.error.lower():
                    # the kernel's words passed straight through
                    feature.error = kernel.explain(exc, feature.type_name)
                report.errors.append((feature.id, feature.error))
            except Exception as exc:  # a kernel crash must not kill the app
                feature.error = kernel.explain(exc, feature.type_name)
                report.errors.append((feature.id, feature.error))
            finally:
                watch.stop()
            for body in ctx.bodies:
                if not body.made and body.name not in there:
                    body.made = feature.id
            try:
                ctx.settle()
            except Exception:
                pass
            for note in naming.drain_notes():
                ctx.log.append("%s: %s" % (feature.name, note))
            self._costs[feature.id] = time.perf_counter() - began
            forced = self._forced_names.get(feature.id)
            if forced:
                watch.rename(ctx, forced)
            self._footprints[feature.id] = watch.result(ctx)
            self._built_now.append(feature.id)
            if reuse:
                # fingerprinted as the feature stands after building: a
                # sketch solves, a reference refreshes what it last found,
                # and the next rebuild will see it as it is now
                key = _fingerprint(chain, _definition(feature, scope,
                                                      ctx.base_dir))
                chain = key
                entries = kept.setdefault(feature.id, [])
                now = _Built.take(ctx, feature.error)
                if hasattr(feature, "largest"):
                    now.fits = (feature.largest,
                                getattr(feature, "largest_sure", True))
                entries.append((key, now))

        if reuse:
            # this rebuild's results first, then the last one's, so an
            # undo straight after an edit finds what it is going back to
            for fid, entries in kept.items():
                for key, built in self._built.get(fid, ()):
                    if len(entries) >= KEEP_RESULTS:
                        break
                    if all(key != k for k, _b in entries):
                        entries.append((key, built))
            self._built = kept
        built_cost = (
            sum(self._costs.get(fid, 0.0) for fid in self._built_now)
            + ((time.perf_counter() - start) if parallel_done else 0.0)
        )
        if reuse and RESULTS_ON_DISK and not restored \
                and (self._built_now or parallel_done) \
                and limit == len(self.features) and not report.errors \
                and built_cost > DISK_AFTER:
            _results_to_disk(chain, ctx)
            if asked and asked != chain:
                # a file from before something a build learns was kept in
                # it opens by what it says, every time until it is saved
                _results_to_disk(asked, ctx)
        # sent back by a worker, so the window knows what its answer is for
        self._chain = chain if reuse else None
        self._applied_chain = None

        for name, err in [(p.name, p.error) for p in self.params if p.error]:
            report.errors.append((-1, "parameter %s: %s" % (name, err)))
        # a model parameter in error is already on its feature's own
        # failure, or held at its last good value; the table shows it

        self.bodies = list(ctx.bodies)
        self.quilts = list(ctx.quilts)
        self._curves = dict(ctx.curves)
        self.shape = self._part_shape(ctx.shape)
        self._sketch_cache = dict(ctx.sketches)
        self.planes = dict(ctx.planes)
        self.axes = dict(ctx.axes)
        self.work_points = {k: v for k, v in
                            getattr(ctx, "points", {}).items() if k != "O"}
        report.warnings = list(ctx.log)
        report.ok = not report.errors
        report.duration = time.perf_counter() - start
        report.feature_count = min(limit, len(self.features))
        self.last_report = report
        return report

    def _learn(self) -> None:
        """What bounds each picked region, before a change moves them."""
        ctx, self._unlearned = self._unlearned, None
        if ctx is not None:
            learn_regions(ctx, self.features)

    def forget_results(self) -> None:
        """Build every feature from scratch next time."""
        self._built = {}

    # -- rebuilt somewhere else ---------------------------------------------

    def remote_request(self, prime: bool = False) -> Dict[str, Any]:
        """Everything a worker needs to rebuild this document as it is."""
        from .rules import document_trusted, trusted_code_in
        if self._chain is not None and self._named_for != self._chain:
            # Built here last. What it holds is named the way a worker
            # names it, so the worker sends back only what is new: the
            # first cut through a big import sent all three hundred
            # solids, redrawn from scratch, to change three of them.
            named = shape_names(self)
            self._keep_remote({name: shape for bucket in named.values()
                               for shape, name in bucket})
            self._named_for = self._chain
        return {"key": self.remote_key, "path": self.path or "",
                "data": self.to_dict(), "trusted": document_trusted(self),
                "trusted_code": trusted_code_in(self),
                "rollback": self.rollback_index,
                "have": sorted(self._remote_shapes), "prime": prime}

    def preview_requests(self, spare: int) -> List[Dict[str, Any]]:
        """Quick looks at a slow rebuild, for spare cores to build while
        one more builds it exactly; empty when there is nothing quicker.

        A part whose bodies build apart has each set of them built on a
        core of its own, the other bodies' features left out.  Otherwise,
        when fillets and chamfers are much of the work, the part is built
        without them.  Neither is the answer: a reference is found against
        the whole part as it stands, so with some of it left out an edge
        can come out as a different edge.  What is shown is replaced by
        the exact build the moment it arrives.
        """
        from .features import ChamferFeature, CodeFeature, FilletFeature
        if spare < 1 or self.rollback_index is not None:
            return []
        if any(isinstance(f, CodeFeature) and not f.suppressed
               for f in self.features):
            return []
        cost = self._walk()[1]
        if cost < PREVIEW_FROM:
            return []
        base = self.remote_request()
        made = {fid: list(mark[2]) for fid, mark in self._footprints.items()
                if mark[2]}
        found = body_groups(self, spare) if spare >= 2 else None
        out: List[Dict[str, Any]] = []
        if found is not None:
            bins, shared = found
            for index, own in enumerate(bins):
                keep = set(own) | set(shared)
                request = dict(base)
                request["data"] = _suppressing(base["data"], keep=keep)
                request["key"] = "%s#bodies%d" % (self.remote_key, index)
                request["names"] = {str(k): v for k, v in made.items()
                                    if k in keep}
                out.append(request)
            return out
        rough = [f.id for f in self.features if not f.suppressed
                 and isinstance(f, (FilletFeature, ChamferFeature))]
        share = sum(self._costs.get(i, 0.0) for i in rough)
        if rough and share >= ROUGH_SHARE * cost:
            request = dict(base)
            request["data"] = _suppressing(base["data"], drop=set(rough))
            request["key"] = "%s#rough" % self.remote_key
            request["names"] = {str(k): v for k, v in made.items()}
            out.append(request)
        return out

    def preview_shape(self, results: List[Dict[str, Any]],
                      requests: List[Dict[str, Any]]):
        """The shape a set of quick looks make together, as drawn: every
        body not hidden from the tree.  None when one of them failed."""
        bodies = []
        for result in results:
            unpacked = _unpack(result)
            for entry in result.get("bodies", []):
                if entry.get("quilt") or \
                        entry.get("name") in self.hidden_bodies:
                    continue
                pieces = entry["pieces"] if "pieces" in entry else [entry]
                for piece in pieces:
                    shape = self._remote_shapes.get(piece["key"])
                    if shape is None and "pack" in piece:
                        shape = unpacked[piece["pack"]]
                    if shape is None:
                        return None
                    bodies.append(shape)
        if not bodies:
            return None
        from . import mesh
        for shape in bodies:
            mesh.accept_stored(shape)
        return bodies[0] if len(bodies) == 1 else kernel.compound(bodies)

    def apply_remote(self, result: Dict[str, Any],
                     request: Dict[str, Any]) -> RebuildReport:
        """Take a worker's rebuild as this document's own.

        Bodies come back as files only when they changed; one the document
        already holds is named, not sent. What a build wrote back into a
        feature, a solved sketch or a reference that followed its face, is
        taken only if nobody has edited that feature in the meantime.

        The shapes are gathered before anything is changed: a result that
        names a shape this document has since let go of raises LookupError
        and leaves the document as it was, to be rebuilt some other way.
        """
        from . import mesh
        from .features import Body, CodeFeature

        unpacked = _unpack(result)
        shapes: Dict[str, TopoDS_Shape] = {}

        def take(entry) -> TopoDS_Shape:
            key = entry["key"]
            shape = self._remote_shapes.get(key)
            if shape is None:
                if "pack" not in entry:
                    raise LookupError("a shape this document no longer has")
                shape = unpacked[entry["pack"]]
                # meshed in the worker before it was sent, so a face
                # without triangles is one the mesher gave up on there
                mesh.accept_stored(shape)
            shapes[key] = shape
            return shape

        bodies: List[Any] = []
        quilts: List[Any] = []
        for entry in result.get("bodies", []):
            if "pieces" in entry:
                # a body sent a piece at a time: the pieces the window
                # already had are the very same objects, so what is drawn
                # of them stays drawn
                parts = [take(p) for p in entry["pieces"]]
                shape = kernel.compound(parts)
            else:
                shape = take(entry)
            body = Body(entry["name"], shape,
                        made=int(entry.get("made", 0)))
            if entry.get("prov"):
                from . import provenance
                body.tags = provenance.restore(shape, entry["prov"])
            (quilts if entry.get("quilt") else bodies).append(body)

        sent = {f.get("id"): json.dumps(f, sort_keys=True)
                for f in request["data"].get("features", [])}
        for state in result.get("features", []):
            feature = self.feature(state.get("id"))
            if feature is None:
                continue
            feature.error = state.get("error", "")
            if isinstance(feature, CodeFeature) and "output" in state:
                feature.output = state.get("output", "")
            if state.get("cost") is not None:
                self._costs[feature.id] = float(state["cost"])
            written = state.get("definition")
            if written and json.dumps(feature.to_dict(), sort_keys=True) \
                    == sent.get(feature.id):
                feature.load_fields(written)

        self._keep_remote(shapes)
        marks = result.get("footprints")
        if marks:
            self._footprints = {int(k): (list(v[0]), list(v[1]), list(v[2]))
                                for k, v in marks.items()}
        # the tree this answer is for; see rebuild()
        self._applied_chain = result.get("chain")
        self._curves = None
        self.bodies = bodies
        self.quilts = quilts
        live = [b for b in bodies if b.valid]
        self.shape = self._part_shape(
            None if not live else live[0].shape if len(live) == 1
            else kernel.compound([b.shape for b in live]))
        self._sketch_cache = {
            fid: self.feature(fid).sketch for fid in result.get("sketches", [])
            if self.feature(fid) is not None
            and hasattr(self.feature(fid), "sketch")}
        from .sketch import SketchPlane
        self.planes = {name: SketchPlane.from_dict(data)
                       for name, data in result.get("planes", {}).items()}
        from .features import STANDARD_AXES, WorkAxis
        self.axes = dict(STANDARD_AXES)
        self.axes.update({name: WorkAxis.from_dict(data)
                          for name, data in result.get("axes", {}).items()})
        self.work_points = {name: tuple(p) for name, p in
                            result.get("points", {}).items()}
        report = RebuildReport()
        report.errors = [tuple(e) for e in result.get("errors", [])]
        report.warnings = list(result.get("warnings", []))
        report.ok = not report.errors
        report.duration = float(result.get("duration", 0.0))
        report.feature_count = int(result.get("feature_count", 0))
        self.last_report = report
        return report

    def _keep_remote(self, shapes: Dict[str, TopoDS_Shape]) -> None:
        """Hold on to the shapes of the last few results, by name.

        Not just the last one: a result built ahead was asked for a moment
        ago, and names what the window held then. Anything no recent result
        names is let go.
        """
        self._remote_recent.insert(0, list(shapes))
        del self._remote_recent[REMOTE_KEEP:]
        pool = dict(self._remote_shapes)
        pool.update(shapes)
        wanted = set()
        for keys in self._remote_recent:
            wanted.update(keys)
        self._remote_shapes = {k: pool[k] for k in wanted if k in pool}

    def all_sketches(self) -> Dict[int, Sketch]:
        return self._sketch_cache

    def plane_names(self) -> List[str]:
        return list(self.planes)

    def plane_visible(self, name: str) -> bool:
        owner, key = self._ucs_plane(name)
        if owner is not None:
            # a UCS's own planes are off until asked for, as Inventor's are
            return key in owner.shown and owner.name \
                not in self.hidden_planes
        return name not in self.hidden_planes

    def _ucs_plane(self, name: str):
        """(the UCS, "XY") when a plane is a UCS's own, else (None, "")."""
        if ": " not in name:
            return None, ""
        from .features import UCS_PLANES
        owner, _sep, label = name.rpartition(": ")
        key = next((k for k, text in UCS_PLANES if text == label), "")
        if key:
            for f in self.features:
                if f.type_name == "ucs" and f.name == owner:
                    return f, key
        return None, ""

    def coordinate_systems(self) -> Dict[str, Any]:
        """Each UCS that built, by name, as the plane its X and Y lie in:
        origin, X and normal (its Z) are all of it."""
        return {f.name: self.planes["%s: XY Plane" % f.name]
                for f in self.features if f.type_name == "ucs"
                and "%s: XY Plane" % f.name in self.planes}

    def set_sketch_visible(self, feature_id: int, visible: bool) -> None:
        if visible:
            self.hidden_sketches.discard(feature_id)
            self.shown_sketches.add(feature_id)
        else:
            self.shown_sketches.discard(feature_id)
            self.hidden_sketches.add(feature_id)
        self.modified = True

    def set_plane_visible(self, name: str, visible: bool) -> None:
        owner, key = self._ucs_plane(name)
        if owner is not None:
            owner.shown = [k for k in owner.shown if k != key] \
                + ([key] if visible else [])
            if visible:
                self.hidden_planes.discard(owner.name)
            self.modified = True
            return
        if visible:
            self.hidden_planes.discard(name)
        else:
            self.hidden_planes.add(name)
        self.modified = True

    # -- which solid bodies are on show --------------------------------------

    def body_visible(self, name: str) -> bool:
        return name not in self.hidden_bodies

    def set_body_visible(self, name: str, visible: bool) -> None:
        if visible:
            self.hidden_bodies.discard(name)
        else:
            self.hidden_bodies.add(name)
        self.modified = True

    def hide_other_bodies(self, name: str) -> None:
        self.hidden_bodies = {b.name for b in self.bodies + self.quilts
                              if b.name != name}
        self.modified = True

    def show_all_bodies(self) -> None:
        if self.hidden_bodies:
            self.hidden_bodies = set()
            self.modified = True

    # -- what the slicer reads in a solid ------------------------------------

    def is_print_area(self, name: str) -> bool:
        """A solid that is not plastic: an infill area, a support blocker."""
        return bool(self.print_areas.get(name, {}).get("as"))

    def _part_shape(self, whole):
        """The part: every solid that is not an area for the slicer."""
        if not any(v.get("as") for v in self.print_areas.values()):
            return whole
        live = [b for b in self.bodies
                if b.valid and not self.is_print_area(b.name)]
        if not live:
            return whole                # nothing left: it is the part, then
        return live[0].shape if len(live) == 1 \
            else kernel.compound([b.shape for b in live])

    def set_print_area(self, name: str, settings: Dict[str, Any]) -> None:
        """What a solid prints as, {} for the part's own plastic."""
        from .printareas import clean
        held = clean(settings)
        if held:
            self.print_areas[name] = held
        else:
            self.print_areas.pop(name, None)
        live = [b.shape for b in self.bodies if b.valid]
        self.shape = self._part_shape(
            None if not live else live[0] if len(live) == 1
            else kernel.compound(live))
        self.note_change()

    def print_pieces(self) -> List[Tuple[str, Any, str, Dict[str, Any]]]:
        """(name, shape, colour, settings) of every visible solid, the
        areas after the plastic: what goes in a 3MF."""
        out = [(b.name, b.shape, self.colour_of(b.name),
                dict(self.print_areas.get(b.name, {})))
               for b in self.bodies if b.valid
               and b.name not in self.hidden_bodies]
        out.sort(key=lambda p: bool(p[3].get("as")))
        return out

    def visible_quilts(self) -> List[Any]:
        """The surfaces as they are drawn: every one not switched off."""
        return [q for q in self.quilts
                if q.valid and q.name not in self.hidden_bodies]

    @property
    def everything(self):
        """The solids and the surfaces together, for picks on either."""
        held = [b.shape for b in self.bodies + self.quilts if b.valid]
        return None if not held else held[0] if len(held) == 1 \
            else kernel.compound(held)

    def shown_shape(self):
        """What the view draws of the part: its visible solids, and its
        visible surfaces beside them."""
        solid = self.visible_shape()
        quilts = [q.shape for q in self.visible_quilts()]
        if not quilts:
            return solid
        held = ([] if solid is None else [solid]) + quilts
        return held[0] if len(held) == 1 else kernel.compound(held)

    def visible_shape(self):
        """The part as it is drawn: every body not hidden from the tree.

        The part itself is all of them, and features and the mass go on
        using that; only the picture leaves the hidden ones out.
        """
        hidden = self.hidden_bodies & {b.name for b in self.bodies}
        if not hidden:
            return self.shape
        live = [b for b in self.bodies if b.valid and b.name not in hidden
                and not self.is_print_area(b.name)]
        if not live:
            return None
        if len(live) == 1:
            return live[0].shape
        return kernel.compound([b.shape for b in live])

    def visible_planes(self) -> Dict[str, Any]:
        return {name: plane for name, plane in self.planes.items()
                if self.plane_visible(name)}

    def autohide_origin_planes(self) -> bool:
        """Put the origin planes away once they have served their purpose.

        That is the moment the part gets its first sketch - not its first
        body.  Waiting for a body meant they came back between finishing a
        sketch and committing the feature that used it, which just flickers.

        Returns True the one time it actually does something, so the caller
        knows to redraw.
        """
        if self.origin_autohidden:
            return False
        if self.shape is None and not self.sketch_features():
            return False
        self.origin_autohidden = True
        self.hidden_planes.update(("XY", "XZ", "YZ"))
        return True

    # -- measurements -------------------------------------------------------

    @property
    def density(self) -> float:
        """g/cm3, from the named material.

        Kept as a property rather than a stored number so a part cannot
        drift into saying it is steel while weighing like plastic.  Files
        written before materials existed carry their own density, and that
        is honoured until the material is set to something real.
        """
        if self._density_override is not None:
            return self._density_override
        return materials.library().material(self.material).density

    @density.setter
    def density(self, value: float) -> None:
        self._density_override = max(0.0, float(value))

    def set_face_appearance(self, faces, name):
        from . import facepaint
        return facepaint.assign(self, faces, name)

    def painted_faces(self):
        from . import facepaint
        looks = facepaint.resolve(self)[0]
        for body in self.bodies:
            if body.name in looks:
                faces = kernel.faces(body.shape)
                for i, look in looks[body.name].items():
                    yield faces[i], look

    def colour_of(self, body: str) -> str:
        """A solid's colour: its own, its own appearance's, else the
        part's appearance."""
        if body in self.body_colours:
            return self.body_colours[body]
        look = self.appearance_of(body)
        return look.colour if look is not None \
            else self.material_appearance.colour

    def appearance_of(self, body: str):
        """A solid's own appearance, when it has one; else None."""
        name = self.body_appearances.get(body)
        return materials.library().carried(name, self.own_looks) \
            if name else None

    def look_of(self, body: str):
        """What a solid is drawn with: its own appearance, else the
        part's, in the solid's own colour where it has one."""
        own = self.appearance_of(body)
        if own is not None:
            return own
        whole = self.material_appearance
        colour = self.body_colours.get(body)
        return whole if not colour else dataclasses.replace(
            whole, colour=colour, texture="")

    def coloured_bodies(self):
        """(name, shape, colour) for every visible solid, for the coloured
        exports."""
        hidden = getattr(self, "hidden_bodies", set())
        return [(b.name, b.shape, self.colour_of(b.name))
                for b in self.bodies if b.valid and b.name not in hidden
                and not self.is_print_area(b.name)]

    @property
    def material_appearance(self):
        """The appearance this document should be drawn with."""
        lib = materials.library()
        return lib.carried(self.appearance or lib.material(
            self.material).appearance, self.own_looks)

    def _looks_carried(self) -> Dict[str, Any]:
        """The looks in use that are not as they ship, for the file."""
        lib = materials.library()
        names = {self.appearance or lib.material(self.material).appearance,
                 *self.body_appearances.values(),
                 *(r["name"] for r in self.face_appearances)}
        return {**{k: v for k, v in self.own_looks.items() if k in names},
                **lib.to_carry(names)}

    def mass_properties(self) -> Dict[str, Any]:
        """Volume, area, mass, centre and box of the part as it stands.

        The geometry is measured once per body and kept until the body
        changes: a new material changes the mass and nothing else, and
        measuring a large import again for it cost seconds.
        """
        if self.shape is None:
            return {}
        held = getattr(self, "_measured", None)
        if held is None or not kernel.same_shape(held[0], self.shape):
            measure_everywhere(self.shape)
            held = (self.shape, kernel.geometry_properties(self.shape))
            self._measured = held
        props = dict(held[1])
        props["mass_g"] = props["volume_mm3"] / 1000.0 * self.density
        # with something in it (5 kg of filament on a spool): filled
        from .inspection import filled
        return filled(self, props)

    def known_volume(self) -> Optional[float]:
        """The volume, if it has been measured for this body already."""
        held = getattr(self, "_measured", None)
        if held is None or self.shape is None \
                or not kernel.same_shape(held[0], self.shape):
            return None
        return held[1]["volume_mm3"]

    # -- undo / redo --------------------------------------------------------

    def snapshot(self) -> str:
        return json.dumps(self.to_dict(), separators=(",", ":"))

    UNDO_DEPTH = 200

    def push_undo(self) -> None:
        state = self.snapshot()
        before = undostep.Before(self, state)
        # the same state twice is one step, not two presses for nothing
        if not self._undo or self._undo[-1] != state:
            self._undo.append(state)
        del self._undo[:-self.UNDO_DEPTH]
        self._redo.clear()
        self._settled = state
        unsaved.step_kept(self, state)
        undostep.pushed(self, before)

    def undo_last_mark(self) -> None:
        """Take back a push_undo whose change never happened."""
        if self._undo and self._undo[-1] == self.snapshot():
            self._undo.pop()

    def note_change(self) -> None:
        """Called whenever the document has been changed and built again.
        A change made without a push_undo before it (a parameter typed in
        the table, a value edited in place) would otherwise fold into the
        step before it, so one Ctrl+Z took both back: here the state it
        was changed from is kept as a step of its own."""
        state = self.snapshot()
        settled = getattr(self, "_settled", None)
        if settled is None:
            self._settled = state
            return
        if state == settled:
            return
        if not self._undo or self._undo[-1] != settled:
            self._undo.append(settled)
            del self._undo[:-self.UNDO_DEPTH]
            self._redo.clear()
        self._settled = state

    def push_sketch_steps(self, feature_id: int, steps) -> int:
        """A finished sketch's own edits, one undo step each.  ``steps``
        are the sketch as it was before each edit, oldest first (the
        sketch editor's undo stack), so after Finish Sketch, Ctrl+Z goes
        back through them one at a time, as Inventor does, rather than
        taking the whole sketch away at once.  Returns how many."""
        base = json.loads(self.snapshot())
        entry = next((f for f in base.get("features", [])
                      if f.get("id") == feature_id), None)
        if entry is None or not steps:
            return 0
        pushed = 0
        final = entry.get("sketch")
        for blob in steps:
            sketch = json.loads(blob)
            # a step recorded for a click that changed nothing is the
            # finished sketch itself: undoing to it would do nothing
            if sketch == final:
                continue
            entry["sketch"] = sketch
            state = json.dumps(base, separators=(",", ":"))
            if not self._undo or self._undo[-1] != state:
                self._undo.append(state)
                pushed += 1
        del self._undo[:-self.UNDO_DEPTH]
        self._redo.clear()
        # what the rebuild after Finish Sketch leaves (the origin planes
        # hidden once there is a body, say) is the settled state, not a
        # change of its own to undo
        self._settled = None
        return pushed

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.snapshot())
        self.load_dict(json.loads(self._undo.pop()))
        self.modified = True
        # the rebuild after it may write to the document; that is not a
        # change to make a step of, nor a reason to drop the redo history
        self._settled = None
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.snapshot())
        self.load_dict(json.loads(self._redo.pop()))
        self.modified = True
        self._settled = None
        return True

    # -- serialisation ------------------------------------------------------

    def to_dict(self) -> Dict[str, Any]:
        # a copy, a worker and an undo step all start from this
        self._learn()
        return {
            "units": self.units,
            "properties": dict(self.properties),
            "rules": self.rules.to_list(),
            "material": self.material,
            "appearance": self.appearance,
            "body_colours": dict(self.body_colours),
            **({"stackups": [dict(s) for s in self.stackups]}
               if self.stackups else {}),
            **({"studies": [dict(s) for s in self.studies]}
               if self.studies else {}),
            **comments.written(self),
            **({"print_areas": {k: dict(v) for k, v in
                                self.print_areas.items()}}
               if self.print_areas else {}),
            "body_appearances": dict(self.body_appearances),
            **({"face_appearances": self.face_appearances} if self.face_appearances else {}),
            **({"looks": looks} if (looks := self._looks_carried()) else {}),
            # written so a file still weighs the right thing on a machine
            # whose library does not have this material
            "density": self.density,
            "next_id": self._next_id,
            "rollback": self.rollback_index,
            "hidden_planes": sorted(self.hidden_planes),
            "hidden_bodies": sorted(self.hidden_bodies),
            "hidden_sketches": sorted(self.hidden_sketches),
            "shown_sketches": sorted(self.shown_sketches),
            "shown_construction": sorted(self.shown_construction),
            "solid_labels": dict(self.solid_labels),
            "section_views": dict(self.section_views),
            "named_entities": {name: refs.to_list() for name, refs
                               in self.named_entities.items()},
            "origin_autohidden": self.origin_autohidden,
            "parameters": self.params.to_list(),
            "features": [f.to_dict() for f in self.features],
            "model_states": self.model_states.to_dict(self),
            "view": self.view.to_dict(),
            "sheet_metal": (self.sheet_metal.to_dict()
                            if self.sheet_metal is not None else None),
            # written only when there are some, so every part made before
            # them reads, and fingerprints, exactly as it did
            **({"annotations": [a.to_dict() for a in self.annotations],
                "annotations_visible": self.annotations_visible}
               if self.annotations else {}),
            **({"machining": [dict(s) for s in self.machining]}
               if getattr(self, "machining", None) else {}),
            **({"standard_part": dict(self.standard_part)}
               if self.standard_part else {}),
            **({"ports": [p.to_dict() for p in self.ports]}
               if self.ports else {}),
            **({"keepouts": [dict(k) for k in self.keepouts]}
               if self.keepouts else {}),
            **({"tolerances": dict(self.tolerances)}
               if self.tolerances else {}),
            **({"requirements": self.requirements.to_list()}
               if self.requirements else {}),
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self._unlearned = None
        self.units = data.get("units", "mm")
        self.properties = {str(k): str(v)
                           for k, v in (data.get("properties") or {}).items()}
        trusted = self.rules.trusted
        self.rules.load(data.get("rules"))
        # an undo step is this document's own history, not a new file, so
        # it does not take back the trust the user has already given
        self.rules.trusted = trusted
        self.requirements.load(data.get("requirements"))
        self.material = data.get("material", "Generic")
        self.appearance = str(data.get("appearance", ""))
        self.stackups = [dict(s) for s in data.get("stackups") or []]
        self.studies = [dict(s) for s in data.get("studies") or []]
        self.comments = comments.read(data.get("comments"))
        self.print_areas = {str(k): dict(v) for k, v in
                            (data.get("print_areas") or {}).items()}
        self.body_colours = {str(k): str(v) for k, v in
                             (data.get("body_colours") or {}).items()}
        self.body_appearances = {str(k): str(v) for k, v in
                                 (data.get("body_appearances") or {}).items()}
        self.face_appearances = list(data.get("face_appearances") or [])
        self.own_looks = dict(data.get("looks") or {})
        self._density_override = None
        stored = data.get("density")
        known = materials.library().materials.get(self.material)
        if stored is not None and (known is None
                                   or abs(float(stored) - known.density)
                                   > 1e-9):
            # either a material this machine has never heard of, or one
            # whose density somebody has since changed: believe the file
            self._density_override = float(stored)
        self._next_id = int(data.get("next_id", 1))
        self.rollback_index = data.get("rollback")
        self.hidden_planes = set(data.get("hidden_planes", []))
        self.hidden_bodies = set(data.get("hidden_bodies", []))
        self.hidden_sketches = set(int(i) for i in
                                   data.get("hidden_sketches", []))
        self.shown_construction = set(int(i) for i in
                                      data.get("shown_construction", []))
        self.shown_sketches = set(int(i) for i in
                                  data.get("shown_sketches", []))
        self.section_views = sections.read(data.get("section_views"))
        self.solid_labels = {str(k): str(v) for k, v in
                             (data.get("solid_labels") or {}).items()}
        from .naming import RefSet
        self.named_entities = {
            str(k): RefSet.from_list(v)
            for k, v in (data.get("named_entities") or {}).items()}
        self.origin_autohidden = bool(data.get("origin_autohidden", False))
        self.view = ViewSetup.from_dict(data.get("view"))
        from .sheetmetal import SheetMetalDefaults
        self.sheet_metal = SheetMetalDefaults.from_dict(
            data.get("sheet_metal"))
        self.machining = [dict(s) for s in data.get("machining") or []
                          if isinstance(s, dict)]
        self.params.load(data.get("parameters", []))
        from .annotations import ModelAnnotation
        self.annotations = [ModelAnnotation.from_dict(a)
                            for a in data.get("annotations") or []]
        self.annotations_visible = bool(data.get("annotations_visible", True))
        self.standard_part = dict(data.get("standard_part") or {})
        from .ports import Port
        self.ports = [Port.from_dict(p) for p in data.get("ports") or []]
        self.keepouts = [dict(k) for k in data.get("keepouts") or []]
        self.tolerances = {str(k): str(v) for k, v in
                           (data.get("tolerances") or {}).items()}
        self.features = []
        for entry in data.get("features", []):
            try:
                self.features.append(Feature.from_dict(entry))
            except FeatureError:
                continue
        highest = max([f.id for f in self.features]
                      + [a.id for a in self.annotations]
                      + [c.id for c in self.comments] + [0])
        self._next_id = max(self._next_id, highest + 1)
        self.model_states.load(data.get("model_states"))
        # a part saved when every sketch counted from d1 is given names
        # that run across the whole part, and the parameters worked out
        # again now that the features they may read are here
        modelparams.assign_names(self)
        self.params.evaluate_all()

    def save(self, path: Optional[str] = None,
             thumbnail: Optional[bytes] = None, mirror: bool = True) -> str:
        """Write the part as an InventCraft archive, preview included.
        ``mirror`` False for a file of InventCraft's own, a cached weld
        bead: no project's text folders are looked for."""
        from .. import APP_NAME, __version__

        path = path or self.path
        if not path:
            raise ValueError("no path given")

        from . import paramlink, threads
        paramlink.rebase(self, path)
        blobs = self.file_blobs()
        blobs.update(self._finished_blob(path))
        written = fileformat.write(
            path, self.doc_type,
            dict(self.to_dict(), **threads.written(self)), units=self.units,
            references=paramlink.references(self),
            thumbnail=thumbnail, created=self.created,
            application="%s %s" % (APP_NAME, __version__),
            blobs=blobs, facts=self.page_facts, mirror=mirror,
        )
        self.path = written
        self.modified = False
        unsaved.note_saved(self)
        return written

    @classmethod
    def load(cls, path: str, build: bool = True) -> "Document":
        """Open an InventCraft part and rebuild it.

        ``build`` False reads it without building: for looking at what a
        part holds (the Frame Generator asking whether a member's part is
        already as it should be) building it is all cost and no use."""
        from . import finished
        opened = fileformat.read(path, expected_type=fileformat.PART)
        doc = cls()
        doc.load_dict(opened.geometry)
        doc.units = opened.manifest.units or doc.units
        doc.created = opened.manifest.created or doc.created
        doc.path = path if opened.migrated_from is None else ""
        doc.modified = opened.migrated_from is not None
        doc.migrated_from = opened.migrated_from
        doc.thumbnail = opened.thumbnail
        doc.images = {name[:-4]: data for name, data in opened.blobs.items()
                      if name.endswith(".png")}
        doc.stored = {name[:-6]: data for name, data in opened.blobs.items()
                      if name.endswith(".bbrep")}
        doc._finished = opened.blobs.get(finished.NAME)
        if build:
            doc.rebuild()
        return doc

    def page_facts(self) -> Dict[str, str]:
        """Size, volume and mass for the page git shows (gittree): four
        figures, so the same model says the same on every computer."""
        if self.shape is None:
            return {}
        box = kernel.bounding_box(self.shape)
        mass = self.mass_properties()
        return {"Size": " x ".join("%.4g" % (box[i + 3] - box[i])
                                   for i in range(3)) + " mm",
                "Volume": "%.4g cm3" % (mass["volume_mm3"] / 1000.0),
                "Mass": "%.4g g" % mass["mass_g"],
                "Solids": str(sum(1 for b in self.bodies if b.valid))}

    def add_image(self, data: bytes) -> str:
        """A picture's PNG bytes kept with the part; the hash a sketch
        refers to it by."""
        import hashlib
        key = hashlib.sha1(data).hexdigest()
        self.images[key] = data
        return key

    def _finished_blob(self, path: str) -> Dict[str, bytes]:
        """The finished shape to save with the part, when what is held is
        what the tree as it stands builds to, and it took any time."""
        from . import finished
        from .features import CodeFeature
        try:
            # not known for bodies built side by side on other cores
            costs = [self._costs.get(f.id, finished.WORTH)
                     for f in self.features if not f.suppressed]
            if not REUSE_RESULTS or self.shape is None \
                    or self.rollback_index is not None \
                    or not self.last_report.ok \
                    or sum(costs) < finished.WORTH \
                    or any(isinstance(f, CodeFeature)
                           for f in self.features):
                return {}
            if self._curves is None and any(
                    getattr(f, "curves", None) for f in self.features):
                return {}
            before, self.path = self.path, path
            try:
                chain = self._walk()[0]
            finally:
                self.path = before
            if chain is None or chain not in (self._chain,
                                              self._applied_chain):
                return {}
            left = BuildContext({})
            left.bodies, left.quilts = self.bodies, self.quilts
            left.sketches = self._sketch_cache
            left.planes, left.axes = self.planes, self.axes
            left.points, left.curves = self.work_points, self._curves or {}
            left.log = list(self.last_report.warnings)
            info, whole = _results_info(left)
            data = finished.pack(info, whole, _disk_key(chain)) \
                if whole is not None else None
            return {finished.NAME: data} if data else {}
        except Exception:                               # noqa: BLE001
            return {}                   # it opens by building, as before

    def file_blobs(self) -> Dict[str, bytes]:
        """Everything kept in the file beside its JSON: the pictures still
        shown, and the geometry of the Stored Body and Derived Part
        features still there."""
        out = self.image_blobs()
        used = {getattr(f, "key", "") for f in self.features
                if getattr(f, "type_name", "") in ("stored_body", "derive")}
        out.update({key + ".bbrep": data for key, data in self.stored.items()
                    if key in used})
        return out

    def image_blobs(self) -> Dict[str, bytes]:
        """The pictures some sketch still shows, for the file; one
        removed from every sketch is not saved."""
        wanted = set()
        for feature in self.features:
            sketch = getattr(feature, "sketch", None)
            for picture in getattr(sketch, "images", {}).values():
                wanted.add(picture.image)
        return {key + ".png": self.images[key] for key in wanted
                if key in self.images}
