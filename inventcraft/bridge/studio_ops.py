"""Studio and appearances for agents: an assembly's animations, written and
looked at without a window, and the looks parts are given, with their
texture and relief."""
from __future__ import annotations

import base64
import dataclasses
import math
import os
from typing import Any, Dict, List, Optional

from ..core import asmtools, explode, kernel, materials
from ..core import studio as core
from . import ops, render, shade
from .assembly_ops import (_apply, _stamped, find_occurrence,
                           need_assembly)
from .errors import BridgeError
from .make_ops import _direction
from .workspace import Workspace

op = ops.op

STEP_KEYS = {"id", "kind", "target", "components", "start", "end", "from",
             "to", "speed", "motion", "direction", "origin", "turns", "view",
             "from_view"}
MOST_PICTURES = 12
VIEW_ROOM = 1.08            # what is left round the model in a named view


# ------------------------------------------------------------- animations


def _constraint(*args, **kwargs):
    # asked for when it is needed: that module brings this one in
    from .assembly5_ops import _constraint as find
    return find(*args, **kwargs)


def _view(d, value: Any) -> Dict[str, Any]:
    """A camera: a view's name, a direction, or {view, up?, zoom?, at?}."""
    spec = dict(value) if isinstance(value, dict) else {"view": value}
    if {"eye", "at", "up", "scale"} <= set(spec):
        return spec                         # one read back from here
    extra = set(spec) - {"view", "up", "zoom", "at"}
    if extra or "view" not in spec:
        raise BridgeError("BAD_VIEW", "a camera view is a name, [x,y,z], or "
                          "{view, up?, zoom?, at?}")
    direction, up = render.view_direction(
        spec["view"], getattr(d, "view", None), spec.get("up"))
    shapes = [o.placed() for o in d.active()
              if o.shape is not None and o.visible]
    if not shapes:
        raise BridgeError("NO_BODY", "there is nothing to look at yet")
    boxes = [kernel.bounding_box(s) for s in shapes]
    low = [min(b[i] for b in boxes) for i in range(3)]
    high = [max(b[i + 3] for b in boxes) for i in range(3)]
    at = spec.get("at") or [(a + b) / 2.0 for a, b in zip(low, high)]
    side = [up[1] * direction[2] - up[2] * direction[1],
            up[2] * direction[0] - up[0] * direction[2],
            up[0] * direction[1] - up[1] * direction[0]]
    size = [h - m for m, h in zip(low, high)]
    tall = sum(abs(u) * s for u, s in zip(up, size))
    wide = sum(abs(u) * s for u, s in zip(side, size))
    zoom = float(spec.get("zoom", 1.0) or 1.0)
    if zoom <= 0:
        raise BridgeError("BAD_VALUE", "zoom is above 0; 2 is twice as near")
    away = 2.0 * math.dist(low, high) + 1.0
    return {"eye": [float(a + d_ * away) for a, d_ in zip(at, direction)],
            "at": [float(c) for c in at], "up": [float(c) for c in up],
            "scale": max(tall, wide / 1.6, 1e-3) * VIEW_ROOM / zoom,
            "ortho": True}


