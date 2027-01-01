"""``simulate``: every study the window has, for an agent.

The same studies the Simulation, Airflow and Motion environments keep with
the document: what an agent sets up a person opens and sees, and the other
way round.
"""
from __future__ import annotations

import base64
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ..core import hlr
from ..core.raster import Buffer, png
from ..simulation import study as core
from . import ops, refs, render
from .errors import BridgeError
from .workspace import Workspace

# the client waits 300 s for an answer; this comes first
LONGEST = 240.0
SUPPORT_KEYS = {"kind", "refs", "name", "holds"}
LOAD_KEYS = {"kind", "refs", "name", "value", "direction", "flip",
             "factor", "density", "whole", "air"}
# keys only some loads have
OWN_KEYS = {"factor": core.WIND, "density": core.WATER,
            "whole": core.HEATING, "air": core.COOLING}
HOLDS = ("radial", "axial", "tangential")
AIR, MOTION = "airflow", "motion"
KINDS = tuple(core.KINDS) + (AIR, MOTION)
# what each kind of study can be told besides, and where it is kept
SETTINGS = {
    core.STRESS: (), core.FATIGUE: ("cycle", "times", "finish"),
    core.PERMANENT: (), core.CONTACT: ("friction",),
    core.DROP: ("height",), core.VIBRATION: ("modes", "speed"),
    core.BUCKLING: ("modes",), core.HEAT: ("air", "still"),
    core.SHAPE: ("keep", "thin"), AIR: ("air",),
    MOTION: ("length", "touching", "floor", "drop", "surface", "joints",
             "bounce", "let_go")}


def _bad(text: str, *hints: str) -> BridgeError:
    return BridgeError("BAD_VALUE", text, list(hints))


def _targets(entry, given: Any, what: str) -> List[core.Target]:
    d = entry.document
    some = given if isinstance(given, list) else [given]
    if not some or some == [None] or some == [""]:
        raise _bad("%s.refs: name the faces it is on" % what,
                   "find_geometry() finds them; in an assembly write "
                   "Bracket:1/<ref>.")
    res = refs.resolver_for(entry)
    out = []
    for n, ref in enumerate(some):
        label = "%s.refs[%d]" % (what, n)
        if entry.doc_type == "assembly":
            got = res.locate(ref, label, allow=("face", "edge"))
            if got.local is None:
                raise _bad("%s: %s is not a face or edge" % (label, ref))
            shapes, occurrence = [got.local], got.occurrence.id
        else:
            found = res.resolve(ref, label, ("face", "edge", "vertex"))
            shapes, occurrence = found.shapes, 0
        for shape in shapes:
            target = core.capture(d, shape, occurrence)
            if target is None:
                raise _bad("%s: %s could not be held on to" % (label, ref))
            if not any(t.same_as(target) for t in out):
                out.append(target)
    return out


def _vector(given: Any, what: str) -> Optional[Tuple[float, float, float]]:
    if given in (None, "", "normal"):
        return None
    if isinstance(given, str):
        named = {"+x": (1, 0, 0), "x": (1, 0, 0), "-x": (-1, 0, 0),
                 "+y": (0, 1, 0), "y": (0, 1, 0), "-y": (0, -1, 0),
                 "+z": (0, 0, 1), "z": (0, 0, 1), "-z": (0, 0, -1)}
        if given.strip().lower() in named:
            return tuple(float(v) for v in named[given.strip().lower()])
    try:
        way = tuple(float(v) for v in given)
        if len(way) == 3 and any(way):
            return way
    except (TypeError, ValueError):
        pass
    raise _bad("%s: %r is not a direction" % (what, given),
               'Use [0, 0, -1], "-Z", or leave it out for square to the '
               "face.")


def _kind(row: Dict[str, Any], kinds, at: str) -> str:
    kind = str(row.get("kind", kinds[0]))
    if kind not in kinds:
        raise _bad("%s.kind: %r" % (at, kind),
                   "Use one of: %s." % ", ".join(kinds))
    return kind


def _said(entry, row: Dict[str, Any], keys, at: str) -> Dict[str, str]:
    """The numbers and expressions of a row, each one that works out."""
    out = {}
    for key in keys:
        if row.get(key) in (None, ""):
            continue
        out[key] = str(row[key])
        try:
            core.number_of(entry.document, out[key], "%s.%s" % (at, key))
        except core.StudyError as exc:
            raise _bad(str(exc))
    return out


