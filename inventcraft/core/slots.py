"""The slots of aluminium extrusions as places to fasten.

A slot runs the length of a rail, so it is not one port but a line of
them: ``slot +X 1@120`` is the port 120 mm along the first slot of the
rail's +X side, a circle on its face looking out, for a plate's hole or a
nut to go to. Rails in a frame are reached through it:
``V-Slot Extrusions 2020 00001:1/slot +X@120``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .constraints3d import AXIS, PARALLEL, Frame, Placement
from .leaves import Flat, compose, inverse
from .ports import BORE, Port

# room left between a screw's end and the rail's core
CLEAR = 0.3


@dataclass
class Slot:
    name: str
    # the slot's line on the rail's face, in the space asked for, from
    # the rail's start; the way it runs, and the way it opens
    origin: np.ndarray
    along: np.ndarray
    normal: np.ndarray
    length: float
    # opening, lip, depth (from the face), cavity
    dims: Dict[str, float] = field(default_factory=dict)

    def at(self, distance: float) -> np.ndarray:
        return self.origin + self.along * distance

    def port(self, distance: float, name: str) -> Port:
        return Port(name, BORE, tuple(float(c) for c in self.at(distance)),
                    tuple(float(c) for c in self.normal), self.dims["slot"])

    def moved(self, p: Placement, name: str = "") -> "Slot":
        return Slot(name or self.name,
                    np.asarray(p.apply_point(tuple(self.origin)), float),
                    np.asarray(p.apply_direction(tuple(self.along)), float),
                    np.asarray(p.apply_direction(tuple(self.normal)), float),
                    self.length, self.dims)


def _rail(info: Dict[str, Any]) -> Optional[Tuple[Dict[str, float], float]]:
    """A part's section and length, when it is a slotted rail."""
    from . import standard_parts as sp
    doc = info.get("doc")
    ends = next((f for f in getattr(doc, "features", [])
                 if f.type_name == "frame_ends"), None)
    if ends is not None:
        if ends.kind not in ("slot_rail", "c_beam"):
            return None
        return dict(ends.dims, kind=ends.kind), float(ends.length) + float(
            ends.extend_a) + float(ends.extend_b)
    spec = info.get("spec") or {}
    if spec.get("family") != "slot-extrusion":
        return None
    row = sp.family("slot-extrusion").row(spec["size"])
    return {"h": row["a"], "b": row["a"], "cell": row["a"],
            "slot": row["opening"], "lip": row["lip"],
            "depth": row["depth"], "cavity": row["cavity"],
            "kind": "slot_rail"}, float(spec["length"])


def of_part(info: Dict[str, Any]) -> List[Slot]:
    """The slots of a rail in its own coordinates; none for any other."""
    from .frames import has_cell
    rail = _rail(info)
    if rail is None:
        return []
    dims, length = rail
    h, b, cell = dims["h"], dims["b"], dims["cell"]
    nx, ny = int(round(b / cell)), int(round(h / cell))
    there = has_cell(dims["kind"], nx, ny)
    z = np.array([0.0, 0.0, 1.0])
    out = []
    for side, (c, s) in (("+X", (1, 0)), ("-X", (-1, 0)), ("+Y", (0, 1)),
                         ("-Y", (0, -1))):
        found = []
        for i in range(nx):
            for j in range(ny):
                if not there(i, j) or there(i + c, j + s):
                    continue
                middle = np.array([(i + 0.5) * cell - b / 2.0,
                                   (j + 0.5) * cell - h / 2.0, 0.0])
                n = np.array([float(c), float(s), 0.0])
                found.append(Slot("", middle + n * cell / 2.0, z, n, length,
                                  dims))
        for k, slot in enumerate(found):
            slot.name = "slot %s" % side + (" %d" % (k + 1)
                                            if len(found) > 1 else "")
        out += found
    return out


def slots_in(doc, occ, world: bool = False) -> List[Slot]:
    """The slots of a placed rail, or of every rail in a placed frame, in
    the component's own space or the assembly's."""
    from .asmcheck import part_info
    path = doc.component_path(occ)
    if not path:
        return []
    here = occ.placement if world else Placement([0.0] * 3, [0.0] * 3)
    if not path.lower().endswith(".icasm"):
        return [s.moved(here) for s in of_part(part_info(path))]
    view = Flat.__new__(Flat)
    view.source, view.library = doc, doc.library
    view.occurrences, view.paths, view.top, view._next = [], {}, {}, -1
    view._add(occ, doc, occ.id, here, "", occ.id, True, 0)
    return [s.moved(leaf.placement, "%s/%s" % (leaf.label.lstrip("/"),
                                               s.name))
            for leaf in view.occurrences
            for s in of_part(part_info(view.paths[leaf.id]))]


