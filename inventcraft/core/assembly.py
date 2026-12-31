"""Assembly and drawing documents.

Both are real InventCraft documents with the same archive layout as a part; what
differs is what ``geometry.json`` holds.  An assembly holds references to
other files rather than geometry of its own, which is why link checking
lives here.

An assembly is a list of *occurrences* - placed instances of a part or of
another assembly - and a list of constraints between them.  Nothing is
copied: the occurrence keeps a relative path, the body is loaded and cached
from the file on disk, and editing that part changes every assembly that
places it, exactly as Inventor works.

Rebuilding an assembly means three things in order: resolve every reference
to a body, re-find the faces and edges the constraints attach to, and solve
the constraints for the placements.  Each step degrades rather than fails -
a missing part marks its occurrence and the rest still builds, a constraint
whose face has been modelled away is marked and skipped.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.TopoDS import TopoDS_Shape

from . import comments, sections, undostep
from . import constraints3d, fileformat, kernel, materials, prefs, unsaved
from .constraints3d import (
    Frame, KIND_LABELS, Placement, ResolvedConstraint, frame_from_shape,
)
from .fileformat import (
    ASSEMBLY, DRAWING, BrokenLink, ComponentRef, FileFormatError,
)
from .naming import ShapeRef
from .rules import RuleSet
from .viewsetup import ViewSetup
from .params import ParameterTable, evaluate, ExpressionError
from .parts import MAX_NESTING, PartLibrary          # noqa: F401  (re-export)


def _same_trsf(a, b, tol: float = 1e-9) -> bool:
    """Whether two transforms put a shape in the same place."""
    return all(abs(a.Value(r, c) - b.Value(r, c)) <= tol
               for r in (1, 2, 3) for c in (1, 2, 3, 4))


# Constrained faces already found on a body, by the body and the
# reference: see AssemblyDocument._frame_for.
_FRAMES: Dict[Any, Any] = {}
FRAME_CACHE_SIZE = 20000

# how far a rebound frame's direction may have turned in the part's own
# coordinates and still be taken for the same geometry
DIRECTION_TOLERANCE = 0.9
RADIUS_TOLERANCE = 0.25          # relative


def _same_sort(cached: Frame, found: Frame) -> bool:
    """Whether a rebound frame is plausibly the one that was stored."""
    if cached is None or not cached.kind:
        return True                  # nothing to compare against yet
    if cached.kind != found.kind:
        return False
    if cached.radius > 1e-9 and abs(found.radius - cached.radius) > (
            RADIUS_TOLERANCE * cached.radius):
        return False
    if cached.kind == constraints3d.POINT:
        return True
    dot = sum(a * b for a, b in zip(cached.direction, found.direction))
    return dot > DIRECTION_TOLERANCE


def _refresh(ref: ShapeRef, shape: TopoDS_Shape,
             found: TopoDS_Shape) -> None:
    """Re-fingerprint a reference from what it actually bound to.

    Without this a face that creeps a little on every edit eventually drifts
    outside the match tolerance and the reference is lost for good.
    """
    pool = kernel.edges(shape) if ref.kind == "edge" else kernel.faces(shape)
    for i, candidate in enumerate(pool):
        if candidate.IsSame(found):
            fresh = ShapeRef.capture(found, ref.kind, i)
            ref.index = i
            ref.centre = fresh.centre
            ref.size = fresh.size
            ref.geom = fresh.geom
            ref.resolved = True
            # and what made it, so the constraint follows the face by that
            # the next time the part changes a lot
            ref.attach_roles(shape, found)
            return


# --------------------------------------------------------------------------
# the part library
# --------------------------------------------------------------------------


# --------------------------------------------------------------------------
# occurrences
# --------------------------------------------------------------------------


@dataclass
class Occurrence:
    """One placed instance of a referenced file."""

    id: int = 0
    ref: ComponentRef = field(default_factory=ComponentRef)
    name: str = ""
    placement: Placement = field(default_factory=Placement)
    grounded: bool = False
    suppressed: bool = False
    visible: bool = True
    # drawn see-through in the view, to look at what is behind or inside
    # it (GitHub #37); a look only, it changes nothing about the part
    transparent: bool = False
    # which of the part's model states this one is; "" is whichever the
    # part was saved in
    model_state: str = ""
    # another occurrence this one is placed with, wherever that goes: a
    # frame assembly follows the skeleton it was made on
    follows: int = 0
    # a copy made by a component pattern (asmtools), placed by it
    pattern: int = 0
    # a sub-assembly that moves here on its own: its constraints' values
    # by name, over the representation it is in (model_state)
    flexible: bool = False
    flex: Dict[str, str] = field(default_factory=dict)
    # here to lay things out by, not a part of the thing: left out of the
    # parts list, the weight and the clash check
    reference: bool = False
    # a weld bead between two components, and what it is (welds.py)
    weld: Dict[str, Any] = field(default_factory=dict)
    # filled in by a rebuild
    error: str = ""
    shape: Optional[TopoDS_Shape] = None
    # the body before the assembly's own holes and cutouts (asmtools)
    _uncut: Optional[TopoDS_Shape] = None
    # the state_key the body was built as
    _built: str = ""

    @property
    def state_key(self) -> str:
        """What the part library builds this as: its model state, or a
        sub-assembly's representation and flexible values."""
        if self.flexible and self.flex:
            from .asmtools import flexible_state
            return flexible_state(self.model_state, self.flex)
        return self.model_state

    @property
    def label(self) -> str:
        return self.name or self.ref.label or self.ref.name or "Component"

    @property
    def icon(self) -> str:
        return ("doc_assembly" if fileformat.is_assembly(self.ref.path)
                else "doc_part")

    def summary(self) -> str:
        if self.error:
            return self.error
        state = []
        if self.grounded:
            state.append("grounded")
        if self.suppressed:
            state.append("suppressed")
        if not self.visible:
            state.append("hidden")
        if self.transparent:
            state.append("transparent")
        p = self.placement.position
        state.append("at %.3g, %.3g, %.3g" % (p[0], p[1], p[2]))
        return "%s  -  %s" % (self.ref.name or self.ref.path, ", ".join(state))

    def placed(self) -> Optional[TopoDS_Shape]:
        """The body where it actually sits, without copying its geometry."""
        if self.shape is None or self.shape.IsNull():
            return None
        return self.shape.Moved(self.placement.location())

    def unplaced(self, picked: TopoDS_Shape) -> TopoDS_Shape:
        """A face or edge picked where the component sits, as the part
        itself holds it.

        Only the placement comes off.  A part's own shape can carry a
        location of its own, as anything read from a STEP file does, and
        its faces sit where that puts them; dropping every location, as
        this once did, took them back to wherever the file first drew them,
        and a constraint built on that put the component somewhere else
        entirely.
        """
        inverse = self.placement.location().Inverted()
        return picked.Located(inverse.Multiplied(picked.Location()))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "ref": self.ref.to_dict(),
            "placement": self.placement.to_dict(),
            "grounded": self.grounded,
            "suppressed": self.suppressed,
            "visible": self.visible,
            **({"transparent": True} if self.transparent else {}),
            "model_state": self.model_state,
            "follows": self.follows,
            **({"pattern": self.pattern} if self.pattern else {}),
            **({"flexible": True, "flex": dict(self.flex)}
               if self.flexible else {}),
            **({"reference": True} if self.reference else {}),
            **({"weld": dict(self.weld)} if self.weld else {}),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Occurrence":
        ref = ComponentRef.from_dict(data.get("ref", {}))
        placement = Placement.from_dict(data.get("placement", {}))
        if "placement" not in data and ref.transform:
            # the transform list is the older way of storing a placement
            t = list(ref.transform) + [0.0] * 6
            placement = Placement(t[0:3], t[3:6])
        return cls(id=int(data.get("id", 0)), ref=ref,
                   name=str(data.get("name", "")), placement=placement,
                   grounded=bool(data.get("grounded", False)),
                   suppressed=bool(data.get("suppressed", False)),
                   visible=bool(data.get("visible", True)),
                   transparent=bool(data.get("transparent", False)),
                   model_state=str(data.get("model_state", "") or ""),
                   follows=int(data.get("follows", 0) or 0),
                   pattern=int(data.get("pattern", 0) or 0),
                   flexible=bool(data.get("flexible", False)),
                   flex={str(k): str(v) for k, v in
                         (data.get("flex") or {}).items()},
                   reference=bool(data.get("reference", False)),
                   weld=dict(data.get("weld") or {}))


@dataclass
class Attachment:
    """Which piece of which component a constraint holds on to."""

    occurrence: int = 0
    kind: str = "face"                       # face or edge
    ref: Optional[ShapeRef] = None
    frame: Frame = field(default_factory=Frame)
    # a named entity of the component's part (Assign Name there): when
    # set, the constraint follows the name, which the part keeps on the
    # right face however it is remodelled
    named: str = ""
    # how it was named when it was made, for a person or an agent to read
    # ("Hole1.wall[0]", "origin.XY"); informational, the geometry is held
    # by ``ref`` and ``frame``
    text: str = ""
    # held between two faces and not by one: the middle of a slot or of a
    # tab.  ``frame`` is then worked out from these
    faces: Optional[List["Attachment"]] = None

    @property
    def valid(self) -> bool:
        if self.occurrence == 0:
            # the assembly itself: its origin, or one of its work planes,
            # axes or points (GitHub #46)
            return self.frame is not None and (
                self.text.startswith("origin.")
                or self.text.startswith("work:"))
        return self.occurrence > 0 and self.frame is not None

    def to_dict(self) -> Dict[str, Any]:
        out = {"occurrence": self.occurrence, "kind": self.kind,
               "ref": self.ref.to_dict() if self.ref else None,
               "frame": self.frame.to_dict()}
        if self.named:
            out["named"] = self.named
        if self.text:
            out["text"] = self.text
        if self.faces:
            out["faces"] = [f.to_dict() for f in self.faces]
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Attachment":
        raw = data.get("ref")
        return cls(occurrence=int(data.get("occurrence", 0)),
                   kind=str(data.get("kind", "face")),
                   ref=ShapeRef.from_dict(raw) if raw else None,
                   frame=Frame.from_dict(data.get("frame", {})),
                   named=str(data.get("named", "")),
                   text=str(data.get("text", "")),
                   faces=[cls.from_dict(f) for f in data["faces"]]
                   if data.get("faces") else None)


