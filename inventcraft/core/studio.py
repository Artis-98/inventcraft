"""Animations of an assembly: what moves when, on a timeline.

An animation is a list of actions, as Inventor Studio's are.  Each takes
one thing from one value to another between two moments:

    constraint   a constraint's value, held inside its limits, the whole
                 mechanism following it as it does in Drive
    parameter    one of the assembly's own parameters
    component    components slid along a direction or turned about an axis,
                 on top of where the constraints put them
    explode      an exploded view, from together (0) to apart (100)
    fade         how solid components look, in percent
    camera       the view, from one to another, or once round the model

An action without a start value goes on from where the one before it on the
same thing ended, or from how the assembly stands.  Nothing here changes
the assembly: ``Player`` works out a moment, and puts everything back.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import asmtools, constraints3d
from .constraints3d import Placement
from .explode import MOVE, TURN, Move
from .params import ExpressionError, evaluate

CONSTRAINT, PARAMETER, COMPONENT = "constraint", "parameter", "component"
EXPLODE, FADE, CAMERA = "explode", "fade", "camera"
KINDS = (CONSTRAINT, PARAMETER, COMPONENT, EXPLODE, FADE, CAMERA)
LABELS = {CONSTRAINT: "Constraint", PARAMETER: "Parameter",
          COMPONENT: "Component", EXPLODE: "Exploded View", FADE: "Fade",
          CAMERA: "Camera"}

CONSTANT, SMOOTH = "constant", "smooth"
SPEEDS = (CONSTANT, SMOOTH)


def eased(x: float, speed: str = SMOOTH) -> float:
    """How far along at ``x`` of the time: evenly, or gathering speed over
    the first part and losing it over the last."""
    x = min(1.0, max(0.0, x))
    return x if speed == CONSTANT else x * x * (3.0 - 2.0 * x)


@dataclass
class Action:
    """One bar on the timeline."""

    id: int = 0
    kind: str = CONSTRAINT
    # the constraint's or parameter's name or id, the exploded view's name;
    # a constraint inside a placed sub-assembly is "occurrence/name"
    target: str = ""
    components: List[int] = field(default_factory=list)
    start: float = 0.0                  # seconds
    end: float = 3.0
    # numbers or expressions; "" to start is "from previous"
    begin: str = ""
    finish: str = "0"
    speed: str = SMOOTH
    # component: slid along or turned about ``direction``
    motion: str = MOVE
    direction: List[float] = field(default_factory=lambda: [0.0, 0.0, 1.0])
    origin: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    # camera: the views gone from (None, from previous) and to, or how many
    # times round the axis through ``origin``
    view_from: Optional[Dict[str, Any]] = None
    view_to: Optional[Dict[str, Any]] = None
    turns: float = 0.0

    @property
    def key(self) -> Tuple:
        """What it acts on: actions alike in this follow one another."""
        if self.kind in (COMPONENT, FADE):
            return (self.kind, tuple(sorted(self.components)),
                    self.motion if self.kind == COMPONENT else "",
                    tuple(round(v, 6) for v in list(self.direction)
                          + list(self.origin))
                    if self.kind == COMPONENT else ())
        if self.kind == CAMERA:
            return (CAMERA,)
        return (self.kind, str(self.target))

    @property
    def length(self) -> float:
        return max(0.0, self.end - self.start)

    def along(self, t: float) -> float:
        if t >= self.end:
            return 1.0
        if t <= self.start:
            return 0.0
        return eased((t - self.start) / self.length, self.speed)

    def to_dict(self) -> Dict[str, Any]:
        plain = Action()
        out = {"id": self.id, "kind": self.kind}
        for name in ("target", "components", "start", "end", "begin",
                     "finish", "speed", "motion", "direction", "origin",
                     "view_from", "view_to", "turns"):
            value = getattr(self, name)
            if value != getattr(plain, name) or name in ("start", "end"):
                out[name] = value
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Action":
        plain = cls()
        start = max(0.0, float(d.get("start", 0.0)))
        return cls(
            id=int(d.get("id", 0)),
            kind=d.get("kind") if d.get("kind") in KINDS else CONSTRAINT,
            target=str(d.get("target", "")),
            components=[int(o) for o in d.get("components") or []],
            start=start, end=max(start, float(d.get("end", 3.0))),
            begin=str(d.get("begin", "")), finish=str(d.get("finish", "0")),
            speed=d.get("speed") if d.get("speed") in SPEEDS else SMOOTH,
            motion=TURN if d.get("motion") == TURN else MOVE,
            direction=[float(v) for v in d.get("direction")
                       or plain.direction][:3],
            origin=[float(v) for v in d.get("origin") or plain.origin][:3],
            view_from=d.get("view_from") or None,
            view_to=d.get("view_to") or None,
            turns=float(d.get("turns", 0.0)))


@dataclass
class Animation:
    name: str = "Animation1"
    length: float = 10.0                # seconds
    fps: int = 30
    repeat: bool = False
    actions: List[Action] = field(default_factory=list)

    @property
    def last(self) -> float:
        """When the last action is over."""
        return max([a.end for a in self.actions], default=0.0)

    def action(self, action_id: int) -> Optional[Action]:
        return next((a for a in self.actions if a.id == action_id), None)

    def add(self, action: Action) -> Action:
        action.id = max([a.id for a in self.actions], default=0) + 1
        self.actions.append(action)
        # an animation is as long as what is in it
        self.length = max(self.length, action.end)
        return action

    def remove(self, action_id: int) -> None:
        self.actions = [a for a in self.actions if a.id != action_id]

    def forget(self, occurrence_id: int) -> None:
        """A component is gone from the assembly: out of the actions, and
        an action with nothing left goes."""
        for a in list(self.actions):
            if a.kind == CONSTRAINT and a.target.startswith(
                    "%d/" % occurrence_id):
                self.actions.remove(a)
            elif occurrence_id in a.components:
                a.components = [i for i in a.components
                                if i != occurrence_id]
                if not a.components:
                    self.actions.remove(a)

    def tracks(self) -> List[Tuple[Tuple, List[Action]]]:
        """The actions by what they act on, in the order first added, each
        in the order it happens."""
        out: Dict[Tuple, List[Action]] = {}
        for a in self.actions:
            out.setdefault(a.key, []).append(a)
        return [(k, sorted(v, key=lambda a: (a.start, a.id)))
                for k, v in out.items()]

    def frames(self) -> int:
        """How many pictures it is, the first and the last included."""
        return max(1, int(round(self.length * self.fps))) + 1

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "length": self.length, "fps": self.fps,
                **({"repeat": True} if self.repeat else {}),
                "actions": [a.to_dict() for a in self.actions]}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Animation":
        return cls(name=str(d.get("name") or "Animation1"),
                   length=max(0.1, float(d.get("length", 10.0))),
                   fps=min(120, max(1, int(d.get("fps", 30)))),
                   repeat=bool(d.get("repeat")),
                   actions=[Action.from_dict(a)
                            for a in d.get("actions") or []])


@dataclass
class Moment:
    """How the assembly looks at one time."""

    time: float = 0.0
    placements: Dict[int, Placement] = field(default_factory=dict)
    # bodies of sub-assemblies with something moving inside them
    shapes: Dict[int, Any] = field(default_factory=dict)
    # 0 gone to 1 solid, for those an action fades
    opacity: Dict[int, float] = field(default_factory=dict)
    camera: Optional[Dict[str, Any]] = None
    values: Dict[str, float] = field(default_factory=dict)
    # "Angle1 stops at its limit, 90"
    limited: List[str] = field(default_factory=list)


def animations(doc) -> List[Animation]:
    return list(getattr(doc, "animations", None) or [])


def find(doc, name: str) -> Optional[Animation]:
    return next((a for a in animations(doc)
                 if a.name.lower() == str(name).lower()), None)


def new_animation(doc, name: str = "", length: float = 10.0,
                  fps: int = 30) -> Animation:
    if name and find(doc, name) is not None:
        raise ValueError("there is already an animation %s" % name)
    i = 1
    while not name:
        if find(doc, "Animation%d" % i) is None:
            name = "Animation%d" % i
        i += 1
    made = Animation(name, max(0.1, float(length)),
                     min(120, max(1, int(fps))))
    doc.animations.append(made)
    doc.modified = True
    return made


# ------------------------------------------------------------- what can move


def constraint_of(doc, target: str):
    """What a constraint action drives: the constraint, by id or name, or
    one inside a placed sub-assembly; None when it has gone."""
    text = str(target)
    if "/" in text:
        oid, name = text.split("/", 1)
        occ = doc.occurrence(int(oid)) if oid.strip().isdigit() else next(
            (o for o in doc.occurrences if o.label == oid.strip()), None)
        if occ is None:
            return None
        try:
            return asmtools.Inside(doc, occ, name.strip())
        except ValueError:
            return None
    if text.isdigit() and doc.constraint(int(text)) is not None:
        return doc.constraint(int(text))
    return next((c for c in doc.constraints if c.name == text), None)


def limits(doc, c) -> Tuple[Optional[float], Optional[float]]:
    """The least and the most a constraint may be."""
    scope = doc.params.scope()

    def said(text):
        if text in ("", None):
            return None
        try:
            return evaluate(text, scope)
        except ExpressionError:
            return None
    return said(getattr(c, "low", "")), said(getattr(c, "high", ""))


def driven_by(doc, c) -> str:
    """The name of the constraint a joint sets this one by, or ""."""
    for link in getattr(doc, "motions", []):
        if link.driven and link.driven == getattr(c, "id", 0) \
                and not isinstance(c, asmtools.Inside):
            driver = doc.constraint(link.driver)
            return driver.name if driver is not None else ""
    return ""


def label(doc, action: Action) -> str:
    """What an action is on, in words."""
    if action.kind == CONSTRAINT:
        c = constraint_of(doc, action.target)
        if c is None:
            return "%s (gone)" % action.target
        return "%s / %s" % (c.occurrence.label, c.name) \
            if isinstance(c, asmtools.Inside) else c.name
    if action.kind in (COMPONENT, FADE):
        names = [o.label for o in (doc.occurrence(i)
                                   for i in action.components)
                 if o is not None]
        text = ", ".join(names[:2]) + (
            " and %d more" % (len(names) - 2) if len(names) > 2 else "")
        return text or "(gone)"
    return "Camera" if action.kind == CAMERA else str(action.target)


def unit(doc, action: Action) -> str:
    if action.kind == CONSTRAINT:
        c = constraint_of(doc, action.target)
        return constraints3d.unit_of(c.kind) if c is not None else "mm"
    if action.kind == COMPONENT:
        return "deg" if action.motion == TURN else "mm"
    if action.kind in (FADE, EXPLODE):
        return "%"
    return ""


def check(doc, animation: Animation) -> List[str]:
    """What will not go as it says, in words."""
    out = []
    scope = doc.params.scope()

    def number(text):
        try:
            return evaluate(text, scope)
        except ExpressionError:
            out.append("%s: %r is not a value" % (label(doc, a), text))
            return None

    for a in animation.actions:
        name = label(doc, a)
        if a.kind == CONSTRAINT:
            c = constraint_of(doc, a.target)
            if c is None:
                out.append("constraint %s is not there" % a.target)
                continue
            if getattr(c, "suppressed", False):
                out.append("%s is suppressed" % name)
            boss = driven_by(doc, c)
            if boss:
                out.append("%s follows %s through a joint: animate %s"
                           % (name, boss, boss))
            low, high = limits(doc, c)
            for text in (a.begin, a.finish):
                v = number(text) if text != "" else None
                if v is None:
                    continue
                if low is not None and v < low - 1e-9:
                    out.append("%s stops at its limit, %g" % (name, low))
                if high is not None and v > high + 1e-9:
                    out.append("%s stops at its limit, %g" % (name, high))
        elif a.kind == PARAMETER and doc.params.get(a.target) is None:
            out.append("parameter %s is not there" % a.target)
        elif a.kind in (COMPONENT, FADE) and any(
                doc.occurrence(i) is None for i in a.components):
            out.append("%s: a component is not there" % LABELS[a.kind])
        elif a.kind == EXPLODE:
            from .explode import find as find_view
            if find_view(doc, a.target) is None:
                out.append("exploded view %s is not there" % a.target)
    for _key, track in animation.tracks():
        for first, then in zip(track, track[1:]):
            if then.start < first.end - 1e-6:
                out.append("%s: two actions at once, %.4g to %.4g s" % (
                    label(doc, first), then.start,
                    min(first.end, then.end)))
    return list(dict.fromkeys(out))


# ------------------------------------------------------------------- camera


def _mix(a, b, k):
    return [float(x) + (float(y) - float(x)) * k for x, y in zip(a, b)]


def _swing(a, b, k):
    """A direction part way from one to another, the short way round."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    a, b = a / (np.linalg.norm(a) or 1), b / (np.linalg.norm(b) or 1)
    angle = math.acos(min(1.0, max(-1.0, float(a @ b))))
    if angle < 1e-6:
        return a
    if math.pi - angle < 1e-6:          # straight opposite: any way round
        side = np.cross(a, [0, 0, 1.0])
        if np.linalg.norm(side) < 1e-6:
            side = np.cross(a, [1.0, 0, 0])
        return _round(a, side, 180.0 * k)
    return (math.sin((1 - k) * angle) * a + math.sin(k * angle) * b
            ) / math.sin(angle)