def _action(d, spec: Any, where: str) -> core.Action:
    if not isinstance(spec, dict):
        raise BridgeError("BAD_VALUE", "%s is an object" % where)
    extra = set(spec) - STEP_KEYS
    if extra:
        raise BridgeError("BAD_VALUE", "%s: no field %s" % (
            where, ", ".join(sorted(extra))),
            ["Fields: %s" % ", ".join(sorted(STEP_KEYS))])
    kind = spec.get("kind") or core.CONSTRAINT
    if kind not in core.KINDS:
        raise BridgeError("BAD_VALUE", "%s: kind is one of %s"
                          % (where, ", ".join(core.KINDS)))
    speed = spec.get("speed", core.SMOOTH)
    if speed not in core.SPEEDS:
        raise BridgeError("BAD_VALUE", "%s: speed is smooth or constant"
                          % where)
    try:
        start, end = float(spec.get("start", 0)), float(spec.get("end", 3))
    except (TypeError, ValueError):
        raise BridgeError("BAD_VALUE", "%s: start and end are seconds"
                          % where)
    if not 0 <= start <= end:
        raise BridgeError("BAD_VALUE", "%s: start is before end, from 0"
                          % where)
    made = core.Action(kind=kind, start=start, end=end, speed=speed,
                       begin="" if spec.get("from") is None
                       else str(spec["from"]))
    if kind == core.CAMERA:
        if spec.get("turns"):
            made.turns = float(spec["turns"])
            made.direction = _direction(spec.get("direction", "+Z"))
            made.origin = [float(c) for c in spec.get("origin") or
                           _view(d, "iso")["at"]]
        elif spec.get("view") is not None:
            made.view_to = _view(d, spec["view"])
        else:
            raise BridgeError("BAD_VALUE", "%s: a camera step needs view, or "
                              "turns (times round the model)" % where)
        if spec.get("from_view") is not None:
            made.view_from = _view(d, spec["from_view"])
        return made
    if spec.get("to") is None:
        raise BridgeError("BAD_VALUE", "%s: to: the value it ends at" % where)
    made.finish = str(spec["to"])
    if kind in (core.COMPONENT, core.FADE):
        names = spec.get("components") or spec.get("target") or []
        names = names if isinstance(names, list) else [names]
        if not names:
            raise BridgeError("BAD_VALUE", "%s: components, by name" % where)
        made.components = [find_occurrence(d, n, where).id for n in names]
        if kind == core.COMPONENT:
            motion = spec.get("motion", "slide")
            if motion not in ("slide", "turn", "move"):
                raise BridgeError("BAD_VALUE", "%s: motion is slide or turn"
                                  % where)
            made.motion = core.TURN if motion == "turn" else core.MOVE
            made.direction = _direction(spec.get("direction", "+Z"))
            middles = explode.centres(d)
            points = [middles[i] for i in made.components if i in middles]
            made.origin = [float(c) for c in spec.get("origin") or (
                [sum(p[k] for p in points) / len(points) for k in range(3)]
                if points else [0, 0, 0])]
        return made
    target = str(spec.get("target", ""))
    if kind == core.CONSTRAINT:
        c = _constraint(d, target)
        # Arm:1/Angle2 is one inside a placed assembly
        target = "%d/%s" % (c.occurrence.id, c.name) \
            if isinstance(c, asmtools.Inside) else str(c.id)
    elif kind == core.PARAMETER:
        if d.params.get(target) is None:
            raise BridgeError("NOT_FOUND", "%s: no parameter %r"
                              % (where, target))
    else:
        found = explode.find(d, target)
        if found is None:
            raise BridgeError("NOT_FOUND", "%s: no exploded view %r"
                              % (where, target),
                              ["explode() makes one."])
        target = found.name
    made.target = target
    return made


def _said(d, a: core.Action) -> Dict[str, Any]:
    unit = core.unit(d, a)
    out: Dict[str, Any] = {"id": a.id, "kind": a.kind, "on": core.label(d, a),
                           "start": a.start, "end": a.end, "speed": a.speed}
    if a.kind == core.CAMERA:
        out["turns" if a.turns else "view"] = a.turns or a.view_to
        return out
    out.update({"from": a.begin or "previous", "to": a.finish})
    if unit:
        out["unit"] = unit
    if a.kind == core.COMPONENT:
        out["motion"] = "turn" if a.motion == core.TURN else "slide"
        out["direction"] = [round(c, 6) for c in a.direction]
    return out


def _info(d, animation: core.Animation) -> Dict[str, Any]:
    return {"name": animation.name, "length": animation.length,
            "fps": animation.fps, "repeat": animation.repeat,
            "steps": [_said(d, a) for a in sorted(
                animation.actions, key=lambda a: (a.start, a.id))],
            "problems": core.check(d, animation)}


def movable(d) -> Dict[str, Any]:
    """What an animation can take hold of, by the names it takes."""
    rows = []
    driven = {m.driven for m in d.motions if m.driven}
    for c in d.constraints:
        if c.suppressed or c.id in driven:
            continue
        low, high = core.limits(d, c)
        rows.append({"target": c.name, "kind": c.kind, "now": c.offset,
                     **({"low": low} if low is not None else {}),
                     **({"high": high} if high is not None else {})})
    for o in d.active():
        path = d.component_path(o)
        if not path or not path.lower().endswith(".icasm"):
            continue
        sub = d.library.sub_assembly(path, o.model_state)
        for c in getattr(sub, "constraints", ()):
            # of what is inside, only what is plainly there to be moved
            if not c.suppressed and (c.low or c.high or c.kind == "angle"):
                low, high = core.limits(sub, c)
                rows.append({"target": "%s/%s" % (o.name, c.name),
                             "kind": c.kind, "now": c.offset,
                             **({"low": low} if low is not None else {}),
                             **({"high": high} if high is not None else {})})
    # what has limits, an angle, or a name somebody gave it comes first
    rows.sort(key=lambda r: ("low" not in r and "high" not in r,
                             r["kind"] != "angle", ":" in
                             r["target"].rsplit("/", 1)[-1]))
    return {"constraints": rows[:60],
            "parameters": [p.name for p in d.params],
            "exploded_views": [v.name for v in explode.views_of(d)]}


