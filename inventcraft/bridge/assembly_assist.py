"""Compact assembly navigation and plans. These queries never place hardware."""
from collections import Counter, defaultdict
from dataclasses import asdict
import heapq
import math
import time

from ..core import asmtools, ports
from .assembly_ops import find_occurrence, find_interference
from .errors import BridgeError

QUERIES = ("overview", "suggest", "bolt_plan", "verify")


def _number(args, key, default, high):
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= high:
        raise BridgeError("BAD_VALUE", "%s must be between 0 and %s" % (key, high))
    return value


def overview(d, focus, args, start, limit):
    """Use occurrence IDs for stable follow-ups, even with repeated names."""
    freedom = d.freedom()
    details = {}
    warnings = []
    if args.get("motions"):
        from ..core import asmcheck
        play = asmcheck.play(d)
        details = play.data["components"]
        warnings = [f.text for f in play.findings if f.level == "warning"]
    failed = []
    redundant = set(freedom.redundant)
    linked = defaultdict(list)
    for c in d.constraints:
        if c.suppressed:
            continue
        for a, b in ((c.a, c.b), (c.b, c.a)):
            linked[a.occurrence].append((c, b.occurrence))
        if c.error:
            failed.append({"id": c.id, "constraint": c.name, "error": c.error,
                           "components": [c.a.occurrence, c.b.occurrence]})
    groups = defaultdict(list)
    counts = Counter()
    rows = []
    for o in d.occurrences:
        if not o.suppressed:
            groups[o.ref.path].append(o.id)
        dof = 0 if o.grounded else freedom.dof.get(o.id)
        if o.suppressed:
            status = "suppressed"
        elif o.error or o.shape is None:
            status = "missing" if o.error else "no body"
        elif o.grounded:
            status = "grounded"
        elif o.follows:
            status = "follower"
        elif dof == 0:
            status = "constrained"
        else:
            status = "free"
        counts[status] += 1
        if focus and o.id != focus.id:
            continue
        row = dict(id=o.id, name=o.name, status=status, dof=dof,
                   constraints=len(linked[o.id]), visible=o.visible)
        if o.label in details:
            row["motions"] = details[o.label]["motions"]
        if o.error:
            row["error"] = o.error
        if focus:
            row["links"] = [dict(id=c.id, name=c.name, kind=c.kind, other=other,
                                 redundant=c.id in redundant, error=c.error)
                            for c, other in linked[o.id][start:start + limit]]
        rows.append(row)
    if focus:
        return dict(component=rows[0], warnings=warnings, total=len(linked[focus.id]))
    repeated = [dict(file=path, quantity=len(ids), first=ids[0])
                for path, ids in groups.items() if len(ids) > 1]
    if args.get("issues_only"):
        rows = [r for r in rows if r["status"] in ("missing", "free", "no body")
                or any(c.error or c.id in redundant for c, _ in linked[r["id"]])]
    return dict(counts=dict(counts), warnings=warnings, dof=d.last_report.dof,
                failed=failed[start:start + limit], failed_count=len(failed),
                redundant=sorted(redundant)[start:start + limit],
                redundant_count=len(redundant), repeated=repeated[start:start + limit],
                repeated_count=len(repeated), components=rows[start:start + limit],
                component_count=len(rows), total=max(map(len, (rows, failed, redundant, repeated))))


def suggest(d, focus, args, start, limit):
    if focus.grounded or focus.follows:
        raise BridgeError("BAD_VALUE", "Choose a movable component first")
    target = find_occurrence(d, args["onto"]) if "onto" in args else None
    if target and (target.id == focus.id or target.suppressed or target.shape is None):
        raise BridgeError("BAD_VALUE", "Choose a different active target with a body")
    slack = _number(args, "slack", 1.0, 1000)
    pairs = asmtools.fit_candidates(d, focus.id, target.id if target else 0,
                                    slack, bool(args.get("align_bores")))
    total = 0

    def candidates():
        nonlocal total
        for pair in pairs:
            total += 1
            yield pair

    top = heapq.nsmallest(start + limit, candidates(), key=lambda p: (p[0], p[5]))
    choices = []
    for cost, a, other, b, distance, dot in top[start:]:
        choices.append(dict(
            target=other.name, kind="align bores" if a.kind == b.kind == ports.BORE
            else "%s to %s" % (a.kind, b.kind),
            diameters_mm=[a.diameter, b.diameter],
            **({"screw": asmtools.bolted_size(a, b)}
               if asmtools.bolted_size(a, b) else {}), travel_mm=round(distance, 4),
            turn_deg=round(math.degrees(math.acos(max(-1, min(1, -dot)))), 2),
            preview=dict(action="connect", dry_run=True,
                         args=dict(component=focus.id, port=a.name, onto=other.id,
                                   onto_port=b.name, compact=True, check_clashes=True))))
        second = max(asmtools.locating_pairs(d, focus, a, other, b, slack),
                     key=lambda row: (row[2], row[3]), default=None)
        if second:
            p, q, pitch, _ = second
            choices[-1]["pitch_mm"] = round(pitch, 5)
            choices[-1]["pattern_preview"] = dict(
                action="locate", dry_run=True,
                args=dict(choices[-1]["preview"]["args"], second_port=p.name,
                          second_onto_port=q.name, slack=slack))
    return dict(total=total, candidates=choices,
                note="Geometric candidates only. Preview the solver result and check interference.")