def _openings(entry, given) -> List[Any]:
    """What a study of the air has: fans, vents, and parts that get warm."""
    from ..simulation import airflow
    kinds = {"fan": airflow.BLOWER, "vent": airflow.OPENING,
             "heat": airflow.WARM}
    fit = {"fan": {"kind", "refs", "name", "value", "unit", "out"},
           "vent": {"kind", "refs", "name"},
           "heat": {"kind", "refs", "name", "value"}}
    units = {"l/s": airflow.LITRES, "m3/h": "m\u00b3/h", "cfm": "CFM"}
    out = []
    for n, row in enumerate(given or []):
        at = "loads[%d]" % n
        if not isinstance(row, dict):
            raise _bad("%s is not an object" % at)
        kind = _kind(row, tuple(kinds), at)
        extra = sorted(set(row) - fit[kind])
        if extra:
            raise _bad("%s: no %s here" % (at, ", ".join(extra)),
                       "It takes: %s." % ", ".join(sorted(fit[kind])))
        o = airflow.Opening(kind=kinds[kind], name=str(row.get("name", "")),
                            targets=_targets(entry, row.get("refs"), at))
        if kind != "vent":
            if row.get("value") in (None, ""):
                raise _bad("%s.value: how much, in %s" % (
                    at, "W" if kind == "heat" else "l/s, or say unit"))
            o.flow = _said(entry, row, ("value",), at)["value"]
        unit = str(row.get("unit") or "l/s").lower().replace("\u00b3", "3")
        if unit not in units:
            raise _bad("%s.unit: %r" % (at, row["unit"]),
                       "Use one of: %s." % ", ".join(units))
        o.unit, o.out = units[unit], bool(row.get("out"))
        out.append(o)
    return out


def _drives(entry, given) -> List[Any]:
    """What makes an assembly move, besides its weight."""
    from ..simulation import motion
    kinds = {"motor": motion.MOTOR, "pusher": motion.PUSHER,
             "spring": motion.SPRING, "force": motion.PUSH}
    fit = {"motor": {"most", "flip"}, "pusher": {"most", "flip"},
           "spring": {"damp", "rest"},
           "force": {"until", "flip", "direction"}}
    out = []
    for n, row in enumerate(given or []):
        at = "loads[%d]" % n
        if not isinstance(row, dict):
            raise _bad("%s is not an object" % at)
        kind = _kind(row, tuple(kinds), at)
        keys = {"kind", "refs", "name", "value"} | fit[kind]
        extra = sorted(set(row) - keys)
        if extra:
            raise _bad("%s: no %s here" % (at, ", ".join(extra)),
                       "It takes: %s." % ", ".join(sorted(keys)))
        if row.get("value") in (None, ""):
            raise _bad("%s.value: how much, in %s" % (
                at, motion.UNITS[kinds[kind]]))
        item = motion.Item(
            kind=kinds[kind], name=str(row.get("name", "")),
            targets=_targets(entry, row.get("refs"), at),
            flip=bool(row.get("flip")),
            direction=_vector(row.get("direction"), at + ".direction"),
            **_said(entry, row, ("value", "most", "damp", "rest", "until"),
                    at))
        if len(item.targets) != item.wants:
            raise _bad("%s: a %s goes on %d, not %d" % (
                at, kind, item.wants, len(item.targets)),
                "A spring's refs are its two ends.")
        out.append(item)
    return out


def _settle(entry, known, kind: str, given: Any) -> None:
    """``settings`` put in the study, each checked and in words if wrong."""
    if given is None:
        return
    if not isinstance(given, dict):
        raise _bad("settings is not an object")
    extra = sorted(set(given) - set(SETTINGS[kind]))
    if extra:
        raise _bad("settings: no %s in a study of %s" % (
            ", ".join(extra), kind), "It takes: %s." % (
                ", ".join(SETTINGS[kind]) or "none"))
    from ..simulation import fatigue, motion
    words = {"cycle": tuple(fatigue.CYCLES), "finish": tuple(
        fatigue.FINISHES), "surface": [c[0] for c in motion.SURFACES],
        "joints": [c[0] for c in motion.JOINTS],
        "bounce": [c[0] for c in motion.BOUNCES]}
    limits = {"modes": (1, 20), "keep": (5, 95), "still": (0, 1e5),
              "length": (0.05, 120)}
    for key, value in given.items():
        if key in words:
            if value not in words[key]:
                raise _bad("settings.%s: %r" % (key, value),
                           "Use one of: %s." % ", ".join(words[key]))
        elif key in ("touching", "floor"):
            value = bool(value)
        elif key == "let_go":
            value = [_constraint(entry, v) for v in value or []]
        elif key in limits:
            low, high = limits[key]
            try:
                value = int(value) if key == "modes" else float(value)
            except (TypeError, ValueError):
                raise _bad("settings.%s: %r is not a number" % (key, value))
            if not low <= value <= high:
                raise _bad("settings.%s: from %g to %g" % (key, low, high))
        else:
            value = _said(entry, given, (key,), "settings").get(key, "")
            if not value and key not in ("thin", "speed"):
                raise _bad("settings.%s: a number or an expression" % key)
        setattr(known, key, value)


