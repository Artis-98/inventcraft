"""The assembly tools through the bridge (core/asmtools.py), as one call:
``assembly_tool(action=..., ...)``, and the library searched by need.

Every action that changes the assembly is atomic and one undo step, as a
constrain() is: a failure puts the assembly back as it was.  Components
are named as everywhere else (``Wheel:1``, ``#7``, ``Wheel`` when only one
is), constraints by their name or ``#id``.
"""
from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional

from ..core import asmtools, kernel, libsearch, ports as portlib
from . import ops, assembly_assist
from .assembly_ops import (_apply, find_interference, constraint_info, find_occurrence,
                           need_assembly, occurrence_info)
from .errors import BridgeError
from .workspace import Workspace

op = ops.op

ACTIONS = {
    "adopt_mount": "preview replacing grounding with two seated bores: {component, onto}",
    "locate": "two-hole registration: {component, onto, port, onto_port, second_port, second_onto_port}",
    "overview": "degrees of freedom, repeats, problems or links: {component?, issues_only?}",
    "suggest": "ranked free ports: {component, onto?, slack?, align_bores?}",
    "bolt_plan": "hardware candidates without placing files: {component, port?, kind?, size?}",
    "verify": "page through visible interference pairs: {component? | components?, against?, moves?, budget?, start?, limit?}",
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
    "mirror": "{components, normal [x,y,z], origin? [x,y,z], folder?, "
              "constraints? true: held as the originals are, the other way "
              "about}",
    "copy": "{components, step [x,y,z], count? 1, constraints? true: those "
            "between them}",
    "replace": "keep its constraints: {component, file}",
    "limits": "{constraint, low?, high?}",
    "drive": "{constraint, start, end, steps?, collisions?}; one inside a "
             "sub-assembly as Carriage:1/Pan angle; read only",
    "joint": "{kind gear|belt|screw|rack|cam, driver, driven, ratio?, "
             "offset?}; driven may be inside a sub-assembly: "
             "Carriage:1/Pan angle",
    "fix_together": "components that move as one from now on, as they "
                    "stand: {components, name?}; a constraint on any holds "
                    "them all",
    "release": "let a fixed group go: {component}",
    "representation": "{name, do capture|activate|delete|rename, "
                      "new_name? (rename)}",
    "flexible": "{component, representation?, values? {constraint name: "
                "value}}",
    "hole": "through several parts: {at [x,y,z], direction, diameter, "
            "depth?, components?}",
    "cutout_for": "{component, into [components], clearance?}",
    "part_joint": "between two parts where they meet: {components? [a, b], "
             "kind finger|tabs|dovetail|twist, count?, tab?, angle?, "
             "clearance?, turn?, diameter?}; no components: the first two "
             "that meet",
    "weld": "a real bead where two components meet: {components [a, b], "
            "throat? mm (0.7 of the thinner wall)} on every seam they make, "
            "or {a, b, throat?} on two faces named as constrain names them; "
            "{component 'Weld 1', throat} changes one. It follows the "
            "joint, weighs, and stays off the parts list",
    "weld_report": "every bead's throat, length and mass; read only",
    "holes_from": "{component, into, clearance?, diameter?, depth?}",
    "keepout": "{name, min [x,y,z], max [x,y,z], turn? degrees about Z "
               "round its middle}",
    "keepouts": "what is in a keep-out; read only",
    "clashes": "which components run into which; read only",
    "check": "{check all|interference|clearance|sweep|play|order|"
             "tool_access|fasteners|tip_over|thermal, threshold?, "
             "components?, axis?, constraint?, start?, end?, steps?, down?, "
             "tool_length?, reach?}; all: every check together, each "
             "finding named by its check; sweep with {component, move "
             "[x,y,z]} drags a part that far and says what it hits; read "
             "only",
    "calc": "{calc bearing_life|choose_bearing|shaft|gear_pair|belt|spring|"
            "snap_fit|beam|bolt_shear|fit, ...}; manufacturing: "
            "sheet_rules {material}, processes, punches, gcode {cam, out, "
            "process?} (writes out), gcode_simulate {path|text, table?}, "
            "cable_path {a_origin, a_dir, b_origin, b_dir, lead?}, and on "
            "a frame assembly's file {frame}: corners {members?}, "
            "saw_cut_list {stock?, kerf?}, welds, pipe_bends, "
            "wire_lengths {slack?, ends?}, base_plate {member?, end? "
            "start|end, margin?, thickness?, hole?} (a leg's foot when "
            "none is said), gusset {members? [a, b], leg?, thickness?} "
            "(where a leg meets a rail when none are said), weld_joints "
            "(a real bead at every joint without one); those three are "
            "written into the frame; no document needed",
    "bolted": "a bolted connection at a hole's mouth: {component, port, "
              "kind? socket_head|hex_bolt|button|countersunk, size?, "
              "washers?, end_at? [x,y,z] a point on the face it ends at "
              "(the nut's side); parts past it are not clamped}",
    "insert_fasteners": "bolted connections in that hole and every one "
                        "like it: {component, port, kind?, size?, "
                        "washers?}",
    "bolt_to_slot": "a plate lying on a slotted extrusion held to it: "
                    "{component, onto (the rail, or a frame), port?, kind?, "
                    "size?, washers?}; in every free hole over a slot, or "
                    "the port named, a slot nut turned along the slot and "
                    "the longest screw that ends short of the rail's core. "
                    "Put the plate there first: connect {component, port, "
                    "onto, onto_port 'slot +X@120'}, the place 120 mm along",
    "set_insert": "heat-set inserts in a printed part, the hole cut in the "
                  "part's own file: {component, port, like? every hole like "
                  "it too, size? M2 to M6} or {component, at [x,y,z] on a "
                  "face, direction [x,y,z] the way it looks, size}",
    "generate": "a part made to size and placed: {part bearing|shaft|gear|"
                "gear_pair|pulley|belt|belt_clamp|belt_tensioner|spring, "
                "..., onto?, onto_port?}; gear and gear_pair take backlash, "
                "the play at the teeth in mm (0.1 to 0.2 printed); belt "
                "{around [pulleys and idlers in the order it goes round], "
                "back? [idlers pressing on it from outside], "
                "cut_at? a component or [x,y,z] to cut it open at, gap? mm "
                "between the ends, show_teeth?} or {teeth1, teeth2, "
                "centre}; belt_clamp {width?, teeth?} two parts to print; "
                "belt_tensioner {bore?, outside?, width?} a fork for an "
                "idler, pulled by an M4 screw",
}
READ_ONLY = assembly_assist.QUERIES + ("weld_report", "ports", "drive", "keepouts", "clashes", "check", "calc")


