"""The assembly tools through the bridge (core/asmtools.py), as one call:
``assembly_tool(action=..., ...)``, and the library searched by need.

Every action that changes the assembly is atomic and one undo step, as a
constrain() is: a failure puts the assembly back as it was.  Components
are named as everywhere else (``Wheel:1``, ``#7``, ``Wheel`` when only one
is), constraints by their name or ``#id``.
"""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from ..core import asmtools, kernel, libsearch, ports as portlib
from . import ops
from .assembly_ops import (_apply, constraint_info, find_occurrence,
                           need_assembly, occurrence_info)
from .errors import BridgeError
from .workspace import Workspace

op = ops.op

ACTIONS = {
    "ports": "a component's ports: {component}",
    "connect": "port to port: {component, port, onto, onto_port, offset?, "
               "flip?}",
    "fit": "intent placement, the closest free fitting ports: {component, "
           "onto?}",
    "place_patterned": "a component in one hole by its port into every "
                       "hole like it: {component}",
    "stack": "{component, count, axis? X|Y|Z, gap?}",
    "pattern": "{components, kind rect|circ, count, spacing?, direction?, "
               "count2?, spacing2?, direction2?, origin?, axis?, angle?}",
    "mirror": "{components, normal [x,y,z], origin? [x,y,z], folder?}",
    "replace": "keep its constraints: {component, file}",
    "limits": "{constraint, low?, high?}",
    "drive": "{constraint, start, end, steps?, collisions?}; read only",
    "joint": "{kind gear|belt|screw|rack|cam, driver, driven, ratio?, "
             "offset?}",
    "representation": "{name, do capture|activate|delete}",
    "flexible": "{component, representation?, values? {constraint name: "
                "value}}",
    "hole": "through several parts: {at [x,y,z], direction, diameter, "
            "depth?, components?}",
    "cutout_for": "{component, into [components], clearance?}",
    "holes_from": "{component, into, clearance?, diameter?, depth?}",
    "keepout": "{name, min [x,y,z], max [x,y,z]}",
    "keepouts": "what is in a keep-out; read only",
    "clashes": "which components run into which; read only",
}
READ_ONLY = ("ports", "drive", "keepouts", "clashes")


def _constraint(d, text: Any):
    t = str(text).strip()
    if t.startswith("#") and t[1:].isdigit():
        found = d.constraint(int(t[1:]))
    elif isinstance(text, int) or t.isdigit():
        found = d.constraint(int(t))
    else:
        found = next((c for c in d.constraints if c.name == t), None) or \
            next((c for c in d.constraints if c.name.lower() == t.lower()),
                 None)
    if found is None:
        raise BridgeError(
            "NO_CONSTRAINT", "no constraint %r" % text,
            ["Constraints: %s" % ", ".join(c.name for c in d.constraints)])
    return found


def _vec(v: Any, what: str, n: int = 3) -> tuple:
    if isinstance(v, str):
        named = dict((k, d) for k, d in (
            ("+X", (1, 0, 0)), ("-X", (-1, 0, 0)), ("+Y", (0, 1, 0)),
            ("-Y", (0, -1, 0)), ("+Z", (0, 0, 1)), ("-Z", (0, 0, -1)),
            ("X", (1, 0, 0)), ("Y", (0, 1, 0)), ("Z", (0, 0, 1))))
        if v.upper() in named:
            return named[v.upper()]
    try:
        out = tuple(float(c) for c in v)
    except Exception:
        raise BridgeError("BAD_VALUE", "%s: give [x, y, z] or +X, -Z..."
                          % what)
    if len(out) != n:
        raise BridgeError("BAD_VALUE", "%s: give %d numbers" % (what, n))
    return out


def _port_list(d, o) -> List[Dict[str, Any]]:
    used = asmtools.used_ports(d).get(o.id, set())
    out = []
    for p in asmtools.ports_of(d, o):
        w = asmtools.world(o, p)
        out.append({"name": p.name, "kind": p.kind,
                    "diameter": round(p.diameter, 4),
                    "at": [round(c, 4) for c in w.origin],
                    "facing": [round(c, 4) for c in w.direction],
                    **({"used": True} if p.name in used else {})})
    return out