def _constraint(entry, name: Any) -> int:
    for c in entry.document.constraints:
        if name in (c.id, c.name) or str(name) == "#%d" % c.id:
            return c.id
    raise _bad("settings.let_go: no constraint %r" % (name,))


def _items(entry, given: Any, kinds, keys, what: str) -> List[core.Item]:
    out = []
    for n, row in enumerate(given or []):
        at = "%s[%d]" % (what, n)
        if not isinstance(row, dict):
            raise _bad("%s is not an object" % at)
        kind = _kind(row, kinds, at)
        fit = {k for k in keys if OWN_KEYS.get(k, kind) == kind}
        extra = sorted(set(row) - fit)
        if extra:
            raise _bad("%s: no %s here" % (at, ", ".join(extra)),
                       "It takes: %s." % ", ".join(sorted(fit)))
        item = core.Item(kind=kind, name=str(row.get("name", "")),
                         targets=[] if kind == core.WIND and not
                         row.get("refs") else
                         _targets(entry, row.get("refs"), at))
        for key in ("factor", "density", "air"):
            if row.get(key) not in (None, ""):
                setattr(item, key, str(row[key]))
        item.whole = bool(row.get("whole"))
        if item.is_load or item.is_heat:
            if row.get("value") in (None, ""):
                raise _bad("%s.value: how much, in %s" % (
                    at, core.UNITS[kind]))
            item.value = str(row["value"])
            item.direction = _vector(row.get("direction"), at + ".direction")
            item.flip = bool(row.get("flip"))
            if kind == core.WIND and item.direction is None:
                raise _bad("%s.direction: which way the wind blows" % at)
        elif "holds" in row:
            holds = [str(h) for h in row["holds"]]
            if kind != core.PIN or set(holds) - set(HOLDS):
                raise _bad("%s.holds is for a pin: any of %s" % (
                    at, ", ".join(HOLDS)))
            for h in HOLDS:
                setattr(item, h, h in holds)
        try:
            shapes = [core.placed(entry.document, t) for t in item.targets]
            core.check(item, shapes)
            if item.is_load or item.is_heat:
                core.value_of(entry.document, item)
                if kind in (core.FORCE, core.MOMENT, core.BEARING):
                    core.vector_of(entry.document, item, shapes)
        except core.StudyError as exc:
            raise _bad("%s: %s" % (at, exc))
        out.append(item)
    return out


def kind_of(s) -> str:
    from ..simulation.airflow import AirStudy
    return AIR if isinstance(s, AirStudy) else s.kind


def _described_moving(s, kind: str, out: Dict[str, Any]) -> Dict[str, Any]:
    """An airflow or a motion study, as it was asked for."""
    from ..simulation import airflow, motion
    del out["supports"]
    names = {airflow.BLOWER: "fan", airflow.OPENING: "vent",
             airflow.WARM: "heat"} if kind == AIR else {
        motion.MOTOR: "motor", motion.PUSHER: "pusher",
        motion.SPRING: "spring", motion.PUSH: "force"}
    for i in s.items:
        row: Dict[str, Any] = {"name": i.name, "kind": names[i.kind],
                               "on": len(i.targets)}
        if kind == AIR:
            if i.kind != airflow.OPENING:
                row.update(value=i.flow, unit="W" if i.kind == airflow.WARM
                           else i.unit)
            if i.out:
                row["out"] = True
        else:
            row.update(value=i.value, unit=motion.UNITS[i.kind])
            row.update({k: getattr(i, k) for k in (
                "most", "damp", "rest", "until") if getattr(i, k)})
            if i.flip:
                row["flip"] = True
            if i.direction:
                row["direction"] = list(i.direction)
        if i.suppressed:
            row["suppressed"] = True
        out["loads"].append(row)
    if kind == AIR:
        out["fineness"] = s.fineness
    else:
        out["gravity"] = list(s.down) if s.gravity else False
    return out