def _calc(args: Dict[str, Any]) -> Dict[str, Any]:
    """The hand checks and generators' numbers, without a document."""
    from ..core import generators as g
    calc = str(args.get("calc", ""))
    f = lambda k, v=0.0: float(args.get(k, v) or v)        # noqa: E731
    try:
        if calc == "bearing_life":
            r = g.bearing_life(str(args.get("bearing", "")), f("radial"),
                               f("axial"), f("rpm", 100), f("rating"),
                               f("reliability", 90))
            return {"calc": calc, **r.to_dict(), "lines": r.lines()}
        if calc == "choose_bearing":
            got = g.choose_bearing(f("shaft"), f("radial"), f("axial"),
                                   f("rpm", 100), f("hours", 20000),
                                   f("outside_max"))
            return {"calc": calc, "bearings": [
                {"name": b.name, "outside": b.outside, "width": b.width,
                 "rating_n": round(b.rating), "hours": round(b.hours)}
                for b in got]}
        if calc == "shaft":
            sh = g.Shaft([tuple(map(float, s)) for s in args["sections"]],
                         f("chamfer", 0.5),
                         str(args.get("material", "Steel, Mild")))
            r = sh.check(tuple(map(float, args["supports"])),
                         [tuple(map(float, x)) for x in
                          args.get("loads", [])], f("torque"),
                         tuple(map(float, args["torque_span"]))
                         if args.get("torque_span") else None)
            return {"calc": calc, **{k: v for k, v in r.items()
                                     if k not in ("x", "stress",
                                                  "moment")}}
        if calc == "gear_pair":
            return {"calc": calc, **g.gear_pair(
                f("module", 1), int(f("z1", 20)), int(f("z2", 40)),
                f("width", 6), f("pressure", 20), f("backlash"))}
        if calc == "belt":
            return {"calc": calc, **g.belt(int(f("teeth1", 20)),
                                           int(f("teeth2", 20)),
                                           f("centre", 100), f("pitch", 2))}
        if calc == "spring":
            s = g.Spring(f("wire", 1), f("outside", 10),
                         f("free_length", 30), f("active", 8),
                         f("tensile", 2000))
            return {"calc": calc, **s.report(f("working_length"))}
        if calc == "snap_fit":
            return {"calc": calc, **g.snap_fit(
                f("length", 15), f("thickness", 1.5), f("deflection", 1),
                f("width", 5), str(args.get("material", "PLA")))}
        if calc == "beam":
            return {"calc": calc, **g.beam(
                f("length", 100), f("load", 100),
                str(args.get("support", "cantilever")),
                str(args.get("kind", "point")),
                str(args.get("section", "rect")), f("a", 10), f("b", 10),
                f("t", 1), str(args.get("material", "Steel, Mild")))}
        if calc == "fit":
            from ..core import tolerance as tollib
            got = tollib.fit(str(args.get("fit", "H7/g6")), f("size", 10))
            return {"calc": calc, "kind": got.kind,
                    "hole": list(got.hole_dev), "shaft": list(got.shaft_dev),
                    "min_clearance": got.min_clearance,
                    "max_clearance": got.max_clearance,
                    "lines": got.lines()}
        if calc == "bolt_shear":
            return {"calc": calc, **g.bolt_shear(
                f("force"), str(args.get("size", "M6")),
                int(f("count", 1)), str(args.get("grade", "8.8")),
                int(f("planes", 1)),
                bool(args.get("threads_in_plane", True)))}
        made = _manufacture_calc(calc, args, f)
        if made is not None:
            return made
    except (KeyError, ValueError, TypeError, OSError) as exc:
        raise BridgeError("BAD_VALUE", "%s: %s" % (calc, exc))
    raise BridgeError("BAD_VALUE", "no calc %r" % calc, [
        "manufacturing: sheet_rules {material}, processes, punches, "
        "gcode {cam, out, process?}, gcode_simulate {path | text, "
        "table?}, cable_path {a_origin, a_dir, b_origin, b_dir, lead?}, "
        "and on a frame assembly's file {frame}: corners, saw_cut_list "
        "{stock?, kerf?}, welds, pipe_bends, wire_lengths",
        "calc: bearing_life {bearing, radial, axial?, rpm, rating?}, "
        "choose_bearing {shaft, radial, rpm, hours}, shaft {sections "
        "[[length, d]...], supports [x1, x2], loads [[x, Fy, Fz]], torque "
        "(N m), torque_span}, gear_pair {module, z1, z2}, belt {teeth1, "
        "teeth2, centre}, spring {wire, outside, free_length, active}, "
        "snap_fit {length, thickness, deflection, width, material}, beam "
        "{length, load, support, kind, section rect|round|tube, a, b, t}, "
        "bolt_shear {force, size, count, grade}"])


def _which(c):
    """What drive takes: a constraint's id, or the one inside itself."""
    return c if isinstance(c, asmtools.Inside) else c.id


def _constraint(d, text: Any):
    t = str(text).strip()
    if "/" in t and not any(c.name == t for c in d.constraints):
        # one inside a placed sub-assembly: Carriage:1/Pan angle
        holder, name = t.rsplit("/", 1)
        o = find_occurrence(d, holder, "constraint")
        try:
            return asmtools.Inside(d, o, name)
        except ValueError as exc:
            path = d.component_path(o)
            inner = d.library.sub_assembly(path, o.model_state) \
                if path and path.lower().endswith(".icasm") else None
            raise BridgeError("NO_CONSTRAINT", str(exc), [
                "Constraints in it: %s" % ", ".join(
                    c.name for c in inner.constraints)] if inner else [
                "%s is a part, not a sub-assembly" % o.name])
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
                    **({"thread": p.thread} if p.thread else {}),
                    **({"used": True} if p.name in used else {})})
    from ..core import slots
    for s in slots.slots_in(d, o, world=True):
        # a line of ports: name@distance is one of them
        out.append({"name": s.name + "@", "kind": "slot",
                    "slot": s.dims["slot"], "length": round(s.length, 4),
                    "from": [round(float(c), 4) for c in s.origin],
                    "along": [round(float(c), 4) for c in s.along],
                    "facing": [round(float(c), 4) for c in s.normal]})
    return out