@op
def assembly_tool(ws: Workspace, action: str, doc: str = "",
                  dry_run: bool = False,
                  expected_revision: Optional[int] = None,
                  **args: Any) -> Dict[str, Any]:
    """The assembly tools by action; see ACTIONS."""
    if action not in ACTIONS:
        raise BridgeError("BAD_VALUE", "no action %r" % action,
                          ["Actions: %s" % "; ".join(
                              "%s %s" % kv for kv in ACTIONS.items())])
    entry = ws.get(doc)
    d = need_assembly(entry)
    if d.last_report is None or any(o.shape is None and not o.error
                                    for o in d.active()):
        d.rebuild()

    def occ(key: str = "component"):
        if key not in args:
            raise BridgeError("BAD_VALUE", "%s needs %s" % (action, key))
        return find_occurrence(d, args[key], key)

    def occs(key: str) -> List[int]:
        held = args.get(key) or []
        if isinstance(held, (str, int)):
            held = [held]
        return [find_occurrence(d, t, key).id for t in held]

    # -- read only ---------------------------------------------------------
    if action == "ports":
        o = occ()
        return {"doc": entry.handle, "component": o.name,
                "ports": _port_list(d, o)}
    if action == "drive":
        c = _constraint(d, args.get("constraint"))
        steps = asmtools.drive(d, c.id, float(args.get("start", 0)),
                               float(args.get("end", 90)),
                               int(args.get("steps", 10)),
                               collisions=bool(args.get("collisions")),
                               stop_at_clash=bool(args.get("collisions")))
        return {"doc": entry.handle, "constraint": c.name, "steps": [
            {"value": round(st.value, 6),
             "placements": {d.occurrence(i).name: {
                 "position": [round(v, 4) for v in p.position]}
                 for i, p in st.placements.items() if d.occurrence(i)},
             **({"clashes": [{"a": a, "b": b, "volume": round(v, 3)}
                             for a, b, v in st.clashes]}
                if st.clashes else {})} for st in steps]}
    if action == "keepouts":
        return {"doc": entry.handle, "in_the_way": [
            {"keepout": k, "component": who, "volume": round(v, 3)}
            for k, who, v in asmtools.keepout_clashes(d)]}
    if action == "clashes":
        return {"doc": entry.handle, "clashes": [
            {"a": a, "b": b, "volume": round(v, 3)}
            for a, b, v in asmtools.clashes(d)]}

    # -- changes -----------------------------------------------------------
    def mutate():
        if action == "connect":
            o, onto = occ(), occ("onto")
            return asmtools.connect(d, o.id, str(args.get("port", "")),
                                    onto.id, str(args.get("onto_port", "")),
                                    str(args.get("offset", "0")),
                                    bool(args.get("flip", False)))
        if action == "fit":
            onto = find_occurrence(d, args["onto"], "onto").id \
                if args.get("onto") else 0
            c = asmtools.intent(d, occ().id, onto)
            if c is None:
                raise BridgeError("NO_FIT", "no free port it fits",
                                  ["assembly_tool(action='ports') lists "
                                   "each component's ports."])
            return c
        if action == "place_patterned":
            return asmtools.place_patterned(d, occ().id)
        if action == "stack":
            return asmtools.stack(d, occ().id, int(args.get("count", 2)),
                                  str(args.get("axis", "Z")),
                                  str(args.get("gap", "0")))
        if action == "pattern":
            values = {}
            for key in ("count", "count2"):
                if key in args:
                    values[key] = int(args[key])
            for key in ("spacing", "spacing2", "angle"):
                if key in args:
                    values[key] = str(args[key])
            for key in ("direction", "direction2", "origin", "axis"):
                if key in args:
                    values[key] = _vec(args[key], key)
            return asmtools.pattern_components(
                d, occs("components"), str(args.get("kind", "rect")),
                **values)
        if action == "mirror":
            return asmtools.mirror_components(
                d, occs("components"), _vec(args.get("origin", (0, 0, 0)),
                                            "origin"),
                _vec(args.get("normal", "X"), "normal"),
                str(args.get("folder", "") or d.base_dir or ""))
        if action == "replace":
            path = ops._absolute(str(args.get("file", "")), "replace")
            if not os.path.exists(path):
                raise BridgeError("NOT_FOUND", "no such file: %s" % path)
            return asmtools.replace_component(d, occ().id, path)
        if action == "limits":
            c = _constraint(d, args.get("constraint"))
            c.low = str(args.get("low", "") or "")
            c.high = str(args.get("high", "") or "")
            return c
        if action == "joint":
            return asmtools.add_motion(
                d, str(args.get("kind", "gear")),
                _constraint(d, args.get("driver")).id,
                _constraint(d, args.get("driven")).id,
                str(args.get("ratio", "1")), str(args.get("offset", "0")))
        if action == "representation":
            name, do = str(args.get("name", "")), str(args.get("do",
                                                              "capture"))
            {"capture": asmtools.capture, "activate": asmtools.activate,
             "delete": asmtools.delete_representation}[do](d, name)
            return name
        if action == "flexible":
            o = occ()
            o.model_state = str(args.get("representation", "") or "")
            values = {str(k): str(v) for k, v in
                      (args.get("values") or {}).items()}
            o.flexible, o.flex = bool(values), values
            return o
        if action == "hole":
            return asmtools.add_hole(
                d, _vec(args.get("at"), "at"),
                _vec(args.get("direction", "-Z"), "direction"),
                float(args.get("diameter", 5)), float(args.get("depth", 0)),
                occs("components"))
        if action == "cutout_for":
            return asmtools.cutout_for(d, occ().id, occs("into"),
                                       float(args.get("clearance", 0.5)))
        if action == "holes_from":
            return asmtools.holes_from(
                d, occ().id, occs("into")[0],
                float(args.get("diameter", 0) or 0),
                float(args.get("clearance", 0.2)),
                float(args.get("depth", 0)))
        if action == "keepout":
            return asmtools.add_keepout(d, str(args.get("name", "keep-out")),
                                        _vec(args.get("min"), "min"),
                                        _vec(args.get("max"), "max"))
        raise BridgeError("BAD_VALUE", "no action %r" % action)

    def finish(made, report):
        out: Dict[str, Any] = {"action": action,
                               "solver": report.message}
        if action == "replace":
            out["kept"], out["lost"] = made
        elif hasattr(made, "kind") and hasattr(made, "a"):
            out["constraint"] = constraint_info(d, made)
        elif isinstance(made, list):
            out["made"] = [d.occurrence(i).name for i in made
                           if isinstance(i, int) and d.occurrence(i)] or \
                [getattr(m, "name", str(m)) for m in made]
        elif hasattr(made, "placement"):
            out["component"] = occurrence_info(d, made)
        elif isinstance(made, dict):
            out["keepout"] = made
        else:
            out["made"] = getattr(made, "name", str(made))
        out["components"] = [occurrence_info(d, o) for o in d.occurrences]
        problems = asmtools.keepout_clashes(d) if d.keepouts or \
            action == "keepout" else []
        if problems:
            out["in_keepouts"] = [{"keepout": k, "component": w}
                                  for k, w, _v in problems]
        out["summary"] = "%s done, %s" % (action, report.message)
        return out

    return _apply(entry, mutate, finish, dry_run, action, expected_revision)