def _round(v, axis, degrees):
    m = Move(kind=TURN, direction=list(axis), distance=degrees).matrix()
    return m[:3, :3] @ np.asarray(v, float)


def between(a: Dict[str, Any], b: Dict[str, Any], k: float
            ) -> Dict[str, Any]:
    """A view part way from one to another: round the model rather than
    through it."""
    ea, eb = (np.asarray(v["eye"], float) - np.asarray(v["at"], float)
              for v in (a, b))
    da, db = float(np.linalg.norm(ea)) or 1.0, float(np.linalg.norm(eb)) or 1.
    at = np.asarray(_mix(a["at"], b["at"], k))
    look = _swing(ea, eb, k)
    up = np.asarray(_swing(a["up"], b["up"], k))
    if abs(float(up @ look)) > 0.999:
        up = np.asarray(a["up"], float)
    return {"eye": [float(v) for v in at + look * (da + (db - da) * k)],
            "at": [float(v) for v in at], "up": [float(v) for v in up],
            "scale": float(a["scale"]) ** (1 - k) * float(b["scale"]) ** k,
            "ortho": bool((b if k >= 1.0 else a).get("ortho", True))}


def orbited(view: Dict[str, Any], degrees: float,
            axis: Sequence[float] = (0.0, 0.0, 1.0),
            about: Optional[Sequence[float]] = None) -> Dict[str, Any]:
    """A view gone round an axis, through what it looks at or ``about``."""
    at = np.asarray(view["at"], float)
    eye = np.asarray(view["eye"], float)
    middle = at if about is None else np.asarray(about, float)
    eye = middle + _round(eye - middle, axis, degrees)
    at = middle + _round(at - middle, axis, degrees)
    return {**view, "eye": [float(v) for v in eye],
            "at": [float(v) for v in at],
            "up": [float(v) for v in _round(view["up"], axis, degrees)]}