def _manufacture_calc(calc: str, args: Dict[str, Any], f):
    """Batch 8's numbers: sheet rules, processes and G-code, cables, and
    a frame's corners, cut list, welds, pipe bends and wire lengths."""
    if calc == "sheet_rules":
        from ..core import sheetrules
        r = sheetrules.rules_for(str(args.get("material", "")))
        shop = sheetrules.load_shop()
        return {"calc": calc, "material": r.material,
                "min_radius_t": r.min_radius, "k_factor": r.k_factor,
                "lines": r.lines() + shop.lines()}
    if calc == "processes":
        from ..core import gcode
        return {"calc": calc, "processes": [
            {"name": p.name, "kind": p.kind, "kerf": p.kerf,
             "feed": p.feed, "describe": p.describe()}
            for p in gcode.processes()]}
    if calc == "punches":
        from ..core import punches
        return {"calc": calc, "punches": [
            {"name": p.name, "shape": p.shape, "describe": p.describe()}
            for p in punches.library()]}
    if calc == "gcode":
        from ..core.cam import CamDocument
        cam = CamDocument.load(str(args["cam"]))
        if args.get("process"):
            if not cam.apply_process(str(args["process"])):
                raise ValueError("no process %r" % args["process"])
        cam.rebuild()
        out = cam.export_gcode(str(args["out"]),
                               bool(args.get("force", False)))
        from ..core import gcode
        with open(out, encoding="utf-8") as fp:
            sim = gcode.simulate(fp.read())
        return {"calc": calc, "path": out,
                "process": cam.cutting_process().name,
                "lines": sim.lines(), "problems": sim.problems}
    if calc == "gcode_simulate":
        from ..core import gcode
        text = args.get("text")
        if text is None:
            with open(str(args["path"]), encoding="utf-8",
                      errors="replace") as fp:
                text = fp.read()
        table = tuple(map(float, args["table"])) if args.get("table") \
            else None
        sim = gcode.simulate(str(text), table)
        return {"calc": calc, "moves": len(sim.moves),
                "cut_length": round(sim.cut_length, 1),
                "rapid_length": round(sim.rapid_length, 1),
                "pierces": sim.pierces, "seconds": round(sim.seconds, 1),
                "bounds": [round(v, 2) for v in sim.bounds],
                "problems": sim.problems}
    if calc == "cable_path":
        from ..core import cables
        pts = cables.path_between(args["a_origin"], args["a_dir"],
                                  args["b_origin"], args["b_dir"],
                                  f("lead", 20))
        return {"calc": calc, "points": [[round(c, 4) for c in p]
                                         for p in pts]}
    if calc in ("corners", "saw_cut_list", "welds", "pipe_bends",
                "wire_lengths", "base_plate", "gusset", "weld_joints"):
        from ..core import cables, frames, framework, piping
        frame_doc = frames.open_frame(str(args["frame"]))
        if frame_doc.frame is None:
            raise ValueError("%s is not a frame" % args["frame"])
        if calc == "weld_joints":
            from ..core import welds
            frame_doc.rebuild()
            made = welds.weld_frame(frame_doc)
            if made:
                frame_doc.save(frame_doc.path)
            return {"calc": calc, "made": [o.name for o in made],
                    "welds": welds.report(frame_doc),
                    "frame": frame_doc.path}
        if calc in ("base_plate", "gusset"):
            from ..ui.manufacture_ui import _foot, _leg_and_rail
            every = [m.id for m in frame_doc.frame.members]
            if calc == "base_plate":
                member = args.get("member")
                end = str(args.get("end", "") or "")
                if member is None:
                    member, end = _foot(frame_doc, every)
                o = framework.base_plate(
                    frame_doc, int(member), end or "start",
                    f("margin", 30.0), f("thickness", 10.0), f("hole", 14.0))
            else:
                pair = args.get("members") or list(_leg_and_rail(
                    frame_doc, every))
                o = framework.gusset(frame_doc, int(pair[0]), int(pair[1]),
                                     f("leg", 0.0), f("thickness", 0.0))
            frame_doc.save(frame_doc.path)
            return {"calc": calc, "placed": o.label,
                    "file": frame_doc.component_path(o),
                    "frame": frame_doc.path}
        if calc == "corners":
            ids = args.get("members") or [m.id for m in
                                          frame_doc.frame.members]
            return {"calc": calc, "joints": [
                {"kind": j.kind, "members": j.members, "others": j.others,
                 "why": j.why}
                for j in framework.corners_by_intent(frame_doc, ids)]}
        if calc == "saw_cut_list":
            pieces = framework.cut_pieces(frame_doc)
            bars = framework.nest(pieces, f("stock", 6000), f("kerf", 3))
            return {"calc": calc, "pieces": [
                {"member": p.member, "profile": p.profile,
                 "length": round(p.length, 1),
                 "angles": [round(p.angle_a, 1), round(p.angle_b, 1)]}
                for p in pieces], "nested": framework.nest_lines(bars)}
        if calc == "welds":
            return {"calc": calc, "welds": [
                {"members": list(w.members), "at": [round(c, 2)
                                                    for c in w.at],
                 "throat": w.size, "all_round": w.all_round}
                for w in framework.weld_points(frame_doc)]}
        if calc == "wire_lengths":
            return {"calc": calc, "cables": [
                {"member": r.member, "size": r.size,
                 "route": round(r.route, 1), "cut": round(r.cut, 1),
                 "bends": r.bends}
                for r in cables.wire_lengths(frame_doc, f("slack", 0.10),
                                             f("ends", 15))]}
        fd = frame_doc.frame
        geos = frames.member_geometries(fd, frames.skeleton_sketches(
            frames.skeleton_path(frame_doc)), [])
        bender = piping.Bender.load()
        out = []
        for m in fd.members:
            geo = geos.get(m.id)
            if geo is None or not frames.is_pipe(geo) \
                    or geo.fam.kind != "pipe":
                continue
            out.append({"member": m.id, "line": m.line_number,
                        "problems": piping.check_bends(
                            geo.route, geo.dims["d"], bender),
                        "ybc": [[round(v, 2) for v in row] for row in
                                piping.ybc_table(geo.route)]})
        return {"calc": calc, "pipes": out}
    return None


# what every action takes, and what some read without their line saying so
_ANY_ARGS = {"component", "revision", "compact"}
_ALSO_ARGS = {
    "connect": {"check_clashes"}, "locate": {"check_clashes", "slack"},
    "adopt_mount": {"datums", "slack"}, "set_insert": {"app_open"},
    "check": {"budget", "min_volume", "allow"},
    "calc": {"force"},
    **{q: {"start", "limit", "budget", "slack", "motions", "issues_only"}
       for q in assembly_assist.QUERIES},
}


def _known_args(action: str, args: Dict[str, Any]) -> None:
    """Refuse an argument the action never reads: a misspelt one used to
    be passed over without a word."""
    import re
    if action == "calc":
        text = ACTIONS[action] + " " + _CALC_ARGS
    elif action == "generate":
        text = ACTIONS[action] + " " + _GENERATE_ARGS
    else:
        text = ACTIONS[action]
    known = set(re.findall(r"\w+", text)) | _ANY_ARGS | _ALSO_ARGS.get(
        action, set())
    extra = [k for k in args if k not in known]
    if extra:
        raise BridgeError("BAD_VALUE", "%s does not take %s" % (
            action, ", ".join(repr(k) for k in extra)),
            ["%s: %s" % (action, ACTIONS[action])])


_CALC_ARGS = ("calc radial axial rpm rating reliability shaft hours "
              "outside_max sections chamfer material supports loads torque "
              "torque_span bearing module z1 z2 width pressure backlash "
              "teeth1 teeth2 centre pitch wire outside free_length active "
              "tensile working_length length thickness deflection load "
              "support kind section a b t fit size force count grade planes "
              "threads_in_plane frame members member end margin hole leg "
              "stock kerf slack ends cam out process path text table "
              "a_origin a_dir b_origin b_dir lead")