@dataclass
class AssemblyConstraint:
    """One relationship between two occurrences."""

    id: int = 0
    kind: str = constraints3d.MATE
    name: str = ""
    a: Attachment = field(default_factory=Attachment)
    b: Attachment = field(default_factory=Attachment)
    offset: str = "0"
    flip: bool = False
    suppressed: bool = False
    # how far it may go: the value is held between these, which is what
    # Drive and dragging respect; "" is no limit
    low: str = ""
    high: str = ""
    # an angle measured one way round: the axis it turns about, as a
    # direction in the first component's own space; None measures the
    # plain angle between the two, 0 to 180
    about: Optional[List[float]] = None
    # which of Inventor's angles it is: "directed" finds its own axis,
    # "undirected" has none, and "vector" has the one that was picked; ""
    # for one that does not say, which its axis does then
    solution: str = ""
    # a joint's own: how far apart its two points are held, whether its
    # own motion is free (then the value is not used), and a direction
    # across the axis on each part, that a turn is measured between
    gap: str = "0"
    loose: bool = False
    across: Optional[List[List[float]]] = None
    # the plane two things are symmetric about
    middle: Optional[Attachment] = None
    # what it was made as (core/positions.py): Concentric and Distance are
    # both a mate to the solver, and not to whoever placed them
    style: str = ""
    # filled in by a rebuild
    error: str = ""

    @property
    def icon(self) -> str:
        from .positions import STYLES
        if self.style in STYLES:
            return STYLES[self.style].icon
        return {constraints3d.MATE: "c_coincident",
                constraints3d.FLUSH: "c_parallel",
                constraints3d.ANGLE: "dimension",
                constraints3d.TANGENT: "c_tangent",
                constraints3d.INSERT: "c_concentric",
                constraints3d.PARALLEL: "c_parallel",
                **{k: "joint_" + k for k in constraints3d.JOINTS}}.get(
                    self.kind, "c_coincident")

    def value(self, scope: Optional[Dict[str, float]] = None) -> float:
        try:
            return evaluate(self.offset or "0", scope or {})
        except ExpressionError:
            return 0.0

    def uses(self, occurrence_id: int) -> bool:
        return occurrence_id in (self.a.occurrence, self.b.occurrence) or (
            self.middle is not None and occurrence_id > 0
            and occurrence_id == self.middle.occurrence)

    def summary(self) -> str:
        if self.error:
            return self.error
        from .positions import summary
        said = summary(self)
        if said:
            return said
        unit = constraints3d.unit_of(self.kind)
        if self.kind in constraints3d.JOINTS:
            said = [KIND_LABELS[self.kind]]
            if self.kind in constraints3d.VALUED:
                said.append("free to move" if self.loose
                            else "%s %s" % (self.offset or "0", unit))
            elif self.kind == constraints3d.RIGID and \
                    self.offset not in ("", "0"):
                said.append("turned %s deg" % self.offset)
            if self.kind in constraints3d.GAPPED and \
                    self.gap not in ("", "0"):
                said.append("gap %s mm" % self.gap)
            if self.low or self.high:
                said.append("between %s and %s" % (self.low or "any",
                                                   self.high or "any"))
            return "  ".join(said)
        if self.kind == constraints3d.PARALLEL:
            return "%s%s" % (KIND_LABELS.get(self.kind, self.kind),
                             "  (opposed)" if self.flip else "")
        return "%s  %s %s%s" % (KIND_LABELS.get(self.kind, self.kind),
                                constraints3d.opening_said(self.offset)
                                or self.offset or "0", unit,
                                "  (one way round)" if self.about and
                                self.kind == constraints3d.ANGLE else
                                "  (flipped)" if self.flip else "")

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "kind": self.kind, "name": self.name,
                "a": self.a.to_dict(), "b": self.b.to_dict(),
                "offset": self.offset, "flip": self.flip,
                "suppressed": self.suppressed,
                **({"low": self.low} if self.low else {}),
                **({"high": self.high} if self.high else {}),
                **({"about": list(self.about)} if self.about else {}),
                **({"solution": self.solution} if self.solution else {}),
                **({"gap": self.gap} if self.gap not in ("", "0") else {}),
                **({"loose": True} if self.loose else {}),
                **({"across": [list(v) for v in self.across]}
                   if self.across else {}),
                **({"middle": self.middle.to_dict()} if self.middle else {}),
                **({"style": self.style} if self.style else {})}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AssemblyConstraint":
        return cls(id=int(data.get("id", 0)),
                   kind=str(data.get("kind", constraints3d.MATE)),
                   name=str(data.get("name", "")),
                   a=Attachment.from_dict(data.get("a", {})),
                   b=Attachment.from_dict(data.get("b", {})),
                   offset=str(data.get("offset", "0")),
                   flip=bool(data.get("flip", False)),
                   suppressed=bool(data.get("suppressed", False)),
                   low=str(data.get("low", "") or ""),
                   high=str(data.get("high", "") or ""),
                   about=[float(v) for v in data["about"]]
                   if data.get("about") else None,
                   solution=str(data.get("solution", "") or ""),
                   gap=str(data.get("gap", "0") or "0"),
                   loose=bool(data.get("loose", False)),
                   across=[[float(v) for v in way] for way in data["across"]]
                   if data.get("across") else None,
                   middle=Attachment.from_dict(data["middle"])
                   if data.get("middle") else None,
                   style=str(data.get("style", "") or ""))


@dataclass
class AssemblyReport:
    ok: bool = True
    dof: int = 0
    placed: int = 0
    missing: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration: float = 0.0
    solver: str = ""

    @property
    def message(self) -> str:
        if self.missing:
            return "%d component(s) missing - %s" % (len(self.missing),
                                                     self.missing[0])
        if self.errors:
            return self.errors[0]
        if not self.placed:
            return "Empty assembly - place a component to begin"
        return "%d component(s), %s" % (self.placed, self.solver or "placed")


# --------------------------------------------------------------------------
# the assembly document
# --------------------------------------------------------------------------


def in_frame_of(doc: "AssemblyDocument", occurrence_id: int
                ) -> List[Tuple[int, TopoDS_Shape]]:
    """Every other component, moved into one component's own frame.

    This is what lets a part be edited inside the assembly it sits in.
    The part itself must stay in its own coordinates, because that is
    where its sketches, its planes and every feature it has were built,
    and a part that moved when you opened it would put every one of them
    somewhere else. So the context moves instead: each other component is
    placed relative to the one being edited rather than to the assembly's
    origin, which looks identical on screen and leaves the part alone.

    Cheap, because nothing is copied: a location is a transform hung on a
    shape, not new geometry.
    """
    target = doc.occurrence(occurrence_id)
    if target is None:
        return []
    back = target.placement.location().Inverted()
    out: List[Tuple[int, TopoDS_Shape]] = []
    for occurrence in doc.occurrences:
        if occurrence.id == occurrence_id or occurrence.suppressed:
            continue
        if not occurrence.visible:
            continue
        shape = occurrence.shape
        if shape is None or shape.IsNull():
            continue
        out.append((occurrence.id,
                    shape.Moved(back.Multiplied(
                        occurrence.placement.location()))))
    return out


@dataclass
class AssemblySketch:
    """A sketch of the assembly's own (GitHub #56), on one of its planes or
    on a component's face where it was when the sketch was started.  It is
    in the assembly's space, so it stays where it is when parts move."""

    id: int = 0
    name: str = "Sketch"
    sketch: Any = None
    visible: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name,
                "sketch": self.sketch.to_dict() if self.sketch else None,
                **({} if self.visible else {"visible": False})}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AssemblySketch":
        from .sketch import Sketch
        raw = data.get("sketch")
        return cls(id=int(data.get("id", 0)),
                   name=str(data.get("name", "Sketch")),
                   sketch=Sketch.from_dict(raw) if raw else None,
                   visible=bool(data.get("visible", True)))