def port(doc, occ, text: str) -> Optional[Port]:
    """``slot +X@120`` on a component, as the port it is there."""
    if "slot " not in text or "@" not in text:
        return None
    name, _at, distance = text.rpartition("@")
    try:
        d = float(distance)
    except ValueError:
        return None
    slot = next((s for s in slots_in(doc, occ) if s.name == name.strip()),
                None)
    return slot.port(d, text) if slot is not None else None


@dataclass
class SlotPlan:
    size: str
    length: float
    nut: str
    room: float
    notes: List[str] = field(default_factory=list)


def plan_screw(dims: Dict[str, float], size: str, grip: float,
               family: str = "iso-4762", under: float = 0.0) -> SlotPlan:
    """The nut and the screw through ``grip`` mm of plate into a slot: the
    longest that ends short of the rail's core, holding in the nut."""
    from . import standard_parts as sp
    nuts = sp.family("t-nut")
    nut = "%s slot %d" % (size, int(dims["slot"]))
    if nut not in nuts.sizes():
        have = [n.split()[0] for n in nuts.sizes()
                if n.endswith("slot %d" % int(dims["slot"]))]
        raise ValueError("there is no %s nut for a %g mm slot; %s" % (
            size, dims["slot"], "it takes " + ", ".join(have) if have
            else "no slot nut fits it"))
    row = nuts.row(nut)
    top = dims["lip"] - row["neck_h"]           # the nut's, below the face
    d = float(size[1:])
    least = under + grip + top + min(row["high"], 0.8 * d)
    room = under + grip + dims["depth"] - CLEAR
    lengths = sp.family(family).lengths_for(size)
    fits = [L for L in lengths if least - 1e-6 <= L <= room + 1e-6]
    notes = []
    if not fits:
        # a 6 mm plate on a 2020 rail: half a diameter in the nut does,
        # and is said
        fits = [L for L in lengths if under + grip + top + d / 2.0 - 1e-6
                <= L <= room + 1e-6]
        if fits:
            notes = ["Only %.1f mm of thread in the nut: the next length up "
                     "meets the rail's core" % (max(fits) - under - grip
                                                - top)]
    if not fits:
        raise ValueError(
            "no standard %s screw is between %.1f mm, to hold in the nut, "
            "and %.1f mm, where it meets the rail's core: change the "
            "plate's thickness, or put a washer in or leave it out" % (size, least, room))
    return SlotPlan(size, max(fits), nut, room, notes)


def holes_over(doc, plate, rail, slack: float = 0.6
               ) -> List[Tuple[Port, Port, Slot, float]]:
    """The holes of a plate that open over a slot of a rail it lies on:
    (the mouth the screw goes in at, the one over the slot, the slot, how
    far along it)."""
    from . import asmtools
    every = [(p, asmtools.world(plate, p)) for p in asmtools.ports_of(
        doc, plate) if p.kind == BORE]
    rails = slots_in(doc, rail, world=True)
    out = []
    for exit_, w in every:
        at, look = np.asarray(w.origin, float), np.asarray(w.direction, float)
        for slot in rails:
            if float(np.dot(look, slot.normal)) > -0.9999:
                continue
            rel = at - slot.origin
            z = float(np.dot(rel, slot.along))
            if abs(float(np.dot(rel, slot.normal))) > 0.05 \
                    or not 0.0 <= z <= slot.length:
                continue
            side = rel - z * slot.along - np.dot(
                rel, slot.normal) * slot.normal
            if float(np.linalg.norm(side)) > slack:
                continue
            mouths = [p for p, q in every if np.dot(q.direction, look)
                      < -0.9999 and np.linalg.norm(np.cross(
                          np.asarray(q.origin) - at, look)) < 0.05]
            if mouths:
                mouth = max(mouths, key=lambda p: float(np.dot(
                    np.asarray(asmtools.world(plate, p).origin) - at,
                    slot.normal)))
                out.append((mouth, exit_, slot, z))
            break
    return out


