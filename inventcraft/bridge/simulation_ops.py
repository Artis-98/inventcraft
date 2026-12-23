"""``simulate``: static studies for an agent.

The same studies the Simulation environment keeps with the document
(simulation/study.py): what an agent sets up a person opens and sees, and
the other way round.
"""
from __future__ import annotations

import base64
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
LOAD_KEYS = {"kind", "refs", "name", "value", "direction", "flip"}
HOLDS = ("radial", "axial", "tangential")
SHOW = tuple(f[0] for f in core.Result.FIELDS)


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


def _items(entry, given: Any, kinds, keys, what: str) -> List[core.Item]:
    out = []
    for n, row in enumerate(given or []):
        at = "%s[%d]" % (what, n)
        if not isinstance(row, dict):
            raise _bad("%s is not an object" % at)
        extra = sorted(set(row) - keys)
        if extra:
            raise _bad("%s: no %s here" % (at, ", ".join(extra)),
                       "It takes: %s." % ", ".join(sorted(keys)))
        kind = str(row.get("kind", kinds[0]))
        if kind not in kinds:
            raise _bad("%s.kind: %r" % (at, kind),
                       "Use one of: %s." % ", ".join(kinds))
        item = core.Item(kind=kind, name=str(row.get("name", "")),
                         targets=_targets(entry, row.get("refs"), at))
        if item.is_load:
            if row.get("value") in (None, ""):
                raise _bad("%s.value: how much, in %s" % (
                    at, core.UNITS[kind]))
            item.value = str(row["value"])
            item.direction = _vector(row.get("direction"), at + ".direction")
            item.flip = bool(row.get("flip"))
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
            if item.is_load:
                core.value_of(entry.document, item)
                if kind != core.PRESSURE:
                    core.vector_of(entry.document, item, shapes)
        except core.StudyError as exc:
            raise _bad("%s: %s" % (at, exc))
        out.append(item)
    return out


def _described(s: core.Study) -> Dict[str, Any]:
    out: Dict[str, Any] = {"study": s.name, "supports": [], "loads": []}
    for i in s.items:
        row: Dict[str, Any] = {"name": i.name, "kind": i.kind,
                               "on": len(i.targets)}
        if i.is_load:
            row.update(value=i.value, unit=core.UNITS[i.kind],
                       direction=list(i.direction) if i.direction else
                       "normal")
            if i.flip:
                row["flip"] = True
        if i.kind == core.PIN:
            row["holds"] = [h for h in HOLDS if getattr(i, h)]
        if i.suppressed:
            row["suppressed"] = True
        out["loads" if i.is_load else "supports"].append(row)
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
    """The colours, drawn without a screen, with their scale beside."""
    from . import labels
    direction, up = render.view_direction(
        view, getattr(document, "view", None), None)
    if scale is None:
        scale = core.natural_scale(got)
    shown = core.bands(got, what, scale)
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
        ink = labels.writing(text)
        ink = np.asarray(ink, float)
        if ink.max() > 1:
            ink = ink / 255.0
        y0, x0 = int(y - ink.shape[0] / 2), int(x)
        y0 = max(0, min(y0, out.shape[0] - ink.shape[0]))
        ink = ink[:, :out.shape[1] - x0]
        spot = out[y0:y0 + ink.shape[0], x0:x0 + ink.shape[1]]
        spot *= 1.0 - 0.85 * ink[:, :, None]
    _key, title, unit = next(f for f in core.Result.FIELDS if f[0] == what)
    write(title + (" " + unit if unit else ""), 10, 14)
    for i, (a, b, colour) in enumerate(rows):
        out[34 + i * tall:34 + (i + 1) * tall, 12:34] = colour
        if not i:
            write("%.4g" % b, 40, 34)
        write("%.4g" % a, 40, 34 + (i + 1) * tall)
    return png((out * 255 + 0.5).clip(0, 255).astype(np.uint8))


@ops.op
def simulate(ws: Workspace, action: str = "run", doc: str = "",
             study: str = "", supports: Any = None, loads: Any = None,
             gravity: Any = None, fineness: Optional[float] = None,
             refine: Optional[int] = None, leave_out: Any = None,
             show: str = "mises", view: Any = "iso",
             scale: Optional[float] = None, width: int = 800,
             height: int = 600, picture_too: bool = True,
             expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Static studies: list; set {study?, supports, loads, gravity,
    fineness, refine, leave_out}; run (the same, and solved); remove."""
    entry = ws.get(doc)
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "a part or an assembly is simulated, "
                          "not a %s" % entry.doc_type)
    if action not in ("list", "set", "run", "remove"):
        raise _bad("unknown action %r" % action,
                   "Use list, set, run or remove.")
    kept = core.studies_of(d)

    def answer(**more) -> Dict[str, Any]:
        return dict({"doc": entry.handle, "revision": entry.revision}, **more)
    if action == "list":
        return answer(studies=[_described(s) for s in kept])
    known = next((s for s in kept if s.name == study), None) if study \
        else (kept[0] if kept else None)
    if action == "remove":
        if known is None:
            raise BridgeError("NOT_FOUND", "no study %r" % study)
        ops._check_revision(entry, expected_revision)
        d.push_undo()
        core.drop(d, known.name)
        return answer(studies=[s.name for s in core.studies_of(d)])
    if show not in SHOW:
        raise _bad("show: %r" % show, "Use one of: %s." % ", ".join(SHOW))
    given = any(v is not None for v in (supports, loads, gravity, fineness,
                                        refine, leave_out))
    if known is None:
        if not given:
            raise BridgeError("NOT_FOUND", "no study %r" % study if study
                              else "there is no study yet",
                              ["Give supports and loads."])
        known = core.Study(study or core.fresh_name(d))
    if given:
        ops._check_revision(entry, expected_revision)
        held = _items(entry, supports, core.CONSTRAINTS, SUPPORT_KEYS,
                      "supports") if supports is not None else \
            [i for i in known.items if not i.is_load]
        pushed = _items(entry, loads, core.LOADS, LOAD_KEYS, "loads") \
            if loads is not None else [i for i in known.items if i.is_load]
        known.items = []
        for item in held + pushed:
            known.add(item)
        if gravity is not None:
            known.gravity = gravity is not False
            if gravity not in (True, False):
                known.down = _vector(gravity, "gravity") or known.down
        if fineness is not None:
            if not 0.1 <= float(fineness) <= 20:
                raise _bad("fineness: 1 suits the model, 2 is twice as fine")
            known.fineness = float(fineness)
        if refine is not None:
            known.refine = max(0, min(4, int(refine)))
        if leave_out is not None:
            if entry.doc_type != "assembly":
                raise _bad("leave_out is for an assembly's components")
            from .assembly_ops import find_occurrence
            known.left_out = [find_occurrence(d, n, "leave_out").id
                              for n in leave_out]
        d.push_undo()
        core.keep(d, known)
    if action == "set":
        return answer(**_described(known))
    if ops.seen_shape(entry) is None:
        raise BridgeError("NO_BODY", "there is no solid to simulate")
    try:
        got = core.run(d, known, longest=LONGEST)
    except core.StudyError as exc:
        raise BridgeError("CANNOT_SOLVE", str(exc), [
            "The study is kept: correct it with the same call."]
            if given else [])
    out = answer(study=known.name, result=_numbers(got))
    if picture_too:
        size = (max(320, min(int(width), 1600)),
                max(240, min(int(height), 1200)))
        out["showing"] = show
        out["png_base64"] = base64.b64encode(picture(
            got, show, view, d, scale, size)).decode("ascii")
    return out