_GENERATE_ARGS = ("part name bearing shaft radial axial rpm hours sections "
                  "chamfer material module teeth width bore bore1 bore2 "
                  "pressure backlash z1 z2 teeth1 teeth2 centre around "
                  "wire outside free_length active tensile onto onto_port "
                  "offset flip")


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
    _known_args(action, args)
    if action == "calc":
        return _calc(args)
    entry = ws.get(doc)
    d = need_assembly(entry)
    if d.last_report is None or any(o.shape is None and not o.error
                                    for o in d.active()):
        d.rebuild()

    def occ(key: str = "component"):
        if key not in args:
            raise BridgeError("BAD_VALUE", "%s needs %s" % (action, key))
        return find_occurrence(d, args[key], key)

    left_loose: List[str] = []

    def occs(key: str) -> List[int]:
        held = args.get(key) or []
        if isinstance(held, (str, int)):
            held = [held]
        return [find_occurrence(d, t, key).id for t in held]

    # -- read only ---------------------------------------------------------
    if "revision" in args and type(args["revision"]) is not int:
        raise BridgeError("BAD_VALUE", "revision must be an integer")
    ops._check_revision(entry, args.get("revision"))
    if action in assembly_assist.QUERIES:
        return assembly_assist.query(ws, entry, action, args)
    if action == "ports":
        o = occ()
        return {"doc": entry.handle, "component": o.name,
                "ports": _port_list(d, o)}
    if action == "drive":
        c = _constraint(d, args.get("constraint"))
        try:
            steps = asmtools.drive(d, _which(c), float(args.get("start", 0)),
                                   float(args.get("end", 90)),
                                   int(args.get("steps", 10)),
                                   collisions=bool(args.get("collisions")),
                                   stop_at_clash=bool(args.get("collisions")))
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))
        stuck = [st for st in steps if st.unmet]
        said = []
        if stuck:
            said.append("%s cannot get to %s: the other constraints do not "
                        "hold there" % (c.name, ", ".join(
                            "%g" % st.value for st in stuck[:8])))
        end = float(args.get("end", 90))
        if steps and steps[-1].clashes:
            a, b, v = steps[-1].clashes[0]
            said.append("%s runs into %s at %g (%g mm³): stopped there, "
                        "nothing past it was looked at"
                        % (a, b, steps[-1].value, round(v, 3)))
        elif steps and abs(steps[-1].value - end) > 1e-6:
            said.append("its limits hold it at %g" % steps[-1].value)
        from .assembly_ops import transform_of
        return {"doc": entry.handle, "constraint": c.name, "steps": [
            {"value": round(st.value, 6), "unreachable": st.unmet}
            if st.unmet else
            {"value": round(st.value, 6),
             "placements": {d.occurrence(i).name: transform_of(p)
                 for i, p in st.placements.items() if d.occurrence(i)},
             **({"clashes": [{"a": a, "b": b, "volume": round(v, 3)}
                             for a, b, v in st.clashes]}
                if st.clashes else {})} for st in steps],
            **({"summary": "; ".join(said)} if said else {})}
    if action == "keepouts":
        return {"doc": entry.handle, "in_the_way": [
            {"keepout": k, "component": who, "volume": round(v, 3)}
            for k, who, v in asmtools.keepout_clashes(d)]}
    if action == "weld_report":
        from ..core import welds
        rows = welds.report(d, inside=True)
        return {"doc": entry.handle, "welds": rows,
                "length": round(sum(r["length"] for r in rows), 1),
                "mass_g": round(sum(r["mass_g"] for r in rows), 1)}
    if action == "clashes":
        return {"doc": entry.handle, "clashes": [
            {"a": a, "b": b, "volume": round(v, 3)}
            for a, b, v in asmtools.clashes(d)]}
    if action == "check":
        from ..core import asmcheck
        which = str(args.get("check", ""))
        if which not in asmcheck.CHECKS:
            raise BridgeError("BAD_VALUE", "no check %r" % which, [
                "checks: %s" % ", ".join(asmcheck.CHECKS)])
        kw: Dict[str, Any] = {}
        if which == "clearance":
            kw = {"threshold": float(args.get("threshold", 1.0)),
                  "ids": occs("components") or None,
                  "axis": args.get("axis"),
                  "budget": min(float(args.get("budget", 60)), 280.0),
                  "start": int(args.get("start", 0) or 0)}
        elif which == "sweep" and args.get("move") is not None:
            o = find_occurrence(d, args.get("component"), "component")
            try:
                report = asmcheck.drag_sweep(
                    d, o.id, _vec(args.get("move"), "move"),
                    int(args.get("steps", 20)))
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc))
            return {"doc": entry.handle, **report.to_dict(),
                    "lines": report.lines()}
        elif which == "sweep":
            kw = {"constraint_id": _which(_constraint(d, args.get(
                "constraint"))), "start": float(args.get("start", 0)),
                "end": float(args.get("end", 90)),
                "steps": int(args.get("steps", 20))}
        elif which == "tool_access":
            kw = {"tool_length": float(args.get("tool_length", 0) or 0)}
        elif which == "tip_over":
            kw = {"down": args.get("down", "-Z")}
        elif which == "thermal":
            kw = {"reach": float(args.get("reach", 5.0))}
        elif which == "interference":
            kw = {"min_volume": float(args.get("min_volume", 0.01)),
                  "allow": args.get("allow")}
        try:
            report = asmcheck.CHECKS[which](d, **kw)
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))
        return {"doc": entry.handle, **report.to_dict(),
                "lines": report.lines()}

    # -- changes -----------------------------------------------------------
    compact = action == "adopt_mount" or args.get("compact", False)
    if compact:
        from .assembly_ops import transform_of
        before = {o.id: transform_of(o) for o in d.occurrences}
        old_dof = d.last_report.dof
        old_ids = set(before)

    from .design_ops import _Parts
    parts = _Parts(ws)

    def mutate():
        if action == "adopt_mount":
            return assembly_assist.adopt_mount(d, occ(), occ("onto"), args, dry_run)
        if action == "locate":
            return assembly_assist.locate(d, occ(), occ("onto"), args)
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
                    values[key] = asmtools.count_text(args[key])
            for key in ("spacing", "spacing2", "angle"):
                if key in args:
                    values[key] = str(args[key])
            for key in ("direction", "direction2", "origin", "axis"):
                if key in args:
                    values[key] = _vec(args[key], key)
            return asmtools.pattern_components(
                d, occs("components"), str(args.get("kind", "rect")),
                **values)
        if action == "copy":
            from ..core import asmcopy
            count = args.get("count", 1)
            if not isinstance(count, int) or not 1 <= count <= 500:
                raise BridgeError("BAD_VALUE", "count is 1 to 500")
            some = occs("components")
            step = _vec(args["step"], "step") if "step" in args \
                else asmcopy.beside(d, some)
            return asmcopy.copy_components(
                d, some, count, step, bool(args.get("constraints", True)))
        if action == "mirror":
            return asmtools.mirror_components(
                d, occs("components"), _vec(args.get("origin", (0, 0, 0)),
                                            "origin"),
                _vec(args.get("normal", "X"), "normal"),
                str(args.get("folder", "") or d.base_dir or ""),
                keep=bool(args.get("constraints", True)), lost=left_loose)
        if action == "replace":
            path = ops._absolute(str(args.get("file", "")), "replace")
            if not os.path.exists(path):
                raise BridgeError("NOT_FOUND", "no such file: %s" % path)
            return asmtools.replace_component(d, occ().id, path)
        if action == "limits":
            c = _constraint(d, args.get("constraint"))
            if isinstance(c, asmtools.Inside):
                raise BridgeError("BAD_VALUE", "limits are set in the "
                                  "sub-assembly's own file")
            for side in ("low", "high"):
                held = args.get(side)
                # 0 is a limit like any other; nothing said is none
                text = "" if held is None else str(held).strip()
                if text:
                    asmtools.must_work_out(d, text, side)
                setattr(c, side, text)
            return c
        if action == "joint":
            return asmtools.add_motion(
                d, str(args.get("kind", "gear")),
                _constraint(d, args.get("driver")).id,
                _which(_constraint(d, args.get("driven"))),
                str(args.get("ratio", "1")), str(args.get("offset", "0")))
        if action == "fix_together":
            from ..core import rigid
            try:
                return rigid.fix_together(d, occs("components"),
                                          str(args.get("name", "") or ""))
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc))
        if action == "release":
            from ..core import rigid
            o = occ()
            group = rigid.group_of(d, o.id)
            if group is None:
                raise BridgeError("BAD_VALUE", "%s is not in a group"
                                  % o.name)
            rigid.release(d, group)
            return group
        if action == "representation":
            name, do = str(args.get("name", "")), str(args.get("do",
                                                              "capture"))
            if do == "rename":
                new = str(args.get("new_name", "") or "")
                try:
                    asmtools.rename_representation(d, name, new)
                except ValueError as exc:
                    raise BridgeError("BAD_VALUE", str(exc))
                return new
            if do not in ("capture", "activate", "delete"):
                raise BridgeError("BAD_VALUE", "do is capture, activate, "
                                  "delete or rename")
            {"capture": asmtools.capture, "activate": asmtools.activate,
             "delete": asmtools.delete_representation}[do](d, name)
            return name
        if action == "flexible":
            o = occ()
            path = d.component_path(o) or ""
            if not path.lower().endswith(".icasm"):
                raise BridgeError("WRONG_TYPE", "%s is not a sub-assembly"
                                  % o.name)
            sub = d.library.sub_assembly(path)
            rep = str(args.get("representation", "") or "")
            if rep and rep != asmtools.MASTER \
                    and rep not in sub.representations:
                raise BridgeError("NOT_FOUND", "%s has no representation %r"
                                  % (o.name, rep), ["It has: %s" % (", ".join(
                                      sub.representations) or "none")])
            values = {str(k): str(v) for k, v in
                      (args.get("values") or {}).items()}
            names = [c.name for c in sub.constraints]
            wrong = [k for k in values if k not in names]
            if wrong:
                raise BridgeError("NOT_FOUND", "%s has no constraint %s" % (
                    o.name, ", ".join(map(repr, wrong))),
                    ["It has: %s" % (", ".join(names) or "none")])
            for k, v in values.items():
                asmtools.must_work_out(sub, v, k)
            o.model_state = rep
            o.flexible, o.flex = bool(values), values
            return o
        if action == "hole":
            return asmtools.add_hole(
                d, _vec(args.get("at"), "at"),
                _vec(args.get("direction", "-Z"), "direction"),
                float(args.get("diameter", 5)), float(args.get("depth", 0)),
                occs("components"))
        if action == "part_joint":
            ids = occs("components")
            return asmtools.add_joint(
                d, ids[0] if len(ids) > 1 else 0,
                ids[1] if len(ids) > 1 else 0,
                str(args.get("kind", "finger")), int(args.get("count", 5)),
                float(args.get("tab", 10)), float(args.get("angle", 10)),
                float(args.get("clearance", 0.15)),
                float(args.get("turn", 30)),
                float(args.get("diameter", 0) or 0))
        if action == "weld":
            from ..core import welds
            from .assembly_ops import AssemblyResolver, _attach
            throat = float(args.get("throat", 0) or 0)
            try:
                if args.get("component"):
                    o = occ()
                    if not welds.is_weld(o):
                        raise ValueError("%s is not a weld" % o.label)
                    welds.set_size(d, o, throat)
                    return o
                if args.get("a") and args.get("b"):
                    res = AssemblyResolver(entry)
                    fa = _attach(res, args["a"], "a")
                    fb = _attach(res, args["b"], "b")
                    return welds.add(d, fa.occurrence, fb.occurrence,
                                     throat, [fa], [fb])
                ids = occs("components")
                if len(ids) != 2:
                    raise ValueError("name the two components")
                return welds.add(d, ids[0], ids[1], throat)
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc))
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
                                        _vec(args.get("max"), "max"),
                                        float(args.get("turn", 0) or 0))
        if action in ("bolted", "insert_fasteners"):
            from ..core import generators as g
            o = occ()
            fn = g.bolted if action == "bolted" else g.insert_fasteners
            more = {}
            if action == "bolted" and args.get("end_at") is not None:
                more["end_at"] = _vec(args.get("end_at"), "end_at")
            try:
                made = fn(d, o.id, str(args.get("port", "")),
                          str(args.get("kind", "socket_head")),
                          str(args.get("size", "") or ""),
                          bool(args.get("washers", True)), **more)
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc), [
                    "port is a hole's mouth where the screw goes in: "
                    "assembly_tool(action='ports') lists them."])
            return made if isinstance(made, list) else [made]
        if action == "bolt_to_slot":
            from ..core import slots
            try:
                return slots.bolt_to_slot(
                    d, occ().id, occ("onto").id, str(args.get("port", "")
                                                     or ""),
                    str(args.get("kind", "socket_head")),
                    str(args.get("size", "") or ""),
                    bool(args.get("washers", False)))
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc))
        if action == "set_insert":
            from ..core import slots
            where = {k: _vec(args[k], k) for k in ("at", "direction")
                     if args.get(k) is not None}
            try:
                return [o.id for o in slots.set_inserts(
                    d, occ().id, str(args.get("port", "") or ""),
                    str(args.get("size", "") or ""),
                    bool(args.get("like", False)), opener=parts.get,
                    saver=lambda one: parts.commit([one],
                                                   args.get("app_open")),
                    **where)]
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc))
        if action == "generate":
            return _generate(d, args, occ if args.get("onto") else None,
                             lambda a: find_occurrence(d, a, "around"))
        raise BridgeError("BAD_VALUE", "no action %r" % action)

    def finish(made, report):
        out: Dict[str, Any] = {"action": action,
                               "solver": report.message}
        if action == "adopt_mount":
            made, mount = made
            moving = occ()
            check = find_interference(d, budget=10, focus={moving.id},
                                      cancelled=ws.should_cancel)
            out.update(mount=mount, interference=check)
            if (not check["complete"] or check.get("failed") or check["count"]
                    or d.freedom().dof.get(moving.id) != 0
                    or any(before[o.id] != transform_of(o) for o in d.occurrences)):
                raise BridgeError("CONSTRAINT_FAILED", "Mount must preserve the pose, "
                                  "remove all freedom and clear the visible clash check",
                                  interference=check)
            if dry_run:
                out["apply"] = dict(doc=entry.handle, action=action, dry_run=False,
                                    args=dict(component=moving.id, onto=occ("onto").id,
                                              revision=entry.revision, datums=mount["datums"],
                                              slack=args.get("slack", 0.1)))
        if left_loose:
            out["no_place_on_the_other_side"] = list(left_loose)
        if action == "replace":
            out["kept"], out["lost"] = made
        elif action in ("bolted", "insert_fasteners", "bolt_to_slot"):
            out["joints"] = [{"lines": j.lines(), "placed": j.placed,
                              "size": j.size, "length": j.length}
                             for j in made]
        elif action in ("locate", "adopt_mount"):
            out["constraints"] = [constraint_info(d, c) for c in made]
        elif action == "generate":
            out.update(made)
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
        if action in ("connect", "locate") and args.get("check_clashes"):
            primary = made[0] if action == "locate" else made
            touched = {primary.a.occurrence, primary.b.occurrence}
            out["interference"] = find_interference(
                d, budget=3, pair_limit=25, focus=touched, cancelled=ws.should_cancel)
            out["interference"]["scope"] = "visible pairs involving either selected part"
        if compact:
            moved = [o for o in d.occurrences if before.get(o.id) != transform_of(o)]
            out["motion"] = dict(dof_before=old_dof, dof_after=report.dof,
                                 changed_count=len(moved),
                                 removed=sorted(old_ids - {o.id for o in d.occurrences}),
                                 changed=[dict(id=o.id, name=o.name, before=before.get(o.id),
                                               after=transform_of(o)) for o in moved[:10]])
        else:
            out["components"] = [occurrence_info(d, o) for o in d.occurrences]
        problems = asmtools.keepout_clashes(d) if d.keepouts or \
            action == "keepout" else []
        if problems:
            out["in_keepouts"] = [{"keepout": k, "component": w}
                                  for k, w, _v in problems]
        out["summary"] = "%s done, %s" % (action, report.message)
        return out

    try:
        got = _apply(entry, mutate, finish, dry_run, action,
                     expected_revision)
    except ValueError as exc:
        parts.restore()
        raise BridgeError("BAD_VALUE", str(exc)) from exc
    except Exception:
        parts.restore()
        raise
    if dry_run:
        parts.restore()
    return got