def _described(s: core.Study) -> Dict[str, Any]:
    kind = kind_of(s)
    out: Dict[str, Any] = {"study": s.name, "kind": kind, "supports": [],
                           "loads": []}
    if SETTINGS[kind]:
        out["settings"] = {k: getattr(s, k) for k in SETTINGS[kind]}
    if kind in (AIR, MOTION):
        return _described_moving(s, kind, out)
    for i in s.items:
        row: Dict[str, Any] = {"name": i.name, "kind": i.kind,
                               "on": len(i.targets)}
        if i.is_load:
            row.update(value=i.value, unit=core.UNITS[i.kind],
                       direction=list(i.direction) if i.direction else
                       "normal")
            if i.flip:
                row["flip"] = True
            if i.kind == core.WIND:
                row["factor"] = i.factor
            if i.kind == core.WATER:
                row["density"] = i.density
        if i.is_heat:
            row.update(value=i.value, unit=core.UNITS[i.kind])
            if i.whole:
                row["whole"] = True
            if i.air:
                row["air"] = i.air
        if i.kind == core.PIN:
            row["holds"] = [h for h in HOLDS if getattr(i, h)]
        if i.suppressed:
            row["suppressed"] = True
        out["loads" if i.is_load or i.is_heat else "supports"].append(row)
    out["gravity"] = list(s.down) if s.gravity else False
    out["fineness"], out["refine"] = s.fineness, s.refine
    return out


def _numbers(got: core.Result) -> Dict[str, Any]:
    s = got.summary

    def r(v, n=4):
        return float("%.*g" % (n, v))

    def at(p):
        return [round(float(v), 2) for v in p]
    out: Dict[str, Any] = {
        "max_stress_mpa": r(s["max_stress"]),
        "max_stress_at": at(s["max_stress_at"]),
        "max_displacement_mm": r(s["max_displacement"]),
        "max_displacement_at": at(s["max_displacement_at"]),
        "safety_factor": None if got.safety is None else r(got.safety, 3),
        "bodies": [{"name": b["name"], "material": b["material"],
                    "max_stress_mpa": r(b["max_stress"]), "at": at(b["at"]),
                    "yield_mpa": b["yield"] or None,
                    "safety_factor": None if b["safety"] is None
                    else r(b["safety"], 3)} for b in s["bodies"]],
        "reactions_n": [{"name": k["name"],
                         "force": [round(v, 3) for v in k["force"]]}
                        for k in s["reactions"]],
        "elements": s["elements"], "nodes": s["nodes"],
        "stress_error_percent": round(100 * s["error"], 1),
        "seconds": s["seconds"], "notes": list(s["notes"])}
    if s["peak_at_support"] and s.get("max_stress_away") is not None:
        out["max_stress_away_from_supports_mpa"] = r(s["max_stress_away"])
        out["notes"].insert(0, "the highest stress is at the edge of a "
                            "support or point load, where it grows with a "
                            "finer mesh: judge by the one away from it")
    if s["weight"]:
        out["weight_n"] = r(s["weight"])
    if len(got.tried) > 1:
        out["meshes"] = [{"elements": t["elements"],
                          "max_stress_mpa": r(t["max_stress"])}
                         for t in got.tried]
    joints = s.get("connected")
    if joints is not None:
        out["connected"] = joints
    if got.safety is None:
        out["verdict"] = "no yield strength on record to judge by"
    elif got.safety < 1:
        out["verdict"] = "it yields: past that the stresses are not real"
    else:
        out["verdict"] = "it does not yield; the least factor is %.3g" \
            % got.safety
    return out