def bolt_plan(d, focus, args, start, limit):
    from ..core import generators
    used = asmtools.used_ports(d).get(focus.id, set())
    bores = [p for p in asmtools.ports_of(d, focus) if p.kind == ports.BORE
             and ("port" not in args or p.name == args["port"])]
    if not bores:
        raise BridgeError("NO_FIT", "No matching bore mouth on this component")
    rows = []
    for p in bores[start:start + limit]:
        world = asmtools.world(focus, p)
        row = dict(port=p.name, diameter_mm=p.diameter, at=list(world.origin),
                   facing=list(world.direction), used=p.name in used)
        rows.append(row)
        if row["used"]:
            continue
        kw = dict(kind=args.get("kind", "socket_head"), size=args.get("size", ""),
                  washers=bool(args.get("washers", True)))
        try:
            joint = generators.plan_bolted(d, focus.id, p.name, **kw)
        except (ValueError, KeyError) as exc:
            row["unavailable"] = str(exc)
            continue
        row["plan"] = asdict(joint)
        kw["size"] = joint.size
        kw["compact"] = True
        row["placement"] = dict(action="bolted", args=dict(component=focus.id,
                                                            port=p.name, **kw))
    return dict(total=len(bores), mouths=rows,
                note="Opposite mouths can describe the same hole. Choose one entry side. "
                     "Verify threads, grip, access and hardware before placement.")


def _several(d, value, what):
    """Ids of visible components, from one name or a list of them."""
    out = set()
    for one in value if isinstance(value, (list, tuple)) else [value]:
        o = find_occurrence(d, one, what)
        if o.suppressed or o.shape is None or not o.visible:
            raise BridgeError("BAD_VALUE", "%s: %s is not a visible active "
                              "component with a body" % (what, o.name))
        out.add(o.id)
    if not out:
        raise BridgeError("BAD_VALUE", "%s names no component" % what)
    return out


def _vector(value, what):
    if isinstance(value, str):
        text = value.strip().upper()
        sign = -1.0 if text.startswith("-") else 1.0
        if text.lstrip("+-") in ("X", "Y", "Z"):
            return [sign * (c == text.lstrip("+-")) for c in "XYZ"]
    try:
        out = [float(c) for c in value]
    except (TypeError, ValueError):
        out = []
    if len(out) != 3 or not all(map(math.isfinite, out)):
        raise BridgeError("BAD_VALUE", "%s is [x, y, z]%s"
                          % (what, " or X, Y, Z" if what == "axis" else ""))
    return out