def _generate(d, args: Dict[str, Any], occ, find=None) -> Dict[str, Any]:
    """A generated part written to the assembly's Library folder and
    placed, put onto a port when ``onto`` and ``onto_port`` say where."""
    from ..core import generators as g
    part = str(args.get("part", ""))
    f = lambda k, v=0.0: float(args.get(k, v) or v)        # noqa: E731
    folder = g._library_folder(d)
    made: Dict[str, Any] = {"part": part}
    docs = []
    around = None
    try:
        if part == "bearing":
            name = str(args.get("bearing", ""))
            if not name:
                pick = g.choose_bearing(f("shaft"), f("radial", 100),
                                        f("axial"), f("rpm", 100),
                                        f("hours", 20000))
                if not pick:
                    raise ValueError("no bearing for a %g mm shaft"
                                     % f("shaft"))
                name = pick[0].name
            life = g.bearing_life(name, f("radial"), f("axial"),
                                  f("rpm", 100))
            made["lines"] = life.lines()
            docs.append((g.bearing_part(name), "Bearing %s" % name,
                         "bore"))
        elif part == "shaft":
            sh = g.Shaft([tuple(map(float, s)) for s in args["sections"]],
                         f("chamfer", 0.5),
                         str(args.get("material", "Steel, Mild")))
            docs.append((sh.part(), str(args.get("name", "Shaft")),
                         "start"))
        elif part == "gear":
            gd = g.spur_gear(f("module", 1), int(f("teeth", 20)),
                             f("width", 6), f("bore"), f("pressure", 20),
                             backlash=f("backlash"))
            docs.append((gd, "Gear m%g z%d" % (f("module", 1),
                                               int(f("teeth", 20))),
                         "bore"))
        elif part == "gear_pair":
            m, z1, z2 = f("module", 1), int(f("z1", 20)), int(f("z2", 40))
            play = f("backlash")
            pair = g.gear_pair(m, z1, z2, f("width", 6), f("pressure", 20),
                               play)
            made["lines"] = pair["lines"]
            docs.append((g.spur_gear(m, z1, f("width", 6), f("bore1",
                                                             f("bore")),
                                     f("pressure", 20), backlash=play),
                         "Gear m%g z%d" % (m, z1), ""))
            docs.append((g.spur_gear(m, z2, f("width", 6), f("bore2",
                                                             f("bore")),
                                     f("pressure", 20), backlash=play),
                         "Gear m%g z%d" % (m, z2), ""))
        elif part == "pulley":
            docs.append((g.pulley(int(f("teeth", 20)), f("bore", 5),
                                  f("width", 6)),
                         "GT2 %dT %g bore" % (int(f("teeth", 20)),
                                              f("bore", 5)), "bore"))
        elif part == "belt":
            from ..core import belts
            showing = bool(args.get("show_teeth"))
            if args.get("around"):
                ring = args["around"]
                if not isinstance(ring, list) or len(ring) < 2:
                    raise ValueError("around is the pulleys and idlers in "
                                     "the order the belt goes round them: "
                                     "[a, b, ...]")
                spot = belts.rounds_of(d, [find(a) for a in ring], [
                    find(a).id for a in args.get("back") or ()])
                around = spot["placement"]
                cut = None
                if args.get("cut_at") is not None:
                    at = args["cut_at"]
                    if isinstance(at, (list, tuple)):
                        at = _vec(at, "cut_at")
                    else:
                        from ..core import kernel
                        at = kernel.shape_centre(find(at).placed())
                    rel = [at[k] - spot["origin"][k] for k in range(3)]
                    cut = tuple(sum(rel[k] * spot[w][k] for k in range(3))
                                for w in ("x", "y"))
                belt, size = belts.part(spot["rounds"], spot["width"], cut,
                                        f("gap", 20.0), showing,
                                        spot["phase"])
                made["lines"] = size["lines"]
                if "mid" in size:
                    made["cut_at"] = [round(float(
                        spot["origin"][k] + size["mid"][0] * spot["x"][k]
                        + size["mid"][1] * spot["y"][k]), 4)
                        for k in range(3)]
                docs.append((belt, "GT2 belt %s %g wide" % (
                    "%.0f open" % size["length"] if cut else
                    "%dT" % size["teeth"], spot["width"]), "first"))
            else:
                spot = {"teeth1": int(float(args["teeth1"])),
                        "teeth2": int(float(args["teeth2"])),
                        "centre": float(args["centre"]),
                        "width": f("width", 6)}
                size = g.belt(spot["teeth1"], spot["teeth2"], spot["centre"])
                made["lines"] = size["lines"]
                if showing:
                    belt = belts.part([
                        belts.Round((0.0, 0.0), spot["teeth1"] / math.pi, 1,
                                    spot["teeth1"]),
                        belts.Round((spot["centre"], 0.0), spot["teeth2"]
                                    / math.pi, 1, spot["teeth2"])],
                        spot["width"], teeth=True)[0]
                else:
                    belt = g.belt_part(spot["teeth1"], spot["teeth2"],
                                       spot["centre"], spot["width"])
                docs.append((belt, "GT2 belt %dT %g wide" % (
                    size["teeth"], spot["width"]), "first"))
        elif part == "belt_clamp":
            from ..core import belts
            for one, name in belts.clamp(f("width", 6), int(f("teeth", 8))):
                docs.append((one, name, "back" if not docs else "under"))
        elif part == "belt_tensioner":
            from ..core import belts
            docs.append((belts.tensioner(f("bore", 5), f("outside", 17),
                                         f("width", 8.5)),
                         "Belt tensioner", "axle"))
        elif part == "spring":
            s = g.Spring(f("wire", 1), f("outside", 10),
                         f("free_length", 30), f("active", 8))
            made["lines"] = s.report()["lines"]
            docs.append((s.part(), "Spring %g x %g x %g" % (
                s.wire, s.outside, s.free_length), "bottom"))
        else:
            raise ValueError("part is bearing, shaft, gear, gear_pair, "
                             "pulley, belt or spring")
    except (KeyError, TypeError) as exc:
        raise BridgeError("BAD_VALUE", "%s needs %s" % (part, exc))
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    placed = []
    for i, (pd, name, port) in enumerate(docs):
        path = g.save(pd, folder, name)
        o = d.place(path)
        d.rebuild()
        placed.append(o)
        if part == "belt_clamp" and i == 1:
            # the lid on the block, a touch above it: on the belt
            o.placement = placed[0].placement.copy()
            o.placement.position = [0.0, 0.0, 6.0]
        if part == "gear_pair" and i == 1:
            a = g.gear_pair(f("module", 1), int(f("z1", 20)),
                            int(f("z2", 40)), f("width", 6))
            o.placement.position = [a["centre_distance"], 0.0, 0.0]
            o.placement.rotation = [0.0, 0.0, math.radians(
                a["second_turn_deg"])]
    if around is not None:
        # it goes round both, so it is put there and held rather than
        # constrained to the one and left to swing about it
        placed[0].placement = around
        placed[0].grounded = True
        d.rebuild()
    elif occ is not None and docs and docs[0][2]:
        target = occ("onto")
        asmtools.connect(d, placed[0].id, docs[0][2], target.id,
                         str(args.get("onto_port", "")))
    made["placed"] = [o.name for o in placed]
    return made