class AssemblyDocument:
    """A set of placed components, referenced by relative path."""

    doc_type = ASSEMBLY

    def __init__(self) -> None:
        self.occurrences: List[Occurrence] = []
        self.constraints: List[AssemblyConstraint] = []
        # the weld beads laid since the last save, occurrence -> the file
        # its body is in until then (welds.py)
        self.beads: Dict[int, str] = {}
        # the assembly's own work planes, axes and points (asm_work)
        self.work: List[Any] = []
        # Part parameters the assembly drives, by their qualified name,
        # box_d2, with the expression that drives each; see
        # assembly_params.  And the parts' values by the same names, for
        # the assembly's own parameters to read; filled in by whoever has
        # the parts open, never saved.
        self.drivers: Dict[str, str] = {}
        self.component_values: Dict[str, float] = {}
        # how a part is got at to read its parameters, path -> document;
        # the window hands its own, which knows what is open in place.
        # None reads the file without building it.
        self.component_reader = None
        self._part_reads: Dict[str, Tuple[float, Any]] = {}
        # sketches in one part that follow edges of another (adaptive);
        # see adaptive.py.  part_opener is how a part is got at to change
        # it, path -> document: the window hands the one that holds parts
        # edited in place.  None opens the file and writes it back.
        self.adaptive: List[Any] = []
        self.part_opener = None
        self._adapting = False
        self._adaptive_docs: Dict[str, Any] = {}
        self.params = ParameterTable()
        self.params.bind(self._resolve_parameters)
        self.units = "mm"
        self.path = ""
        self.created = fileformat.now()
        self.modified = False
        self.thumbnail: Optional[bytes] = None
        self.migrated_from: Optional[int] = None
        self.properties: Dict[str, str] = prefs.prefs().stamp({})
        # the columns its Bill of Materials shows, picked there and kept
        # with the assembly; empty is the usual set
        self.bom_columns: List[str] = []
        # section views kept by name (core/sections.py)
        self.section_views: Dict[str, Any] = {}
        # exploded views, for drawings and instructions: see explode.py
        self.exploded: List[Any] = []
        # what moves when, on a timeline: see studio.py
        self.animations: List[Any] = []
        self.rules = RuleSet()
        self.material = "Generic"
        # "" means "whatever the material comes in", which is what somebody
        # means when they pick a material and nothing else.  Setting it is
        # an override, and it changes not one gram.
        self.appearance = ""
        # which face is Front, and where Home is: Inventor keeps both in
        # the document, so a part opens the way it was set up
        self.view = ViewSetup()
        # a frame assembly's skeleton and members; None for any other
        self.frame = None
        self._density_override = None
        # see asmtools: component patterns, joints passing motion on,
        # holes and cutouts through several parts, keep-outs, and the
        # positional representations with the one it is in ("" Master)
        self.patterns: List[Any] = []
        self.motions: List[Any] = []
        # components fixed to each other, moving as one: see rigid.py
        self.rigid: List[Any] = []
        self.cuts: List[Any] = []
        # the assembly's own sketches (GitHub #56): drawn where the parts
        # are, for laying out, for hole centres, and for cuts through the
        # parts made from them; see AssemblySketch
        self.sketches: List["AssemblySketch"] = []
        # where the End of Features stands among the cuts: the index of the
        # first one left out, or None for all of them
        self.cuts_end: Optional[int] = None
        self.keepouts: List[Dict[str, Any]] = []
        self.representations: Dict[str, Dict[str, Any]] = {}
        self.representation = ""

        self.library = PartLibrary()
        self.shape: Optional[TopoDS_Shape] = None
        self.last_report = AssemblyReport()

        # tolerance stack-ups worked out on it (core/stackup.py)
        self.stackups: List[Dict[str, Any]] = []
        # static studies, see simulation/study.py
        self.studies: List[Dict[str, Any]] = []
        # what people say about it, pinned to its faces (core/comments.py)
        self.comments: List[Any] = []
        self._next_id = 1
        self._undo: List[str] = []
        self._redo: List[str] = []

    # ---------------------------------------------------------- parameters

    def rename_parameter(self, old: str, new: str) -> None:
        """A parameter renamed, in everything here that reads it."""
        from . import modelparams
        from .params import CONSTANTS, FUNCTIONS
        new = str(new).strip()
        if new == old:
            return
        if old not in self.params:
            raise ExpressionError("there is no parameter called %r" % old)
        if new in FUNCTIONS or new in CONSTANTS:
            raise ExpressionError("%r is a reserved name" % new)
        self.params.rename(old, new)
        to = {old: new}

        def say(text):
            return modelparams._substitute(text, to) if text else text
        for held, fields in ((self.constraints, ("offset", "low", "high")),
                             (self.work, ("offset", "angle")),
                             (self.patterns, (
                                 "count", "spacing", "count2", "spacing2",
                                 "angle"))):
            for item in held:
                for name in fields:
                    text = getattr(item, name, None)
                    if isinstance(text, str):
                        setattr(item, name, say(text))
        self.drivers = {k: say(v) for k, v in self.drivers.items()}

        class Features:                 # what is cut in the assembly
            params = ()
            features = list(getattr(self, "cuts", None) or ())
        modelparams.rewrite(Features, to)
        self.params.evaluate_all()
        self.modified = True

    def _foreign_names(self) -> set:
        """Names the offsets and parameters use that are not the assembly's.

        These can only be parts' parameters, box_d2, so when there are none
        no part needs to be read at all.
        """
        from .params import CONSTANTS, FUNCTIONS, referenced_names

        own = set(self.params.names())
        texts = [c.offset for c in self.constraints if c.offset]
        texts += [p.expression for p in self.params]
        out = set()
        for text in texts:
            try:
                names = referenced_names(text)
            except Exception:
                continue
            out.update(n for n in names
                       if n not in own and n not in FUNCTIONS
                       and n not in CONSTANTS)
        return out

    def _read_part(self, path: str):
        """A part for its parameters: the window's way, or from its file."""
        if self.component_reader is not None:
            return self.component_reader(path)
        from .assembly_params import load_unbuilt

        key = os.path.normcase(os.path.abspath(path))
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            return None
        hit = self._part_reads.get(key)
        if hit is not None and hit[0] == stamp:
            return hit[1]
        document = load_unbuilt(path)
        self._part_reads[key] = (stamp, document)
        return document

    def refresh_component_values(self, force: bool = False) -> None:
        """Read the parts' parameters, when anything here uses one.

        An offset written as plate_d3 needs the plate's d3 from the moment
        the assembly opens, not from the first time somebody looks at the
        Parameters table.
        """
        if not force and not self._foreign_names():
            return
        from .assembly_params import AssemblyParameters

        try:
            values = AssemblyParameters(self, self._read_part).part_scope()
        except Exception:
            return
        self.component_values = values
        self.params.evaluate_all()

    def _resolve_parameters(self) -> None:
        """The assembly's own parameters, able to read its parts' as well.

        An assembly parameter may be written as box_d2 * 2.  The parts'
        values are whatever the window last read into component_values;
        with none, such a parameter says it cannot find the name, which is
        the truth.
        """
        from . import modelparams

        expressions = {p.name: p.expression for p in self.params}
        order, cyclic = modelparams._order(expressions)
        scope = {k: v for k, v in (self.component_values or {}).items()
                 if k not in expressions}
        for name in order:
            param = self.params[name]
            if name in cyclic:
                param.error, param.value = "circular reference", 0.0
            else:
                try:
                    param.value = evaluate(param.expression, scope)
                    param.error = ""
                except ExpressionError as exc:
                    param.error, param.value = str(exc), 0.0
            scope[name] = param.value

    # ------------------------------------------------------------ identity

    @property
    def title(self) -> str:
        if self.path:
            return os.path.splitext(os.path.basename(self.path))[0]
        # what whoever made it called it, until it has a file
        return getattr(self, "called", "") or "Assembly%d" % getattr(
            self, "untitled", 1)

    @property
    def base_dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.path)) if self.path else ""

    def new_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    def unique_name(self, base: str) -> str:
        """Inventor's occurrence naming: Bracket:1, Bracket:2, and so on."""
        taken = {o.name for o in self.occurrences}
        i = 1
        while "%s:%d" % (base, i) in taken:
            i += 1
        return "%s:%d" % (base, i)

    # ------------------------------------------------------------ contents

    @property
    def components(self) -> List[ComponentRef]:
        """The referenced files, in placement order."""
        return [o.ref for o in self.occurrences]

    def occurrence(self, occurrence_id: int) -> Optional[Occurrence]:
        # where it was last time, looked at first: asked once for each of
        # five thousand components, a search each time took seconds
        held = self.occurrences
        where = getattr(self, "_where", None) or {}
        i = where.get(occurrence_id, -1)
        if 0 <= i < len(held) and held[i].id == occurrence_id:
            return held[i]
        found = None
        self._where = where = {}
        for i, o in enumerate(held):
            if o.id not in where:
                where[o.id] = i
                if o.id == occurrence_id:
                    found = o
        return found

    def constraint(self, constraint_id: int) -> Optional[AssemblyConstraint]:
        return next((c for c in self.constraints if c.id == constraint_id),
                    None)

    def constraints_on(self, occurrence_id: int) -> List[AssemblyConstraint]:
        return [c for c in self.constraints if c.uses(occurrence_id)]

    def place(self, target_path: str, label: str = "",
              base_dir: Optional[str] = None) -> Occurrence:
        """Place a file in the assembly, grounding the very first one.

        Inventor grounds the first component placed, and it is the right
        default: without one fixed body the whole assembly is free to drift
        wherever the solver happens to leave it.
        """
        base = base_dir if base_dir is not None else self.base_dir
        stem = os.path.splitext(os.path.basename(target_path))[0]
        ref = ComponentRef(
            # an unsaved assembly has no folder to be relative to, so the
            # absolute path is kept until the first save turns it relative
            path=(fileformat.relative_path(target_path, base) if base
                  else os.path.abspath(target_path).replace(os.sep, "/")),
            name=os.path.basename(target_path),
            label=label or stem,
        )
        occurrence = Occurrence(id=self.new_id(), ref=ref,
                                name=self.unique_name(label or stem),
                                grounded=not self.occurrences)
        self.occurrences.append(occurrence)
        self.modified = True
        return occurrence

    # the older component-level API, kept because a reference is still the
    # right unit for link checking and for the manifest
    def add_component(self, target_path: str, label: str = "",
                      base_dir: Optional[str] = None) -> ComponentRef:
        return self.place(target_path, label, base_dir).ref

    def remove_component(self, ref: ComponentRef) -> None:
        match = next((o for o in self.occurrences if o.ref is ref), None)
        if match is not None:
            self.remove_occurrence(match.id)

    def remove_occurrence(self, occurrence_id: int) -> None:
        """Drop an occurrence, and every constraint that mentioned it."""
        self.occurrences = [o for o in self.occurrences
                            if o.id != occurrence_id]
        self.constraints = [c for c in self.constraints
                            if not c.uses(occurrence_id)]
        # an adaptive sketch whose source goes stays where it last was,
        # the way Inventor's does: the link goes, the lines stay
        self.adaptive = [link for link in self.adaptive
                         if occurrence_id not in (link.target, link.source)]
        for view in self.exploded:
            view.forget(occurrence_id)
        for animation in self.animations:
            animation.forget(occurrence_id)
        self._forget_links()
        from .rigid import forget
        forget(self, occurrence_id)
        # a pattern loses a copy, or its original and with it the pattern
        for pattern in list(self.patterns):
            if occurrence_id in pattern.sources:
                self.patterns.remove(pattern)
                for row in pattern.members:
                    for oid in row:
                        held = self.occurrence(oid)
                        if held is not None:
                            held.pattern = 0
                continue
            pattern.members = [[i for i in row if i != occurrence_id]
                               for row in pattern.members]
        self.cuts = [c for c in self.cuts if c.source != occurrence_id]
        for cut in self.cuts:
            cut.targets = [t for t in cut.targets if t != occurrence_id]
        # a joint with one of its two parts gone goes too
        self.cuts = [c for c in self.cuts
                     if c.kind != "joint" or c.targets]
        self.modified = True

    def _forget_links(self) -> None:
        """Joints between constraints that are no longer here go too."""
        known = {c.id for c in self.constraints}
        self.motions = [m for m in self.motions
                        if m.driver in known and (
                            self.occurrence(m.within) is not None
                            if m.within else m.driven in known)]

    def add_adaptive(self, target: int, feature: int, record: int,
                     source: int, ref: Dict[str, Any], kind: str = "sketch"):
        """Tie a projection in one part's sketch to an edge of another, or
        (kind "extent") an extrusion's To to a face of another, or (kind
        "derive") a derived part to the part it comes from.  A feature has
        one of these, so a new one takes the old one's place."""
        from .adaptive import AdaptiveLink

        if kind in ("extent", "next", "derive"):
            self.adaptive = [link for link in self.adaptive
                             if not (link.kind == kind
                                     and link.target == target
                                     and link.feature == feature)]
        link = AdaptiveLink(id=self.new_id(), target=target, feature=feature,
                            record=record, source=source, ref=dict(ref),
                            kind=kind)
        self.adaptive.append(link)
        self.modified = True
        return link

    # -- the assembly's own sketches ---------------------------------------

    def sketch(self, sketch_id: int) -> Optional["AssemblySketch"]:
        return next((s for s in self.sketches if s.id == sketch_id), None)

    def add_sketch(self, sketch, name: str = "") -> "AssemblySketch":
        """A sketch kept in the assembly itself, not in any part."""
        taken = {s.name for s in self.sketches}
        n = 1
        while not name and "Sketch%d" % n in taken:
            n += 1
        held = AssemblySketch(id=self.new_id(), name=name or "Sketch%d" % n,
                              sketch=sketch)
        self.sketches.append(held)
        self.modified = True
        return held

    def remove_sketch(self, sketch_id: int) -> List[str]:
        """A sketch gone, and the cuts made from it with it.  The names
        of the cuts that went."""
        made = [c for c in self.cuts if c.kind in ("extrude", "sketch_holes")
                and getattr(c, "sketch", 0) == sketch_id]
        if self.cuts_end is not None:
            self.cuts_end -= sum(1 for i, c in enumerate(self.cuts)
                                 if c in made and i < self.cuts_end)
        self.cuts = [c for c in self.cuts if c not in made]
        self.sketches = [s for s in self.sketches if s.id != sketch_id]
        self.modified = True
        return [c.name for c in made]

    def add_constraint(self, constraint: AssemblyConstraint
                       ) -> AssemblyConstraint:
        constraint.id = constraint.id or self.new_id()
        if not constraint.name:
            existing = sum(1 for c in self.constraints
                           if c.kind == constraint.kind) + 1
            constraint.name = "%s:%d" % (
                KIND_LABELS.get(constraint.kind, constraint.kind), existing)
        self.constraints.append(constraint)
        self.modified = True
        return constraint

    def remove_constraint(self, constraint_id: int) -> None:
        self.constraints = [c for c in self.constraints
                            if c.id != constraint_id]
        self._forget_links()
        self.modified = True

    def ground(self, occurrence_id: int, grounded: bool) -> None:
        occurrence = self.occurrence(occurrence_id)
        if occurrence is not None:
            from .rigid import group_of
            group = group_of(self, occurrence_id)
            for oid in group.members if group else [occurrence_id]:
                self.occurrence(oid).grounded = grounded
            self.modified = True

    # ------------------------------------------------------------ link state

    def broken_links(self, base_dir: Optional[str] = None) -> List[BrokenLink]:
        base = base_dir if base_dir is not None else self.base_dir
        if not base:
            return []
        return fileformat.check_links(
            [o.ref for o in self.occurrences if not o.weld], base)

    def resolved_components(self, base_dir: Optional[str] = None
                            ) -> List[tuple]:
        """(reference, absolute path or None) for every component."""
        base = base_dir if base_dir is not None else self.base_dir
        return [(ref, ref.resolve(base) if base else None)
                for ref in self.components]

    def component_path(self, occurrence: Occurrence,
                       base_dir: Optional[str] = None) -> Optional[str]:
        base = base_dir if base_dir is not None else self.base_dir
        if occurrence.weld:
            from .welds import path_of
            return path_of(self, occurrence)
        if not base:
            # an unsaved assembly has nothing to be relative to, so the stored
            # path is already absolute
            candidate = occurrence.ref.path
            return candidate if candidate and os.path.exists(candidate) else None
        return occurrence.ref.resolve(base)

    # --------------------------------------------------------------- rebuild

    def active(self) -> List[Occurrence]:
        return [o for o in self.occurrences if not o.suppressed]

    def rebuild(self, base_dir: Optional[str] = None,
                depth: int = 0) -> AssemblyReport:
        """Load the bodies, re-find the constrained geometry, solve, place."""
        started = time.perf_counter()
        report = AssemblyReport()
        base = base_dir if base_dir is not None else self.base_dir
        from . import paramlink
        paramlink.refresh(self)
        report.warnings.extend(paramlink.problems(self))
        if self.patterns:
            from .asmtools import count_patterns
            count_patterns(self)

        if depth == 0:
            # every part not built yet, built on every core before the
            # assembly goes looking for them one at a time
            from .parts import leaf_parts
            wanted = []
            for occurrence in self.occurrences:
                if occurrence.suppressed:
                    continue
                path = self.component_path(occurrence, base)
                if path:
                    wanted += leaf_parts(path)
            try:
                self.library.prefetch(wanted)
            except Exception:
                pass            # the ordinary build below still builds them

        if getattr(self, "frame", None) is not None:
            from . import frames
            for problem in frames.sync(self):
                report.warnings.append(problem)
        # a frame placed here follows its skeleton: brought up to it first,
        # so the file read below is the frame as the skeleton is now
        for occurrence in self.occurrences:
            path = self.component_path(occurrence, base) \
                if not occurrence.suppressed else None
            if path and fileformat.is_assembly(path):
                from . import frames
                if frames.is_frame(path):
                    for problem in frames.refresh(path):
                        report.warnings.append("%s: %s" % (occurrence.label,
                                                           problem))
            # what the members became is read from their files below; the
            # library keeps them by date, so a member written just now is
            # read again
        self._drive_inside()
        self._read_at = {}
        for occurrence in self.occurrences:
            occurrence.error = ""
            occurrence._built = occurrence.state_key
            occurrence.shape = None
            occurrence._uncut = None
            if occurrence.suppressed:
                continue
            path = self.component_path(occurrence, base)
            if path is None and occurrence.weld:
                continue            # laid when the parts are in place
            if path is None:
                occurrence.error = ("file not found: %s"
                                    % (occurrence.ref.path or "(no path)"))
                report.missing.append(occurrence.label)
                continue
            if not occurrence.weld and path not in self._read_at:
                from .parts import stamp_of
                try:
                    self._read_at[path] = stamp_of(path)
                except OSError:
                    pass
            try:
                occurrence.shape = self.library.shape(
                    path, depth, state=occurrence.state_key)
            except FileFormatError as exc:
                occurrence.error = str(exc)
                report.errors.append("%s: %s" % (occurrence.label, exc))
            except Exception as exc:                 # a part that will not build
                occurrence.error = "could not build %s: %s" % (
                    os.path.basename(path), exc)
                report.errors.append(occurrence.error)

        # the parts may have changed since their parameters were last read
        self.refresh_component_values()
        report = self._solve_and_place(report, base, started)
        if self.adaptive and depth == 0 and not self._adapting:
            report = self._follow_adaptive(report, base_dir)
        return report

    def files_under(self) -> List[str]:
        """Every file placed here, however deep."""
        from .parts import files_under
        out: List[str] = []
        for o in self.active():
            path = None if o.weld else self.component_path(o)
            if path and path not in out:
                out.append(path)
        for path in list(out):
            out += [p for p in files_under(path) if p not in out]
        return out

    def behind(self) -> List[str]:
        """The files placed here that have been written, or whose linked
        parameters have, since their bodies were read."""
        from .parts import stamp_of
        out = []
        for path, at in getattr(self, "_read_at", {}).items():
            try:
                if stamp_of(path) != at:
                    out.append(path)
            except OSError:
                out.append(path)
        return out

    def _open_for_adaptive(self, path: str):
        """A part to move projected lines in, when no window holds it."""
        if self.part_opener is not None:
            return self.part_opener(path)
        from .document import Document

        key = os.path.normcase(os.path.abspath(path))
        held = self._adaptive_docs.get(key)
        if held is None:
            held = Document.load(path)
            held.rebuild()
            self._adaptive_docs[key] = held
        return held

    def _follow_adaptive(self, report: "AssemblyReport",
                         base_dir: Optional[str]) -> "AssemblyReport":
        """Move each adaptive sketch onto the edge it follows, and place
        the parts that changed again."""
        from . import adaptive

        self._adapting = True
        try:
            changed = adaptive.update(self, self._open_for_adaptive)
            if changed:
                if self.part_opener is None:
                    # nothing else holds them: written back, which is how
                    # the library below sees what they became
                    for document in changed:
                        if document.path:
                            document.save(document.path)
                            self.library.forget(document.path)
                report = self.rebuild(base_dir)
        finally:
            self._adapting = False
        for link in self.adaptive:
            if link.error:
                target = self.occurrence(link.target)
                report.warnings.append("%s: %s" % (
                    target.label if target else "adaptive sketch",
                    link.error))
        return report

    def resolve(self, base_dir: Optional[str] = None) -> AssemblyReport:
        """Solve again with the bodies already loaded.

        What a change to the relationships needs, and all it needs: a new
        constraint, an offset tried at 12 and then 13, a component let go
        after a drag.  Nothing is read from disk, which on a big assembly
        kept on a network drive is most of a rebuild.  Anything not loaded
        yet sends it the long way round.
        """
        started = time.perf_counter()
        base = base_dir if base_dir is not None else self.base_dir
        if self.patterns:
            from .asmtools import count_patterns
            count_patterns(self)
        if any(o.shape is None and not o.error for o in self.active()):
            return self.rebuild(base_dir)
        report = AssemblyReport()
        self._drive_inside()
        for occurrence in self.active():
            if occurrence.shape is not None \
                    and occurrence._built != occurrence.state_key:
                # a sub-assembly with something in it moved: its body as
                # it is now, and nothing else read again
                path = self.component_path(occurrence, base)
                shape = self.library.shape(
                    path, 0, state=occurrence.state_key) if path else None
                if shape is not None:
                    occurrence.shape, occurrence._uncut = shape, None
                    occurrence._built = occurrence.state_key
            if not occurrence.error:
                continue
            if occurrence.error.startswith("file not found"):
                report.missing.append(occurrence.label)
            else:
                report.errors.append(occurrence.error)
        report = self._solve_and_place(report, base, started)
        if self.adaptive and not self._adapting:
            # a component dragged or constrained somewhere new: what
            # follows it is moved now, not at the next full rebuild
            report = self._follow_adaptive(report, base_dir)
        return report

    def _drive_inside(self) -> None:
        """Joints from here to a constraint inside a sub-assembly: its
        value there, as the driving constraint stands now."""
        links = [m for m in self.motions if m.within]
        if not links:
            return
        from .asmtools import motion_value
        scope = dict(self.component_values or {})
        scope.update(self.params.scope())
        for link in links:
            occ, driver = self.occurrence(link.within), self.constraint(
                link.driver)
            if occ is None or driver is None or driver.suppressed:
                continue
            try:
                value = evaluate(driver.offset or "0", scope)
            except ExpressionError:
                continue
            value = self._driven(driver, value, scope, 1)
            value = self._held_in(driver, value)
            occ.flexible = True
            occ.flex[link.inside] = "%.9g" % motion_value(self, link, value)

    # ------------------------------------------------------------ dragging

    def begin_drag(self, occurrence_id: int) -> None:
        """A component is about to be dragged: its constraints are found
        on the bodies once, not on every move of the mouse (#29)."""
        saved = {c.id: c.error for c in self.constraints}
        try:
            resolved = self._resolve_constraints(AssemblyReport())
        finally:
            for constraint in self.constraints:
                constraint.error = saved.get(constraint.id, constraint.error)
        from .rigid import holds
        occurrence_id = holds(self).get(occurrence_id, (occurrence_id,))[0]
        self._drag_held = [c for c in resolved
                           if occurrence_id in (c.occ_a, c.occ_b)]
        # one that a gear or a rack ties to another takes it along
        from .linked import drag_of
        self._drag_link = drag_of(self, occurrence_id, resolved)
        if self._drag_link is not None:
            self._drag_held = self._drag_link.held

    def drag_to(self, occurrence_id: int, wanted, carry: bool = True
                ) -> bool:
        """Put a dragged component as near ``wanted`` as its constraints
        let it, everything else held where it is: a part mated to a face
        slides over the face, one on an axis turns and slides along it.
        True when it could go there at all.  What a link ties to it comes
        along, unless ``carry`` is off, which only tries the part."""
        occurrence = self.occurrence(occurrence_id)
        if occurrence is None:
            return False
        from . import rigid
        lead = rigid.holds(self).get(occurrence_id)
        if lead is not None:
            # the group goes where the one held takes it
            wanted = rigid.compose(wanted, rigid.inverse(lead[1]))
            occurrence_id = lead[0]
            occurrence = self.occurrence(occurrence_id)
        held = getattr(self, "_drag_held", None)
        if not held or occurrence.grounded:
            occurrence.placement = wanted
            rigid.place(self)
            return True
        placements = {o.id: o.placement.copy() for o in self.active()
                      if o.shape is not None}
        placements[occurrence_id] = wanted.copy()
        report = constraints3d.solve(placements, held, [occurrence_id])
        if not report.ok:
            return False
        before = {o.id: o.placement.copy() for o in self.occurrences}
        occurrence.placement = placements[occurrence_id]
        rigid.place(self)
        link = getattr(self, "_drag_link", None)
        return link.carry(before) if carry and link is not None else True

    def end_drag(self) -> None:
        self._drag_held = self._drag_link = None

    def freedom(self) -> constraints3d.Freedom:
        """How many motions each free component still has, and which
        constraints add nothing; read from the constraints as they stand
        (after a rebuild or resolve), without moving anything."""
        saved = {c.id: c.error for c in self.constraints}
        resolved = self._resolve_constraints(AssemblyReport())
        for constraint in self.constraints:
            constraint.error = saved.get(constraint.id, constraint.error)
        placements = {o.id: o.placement.copy() for o in self.active()
                      if o.shape is not None}
        from .asm_work import fixed_placements
        fixed_placements(placements, resolved)
        from .rigid import holds
        led = holds(self)
        free = [o.id for o in self.active()
                if o.shape is not None and not o.grounded
                and not o.weld and o.id not in led]
        found = constraints3d.freedom(placements, resolved, free)
        for oid, (lead, _pose) in led.items():
            if lead in found.dof:
                found.dof[oid] = found.dof[lead]
        return found

    def _solve_and_place(self, report: AssemblyReport, base: Optional[str],
                         started: float) -> AssemblyReport:
        """Find the constrained geometry, solve, and put everything there."""
        if self._foreign_names() - set(self.component_values or {}):
            self.refresh_component_values()
        from . import rigid
        rigid.follow_moves(self)
        led = rigid.holds(self)
        resolved = self._resolve_constraints(report)

        placements = {o.id: o.placement.copy() for o in self.active()
                      if o.shape is not None}
        from .asm_work import fixed_placements
        fixed_placements(placements, resolved)
        free = [o.id for o in self.active()
                if o.shape is not None and not o.grounded
                and not o.pattern and not o.weld and o.id not in led]
        copies = [o for o in self.active() if o.pattern and any(
            o.id in (c.occ_a, c.occ_b) for c in resolved)]
        from .placing import squared
        leading = {lead for lead, _pose in led.values()}
        squared(placements, resolved, [i for i in free if i not in leading])
        for _turn in range(4):
            solved = constraints3d.solve(placements, resolved, free)
            for occurrence in self.active():
                if occurrence.id in placements:
                    occurrence.placement = placements[occurrence.id]
            rigid.place(self)
            if not copies:
                break
            # something is constrained to a pattern's copy: the copies go
            # where their originals now are, and it goes after them
            from .asmtools import place_patterns, pose
            was = {o.id: pose(o.placement) for o in copies}
            place_patterns(self)
            if all(abs(pose(o.placement) - was[o.id]).max() < 1e-7
                   for o in copies):
                break
            placements = {o.id: o.placement.copy() for o in self.active()
                          if o.shape is not None}
            fixed_placements(placements, resolved)
        for occurrence in self.active():
            target = self.occurrence(occurrence.follows) \
                if occurrence.follows else None
            if target is not None:
                occurrence.placement = target.placement.copy()
        if any(o.weld for o in self.occurrences):
            from .welds import sync
            report.warnings.extend(sync(self))
        if self.patterns:
            from .asmtools import place_patterns
            place_patterns(self)
        if self.cuts or any(o._uncut is not None for o in self.occurrences):
            from .asmtools import apply_cuts
            for problem in apply_cuts(self):
                report.warnings.append(problem)

        for constraint in self.constraints:
            if constraint.id in solved.unsatisfied and not constraint.error:
                constraint.error = "cannot be satisfied with the others"
            elif getattr(constraint, "_fresh", False):
                # a new joint's turn is 0 where it first came to stand
                constraint._fresh = False
                if constraint.loose:
                    from .asmtools import across
                    across(self, constraint)

        bodies, members, names = [], [], []
        for occurrence in self.active():
            if not occurrence.visible:
                continue
            placed = occurrence.placed()
            if placed is None:
                continue
            bodies.append(placed)
            members.append(self.component_path(occurrence, base))
            names.append(occurrence.name)
        self.shape = kernel.compound(bodies) if bodies else None
        # which file each body in that compound came from, in its order, so
        # an assembly placed in another can still show every part in its
        # own colour rather than all of them in one
        self.members = members
        self.member_names = names

        report.placed = sum(1 for o in self.active() if o.shape is not None)
        report.dof = solved.dof
        report.solver = solved.message
        report.ok = (not report.missing and not report.errors and solved.ok)
        report.duration = time.perf_counter() - started
        self.last_report = report
        return report

    def _resolve_constraints(self, report: AssemblyReport
                             ) -> List[ResolvedConstraint]:
        """Re-find each constrained face or edge on the body as it is now.

        When the reference rebinds, the stored frame is refreshed from what
        was found - so editing a part moves the constraint with the geometry.
        When it does not, the last known frame is kept and used anyway: a
        stale frame still holds the assembly together, which beats dropping
        the constraint the moment somebody adds a fillet.
        """
        # an offset may name a part's parameter, box_d2, as well as one of
        # the assembly's own
        scope = dict(self.component_values or {})
        scope.update(self.params.scope())
        out: List[ResolvedConstraint] = []

        for constraint in self.constraints:
            constraint.error = ""
            if constraint.suppressed:
                continue

            frames = []
            broken = False
            for attachment in (constraint.a, constraint.b):
                if attachment.occurrence == 0:
                    # the assembly itself, which never moves (GitHub #46)
                    from .asm_work import assembly_frame
                    frame = assembly_frame(self, attachment)
                    if frame is None:
                        constraint.error = ("%s is gone" % (
                            attachment.text or "what it held on to"))
                        broken = True
                        break
                    frames.append(frame)
                    continue
                occurrence = self.occurrence(attachment.occurrence)
                if occurrence is None or occurrence.suppressed:
                    constraint.error = "a component it uses is not here"
                    broken = True
                    break
                if occurrence.shape is None:
                    constraint.error = "%s has no body" % occurrence.label
                    broken = True
                    break
                gone = next((held.named for held in
                             attachment.faces or [attachment]
                             if held.named and not self.follow_name(
                                 held, occurrence)), None)
                if gone is not None:
                    constraint.error = ("%s has nothing called %s"
                                        % (occurrence.label, gone))
                    broken = True
                    break
                if attachment.kind == "port":
                    from .asmtools import port_frame
                    frames.append(port_frame(self, attachment, occurrence))
                    continue
                frame = self._frame_for(attachment, occurrence.shape)
                if constraint.style == "profile":
                    from .positions import profile_frame
                    frame = profile_frame(attachment, occurrence.shape, frame)
                frames.append(frame)

            if broken:
                continue
            if any(f is None for f in frames):
                constraint.error = "the geometry it held on to is gone"
                report.errors.append("%s: %s" % (constraint.name,
                                                 constraint.error))
                continue
            if not constraints3d.compatible(frames[0], frames[1],
                                            constraint.kind):
                constraint.error = constraints3d.describe(
                    constraint.kind, frames[0], frames[1])
                report.errors.append("%s: %s" % (constraint.name,
                                                 constraint.error))
                continue

            try:
                offset = evaluate(constraint.offset or "0", scope)
            except ExpressionError as exc:
                # placed at no offset rather than dropped, and said why
                offset = 0.0
                constraint.error = "offset %s: %s" % (constraint.offset, exc)
                report.warnings.append("%s: %s" % (constraint.name,
                                                   constraint.error))
            if self.motions:
                offset = self._driven(constraint, offset, scope)
            if constraint.kind == constraints3d.SLOT:
                from .positions import measure_slot
                measure_slot(self, constraint)
            extra = self._of_a_joint(constraint, scope, report) \
                if (constraint.kind in constraints3d.JOINTS
                    or constraint.loose or constraint.across) else {}
            if constraint.middle is not None:
                from .positions import middle_of
                extra["middle"], why = middle_of(self, constraint)
                if why:
                    constraint.error = why
                    report.errors.append("%s: %s" % (constraint.name, why))
                    continue
            if constraint.low or constraint.high:
                from .asmtools import clamp
                offset = clamp(self, constraint, offset)
            out.append(ResolvedConstraint(
                id=constraint.id, kind=constraint.kind,
                occ_a=constraint.a.occurrence, occ_b=constraint.b.occurrence,
                frame_a=frames[0], frame_b=frames[1],
                offset=offset, flip=constraint.flip,
                about=tuple(constraint.about) if constraint.about
                else None, **extra))
        from .rigid import redirect
        return redirect(self, out)

    def _of_a_joint(self, constraint: "AssemblyConstraint", scope, report
                    ) -> Dict[str, Any]:
        """What a joint says beyond a constraint: its gap, whether it is
        free to move and between what."""
        from .asmtools import across

        def said(text: str, what: str) -> Optional[float]:
            if not text:
                return None
            try:
                return float(evaluate(text, scope))
            except ExpressionError as exc:
                constraint.error = "%s %s: %s" % (what, text, exc)
                report.warnings.append("%s: %s" % (constraint.name,
                                                   constraint.error))
                return None
        if not constraint.across and constraint.kind in (
                set(constraints3d.JOINTS)
                - {constraints3d.BALL, constraints3d.PLANAR}):
            across(self, constraint)
            constraint._fresh = True
        # one a link sets, or that sets another, stands at its value
        tied = any(constraint.id in (m.driver, m.driven)
                   for m in self.motions)
        low, high = said(constraint.low, "least"), said(constraint.high,
                                                        "most")
        if low is not None and high is not None and low > high:
            low, high = high, low
        return dict(
            gap=said(constraint.gap, "gap") or 0.0,
            loose=constraint.loose and not tied
            and (constraint.kind in constraints3d.VALUED
                 or constraint.kind not in constraints3d.JOINTS),
            low=low, high=high,
            across=tuple(tuple(v) for v in constraint.across)
            if constraint.across else None)

    def _driven(self, constraint: "AssemblyConstraint", offset: float,
                scope, depth: int = 0) -> float:
        """A constraint's value as a joint driving it says, from the
        driving constraint's own value (which may be driven in turn)."""
        from .asmtools import motion_value

        link = next((m for m in self.motions
                     if m.driven == constraint.id), None)
        driver = self.constraint(link.driver) if link else None
        if driver is None or driver.suppressed or depth > 8:
            return offset
        try:
            value = evaluate(driver.offset or "0", scope)
        except ExpressionError:
            return offset
        value = self._driven(driver, value, scope, depth + 1)
        return motion_value(self, link, self._held_in(driver, value))

    def _held_in(self, constraint: "AssemblyConstraint", value: float
                 ) -> float:
        """A driving constraint's value as its own limits leave it."""
        from .asmtools import clamp
        return clamp(self, constraint, value) \
            if constraint.low or constraint.high else value

    def follow_name(self, attachment: Attachment,
                    occurrence: "Occurrence") -> bool:
        """Point a named attachment at whatever its part calls that name
        now: Inventor's named geometry, seen through the component."""
        path = self.component_path(occurrence)
        if path is None:
            return False
        held = self.library.names(path).get(attachment.named)
        if not held:
            return False
        try:
            ref = ShapeRef.from_dict(held[0])
        except Exception:
            return False
        if attachment.ref is None or \
                attachment.ref.to_dict() != ref.to_dict() \
                or not attachment.frame or not attachment.frame.kind:
            attachment.ref = ref
            attachment.kind = ref.kind if ref.kind in ("face", "edge") \
                else attachment.kind
            # where it is now, in the part's own coordinates: the frame
            # the solver works from, which a named face that has moved
            # must not keep from before
            if occurrence.shape is not None:
                try:
                    found = ref.resolve(occurrence.shape)
                except Exception:
                    found = None
                frame = frame_from_shape(found) if found is not None \
                    else None
                if frame is None:
                    return False
                attachment.frame = frame
        return True

    def world_shape(self, attachment: Attachment) -> Optional[TopoDS_Shape]:
        """The picked face or edge itself, where its component sits."""
        if not attachment or not attachment.valid or attachment.ref is None:
            return None
        occurrence = self.occurrence(attachment.occurrence)
        if occurrence is None or occurrence.shape is None:
            return None
        try:
            found = attachment.ref.resolve(occurrence.shape)
        except Exception:
            return None
        if found is None:
            return None
        return found.Moved(occurrence.placement.location())

    def world_frame(self, attachment: Attachment) -> Optional[Frame]:
        """Where an attachment's geometry actually is, in the assembly.

        Frames are stored in the part's own coordinates, because that is
        what survives the component being moved; the solver applies each
        placement as it goes.  Anything that wants to *draw* the geometry -
        an arrow showing which way a face looks - needs the same sum done
        once, in world space.
        """
        if not attachment or not attachment.valid:
            return None
        if attachment.occurrence == 0:
            # the assembly itself: already where it is (GitHub #46)
            from .asm_work import assembly_frame
            return assembly_frame(self, attachment)
        occurrence = self.occurrence(attachment.occurrence)
        if occurrence is None or occurrence.shape is None:
            return None
        local = self._frame_for(attachment, occurrence.shape)
        if local is None:
            return None
        placement = occurrence.placement
        return Frame(local.kind,
                     placement.apply_point(local.origin),
                     placement.apply_direction(local.direction),
                     local.radius, local.label)

    def work_item(self, item_id: int):
        """One of the assembly's work planes, axes or points, by id."""
        return next((w for w in self.work if w.id == item_id), None)

    def _new_work_id(self) -> int:
        return self.new_id()

    @staticmethod
    def _frame_for(attachment: Attachment,
                   shape: TopoDS_Shape) -> Optional[Frame]:
        """The constrained geometry on the body as it stands now.

        The fingerprint match is tried first.  When it misses - a face that
        moved further than the naming tolerance allows, which a part getting
        thicker does easily - the stored index is taken instead, but only if
        what it lands on is still recognisably the same sort of thing: same
        frame kind, same radius, still facing the same way in the part's own
        coordinates.  That check is what keeps an index fallback from quietly
        mating the wrong face.
        """
        cached = attachment.frame
        ref = attachment.ref
        if attachment.faces:
            ends = [AssemblyDocument._frame_for(f, shape)
                    for f in attachment.faces]
            if all(ends):
                from .positions import between
                attachment.frame = between(*ends) or cached
            return attachment.frame
        if ref is None:
            return cached if cached else None

        # Finding a face again means looking through every face of the
        # body, which for a part read from a STEP file is thousands, and
        # it was done for every relationship on every solve.  The same
        # body and the same reference find the same face, so the answer is
        # kept until the body changes.
        try:
            key = (hash(shape), json.dumps(ref.to_dict(), sort_keys=True))
        except Exception:                                   # noqa: BLE001
            key = None
        if key is not None and key in _FRAMES:
            frame = _FRAMES[key]
            if frame is not None and _same_sort(cached, frame):
                attachment.frame = frame
                return frame
            return cached if cached else None

        try:
            found = ref.resolve(shape)
        except Exception:
            found = None
        frame = frame_from_shape(found) if found is not None else None
        if key is not None:
            if len(_FRAMES) > FRAME_CACHE_SIZE:
                _FRAMES.clear()
            _FRAMES[key] = frame
        if frame is None or not _same_sort(cached, frame):
            return cached if cached else None

        attachment.frame = frame
        _refresh(ref, shape, found)
        return frame

    def attach(self, occurrence: Occurrence, kind: str,
               local_subshape: TopoDS_Shape) -> Optional[Attachment]:
        """Build an attachment from a picked face or edge of a component.

        ``local_subshape`` is in the component's own coordinates - the caller
        strips the placement first, which is free because the placed body
        shares its geometry with the cached original.
        """
        frame = frame_from_shape(local_subshape)
        if frame is None or occurrence.shape is None:
            return None
        pool = (kernel.edges(occurrence.shape) if kind == "edge"
                else kernel.faces(occurrence.shape))
        index = next((i for i, candidate in enumerate(pool)
                      if candidate.IsSame(local_subshape)), None)
        if index is None:
            # The same face, held through a different chain of locations
            # that comes to the same place: taking the placement off a
            # picked face composes it with its inverse rather than undoing
            # it.  A part that repeats one face in many places, the pins of
            # an imported chip, has to be told apart by where each sits.
            want = local_subshape.Location().Transformation()
            index = next((i for i, candidate in enumerate(pool)
                          if candidate.IsPartner(local_subshape)
                          and _same_trsf(candidate.Location().Transformation(),
                                         want)), None)
        if index is None:
            # the same surface, wherever it is held, as a last resort
            index = next((i for i, candidate in enumerate(pool)
                          if candidate.TShape() == local_subshape.TShape()),
                         None)
        ref = (ShapeRef.capture(pool[index], kind, index)
               if index is not None
               else ShapeRef.capture(local_subshape, kind, 0))
        if index is not None:
            # which feature of the part made the face, where the part knows
            ref.attach_roles(occurrence.shape, pool[index])
        attachment = Attachment(occurrence=occurrence.id, kind=kind,
                                ref=ref, frame=frame)
        # a face the part has named is held by its name, so the constraint
        # follows it through whatever the part goes through later
        if index is not None:
            attachment.named = self._name_in_part(occurrence, pool[index])
        return attachment

    def _name_in_part(self, occurrence: "Occurrence", local) -> str:
        path = self.component_path(occurrence)
        if path is None or occurrence.shape is None:
            return ""
        for name, held in self.library.names(path).items():
            try:
                found = ShapeRef.from_dict(held[0]).resolve(occurrence.shape)
            except Exception:
                continue
            if found is not None and found.IsSame(local):
                return name
        return ""

    @property
    def density(self) -> float:
        """g/cm3, from the named material, unless the file overrode it."""
        if self._density_override is not None:
            return self._density_override
        return materials.library().material(self.material).density

    @density.setter
    def density(self, value: float) -> None:
        self._density_override = max(0.0, float(value))

    @property
    def material_appearance(self):
        lib = materials.library()
        if self.appearance:
            return lib.appearance(self.appearance)
        return lib.appearance_for(self.material)

    def mass_properties(self) -> Dict[str, Any]:
        """Same shape of answer as a part, so the panel needs no special case."""
        if self.shape is None:
            return {}
        from .document import measure_everywhere
        measure_everywhere(self.shape)
        props = kernel.geometry_properties(self.shape)
        props["mass_g"] = props["volume_mm3"] / 1000.0 * self.density
        return props

    # ------------------------------------------------------------ edit stack

    def snapshot(self) -> str:
        return json.dumps(self.to_dict())

    # An undo step is the assembly as it was, and, for an edit that writes
    # files of its own (a frame's or a pipe's: the frame assembly and the
    # parts of its members, fittings and insulation), those folders as they
    # were too.  Undoing writes them back, files the edit made are taken
    # away and files it removed come back; redo does the same the other
    # way.  Without them, a frame edit took no step at all, so Ctrl+Z went
    # back past it to whatever came before, several changes at once.

    @staticmethod
    def _folders_now(folders: Sequence[str]) -> Dict[str, Optional[Dict[
            str, bytes]]]:
        import zlib
        out: Dict[str, Optional[Dict[str, bytes]]] = {}
        for folder in folders:
            if not os.path.isdir(folder):
                out[folder] = None
                continue
            held = {}
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                if os.path.isfile(path):
                    with open(path, "rb") as fp:
                        held[name] = zlib.compress(fp.read(), 3)
            out[folder] = held
        return out

    @staticmethod
    def _put_folders(saved: Dict[str, Optional[Dict[str, bytes]]]) -> None:
        import shutil
        import zlib
        for folder, files in saved.items():
            if files is None:
                if os.path.isdir(folder):
                    shutil.rmtree(folder, ignore_errors=True)
                continue
            os.makedirs(folder, exist_ok=True)
            for name in os.listdir(folder):
                path = os.path.join(folder, name)
                if os.path.isfile(path) and name not in files:
                    try:
                        os.remove(path)
                    except OSError:
                        pass
            for name, blob in files.items():
                data = zlib.decompress(blob)
                path = os.path.join(folder, name)
                try:
                    with open(path, "rb") as fp:
                        if fp.read() == data:
                            continue
                except OSError:
                    pass
                with open(path, "wb") as fp:
                    fp.write(data)

    def push_undo(self, folders: Sequence[str] = ()) -> None:
        """Keep the assembly as it is now for Ctrl+Z, and ``folders`` with
        it when the edit about to happen writes files there."""
        entry = (self.snapshot(), self._folders_now(list(folders))) \
            if folders else self.snapshot()
        before = undostep.Before(self, None if folders else entry)
        self._undo.append(entry)
        del self._undo[:-60]
        self._redo.clear()
        # an edit that writes files of its own always is something
        unsaved.step_kept(self, None if folders else entry)
        undostep.pushed(self, before)

    def drop_undo(self) -> None:
        """Forget the last step without going back to it."""
        if self._undo:
            self._undo.pop()

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _step(self, source: list, target: list) -> None:
        entry = source.pop()
        if isinstance(entry, tuple):
            snap, saved = entry
            target.append((self.snapshot(), self._folders_now(list(saved))))
            self._put_folders(saved)
        else:
            snap = entry
            target.append(self.snapshot())
        self.load_dict(json.loads(snap))
        self.modified = True
        # what was read from the files put back is read again
        self.reload_changed = True

    def _skip_same(self, stack: list) -> None:
        """Steps that are the assembly exactly as it is now go: a dialog
        opened and cancelled, or a constraint window closed with nothing
        more placed, leaves one, and Ctrl+Z on it would do nothing."""
        now = None
        while stack and isinstance(stack[-1], str):
            now = now or self.snapshot()
            if stack[-1] != now:
                break
            stack.pop()

    def undo(self) -> bool:
        self._skip_same(self._undo)
        if not self._undo:
            return False
        self._step(self._undo, self._redo)
        return True

    def redo(self) -> bool:
        self._skip_same(self._redo)
        if not self._redo:
            return False
        self._step(self._redo, self._undo)
        return True

    # ------------------------------------------------------- serialisation

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "properties": dict(self.properties),
            "rules": self.rules.to_list(),
            "next_id": self._next_id,
            "parameters": self.params.to_list(),
            "parameter_drivers": dict(self.drivers),
            "occurrences": [o.to_dict() for o in self.occurrences],
            "constraints": [c.to_dict() for c in self.constraints],
            "work": [w.to_dict() for w in self.work],
            "material": self.material,
            "appearance": self.appearance,
            "density": self.density,
            "bom_columns": list(self.bom_columns),
            "section_views": dict(self.section_views),
            # a mirror of the occurrence list in the plain reference form, so
            # anything that only wants to know what this file depends on can
            # read it without understanding placements
            "components": [o.ref.to_dict() for o in self.occurrences],
            "view": self.view.to_dict(),
            "frame": self.frame.to_dict() if getattr(self, "frame", None)
            else None,
            **({"adaptive": [link.to_dict() for link in self.adaptive]}
               if self.adaptive else {}),
            **({"exploded": [v.to_dict() for v in self.exploded]}
               if self.exploded else {}),
            **({"patterns": [p.to_dict() for p in self.patterns]}
               if self.patterns else {}),
            **({"motions": [m.to_dict() for m in self.motions]}
               if self.motions else {}),
            **({"rigid": [g.to_dict() for g in self.rigid]}
               if self.rigid else {}),
            **({"cuts": [c.to_dict() for c in self.cuts]}
               if self.cuts else {}),
            **({"sketches": [s.to_dict() for s in self.sketches]}
               if self.sketches else {}),
            **({"cuts_end": self.cuts_end}
               if self.cuts_end is not None else {}),
            **({"keepouts": [dict(k) for k in self.keepouts]}
               if self.keepouts else {}),
            **({"stackups": [dict(s) for s in self.stackups]}
               if self.stackups else {}),
            **({"studies": [dict(s) for s in self.studies]}
               if self.studies else {}),
            **comments.written(self),
            **({"animations": [a.to_dict() for a in self.animations]}
               if self.animations else {}),
            **({"representations": dict(self.representations),
                "representation": self.representation}
               if self.representations else {}),
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self.units = data.get("units", "mm")
        self.properties = {str(k): str(v)
                           for k, v in (data.get("properties") or {}).items()}
        self.section_views = sections.read(data.get("section_views"))
        self.bom_columns = [str(c) for c in data.get("bom_columns") or []]
        from .explode import ExplodedView
        from .studio import Animation
        self.animations = [Animation.from_dict(a)
                           for a in data.get("animations") or []]
        self.exploded = [ExplodedView.from_dict(v)
                         for v in data.get("exploded") or []]
        self.view = ViewSetup.from_dict(data.get("view"))
        from .frames import FrameDefinition
        self.frame = FrameDefinition.from_dict(data.get("frame"))
        trusted = self.rules.trusted
        self.rules.load(data.get("rules"))
        self.rules.trusted = trusted
        self.material = data.get("material", "Generic")
        self.appearance = str(data.get("appearance", ""))
        self._density_override = None
        stored = data.get("density")
        known = materials.library().materials.get(self.material)
        if stored is not None and (known is None
                                   or abs(float(stored) - known.density)
                                   > 1e-9):
            self._density_override = float(stored)
        self.drivers = {str(k): str(v) for k, v in
                        (data.get("parameter_drivers") or {}).items()}
        self.params = ParameterTable()
        self.params.bind(self._resolve_parameters)
        self.params.load(data.get("parameters", []))

        raw = data.get("occurrences")
        if raw is None:
            # an assembly written before placements existed: every reference
            # becomes an occurrence at the origin
            raw = [{"ref": c} for c in data.get("components", [])]
        self.occurrences = [Occurrence.from_dict(o) for o in raw]
        self.constraints = [AssemblyConstraint.from_dict(c)
                            for c in data.get("constraints", [])]
        from .asm_work import WorkItem
        self.work = [WorkItem.from_dict(w) for w in data.get("work") or []]
        from .adaptive import AdaptiveLink
        self.adaptive = [AdaptiveLink.from_dict(a)
                         for a in data.get("adaptive") or []]
        from .asmtools import AssemblyCut, ComponentPattern, MotionLink
        self.patterns = [ComponentPattern.from_dict(p)
                         for p in data.get("patterns") or []]
        self.motions = [MotionLink.from_dict(m)
                        for m in data.get("motions") or []]
        from .rigid import RigidGroup
        self.rigid = [RigidGroup.from_dict(g)
                      for g in data.get("rigid") or []]
        self._rigid_at = {}
        self.cuts = [AssemblyCut.from_dict(c) for c in data.get("cuts") or []]
        self.sketches = [AssemblySketch.from_dict(s)
                         for s in data.get("sketches") or []]
        end = data.get("cuts_end")
        self.cuts_end = int(end) if end is not None else None
        self.keepouts = [dict(k) for k in data.get("keepouts") or []]
        self.stackups = [dict(s) for s in data.get("stackups") or []]
        self.studies = [dict(s) for s in data.get("studies") or []]
        self.comments = comments.read(data.get("comments"))
        self.representations = {str(k): dict(v) for k, v in
                                (data.get("representations") or {}).items()}
        self.representation = str(data.get("representation", "") or "")

        for occurrence in self.occurrences:
            if not occurrence.name:
                occurrence.name = self.unique_name(
                    occurrence.ref.label
                    or os.path.splitext(occurrence.ref.name)[0] or "Component")

        known = ([o.id for o in self.occurrences]
                 + [c.id for c in self.constraints]
                 + [link.id for link in self.adaptive]
                 + [p.id for p in self.patterns]
                 + [m.id for m in self.motions]
                 + [g.id for g in self.rigid]
                 + [c.id for c in self.cuts]
                 + [s.id for s in self.sketches]
                 + [w.id for w in self.work]
                 + [c.id for c in self.comments])
        self._next_id = max(int(data.get("next_id", 1)),
                            (max(known) + 1) if known else 1)
        for occurrence in self.occurrences:
            if not occurrence.id:
                occurrence.id = self.new_id()

    def save(self, path: Optional[str] = None,
             thumbnail: Optional[bytes] = None) -> str:
        from .. import APP_NAME, __version__

        path = path or self.path
        if not path:
            raise ValueError("no path given")

        previous = self.base_dir
        written_path = fileformat.ensure_extension(path, ASSEMBLY)
        new_base = os.path.dirname(os.path.abspath(written_path))
        if not previous:
            # the assembly has never been saved, so its components were stored
            # as absolute paths; now there is a folder to be relative to
            self._make_relative(new_base)
        elif os.path.normcase(previous) != os.path.normcase(new_base):
            self._rebase(previous, new_base)
        if any(o.weld for o in self.occurrences):
            from .welds import store
            store(self, self.path or "", os.path.abspath(written_path))

        from . import paramlink
        paramlink.rebase(self, written_path)
        # the manifest carries the reference list too, so a broken assembly
        # can be diagnosed without unpacking the model data
        written = fileformat.write(
            path, ASSEMBLY, self.to_dict(), units=self.units,
            thumbnail=thumbnail, created=self.created,
            application="%s %s" % (APP_NAME, __version__),
            references=[{"path": c.path, "name": c.name}
                        for c in self.components]
            + paramlink.references(self),
        )
        self.path = written
        self.modified = False
        unsaved.note_saved(self)
        return written

    def _rebase(self, old_base: str, new_base: str) -> None:
        """Keep relative component paths pointing at the same files.

        Save As into another folder would otherwise silently break every
        link, which is the single most annoying thing an assembly can do.
        """
        for ref in self.components:
            if not ref.path or os.path.isabs(ref.path):
                continue
            absolute = os.path.normpath(os.path.join(old_base, ref.path))
            ref.path = fileformat.relative_path(absolute, new_base)

    def _make_relative(self, base: str) -> None:
        for ref in self.components:
            if ref.path and os.path.isabs(ref.path):
                ref.path = fileformat.relative_path(ref.path, base)

    @classmethod
    def load(cls, path: str) -> "AssemblyDocument":
        opened = fileformat.read(path, expected_type=ASSEMBLY)
        doc = cls()
        doc.path = path
        doc.load_dict(opened.geometry)
        doc.units = opened.manifest.units or doc.units
        doc.created = opened.manifest.created or doc.created
        doc.thumbnail = opened.thumbnail
        doc.migrated_from = opened.migrated_from
        doc.modified = opened.migrated_from is not None
        return doc