def _location(move, n):
    """{"turn": degrees, "axis", "about", "move"}: turned first, then moved,
    in the assembly's coordinates, from where the components are now."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
    from OCP.TopLoc import TopLoc_Location
    fields = {"name", "move", "turn", "axis", "about"}
    if not isinstance(move, dict) or set(move) - fields or not (
            {"move", "turn"} & set(move)):
        raise BridgeError(
            "BAD_VALUE", "moves[%d]: give move, or turn with axis and about"
            % n, ['{"move": [0, 0, 5], "turn": 30, "axis": "Z", '
                  '"about": [0, 0, 0]}'])
    if {"axis", "about"} & set(move) and "turn" not in move:
        raise BridgeError("BAD_VALUE", "moves[%d]: axis and about go with "
                          "turn (degrees)" % n)
    turned, shifted = gp_Trsf(), gp_Trsf()
    if "turn" in move:
        angle = move["turn"]
        axis = _vector(move.get("axis", "Z"), "axis")
        if isinstance(angle, bool) or not isinstance(angle, (int, float)) \
                or not math.isfinite(angle) or not any(axis):
            raise BridgeError("BAD_VALUE", "moves[%d]: turn is in degrees, "
                              "about an axis with a length" % n)
        turned.SetRotation(gp_Ax1(gp_Pnt(*_vector(
            move.get("about", [0, 0, 0]), "about")), gp_Dir(*axis)),
            math.radians(angle))
    shifted.SetTranslation(gp_Vec(*_vector(move.get("move", [0, 0, 0]),
                                           "move")))
    return TopLoc_Location(shifted.Multiplied(turned))


def _tried(ws, d, chosen, against, moves, start, limit, budget, small):
    """The overlap of the chosen components, as one, at each of a list of
    places. Nothing is moved."""
    if not isinstance(moves, (list, tuple)) or not 1 <= len(moves) <= 1000:
        raise BridgeError("BAD_VALUE", "moves is a list of 1 to 1000 places")
    places = [_location(m, n) for n, m in enumerate(moves)]
    if start >= len(places):
        raise BridgeError("BAD_VALUE", "start is %d; there are %d moves"
                          % (start, len(places)))
    began, rows, at = time.perf_counter(), [], start
    while at < len(places) and len(rows) < limit:
        left = budget - (time.perf_counter() - began)
        if rows and (left <= 0 or ws.should_cancel and ws.should_cancel()):
            break
        got = find_interference(
            d, small, budget=max(left, 0.1), focus=chosen, against=against,
            moved=places[at], cancelled=ws.should_cancel)
        if rows and not got["complete"]:
            break                   # begun again, with a whole budget
        row = dict(n=at, volume_mm3=round(sum(
            p["volume_mm3"] for p in got["pairs"]), 3), pairs=got["pairs"])
        if moves[at].get("name"):
            row["name"] = moves[at]["name"]
        for key in ("not_tested", "failed"):
            if got.get(key):
                row[key] = got[key]
        row["clear"] = not (got["pairs"] or got.get("not_tested")
                            or got.get("failed"))
        rows.append(row)
        at += 1
        if ws.progress:
            ws.progress(at, len(places), "place %d" % at)
    out = dict(moves=rows, clear=[r["n"] for r in rows if r["clear"]],
               moves_total=len(places),
               complete=at >= len(places) and not any(
                   "not_tested" in r for r in rows),
               min_volume_mm3=small,
               note="Each place is counted from where the components are "
                    "now; nothing was moved. Screws' own threads count as "
                    "overlap here.")
    if at < len(places):
        out["next_start"] = at
    return out


def query(ws, entry, action, args):
    d = entry.document
    start = _number(args, "start", 0, 10000000)
    # a check is asked for the answer, not for a page of it
    limit = _number(args, "limit", *((1000, 1000) if action == "verify"
                                    else (10, 100)))
    if not isinstance(start, int) or not isinstance(limit, int) or not limit:
        raise BridgeError("BAD_VALUE", "Use integer start and limit, limit "
                          "1 to 100 (verify: 1000)")
    focus = find_occurrence(d, args["component"]) if "component" in args else None
    if action == "verify" and focus and (
            focus.suppressed or focus.shape is None or not focus.visible):
        raise BridgeError("BAD_VALUE", "Choose a visible active component with a body")
    if action in ("suggest", "bolt_plan") and (
            not focus or focus.suppressed or focus.shape is None):
        raise BridgeError("BAD_VALUE", "Choose an active component with a body")
    if action == "verify":
        budget = _number(args, "budget", 30, 120)
        if not budget:
            raise BridgeError("BAD_VALUE", "Use a positive time budget")
        small = _number(args, "min_volume", 0.01, 1e9)
        if focus and args.get("components") is not None:
            raise BridgeError("BAD_VALUE", "Give component or components, "
                              "not both")
        chosen = {focus.id} if focus else (
            _several(d, args["components"], "components")
            if args.get("components") is not None else None)
        against = (_several(d, args["against"], "against")
                   if args.get("against") is not None else None)
        if chosen is None and (against or args.get("moves") is not None):
            raise BridgeError("BAD_VALUE", "against and moves need the "
                              "components they are for")
        if against and against & chosen:
            raise BridgeError("BAD_VALUE", "against names a component that "
                              "is among the chosen ones")
        if args.get("moves") is not None:
            result = _tried(ws, d, chosen, against, args["moves"], start,
                            limit, budget, small)
        else:
            result = find_interference(
                d, small, budget=budget, start=start, progress=ws.progress,
                cancelled=ws.should_cancel, pair_limit=limit, focus=chosen,
                against=against)
        if focus:
            result["component"] = focus.name
        elif chosen:
            result["chosen"] = [o.name for o in d.occurrences
                                if o.id in chosen]
        if against:
            result["against"] = [o.name for o in d.occurrences
                                 if o.id in against]
        result["scope"] = ("visible pairs between the two groups" if against
                           else "visible pairs involving the component" if focus
                           else "visible pairs involving the chosen components"
                           if chosen else "visible active bodies")
        result["excluded"] = sum(not o.visible or o.shape is None for o in d.active())
        result["dof"] = d.last_report.dof
        result["failed_constraints"] = sum(bool(c.error) for c in d.constraints if not c.suppressed)
    else:
        fn = {"overview": overview, "suggest": suggest, "bolt_plan": bolt_plan}[action]
        result = fn(d, focus, args, start, limit)
        if start + limit < result["total"]:
            result["next_start"] = start + limit
    for row in result.get("candidates", []) + result.get("mouths", []):
        for key in ("preview", "pattern_preview", "placement"):
            if key in row:
                row[key]["doc"] = entry.handle
                row[key]["args"]["revision"] = entry.revision
    if "next_start" in result:
        result["resume"] = dict(doc=entry.handle, action=action,
                                args=dict(args, start=result["next_start"], revision=entry.revision))
    return dict(result, doc=entry.handle, revision=entry.revision, action=action)


def locate(d, moving, target, args):
    if (moving.id == target.id or moving.grounded or moving.follows or
            moving.suppressed or target.suppressed):
        raise BridgeError("BAD_VALUE", "Choose a movable part and a different active target")
    slack = _number(args, "slack", 1.0, 1000)
    used = asmtools.used_ports(d)
    a = ports.find(asmtools.ports_of(d, moving), str(args.get("port", "")))
    b = ports.find(asmtools.ports_of(d, target), str(args.get("onto_port", "")))
    if (not a or not b or (abs(a.diameter - b.diameter) > slack
                           and not asmtools.bolted_size(a, b)) or
            a.name in used.get(moving.id, ()) or b.name in used.get(target.id, ())):
        raise BridgeError("NO_FIT", "Choose two free bore mouths of matching diameter")
    for p, q, _, _ in asmtools.locating_pairs(d, moving, a, target, b, slack):
        if p.name == args.get("second_port") and q.name == args.get("second_onto_port"):
            return asmtools.locate(d, moving, a, target, b, p, q)
    raise BridgeError("NO_FIT", "The second holes must be coplanar and match in pitch")


def adopt_mount(d, moving, target, args, dry_run):
    """Replace grounding with two native references without guessing a new pose."""
    if moving.id == target.id or any(
            not o.grounded or o.suppressed or o.follows or not o.visible
            or o.error or o.shape is None for o in (moving, target)):
        raise BridgeError("BAD_VALUE", "Choose two distinct visible grounded parts")
    if any(moving.id in (c.a.occurrence, c.b.occurrence) for c in d.constraints):
        raise BridgeError("BAD_VALUE", "The moving part already has constraints")
    used = asmtools.used_ports(d)

    def mouths(o):
        return [asmtools.world(o, p) for p in asmtools.ports_of(d, o)
                if p.kind == ports.BORE and p.name not in used.get(o.id, ())]

    slack = _number(args, "slack", 0.1, 1)
    targets = mouths(target)
    matches = [(a, b) for a in mouths(moving) for b in targets
               if math.dist(a.origin, b.origin) < 1e-6
               and math.dist(a.direction, [-x for x in b.direction]) < 1e-6
               and (abs(a.diameter - b.diameter) <= slack
                    or asmtools.bolted_size(a, b))]
    if len(matches) < 2:
        raise BridgeError("NO_FIT", "Need two seated pairs of opposite, coaxial bore mouths")
    for side in zip(*matches):
        if len(set(p.name for p in side)) != len(side):
            raise BridgeError("NO_FIT", "Ambiguous bore matches. Choose explicit locate ports.")
    first = matches[0][0]
    for p, _ in matches:
        if (math.dist(first.direction, p.direction) > 1e-6 or
                abs(sum((x-y)*z for x, y, z in zip(
                    first.origin, p.origin, first.direction))) > 1e-6):
            raise BridgeError("NO_FIT", "More than one mounting plane")
    from itertools import combinations
    (a, b), (p, q) = max(combinations(matches, 2),
                         key=lambda pair: math.dist(pair[0][0].origin, pair[1][0].origin))
    pitch = math.dist(a.origin, p.origin)
    names = [a.name, b.name, p.name, q.name]
    if pitch < 1e-4:
        raise BridgeError("NO_FIT", "Need two distinct mounting axes")
    if not dry_run and (args.get("datums") != names or "revision" not in args):
        raise BridgeError("BAD_VALUE", "Preview this mount and send its apply arguments")
    moving.grounded = False
    primary = asmtools.connect(d, moving.id, a.name, target.id, b.name, move=False)
    secondary = asmtools.connect(d, moving.id, p.name, target.id, q.name, move=False)
    secondary.kind = asmtools.MATE
    return [primary, secondary], dict(datums=names, pitch_mm=pitch, matched=len(matches))