def bolt_to_slot(doc, plate_id: int, rail_id: int, port_name: str = "",
                 kind: str = "socket_head", size: str = "",
                 washers: bool = False) -> List[Any]:
    """A plate that lies on a rail, held to it: in each hole over a slot,
    or the one named, a screw as long as the slot allows and its nut in
    the slot, turned along it."""
    from . import asmtools
    from . import generators as g
    from . import standard_parts as sp
    plate, rail = doc.occurrence(plate_id), doc.occurrence(rail_id)
    if not slots_in(doc, rail):
        raise ValueError("%s has no slots: it is not a slotted extrusion"
                         % rail.label)
    used = asmtools.used_ports(doc).get(plate_id, set())
    spots = holes_over(doc, plate, rail)
    if port_name:
        spots = [s for s in spots if port_name in (s[0].name, s[1].name)]
    else:
        spots = [s for s in spots if s[0].name not in used]
    if not spots:
        raise ValueError(
            "no free hole of %s%s opens over a slot of %s; the plate has to "
            "lie on the rail first: connect one of its holes to a place on "
            "a slot, such as %s@50" % (
                plate.label, " at " + port_name if port_name else "",
                rail.label, slots_in(doc, rail)[0].name))
    folder = g._library_folder(doc)
    family = g.SCREW_FAMILY.get(kind, kind)
    plans = []
    for mouth, exit_, slot, z in spots:
        fits = size or g.size_for_hole(mouth.diameter)[0]
        if not fits:
            raise ValueError("a %.2f mm hole is for no metric screw"
                             % mouth.diameter)
        a = asmtools.world(plate, mouth).origin
        b = asmtools.world(plate, exit_).origin
        grip = float(math.dist(a, b))
        washer = sp.family(g.WASHER_FAMILY)
        under = washer.row(fits)["h"] if washers and kind != "countersunk" \
            and fits in washer.sizes() else 0.0
        plans.append((mouth, exit_, slot, grip, under,
                      plan_screw(slot.dims, fits, grip, family, under)))

    def place(fid, chosen, length=0.0):
        o = doc.place(sp.write_part(sp.spec(fid, chosen, length), folder))
        doc.rebuild()
        joint.placed.append(o.label)
        return o

    def named(o, want, sign, d=None):
        found = [p for p in asmtools.ports_of(doc, o) if p.kind == want
                 and p.direction[2] * sign > 0.5]
        found.sort(key=lambda p: (not p.root, abs(p.diameter - d))
                   if want == "shaft" else abs(p.diameter - d))
        return found[0].name

    out = []
    for mouth, exit_, slot, grip, under, plan in plans:
        d = float(plan.size[1:])
        joint = g.Joint(plan.size, family, plan.length, grip)
        joint.stack = [plate.label]
        joint.washer_under_head = under > 0
        lip = slot.dims["lip"] - sp.family("t-nut").row(plan.nut)["neck_h"]
        target, onto = plate_id, mouth.name
        if under:
            w = place(g.WASHER_FAMILY, plan.size)
            asmtools.connect(doc, w.id, named(w, "bore", -1, d), target, onto)
            target, onto = w.id, named(w, "bore", 1, d)
        s = place(family, plan.size, plan.length)
        asmtools.connect(doc, s.id, named(s, "shaft", -1, d), target, onto)
        nut = place("t-nut", plan.nut)
        c = asmtools.connect(doc, nut.id, "bore", plate_id, exit_.name,
                             "%g" % lip)
        _along(doc, nut, plate, slot.along)
        joint.threaded_in = nut.label
        joint.engagement = plan.length - under - grip - lip
        joint.notes.append("In %s of %s, %.1f mm clear of the rail's core"
                           % (slot.name, rail.label,
                              plan.room + CLEAR - plan.length))
        joint.notes += plan.notes
        out.append(joint)
    doc.rebuild()
    return out


def _along(doc, nut, plate, along) -> None:
    """The nut turned to lie along the slot, and held so."""
    from .assembly import AssemblyConstraint, Attachment
    from .constraints3d import rotation_vector
    z = np.asarray(nut.placement.apply_direction((0.0, 0.0, 1.0)), float)
    y = np.asarray(along, float)
    turn = np.column_stack([np.cross(y, z), y, z])
    nut.placement = Placement(list(nut.placement.position),
                              [float(c) for c in rotation_vector(turn)])
    for axis, way in (("X", (1.0, 0.0, 0.0)), ("Y", (0.0, 1.0, 0.0)),
                      ("Z", (0.0, 0.0, 1.0))):
        if abs(float(np.dot(plate.placement.apply_direction(way), y))) \
                < 1.0 - 1e-6:
            continue
        ends = [Attachment(occurrence=o.id, kind="edge", ref=None,
                           frame=Frame(AXIS, (0.0, 0.0, 0.0), v, 0.0,
                                       "origin %s axis" % name),
                           text="origin." + name)
                for o, name, v in ((nut, "Y", (0.0, 1.0, 0.0)),
                                   (plate, axis, way))]
        doc.add_constraint(AssemblyConstraint(kind=PARALLEL, a=ends[0],
                                              b=ends[1]))
        return


# ----------------------------------------------- inserts in printed parts