# ------------------------------------------------------------------- player


class Player:
    """Works out how the assembly stands at any time of an animation.

        with Player(doc, animation, camera) as player:
            moment = player.at(1.5)

    ``camera`` is the view it starts from.  The assembly is put back after
    each moment, so what is on screen may be anything while the document
    stays as it is.

    A mechanism is walked to where it is wanted, a tenth of a second at a
    time from the start: a crank solved straight at half a turn may come
    out folded the other way, and a moment has to look the same whichever
    way it was reached."""

    KEPT = 4000
    STEP = 0.1

    def __init__(self, doc, animation: Animation,
                 camera: Optional[Dict[str, Any]] = None) -> None:
        self.doc, self.animation, self.home = doc, animation, camera
        self._tracks = animation.tracks()
        self._places = {o.id: o.placement.copy() for o in doc.occurrences}
        self._inside: Dict[str, asmtools.Inside] = {}
        # angles measured one way round while they are driven
        self._about: List[Tuple[Any, List[float]]] = []
        self._moments: Dict[int, Moment] = {}
        # (values, placements, bodies) at each step of the walk
        self._walk: List[Tuple] = [
            (None, {o.id: o.placement.copy() for o in doc.active()}, {})]
        self._solves = 0
        self._unmet: Dict[Any, List[str]] = {}
        self._scope = doc.params.scope()
        self._start: Dict[Tuple, float] = {}
        self._views: Dict[str, Any] = {}
        for key, track in self._tracks:
            self._begin(key, track)

    def __enter__(self) -> "Player":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    # -- values

    def _number(self, text, fallback=0.0) -> float:
        try:
            return evaluate(text or "0", self._scope)
        except ExpressionError:
            return fallback

    def _begin(self, key, track) -> None:
        """Where a track starts from, and an angle that goes past half a
        turn measured one way round for as long as this lasts."""
        a = track[0]
        now = 0.0
        if a.kind == CONSTRAINT:
            c = constraint_of(self.doc, a.target)
            if c is None:
                return
            if isinstance(c, asmtools.Inside):
                self._inside[a.target] = c
            now = self._number(c.offset)
            if getattr(c, "loose", False):
                stands = asmtools.present_value(self.doc, c)
                now = now if stands is None else stands
            if c.kind == constraints3d.ANGLE and not isinstance(
                    c, asmtools.Inside) and not c.about:
                said = [now] + [self._number(t) for x in track
                                for t in (x.begin, x.finish) if t != ""]
                if min(said) < 0.0 or max(said) > 180.0:
                    axis = asmtools.turn_axis(self.doc, c)
                    if axis is not None:
                        self._about.append((c, axis))
        elif a.kind == PARAMETER:
            now = float(self._scope.get(a.target, 0.0))
        elif a.kind == FADE:
            now = 100.0
        self._start[key] = now

    def _value(self, key, track, t: float) -> float:
        value = self._start.get(key, 0.0)
        for i, a in enumerate(track):
            begin = value if a.begin == "" else self._number(a.begin)
            if t < a.start and i:
                break
            if t < a.start:
                # before the first one, its own first value
                return begin
            value = begin + (self._number(a.finish) - begin) * a.along(t)
        return value

    # -- a moment

    def at(self, t: float) -> Moment:
        t = min(max(0.0, float(t)), self.animation.length)
        slot = int(round(t * 1000))
        held = self._moments.get(slot)
        if held is None:
            held = self._work_out(t)
            if len(self._moments) >= self.KEPT:
                self._moments.clear()
            self._moments[slot] = held
        return held

    def _work_out(self, t: float) -> Moment:
        doc = self.doc
        out = Moment(t)
        overlay: List[Tuple[List[int], np.ndarray]] = []
        _values, stood, bodies = self._stand(t, out)
        for key, track in self._tracks:
            a = track[0]
            if a.kind == CAMERA:
                out.camera = self._camera(track, t)
            elif a.kind == FADE:
                value = self._value(key, track, t)
                for oid in a.components:
                    out.opacity[oid] = min(1.0, max(0.0, value / 100.0))
            elif a.kind == COMPONENT:
                overlay.append((list(a.components), Move(
                    kind=a.motion, direction=a.direction, origin=a.origin,
                    distance=self._value(key, track, t)).matrix()))
            elif a.kind == EXPLODE:
                overlay += self._exploded(
                    a.target, self._value(key, track, t) / 100.0)
        out.placements = {i: p.copy() for i, p in stood.items()
                          if doc.occurrence(i) is not None}
        out.shapes = dict(bodies)
        for ids, matrix in overlay:
            for oid in ids:
                if oid in out.placements:
                    out.placements[oid] = _moved(out.placements[oid], matrix)
        return out

    def _wanted(self, t: float, out: Optional[Moment] = None) -> Tuple:
        """What the constraints and parameters are set to at a time."""
        doc, wanted = self.doc, []
        for key, track in self._tracks:
            a = track[0]
            if a.kind == CONSTRAINT:
                c = self._inside.get(a.target) or constraint_of(
                    doc, a.target)
                if c is None:
                    continue
                value = self._value(key, track, t)
                kept = asmtools.clamp(doc, c, value)
                if out is not None:
                    name = label(doc, a)
                    out.values[name] = kept
                    if abs(kept - value) > 1e-9:
                        out.limited.append("%s stops at its limit, %g" % (
                            name, kept))
                wanted.append((CONSTRAINT, a.target, "%.9g" % kept))
            elif a.kind == PARAMETER and doc.params.get(a.target) is not None:
                value = self._value(key, track, t)
                if out is not None:
                    out.values[a.target] = value
                wanted.append((PARAMETER, a.target, "%.9g" % value))
        return tuple(wanted)

    def _stand(self, t: float, out: Moment) -> Tuple:
        """Where everything is, the mechanism walked there."""
        wanted = self._wanted(t, out)
        if not wanted:
            return self._walk[0]
        n = int(t / self.STEP + 1e-6)
        while len(self._walk) <= n + 1:
            # the walk's entry i + 1 is at i steps; entry 0 is as it stands
            i = len(self._walk) - 1
            self._walk.append(self._solve(self._wanted(i * self.STEP),
                                          self._walk[-1]))
        stood = self._solve(wanted, self._walk[n + 1])
        for name in self._unmet.get(stood[0], ()):
            out.limited.append("%s cannot be met here: the mechanism does "
                               "not reach this" % name)
        return stood

    def _solve(self, wanted: Tuple, came: Tuple) -> Tuple:
        """The assembly solved with these values, from where it was, and
        put back."""
        if wanted == came[0]:
            return came
        doc = self.doc
        held = [(c, c.offset, c.about, c.loose) for c in doc.constraints]
        params = {p.name: p.expression for p in doc.params}
        bodies = [(o, o.placement, o.shape, o._uncut, o._built, o.error)
                  for o in doc.occurrences]
        modified, report = doc.modified, doc.last_report
        self._solves += 1
        try:
            for o in doc.active():
                if o.id in came[1]:
                    o.placement = came[1][o.id].copy()
            for c, axis in self._about:
                c.about = axis
            changed = False
            for kind, name, text in wanted:
                if kind == PARAMETER:
                    doc.params.set_expression(name, text)
                    changed = True
            if changed:
                doc.params.evaluate_all()
            for kind, name, text in wanted:
                if kind == CONSTRAINT:
                    c = self._inside.get(name) or constraint_of(doc, name)
                    if c is not None:
                        c.offset = text
                        c.loose = False
            doc.resolve()
            self._unmet[wanted] = asmtools.unmet(doc)
            return (wanted,
                    {o.id: o.placement.copy() for o in doc.active()},
                    {o.id: o.shape for o in doc.active() if o.flexible})
        finally:
            for c, offset, about, loose in held:
                c.offset, c.about, c.loose = offset, about, loose
            for inside in self._inside.values():
                inside.put_back()
            changed = False
            for name, text in params.items():
                if doc.params[name].expression != text:
                    doc.params.set_expression(name, text)
                    changed = True
            if changed:
                doc.params.evaluate_all()
            for o, placement, shape, uncut, built, error in bodies:
                o.placement, o.shape, o._uncut = placement, shape, uncut
                o._built, o.error = built, error
            doc.modified, doc.last_report = modified, report

    def _exploded(self, name: str, k: float):
        """An exploded view pulled apart by this much, the last thing on
        coming off first."""
        from .explode import find as find_view
        view = find_view(self.doc, name)
        if view is None or k <= 0.0:
            return []
        steps = sorted({m.step for m in view.moves}, reverse=True)
        out = []
        for m in sorted(view.moves, key=lambda m: m.step):
            i = steps.index(m.step)
            part = min(1.0, max(0.0, k * len(steps) - i))
            if part > 0.0:
                out.append((m.moved(), Move(
                    kind=m.kind, direction=m.direction, origin=m.origin,
                    distance=m.distance * part).matrix()))
        return out

    def _camera(self, track, t: float) -> Optional[Dict[str, Any]]:
        view = self.home
        for i, a in enumerate(track):
            begin = a.view_from or view
            if t < a.start and i:
                break
            if begin is None:
                begin = a.view_to
            if begin is None:
                return None
            if t < a.start:
                return begin
            k = a.along(t)
            view = orbited(begin, 360.0 * a.turns * k, a.direction,
                           a.origin if any(a.origin) else None) \
                if a.turns else \
                between(begin, a.view_to or begin, k)
        return view

    # -- afterwards

    def close(self) -> None:
        """Settle the assembly where it was: what a solve leaves on it, the
        values it read and what is still free, as it stands."""
        if not self._solves:
            return
        self._solves = 0
        doc = self.doc
        modified = doc.modified
        doc.resolve()
        for o in doc.occurrences:
            if o.id in self._places:
                o.placement = self._places[o.id]
        doc.modified = modified


def _moved(p: Placement, m: np.ndarray) -> Placement:
    R = m[:3, :3]
    angle = math.acos(min(1.0, max(-1.0, (float(np.trace(R)) - 1) / 2)))
    if angle < 1e-9:
        return p.translated(m[:3, 3])
    w = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    size = float(np.linalg.norm(w))
    if size < 1e-9:                     # half a turn: the axis from R + I
        column = int(np.argmax(np.diag(R)))
        w = (R + np.eye(3))[:, column]
        size = float(np.linalg.norm(w))
    turned = p.rotated([float(v) for v in w / size * angle], (0., 0., 0.))
    return turned.translated(m[:3, 3])