def _library_folder(entry, d) -> str:
    base = d.base_dir or os.path.dirname(entry.path or "")
    if not base:
        raise BridgeError("BAD_VALUE", "save the assembly first: library "
                          "parts go in a Library folder beside it",
                          ["save_document(doc, path)"])
    return os.path.join(base, "Library")


def _left_out() -> Dict[str, Any]:
    from ..core import families as tables
    return {"left_out": [{"file": path, "why": why} for path, why in
                         sorted(tables.left_out.items())]} \
        if tables.left_out else {}


def _family_info(fam, choose, offset: int, limit: int) -> Dict[str, Any]:
    """A part family's columns, and its sizes a page at a time."""
    rows = fam.rows
    if choose:
        unknown = [k for k in choose if k != "size" and k not in fam.columns]
        if unknown:
            raise BridgeError("BAD_VALUE", "%s has no column %s" % (
                fam.name, ", ".join(unknown)),
                ["columns: " + ", ".join(fam.columns)])
        rows = [r for r in rows if all(
            str(r[k]) == str(v) or (isinstance(r[k], float) and
                                    isinstance(v, (int, float))
                                    and abs(r[k] - v) < 1e-9)
            for k, v in choose.items())]
    page = rows[offset:offset + limit]
    out: Dict[str, Any] = {
        "family": fam.id, "name": fam.name, "category": fam.category,
        "own": fam.own, "choose": fam.choices(), "columns": fam.columns,
        "free": [{"name": f.name, "least": f.least, "most": f.most,
                  "step": f.step} for f in fam.free],
        "total": len(rows), "sizes": page}
    if fam.labels:
        out["labels"] = fam.labels
    if fam.standard:
        out["standard"] = fam.standard
    if fam.order_column():
        out["order_number"] = fam.order_column()
    if offset + len(page) < len(rows):
        out["next_offset"] = offset + len(page)
    return out