class DrawingDocument:
    """Sheets of views taken from a part or an assembly."""

    doc_type = DRAWING

    def __init__(self) -> None:
        self.units = "mm"
        self.sheet_size = "A3"
        self.scale = "1:1"
        self.source = ComponentRef()
        self.views: List[Dict[str, Any]] = []
        self.path = ""
        self.created = fileformat.now()
        self.modified = False
        self.thumbnail: Optional[bytes] = None
        self.migrated_from: Optional[int] = None

    @property
    def title(self) -> str:
        if self.path:
            return os.path.splitext(os.path.basename(self.path))[0]
        return "Drawing1"

    @property
    def base_dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.path)) if self.path else ""

    def set_source(self, target_path: str,
                   base_dir: Optional[str] = None) -> ComponentRef:
        base = base_dir if base_dir is not None else self.base_dir
        self.source = ComponentRef(
            path=(fileformat.relative_path(target_path, base) if base
                  else os.path.basename(target_path)),
            name=os.path.basename(target_path),
            label=os.path.splitext(os.path.basename(target_path))[0],
        )
        self.modified = True
        return self.source

    def broken_links(self, base_dir: Optional[str] = None) -> List[BrokenLink]:
        base = base_dir if base_dir is not None else self.base_dir
        if not base or not self.source.path:
            return []
        return fileformat.check_links([self.source], base)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "sheet_size": self.sheet_size,
            "scale": self.scale,
            "source": self.source.to_dict(),
            "views": list(self.views),
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self.units = data.get("units", "mm")
        self.sheet_size = data.get("sheet_size", "A3")
        self.scale = data.get("scale", "1:1")
        self.source = ComponentRef.from_dict(data.get("source", {}))
        self.views = list(data.get("views", []))

    def save(self, path: Optional[str] = None,
             thumbnail: Optional[bytes] = None) -> str:
        from .. import APP_NAME, __version__

        path = path or self.path
        if not path:
            raise ValueError("no path given")
        references = ([{"path": self.source.path, "name": self.source.name}]
                      if self.source.path else [])
        written = fileformat.write(
            path, DRAWING, self.to_dict(), units=self.units,
            thumbnail=thumbnail, created=self.created,
            application="%s %s" % (APP_NAME, __version__),
            references=references,
        )
        self.path = written
        self.modified = False
        return written

    @classmethod
    def load(cls, path: str) -> "DrawingDocument":
        opened = fileformat.read(path, expected_type=DRAWING)
        doc = cls()
        doc.load_dict(opened.geometry)
        doc.units = opened.manifest.units or doc.units
        doc.created = opened.manifest.created or doc.created
        doc.path = path
        doc.thumbnail = opened.thumbnail
        doc.migrated_from = opened.migrated_from
        doc.modified = opened.migrated_from is not None
        return doc


def open_any(path: str):
    """Open whichever document type the file declares."""
    manifest = fileformat.peek(path)
    if manifest.type == ASSEMBLY:
        return AssemblyDocument.load(path)
    if manifest.type == DRAWING:
        return DrawingDocument.load(path)
    if manifest.type == fileformat.CAM:
        from .cam import CamDocument

        return CamDocument.load(path)
    from .document import Document
    return Document.load(path)