def pick(d, name: str) -> core.Animation:
    found = core.animations(d)
    if name:
        one = core.find(d, name)
        if one is None:
            raise BridgeError("NOT_FOUND", "no animation %r" % name, [
                "There are: %s" % (", ".join(a.name for a in found)
                                   or "none; action=\"set\" makes one")])
        return one
    if len(found) != 1:
        raise BridgeError("BAD_VALUE", "name: which animation" if found
                          else "there is no animation yet",
                          ["studio(action=\"set\", name=..., steps=[...])"])
    return found[0]


def pictures(entry, d, animation, at: List[float], view: Any, up: Any,
             width: int, height: int):
    """(time, png, moment) at each time, all framed alike so that what
    moves is seen to; a camera step has its own way."""
    camera = _view(d, {"view": view, "up": up} if up else view)
    with core.Player(d, animation, camera) as player:
        moments = [player.at(t) for t in at]
    drawn = [ops._drawn_items(entry, m) for m in moments]
    direction, vertical = render.view_direction(
        view, getattr(d, "view", None), up)
    stuck = [ops._drawn_decals(entry, m) for m in moments]
    boxes = [kernel.bounding_box(it["shape"]) for items in drawn
             for it in items]
    whole = ([min(b[i] for b in boxes) for i in range(3)]
             + [max(b[i] for b in boxes) for i in range(3, 6)])
    for t, moment, items, decals in zip(at, moments, drawn, stuck):
        c, frame, box = moment.camera, None, whole
        way, vertical_now = direction, vertical
        if c is not None:
            away = math.dist(c["eye"], c["at"]) or 1.0
            way = [(e - a) / away for e, a in zip(c["eye"], c["at"])]
            vertical_now, frame, box = c["up"], (c["at"], c["scale"]), None
        png, _info_ = shade.render_items(
            items, way, vertical_now, (width, height), edges=True, focus=box,
            frame=frame, decals=decals)
        yield t, png, moment