@op
def library_search(ws: Workspace, text: str, limit: int = 20,
                   place: int = 0, doc: str = "") -> Dict[str, Any]:
    """Library sizes that do what the words ask, best first; place=N
    places the Nth (1 is the first) in the assembly doc."""
    hits = libsearch.search(text, limit=max(int(limit), 1))
    out: Dict[str, Any] = {"hits": [
        {"n": i + 1, "description": h.description, "category": h.category,
         "spec": h.spec, **({"why": h.why} if h.why else {}),
         **({"file": h.path} if h.path else {})}
        for i, h in enumerate(hits)]}
    if not hits:
        out["hint"] = ("Nothing in the library fits. Name the kind (bearing, "
                       "screw, motor, pulley...) and sizes in mm.")
    if place:
        if not 1 <= int(place) <= len(hits):
            raise BridgeError("BAD_VALUE", "place is 1 to %d" % len(hits))
        from ..core import standard_parts as sp
        from .assembly_ops import place_component

        entry = ws.get(doc)
        d = need_assembly(entry)
        hit = hits[int(place) - 1]
        if hit.path:
            path = hit.path
        else:
            folder = os.path.join(d.base_dir or os.path.dirname(
                entry.path or "") or os.getcwd(), "Library")
            path = sp.write_part(hit.spec, folder)
        out["placed"] = place_component(ws, doc=entry.handle, file=path)
    return out