def picture(got: core.Result, what: str, view: Any, document,
            scale: Optional[float], size: Tuple[int, int]) -> bytes:
    """The colours of a study, drawn without a screen."""
    if isinstance(got, core.ShapeResult):
        grey = (0.42, 0.55, 0.66)
        # each triangle its own corners, so each is lit by itself
        at = got.x[got.tris].reshape(-1, 3)
        shown = core.Bands(at, np.arange(len(at)).reshape(-1, 3), np.repeat(
            np.array([grey]), len(at), 0), [(0.0, 0.0, grey)], 0.0, 0.0)
        return painted(shown, "What is left", view, document, size)
    if isinstance(got, core.ModesResult):
        scale = got.scale * (1.0 if scale is None else scale)
    elif isinstance(got, core.HeatResult):
        scale = 0.0
    elif scale is None:
        scale = core.natural_scale(got)
    _key, title, unit = next((f for f in got.FIELDS if f[0] == what),
                             got.FIELDS[0])
    return painted(core.bands(got, what, scale),
                   title + (" " + unit if unit else ""), view, document, size)


def painted(shown: core.Bands, title: str, view: Any, document,
            size: Tuple[int, int]) -> bytes:
    """Coloured triangles from a side, with their scale beside."""
    from . import labels
    direction, up = render.view_direction(
        view, getattr(document, "view", None), None)
    over = 2
    w, h = size[0] * over, size[1] * over
    axis = hlr.camera(direction, up)
    cam = np.array([(d.X(), d.Y(), d.Z()) for d in (
        axis.XDirection(), axis.YDirection(), axis.Direction())])
    p = shown.points.dot(cam.T)
    low, high = p[:, :2].min(0), p[:, :2].max(0)
    side = 110 * over                   # kept free for the scale
    k = float(min((w - side) * 0.92 / max(high[0] - low[0], 1e-6),
                  h * 0.9 / max(high[1] - low[1], 1e-6)))
    middle = (low + high) / 2
    xyz = np.column_stack((
        (p[:, 0] - middle[0]) * k + side + (w - side) / 2.0,
        h / 2.0 - (p[:, 1] - middle[1]) * k, p[:, 2]))
    corners = p[shown.triangles]
    n = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    colours = np.array([c for _a, _b, c in shown.legend])
    paint = shown.colours[shown.triangles[:, 0]]
    which = np.abs(paint[:, None] - colours[None]).sum(2).argmin(1)
    buffer = Buffer(w, h)
    for i in range(len(colours)):
        buffer.draw(xyz, np.repeat(n, 3, 0), shown.triangles[which == i], i)
    image = np.full((w * h, 3), 0.97)
    seen = np.nonzero(buffer.who >= 0)[0]
    normal = buffer.normal[seen]
    lit = 0.72 + 0.28 * np.abs(normal.dot(np.array((-0.3, 0.6, 0.74))))
    image[seen] = colours[buffer.who[seen]] * lit[:, None]
    out = image.reshape(h, w, 3).reshape(size[1], over, size[0], over,
                                         3).mean(axis=(1, 3))
    rows = list(reversed(shown.legend))
    tall = min(22, (size[1] - 60) // len(rows))

    def write(text, x, y):
        ink = labels.writing(text.replace("\u00b0", "deg "))
        ink = np.asarray(ink, float)
        if ink.max() > 1:
            ink = ink / 255.0
        y0, x0 = int(y - ink.shape[0] / 2), int(x)
        y0 = max(0, min(y0, out.shape[0] - ink.shape[0]))
        ink = ink[:, :out.shape[1] - x0]
        spot = out[y0:y0 + ink.shape[0], x0:x0 + ink.shape[1]]
        spot *= 1.0 - 0.85 * ink[:, :, None]
    write(title, 10, 14)
    if len(rows) < 2:
        rows = []
    for i, (a, b, colour) in enumerate(rows):
        out[34 + i * tall:34 + (i + 1) * tall, 12:34] = colour
        if not i:
            write(shown.words(b), 40, 34)
        write(shown.words(a), 40, 34 + (i + 1) * tall)
    return png((out * 255 + 0.5).clip(0, 255).astype(np.uint8))


def _told(got, kind: str) -> Dict[str, Any]:
    """An answer of any other kind: in words, as the window says it, and
    the numbers somebody would go on with."""
    s = got.summary
    out: Dict[str, Any] = {"says": got.lines()}

    def some(*keys):
        for key in keys:
            value = s.get(key)
            if value is None:
                continue
            out[key] = float("%.5g" % value) if isinstance(value, float) \
                else [round(float(v), 3) for v in value] \
                if isinstance(value, (list, tuple)) and value and \
                isinstance(value[0], (int, float)) else value
    if kind in (core.VIBRATION, core.BUCKLING):
        out["frequencies_hz" if kind == core.VIBRATION else
            "buckles_at_times_the_load"] = [
                float("%.5g" % v) for v in s["values"]]
    elif kind == core.HEAT:
        out["hottest_c"], out["coolest_c"] = (
            round(float(s[k]), 2) for k in ("high", "low"))
        some("high_at", "watts")
    elif kind == core.SHAPE:
        out["left_percent"] = round(100 * s["kept"], 1)
        out["stiffness_percent"] = round(100 * s["stiff"], 1)
        some("pieces")
    elif kind == core.FATIGUE:
        w = got.worst
        out.update(lasts_times=float("%.3g" % w["times"]),
                   load_could_be_times=float("%.3g" % w["margin"]),
                   at=[round(float(v), 2) for v in w["at"]])
    elif kind == core.PERMANENT:
        some("stays", "stays_at", "first", "breaks", "held", "flowed")
    elif kind == core.CONTACT:
        some("joints", "bolts", "max_stress", "max_displacement")
    elif kind == core.DROP:
        out["highest_stress_mpa"] = float("%.4g" % got.values("ever").max())
        some("force", "slows", "lasts")
    elif kind == AIR:
        some("volume", "flow", "change", "stale", "age", "settled")
        if "warm" in s:
            out["hottest_c"] = {b["name"]: round(float(b["high"]), 1)
                                for b in s["warm"]["bodies"]}
    return out


def _track(got, count: int = 11) -> List[Dict[str, Any]]:
    """Where each moving part's middle is, and how it has turned, at a few
    moments spread over the study."""
    pick = np.unique(np.linspace(0, len(got.t) - 1, count).round()
                     .astype(int))
    out = []
    for b, name in enumerate(got.job.names):
        if not b:
            continue
        out.append({"part": name, "seconds": [
            round(float(got.t[k]), 3) for k in pick],
            "middle": [[round(float(v), 2) for v in got.x[k, b]]
                       for k in pick],
            "speed_mm_s": [round(float(v), 2) for v in
                           got.curve(b, "speed")[pick]],
            "turning_rpm": [round(float(v), 2) for v in
                            got.curve(b, "turning")[pick]]})
    return out


class _Watch:
    """Beside a study that is solved: tells the client every few seconds
    what it is doing, and ends it when the client asks for that."""

    EVERY = 5.0

    def __init__(self, ws: Workspace) -> None:
        self.ws, self.words, self.solving = ws, "Starting", None
        self.cancelled = False
        self.began = time.monotonic()
        self.over = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def __enter__(self) -> "_Watch":
        self.tell()
        if self.ws.BESIDE:
            self.thread = threading.Thread(target=self._beside, daemon=True)
            self.thread.start()
        return self

    def __exit__(self, kind, exc, _trace) -> None:
        self.over.set()
        if self.thread is not None:
            self.thread.join()
        if self.cancelled and (exc is None
                               or isinstance(exc, core.StudyError)):
            raise BridgeError("CANCELLED", "stopped by the user; the study "
                              "itself is kept") from None

    def tell(self) -> None:
        # of the seconds it may take: how much there is to do is not known
        self.ws.progress(min(int(time.monotonic() - self.began),
                             int(LONGEST) - 1), int(LONGEST), self.words)

    def ask(self) -> None:
        if not self.cancelled and self.ws.should_cancel():
            self.cancelled = True
        if self.cancelled and self.solving is not None:
            self.solving.stop()

    def _beside(self) -> None:
        told = time.monotonic()
        while not self.over.wait(min(0.3, self.EVERY)):
            self.ask()
            if time.monotonic() - told >= self.EVERY:
                told = time.monotonic()
                self.tell()

    def say(self, words: str) -> None:
        self.words = str(words)
        if not self.ws.BESIDE:
            self.tell()
            self.ask()

    def started(self, solving) -> None:
        self.solving = solving
        if self.cancelled:
            solving.stop()


def _within(watch: _Watch, run, *args):
    """Run with a stop at LONGEST, said in words."""
    late: List[threading.Timer] = []

    def started(solving) -> None:
        watch.started(solving)
        if not late:
            late.append(threading.Timer(LONGEST, solving.stop))
            late[0].daemon = True
            late[0].start()
    try:
        return run(*args, say=watch.say, started=started)
    except core.StudyError as exc:
        if str(exc) == "stopped":
            raise core.StudyError(
                "not done in %.0f s: use a lower fineness or a shorter "
                "length, or run it in the window" % LONGEST) from None
        raise
    finally:
        for timer in late:
            timer.cancel()


def _air_picture(got, what: str, view: Any, document, size) -> bytes:
    from ..simulation import airflow_view as look
    fields = {"speed": (look.SPEED, "Air speed m/s"),
              "age": (look.AGE, "Changes old"),
              "heat": (look.HEAT, "Temperature \u00b0C")}
    if what == "paths":
        return painted(look.paths(got), "Air speed m/s", view, document,
                       size)
    field, title = fields[what]
    # the cut that is square to where it is looked at from
    direction, _up = render.view_direction(
        view, getattr(document, "view", None), None)
    axis = int(np.abs(np.array(direction)).argmax())
    shown, where = look.slice_at(got, axis, 0.5, field)
    return painted(shown, "%s, %s = %.0f" % (title, "XYZ"[axis], where),
                   view, document, size)


def _shows(kind: str) -> Tuple[str, ...]:
    from ..simulation.fatigue import FatigueResult
    if kind == AIR:
        return ("paths", "speed", "age", "heat")
    if kind in (core.VIBRATION, core.BUCKLING):
        return tuple(str(n) for n in range(1, 21))
    if kind == MOTION:
        return ()
    return tuple(f[0] for f in {
        core.STRESS: core.Result, core.FATIGUE: FatigueResult,
        core.PERMANENT: core.BentResult, core.CONTACT: core.ContactResult,
        core.DROP: core.DropResult, core.HEAT: core.HeatResult,
        core.SHAPE: core.ShapeResult}[kind].FIELDS)


def _all(document) -> List[Any]:
    from ..simulation import airflow, motion
    return core.studies_of(document) + airflow.studies_of(document) \
        + motion.studies_of(document)


def _new(entry, kind: str, name: str):
    from ..simulation import airflow, motion
    d = entry.document
    if kind == AIR:
        return airflow.AirStudy(name or airflow.fresh_name(d))
    if kind == MOTION:
        if entry.doc_type != "assembly":
            raise _bad("motion is for an assembly: a part has nothing to "
                       "move against")
        return motion.MotionStudy(name or motion.fresh_name(d))
    return core.Study(name or core.fresh_name(d), kind=kind)


@ops.op
def simulate(ws: Workspace, action: str = "run", doc: str = "",
             study: str = "", kind: str = "", supports: Any = None,
             loads: Any = None, settings: Any = None,
             gravity: Any = None, fineness: Optional[float] = None,
             refine: Optional[int] = None, leave_out: Any = None,
             show: str = "", view: Any = "iso",
             scale: Optional[float] = None, width: int = 800,
             height: int = 600, picture_too: bool = True,
             expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Studies: list; set {study?, kind?, supports, loads, settings,
    gravity, fineness, refine, leave_out}; run (the same, and solved);
    remove."""
    from ..simulation import motion
    entry = ws.get(doc)
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "a part or an assembly is simulated, "
                          "not a %s" % entry.doc_type)
    if action not in ("list", "set", "run", "remove"):
        raise _bad("unknown action %r" % action,
                   "Use list, set, run or remove.")
    if kind and kind not in KINDS:
        raise _bad("kind: %r" % kind, "Use one of: %s." % ", ".join(KINDS))
    kept = _all(d)

    def answer(**more) -> Dict[str, Any]:
        return dict({"doc": entry.handle, "revision": entry.revision}, **more)
    if action == "list":
        return answer(studies=[_described(s) for s in kept])
    known = next((s for s in kept if s.name == study), None) if study \
        else next((s for s in kept if not kind or kind_of(s) == kind), None)
    if action == "remove":
        if known is None:
            raise BridgeError("NOT_FOUND", "no study %r" % study)
        ops._check_revision(entry, expected_revision)
        d.push_undo()
        core.drop(d, known.name)
        return answer(studies=[s.name for s in _all(d)])
    given = any(v is not None for v in (supports, loads, settings, gravity,
                                        fineness, refine, leave_out))
    if known is None:
        if not given and kind not in (core.DROP, MOTION):
            raise BridgeError("NOT_FOUND", "no study %r" % study if study
                              else "there is no study yet",
                              ["Give supports and loads."])
        known, given = _new(entry, kind or core.STRESS, study), True
    is_ = kind_of(known)
    if kind and kind != is_:
        if AIR in (kind, is_) or MOTION in (kind, is_):
            raise _bad("%s is a study of %s: give another name for one of "
                       "%s" % (known.name, is_, kind))
        known.kind, is_, given = kind, kind, True
    shows = _shows(is_)
    if show and show not in shows:
        raise _bad("show: %r" % show, "Use one of: %s." % ", ".join(shows)
                   if shows else "A motion is told as numbers.")
    if given:
        ops._check_revision(entry, expected_revision)
        if is_ in (AIR, MOTION):
            if supports:
                raise _bad("supports: none in a study of %s" % is_)
            if loads is not None:
                some = (_openings if is_ == AIR else _drives)(entry, loads)
                known.items = []
                for item in some:
                    known.add(item)
        else:
            warm = is_ == core.HEAT
            if warm and supports:
                raise _bad("supports: heat asks for none", "Its loads are "
                           "%s." % ", ".join(core.HEATS))
            pushes = core.HEATS if warm else core.LOADS
            held = _items(entry, supports, core.CONSTRAINTS, SUPPORT_KEYS,
                          "supports") if supports is not None else \
                [i for i in known.items if not (i.is_load or i.is_heat)]
            pushed = _items(entry, loads, pushes, LOAD_KEYS, "loads") \
                if loads is not None else [
                    i for i in known.items if i.is_load or i.is_heat]
            known.items = []
            for item in held + pushed:
                known.add(item)
        _settle(entry, known, is_, settings)
        if gravity is not None:
            if is_ == AIR:
                raise _bad("gravity: warm air rising by itself is not "
                           "looked at")
            known.gravity = gravity is not False
            if gravity not in (True, False):
                known.down = _vector(gravity, "gravity") or known.down
        if fineness is not None:
            if is_ == MOTION:
                raise _bad("fineness: a motion has no mesh")
            if not 0.1 <= float(fineness) <= 20:
                raise _bad("fineness: 1 suits the model, 2 is twice as fine")
            known.fineness = float(fineness)
        if refine is not None:
            if is_ not in (core.STRESS, core.FATIGUE):
                raise _bad("refine: only for stress and fatigue; raise the "
                           "fineness")
            known.refine = max(0, min(4, int(refine)))
        if leave_out is not None:
            if entry.doc_type != "assembly" or is_ == MOTION:
                raise _bad("leave_out is for an assembly's components, and "
                           "not in a motion")
            from .assembly_ops import find_occurrence
            known.left_out = [find_occurrence(d, n, "leave_out").id
                              for n in leave_out]
        d.push_undo()
        core.keep(d, known)
    if action == "set":
        return answer(**_described(known))
    if ops.seen_shape(entry) is None:
        raise BridgeError("NO_BODY", "there is no solid to simulate")
    hints = ["The study is kept: correct it with the same call."] \
        if given else []
    try:
        with _Watch(ws) as watch:
            if is_ == AIR:
                from ..simulation import airflow
                got = _within(watch, airflow.run, d, known)
            elif is_ == MOTION:
                got = _within(watch, motion.run, d, known)
            else:
                got = core.run(d, known, watch.say, watch.started,
                               longest=LONGEST)
    except motion.CannotMove as exc:
        names = [c.name for c in d.constraints if c.id in exc.holding]
        raise BridgeError("CANNOT_SOLVE", str(exc), hints + ([
            "settings.let_go: %r lets go of what holds it." % names]
            if names else []))
    except core.StudyError as exc:
        raise BridgeError("CANNOT_SOLVE", str(exc), hints)
    out = answer(study=known.name, kind=is_, result=_numbers(got)
                 if is_ == core.STRESS else _told(got, is_))
    if is_ == MOTION:
        out["result"]["track"] = _track(got)
        return out
    if picture_too:
        size = (max(320, min(int(width), 1600)),
                max(240, min(int(height), 1200)))
        out["showing"] = show = show or shows[0]
        if is_ == AIR:
            if show == "heat" and got.t is None:
                raise _bad("show: nothing in it gives off heat")
            data = _air_picture(got, show, view, d, size)
        else:
            if isinstance(got, core.ModesResult):
                got.pick = min(int(show), len(got.shapes)) - 1
                out["showing"] = got.title(got.pick)
            data = picture(got, show, view, d, scale, size)
        out["png_base64"] = base64.b64encode(data).decode("ascii")
    return out