@op
def library_family(ws: Workspace, family: str = "", size: str = "",
                   values: Optional[Dict[str, float]] = None,
                   choose: Optional[Dict[str, Any]] = None,
                   offset: int = 0, limit: int = 50, place: Any = False,
                   component: str = "", doc: str = "") -> Dict[str, Any]:
    """Part families: every one, or with ``family`` its columns and sizes
    (``choose`` keeps the ones with those values).  With ``place`` a size
    is placed in the assembly ``doc``, its free ``values`` given; with
    ``component`` that component is changed to it, its constraints kept."""
    from ..core import families as tables
    from ..core import standard_parts as sp

    listed = sp.families(fresh=True)
    if not family and not component:
        return dict({"families": [
            {"family": f.id, "name": f.name, "category": f.category,
             "sizes": len(f.rows), "own": f.table.own}
            for f in listed if f.table is not None]}, **_left_out())
    if not place and not component:
        fam = next((f for f in listed if f.id == family), None)
        if fam is None or fam.table is None:
            raise BridgeError(
                "NOT_FOUND", "there is no part family %r" % family,
                ["library {families: true} lists them"])
        return dict(_family_info(fam.table, choose, max(int(offset), 0),
                                 max(int(limit), 1)), **_left_out())
    entry = ws.get(doc)
    d = need_assembly(entry)
    occ = find_occurrence(d, component) if component else None
    held = sp.spec_of(d.component_path(occ)) if occ is not None else None
    if occ is not None and not family:
        if not held:
            raise BridgeError("BAD_VALUE", "%s is not a part from the "
                              "library" % occ.name)
        family = held["family"]
    fam = next((f for f in listed if f.id == family), None)
    if fam is None:
        raise BridgeError("NOT_FOUND", "the library has no %r%s" % (
            family, "; the part stays as it is" if occ is not None else ""),
            ["library {families: true} lists the part families"])
    if not size and choose and fam.table is not None:
        rows = _family_info(fam.table, choose, 0, 5)
        if rows["total"] != 1:
            raise BridgeError("BAD_VALUE", "%d sizes have those values: "
                              "name one" % rows["total"],
                              [r["size"] for r in rows["sizes"]])
        size = rows["sizes"][0]["size"]
    size = str(size or (held or {}).get("size", ""))
    if held and held["family"] == family:
        # what is not said stays as it was, where the size allows it
        kept = dict(held.get("values") or {})
        kept.update(values or {})
        values = kept
    try:
        length = float((values or {}).get("length", 0.0)
                       or (held or {}).get("length", 0.0)) \
            if fam.table is None else 0.0
        spec = sp.spec(fam.id, size, length,
                       values if fam.table is not None else None)
        if size not in fam.sizes():
            raise KeyError("%s has no size %s" % (fam.name, size))
        path = sp.write_part(spec, _library_folder(entry, d))
    except KeyError as exc:
        raise BridgeError("BAD_VALUE", str(exc.args[0]),
                          ["library {family: %r} lists its sizes" % family])
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    if occ is not None:
        out = assembly_tool(ws, "replace", doc=entry.handle,
                            component=occ.name, file=path)
        out["spec"] = spec
        return out
    from .assembly_ops import place_component
    out = {"spec": spec, "description": sp.description(spec),
           "placed": place_component(ws, doc=entry.handle, file=path)}
    out["doc"], out["revision"] = entry.handle, out["placed"]["revision"]
    return out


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
            path = sp.write_part(hit.spec, _library_folder(entry, d))
        out["placed"] = place_component(ws, doc=entry.handle, file=path)
        # the assembly has changed: say so where a change says it, or the
        # next one is refused as made on an old revision
        out["doc"] = entry.handle
        out["revision"] = out["placed"]["revision"]
    return out