def set_inserts(doc, occ_id: int, port_name: str = "", size: str = "",
                like: bool = False, at=None, direction=None, opener=None,
                saver=None) -> List[Any]:
    """Heat-set inserts in a printed part: at a hole's mouth, or at a
    point on a face, its hole cut in the part's own file to the size and
    depth the insert wants, and the insert placed in it. ``like`` does
    every hole of that size facing the same way too. ``opener`` gives a
    part's document for its path and ``saver`` keeps it, where a window
    or a workspace holds it open."""
    from . import asmtools, kernel
    from . import generators as g
    from . import standard_parts as sp
    from .document import Document
    occ = doc.occurrence(occ_id)
    path = doc.component_path(occ)
    if not path or path.lower().endswith(".icasm"):
        raise ValueError("%s is not a part: its hole is cut in the part's "
                         "own file" % occ.label)
    if port_name:
        every = [p for p in asmtools.ports_of(doc, occ) if p.kind == BORE]
        first = next((p for p in every if p.name == port_name), None)
        if first is None:
            raise ValueError("%s has no hole %s" % (occ.label, port_name))
        spots = [p for p in every if p is first or like and abs(
            p.diameter - first.diameter) < 1e-3 and np.dot(
                p.direction, first.direction) > 0.999]
    elif at is not None and direction is not None:
        back = inverse(occ.placement)
        way = np.asarray(direction, float)
        way = way / np.linalg.norm(way)
        spots = [Port("", BORE, tuple(back.apply_point(tuple(at))),
                      tuple(back.apply_direction(tuple(way))), 0.0)]
    else:
        raise ValueError("say where: a hole's port, or at and direction, "
                         "the way the face looks")
    fam = sp.family("heat-insert")
    if not size:
        wide = spots[0].diameter
        size = next((s for s in fam.sizes()
                     if abs(fam.row(s)["hole"] - wide) < 0.15), "") \
            or (g.size_for_hole(wide)[0] if wide else "") or ""
    if size not in fam.sizes():
        raise ValueError("say the size: %s" % ", ".join(fam.sizes()))
    row = fam.row(size)
    hole, depth = row["hole"], row["length"] + 1.0
    if spots[0].diameter > hole + 0.05:
        raise ValueError("the hole is %.2f mm and an %s insert wants %g: it "
                         "would fall in" % (spots[0].diameter, size, hole))
    shape = occ.shape
    cuts = []
    for p in spots:
        out = np.asarray(p.direction, float)
        x = np.cross(out, (0.0, 0.0, 1.0) if abs(out[2]) < 0.9
                     else (1.0, 0.0, 0.0))
        x /= np.linalg.norm(x)
        # beside the hole that is there, within the one to be cut
        start = np.asarray(p.origin, float) + x * (
            (p.diameter + hole) / 4.0 if p.diameter < hole - 0.1
            else hole / 2.0 + 0.3)
        hits = kernel.ray_hits(shape, tuple(start - out * 1e-3), tuple(-out))
        wall = float(hits[0]) if hits else 0.0
        if wall < row["length"] - 1e-3:
            raise ValueError("%s is %.1f mm thick there and the insert is "
                             "%g mm long" % (occ.label, wall, row["length"]))
        cuts.append((p, x, min(depth, wall)))
    part = (opener or Document.load)(path)
    _cut_holes(part, size, hole, cuts)
    part.rebuild()
    if not part.last_report.ok:
        raise ValueError("the part does not build with the holes: %s"
                         % "; ".join(m for _f, m in part.last_report.errors))
    (saver or (lambda one: one.save(path)))(part)
    doc.rebuild()
    made = []
    file = sp.write_part(sp.spec("heat-insert", size), g._library_folder(doc))
    for p, _x, _deep in cuts:
        mouth = next((q for q in asmtools.ports_of(doc, occ)
                      if q.kind == BORE and abs(q.diameter - hole) < 1e-3
                      and math.dist(q.origin, p.origin) < 1e-3), None)
        o = doc.place(file)
        doc.rebuild()
        if mouth is None:
            raise ValueError("the hole cut for the insert was not found "
                             "again")
        foot = next(q for q in asmtools.ports_of(doc, o)
                    if q.kind == "shaft" and q.direction[2] < -0.5)
        asmtools.connect(doc, o.id, foot.name, occ_id, mouth.name,
                         "%g" % -row["length"])
        made.append(o)
    doc.rebuild()
    return made


def _cut_holes(part, size: str, hole: float, cuts) -> None:
    from .features import CUT, ExtrudeFeature, SketchFeature
    from .sketch import Sketch, SketchPlane
    n, taken = 1, {f.name for f in part.features}
    while "%s Insert Hole %d" % (size, n) in taken:
        n += 1
    for p, x, deep in cuts:
        name = "%s Insert Hole %d" % (size, n)
        n += 1
        sketch = Sketch(SketchPlane(tuple(p.origin), tuple(p.direction),
                                    tuple(float(c) for c in x), name=name),
                        name + " Sketch")
        sketch.add_circle((0.0, 0.0), hole / 2.0)
        held = SketchFeature(name=name + " Sketch")
        held.sketch = sketch
        part.add_feature(held)
        cut = ExtrudeFeature(name=name)
        cut.sketch_id, cut.distance = held.id, "%g" % deep
        cut.operation, cut.reversed = CUT, True
        part.add_feature(cut)