@op
def studio(ws: Workspace, doc: str = "", action: str = "list",
           name: str = "", steps: Any = None, length: Any = None,
           fps: Any = None, repeat: Optional[bool] = None,
           remove: Any = None, rename: str = "", at: Any = None,
           view: Any = "iso", up: Any = None, width: int = 640,
           height: int = 480, path: str = "", dry_run: bool = False,
           expected_revision: Optional[int] = None, **_film
           ) -> Dict[str, Any]:
    """An assembly's animations; see the tool."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if d.occurrences and not any(o.shape is not None for o in d.occurrences):
        d.rebuild()
    if action == "list":
        found = core.animations(d)
        return {"doc": entry.handle, "revision": entry.revision,
                "animations": [_info(d, a) for a in found],
                "can_move": movable(d),
                "summary": "%d animation%s" % (
                    len(found), "" if len(found) == 1 else "s")}
    if action in ("frames", "film"):
        animation = pick(d, name)
        try:
            times = [float(t) for t in (at if isinstance(at, (list, tuple))
                                        else [at])] if at is not None else []
        except (TypeError, ValueError):
            raise BridgeError("BAD_VALUE", "at: seconds, [0, 1.5, 3]")
        width = max(64, min(int(width), 1280)) // 2 * 2
        height = max(64, min(int(height), 1280)) // 2 * 2
        if action == "film":
            return _pages(entry, d, animation, path, view, up, width, height)
        if not times:
            last = animation.last or animation.length
            times = [last * i / 5.0 for i in range(6)]
        if len(times) > MOST_PICTURES:
            raise BridgeError("BAD_VALUE", "at most %d pictures in one call"
                              % MOST_PICTURES)
        if ws.should_cancel():
            raise BridgeError("CANCELLED", "stopped by the user")
        out = []
        for t, png, moment in pictures(entry, d, animation, times, view, up,
                                       width, height):
            out.append({"time": round(t, 3), "values": {
                k: round(v, 4) for k, v in moment.values.items()},
                **({"limited": moment.limited} if moment.limited else {}),
                "png_base64": base64.b64encode(png).decode("ascii")})
        return {"doc": entry.handle, "revision": entry.revision,
                "animation": animation.name, "pictures": out,
                "problems": core.check(d, animation)}
    if action not in ("set", "add", "delete"):
        raise BridgeError("BAD_VALUE", "action is list, set, add, delete, "
                          "frames or film")
    if steps is not None and not isinstance(steps, list):
        raise BridgeError("BAD_VALUE", "steps is a list")

    def mutate():
        if action == "delete":
            d.animations.remove(pick(d, name))
            return None
        found = core.find(d, name) if name else None
        if action == "set":
            if found is None:
                found = core.new_animation(d, name, length or 0.1)
            elif steps is not None:
                found.actions = []
        else:
            found = pick(d, name)
        for gone in (remove if isinstance(remove, list)
                     else [] if remove is None else [remove]):
            if found.action(int(gone)) is None:
                raise BridgeError("NOT_FOUND", "no step with id %s" % gone)
            found.remove(int(gone))
        for i, spec in enumerate(steps or []):
            made = _action(d, spec, "step %d" % i)
            old = found.action(int(spec["id"])) if spec.get("id") else None
            if old is not None:
                made.id = old.id
                found.actions[found.actions.index(old)] = made
            else:
                found.add(made)
        if rename:
            if core.find(d, rename) not in (None, found):
                raise BridgeError("BAD_NAME", "there is already an animation "
                                  "%s" % rename)
            found.name = rename
        if fps is not None:
            found.fps = min(120, max(1, int(fps)))
        if repeat is not None:
            found.repeat = bool(repeat)
        # never shorter than what happens in it
        found.length = max(0.1, float(length) if length is not None
                           else found.last if action == "set"
                           and steps is not None else found.length,
                           found.last)
        return found

    def finish(made, _report):
        if made is None:
            return {"summary": "deleted the animation | rev @REV@"}
        info = _info(d, made)
        return {"animation": info, "summary": "%s: %d steps, %g s%s | rev "
                "@REV@" % (made.name, len(made.actions), made.length,
                           ", %d problems" % len(info["problems"])
                           if info["problems"] else "")}
    return _stamped(_apply(entry, mutate, finish, dry_run, "studio",
                           expected_revision))


def _pages(entry, d, animation, path, view, up, width, height):
    """Without a window: a numbered picture for each frame."""
    if not str(path).lower().endswith(".png"):
        raise BridgeError(
            "BAD_PATH", "an MP4 is filmed by the InventCraft window",
            ["Open the assembly in the app and film its g handle, or give a "
             "path ending in .png for a numbered picture of each frame."])
    path = ops._absolute(path, "film")
    n = animation.frames()
    if n > 600:
        raise BridgeError("BAD_VALUE", "%d pictures is a lot: a lower fps, "
                          "or a shorter animation" % n)
    stem, made = os.path.splitext(path)[0], []
    # a few at a time, so that a long one does not hold them all
    for first in range(0, n, 24):
        times = [min(animation.length, i / animation.fps)
                 for i in range(first, min(n, first + 24))]
        for _t, png, _m in pictures(entry, d, animation, times, view, up,
                                    width, height):
            name = "%s %04d.png" % (stem, len(made) + 1)
            with open(name, "wb") as handle:
                handle.write(png)
            made.append(name)
    return {"doc": entry.handle, "revision": entry.revision,
            "animation": animation.name, "frames": len(made),
            "first": made[0], "last": made[-1], "fps": animation.fps,
            "summary": "%d pictures at %d a second" % (len(made),
                                                       animation.fps)}


# ------------------------------------------------------------- appearances

LOOK_FIELDS = {
    "category": str, "colour": str, "roughness": (0.0, 1.0),
    "metallic": bool, "opacity": (0.0, 1.0), "texture": str,
    "texture_scale": (0.1, 1e5), "texture_rotation": (-360.0, 360.0),
    "texture_x": (-1e5, 1e5), "texture_y": (-1e5, 1e5), "bump": (-2.0, 2.0),
    "bump_map": str, "bump_scale": (0.0, 1e4),
    "bump_rotation": (-360.0, 360.0)}


def bump_maps() -> List[str]:
    folder = os.path.join(materials.TEXTURES, "bumps")
    shipped = {os.path.basename(a.texture)
               for a in materials.library().appearances.values() if a.texture}
    try:
        return ["bumps/" + n for n in sorted(os.listdir(folder))
                if n.lower().endswith((".png", ".jpg")) and n not in shipped]
    except OSError:
        return []


def _look(name: str) -> materials.Appearance:
    lib = materials.library()
    found = lib.appearances.get(name) or next(
        (a for a in lib.appearances.values()
         if a.name.lower() == str(name).strip().lower()), None)
    if found is None:
        near = [a.name for a in lib.search(name, True)][:8]
        raise BridgeError("NOT_FOUND", "no appearance %r" % name,
                          ["Near it: %s" % ", ".join(near)] if near else
                          ["appearances(action=\"list\", query=...)"])
    return found


def _full(look) -> Dict[str, Any]:
    lib = materials.library()
    out = dataclasses.asdict(look)
    out["ships"] = lib.shipped(look.name) is not None
    if lib.is_adjusted(look.name):
        out["adjusted"] = True
    return out


@op
def appearances(ws: Workspace, action: str = "list", name: str = "",
                query: str = "", category: str = "", base: str = "",
                values: Any = None, limit: int = 40, offset: int = 0,
                doc: str = "") -> Dict[str, Any]:
    """The looks a part can be given; see the tool."""
    lib = materials.library()
    if action == "list":
        found = [a for a in lib.search(query, True)
                 if not category or a.category.lower() == category.lower()]
        shown = found[max(0, int(offset)):][:max(1, min(int(limit), 200))]
        return {"appearances": [
            {"name": a.name, "category": a.category, "colour": a.colour,
             **({"textured": True} if a.texture else {}),
             **({"bump": a.bump} if a.bump else {})} for a in shown],
            "total": len(found), "categories": lib.categories(True),
            "bump_maps": bump_maps(),
            "summary": "%d of %d appearances" % (len(shown), len(found))}
    if action == "get":
        return {"appearance": _full(_look(name))}
    if action == "reset":
        look = _look(name)
        if lib.shipped(look.name) is None:
            raise BridgeError("BAD_VALUE", "%s is not one that ships"
                              % look.name)
        made = lib.reset_appearance(look.name)
    elif action == "delete":
        look = _look(name)
        if not lib.remove(look.name, True):
            raise BridgeError("BAD_VALUE", "%s ships with InventCraft: "
                              "reset puts it back as it came" % look.name)
        lib.version += 1
        lib.save_user()
        return {"deleted": look.name, "summary": "deleted %s" % look.name}
    elif action == "set":
        if not str(name).strip():
            raise BridgeError("BAD_VALUE", "name: the appearance to make or "
                              "change")
        name = str(name).strip()
        old = lib.appearances.get(name)
        start = _look(base) if base else old or materials.Appearance()
        made = dataclasses.replace(start, name=name)
        for key, value in dict(values or {}).items():
            rule = LOOK_FIELDS.get(key)
            if rule is None:
                raise BridgeError("BAD_VALUE", "no field %r" % key, [
                    "Fields: %s" % ", ".join(LOOK_FIELDS)])
            if rule is bool:
                value = bool(value)
            elif rule is str:
                value = str(value)
            else:
                try:
                    value = float(value)
                except (TypeError, ValueError):
                    raise BridgeError("BAD_VALUE", "%s is a number" % key)
                if not rule[0] <= value <= rule[1]:
                    raise BridgeError("BAD_VALUE", "%s is %g to %g"
                                      % ((key,) + rule))
            setattr(made, key, value)
        if not (len(made.colour) == 7 and materials.plain_colour(
                made.colour)):
            raise BridgeError("BAD_VALUE", "colour is \"#rrggbb\"")
        if made.texture and not materials.texture_file(made):
            raise BridgeError("NOT_FOUND", "texture: no picture %s"
                              % made.texture)
        if made.bump_map and not materials.bump_file(made):
            raise BridgeError("NOT_FOUND", "bump_map: no picture %s"
                              % made.bump_map, ["Shipped: %s"
                                                % ", ".join(bump_maps())])
        if not base and old is None and not values:
            raise BridgeError("BAD_VALUE", "values: what it looks like")
        lib.put_appearance(made)
    else:
        raise BridgeError("BAD_VALUE", "action is list, get, set, reset or "
                          "delete")
    if lib.path:
        lib.save_user()
    return {"appearance": _full(made), "summary": "%s: %s" % (
        made.name, "as it ships" if action == "reset" else "saved in the "
        "appearance library")}