# ------------------------------------------------------ your own libraries

@op
def library(ws: Workspace, action: str, doc: str = "", folder: str = "",
            category: str = "My Parts", keywords: str = "",
            description: str = "", name: str = "", sketch: str = "",
            shape: str = "", a: float = 0.0, b: float = 0.0,
            c: float = 0.0, table: str = "", check: bool = True
            ) -> Dict[str, Any]:
    """Your own libraries, as Add to Library and the Punch Library do:
    add_family files a saved part as a part family, ``table`` its sizes as
    CSV text or a CSV file (core/families.py), every size built once;
    add_part files a saved part in a library folder; punches lists the
    punches; add_punch saves one (shape round|square|rect|obround|keyhole|
    ... with a, b, c, or the outline of a part's sketch); remove_punch."""
    from ..core import libsearch, prefs, punches
    if action == "punches":
        return {"punches": [{"name": p.name, "shape": p.shape, "a": p.a,
                             "b": p.b, "c": p.c} for p in punches.library()],
                "folder": punches.library_folder()}
    if action == "remove_punch":
        punches.remove(name)
        return {"removed": name}
    if action == "add_punch":
        if not name:
            raise BridgeError("BAD_VALUE", "name: what the punch is called")
        points: List[List[float]] = []
        if sketch:
            entry = ws.get(doc)
            d = entry.document
            found = next((f for f in getattr(d, "features", [])
                          if getattr(f, "type_name", "") == "sketch"
                          and f.name == sketch), None)
            if found is None:
                raise BridgeError("NOT_FOUND", "no sketch %r" % sketch)
            try:
                points = punches.outline_from_sketch(found.sketch)
            except Exception as exc:                    # noqa: BLE001
                raise BridgeError("BAD_VALUE", str(exc))
            shape = "outline"
        if not shape:
            raise BridgeError("BAD_VALUE", "shape, or sketch for an "
                              "outline of your own")
        punch = punches.Punch(name, shape, float(a), float(b), float(c),
                              points)
        try:
            punch.outline()
        except Exception as exc:                        # noqa: BLE001
            raise BridgeError("BAD_VALUE", str(exc))
        return {"saved": punches.save(punch), "name": name, "shape": shape}
    if action == "add_family":
        return _add_family(ws, doc, folder, category, keywords, name, table,
                           check)
    if action == "add_part":
        entry = ws.get(doc)
        path = getattr(entry.document, "path", "") or ""
        if not path or getattr(entry.document, "modified", False):
            raise BridgeError("NOT_SAVED", "save the part first: the "
                              "library files the saved file")
        target = folder or next(iter(prefs.prefs().library_folders), "")
        if not target:
            raise BridgeError("BAD_VALUE", "folder: there is no library "
                              "folder yet; give one")
        return {"filed": libsearch.promote(path, target, category, keywords,
                                           description)}
    raise BridgeError("BAD_VALUE", "action is add_part, add_family, "
                      "punches, add_punch or remove_punch")


def _add_family(ws: Workspace, doc: str, folder: str, category: str,
                keywords: str, name: str, table: str,
                check: bool) -> Dict[str, Any]:
    from ..core import families as tables, prefs

    entry = ws.get(doc)
    d = entry.document
    path = getattr(d, "path", "") or ""
    if not path.lower().endswith(".icpart"):
        raise BridgeError("NOT_SAVED", "a family is made from a saved part")
    if getattr(d, "modified", False):
        raise BridgeError("NOT_SAVED", "save the part first: the family is "
                          "made from the saved file")
    if not table.strip():
        raise BridgeError(
            "BAD_VALUE", "table: the sizes, as CSV text or a CSV file",
            ["the first column is size; the others are parameters (%s), "
             "on:<feature>, prop:Stock Number, or words to choose by"
             % ", ".join(tables.parameter_names(d)[:20])])
    stem = os.path.splitext(os.path.basename(path))[0]
    try:
        if "\n" not in table.strip():
            fam = tables.read(ops._absolute(table.strip(), "add_family"))
        else:
            fam = tables.parse(table, stem)
            if fam.id == stem:
                fam.id = ""             # made from its name when it is filed
    except (OSError, ValueError) as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    fam.name = name or fam.name
    if category != "My Parts" or not fam.category:
        fam.category = category
    fam.keywords = keywords or fam.keywords
    fam.path = os.path.splitext(path)[0] + ".csv"      # beside its part
    wrong = tables.check(fam, build=check)
    if wrong:
        raise BridgeError("BAD_VALUE", "the family was not filed: "
                          + wrong[0], wrong[1:20])
    target = folder or next(iter(prefs.prefs().library_folders), "")
    if not target:
        raise BridgeError("BAD_VALUE", "folder: there is no library folder "
                          "yet; give one")
    try:
        filed = tables.file(fam, path, target)
    except (OSError, ValueError) as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    listed = any(f.id == filed.id for f in tables.library())
    return dict({"family": filed.id, "table": filed.path,
                 "part": filed.backbone, "sizes": len(filed.rows),
                 "in_library": listed},
                **({} if listed else {"hint": "%s is not one of the user's "
                                      "library folders: they add it with "
                                      "Add Folder in Place from Library"
                                      % target}))
