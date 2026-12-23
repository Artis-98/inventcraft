"""Cuts and rounds on part of a body: only the holes and studs in reach.

A plate with a thousand holes is one solid, and OpenCASCADE walks all of it
for every hole added and once more for every rim rounded.  Most of that plate
is *islands*: patches of faces (a hole's wall, a stud, a pocket) that meet the
rest only along a closed wire inside a big flat face.  Take an island out,
with its wires, and what is left is a proper solid with the hole filled in.
So the work is done on a small solid, the plate with the islands the tool can
reach and no others, and the rest are put back into the flat faces after.

Everything here either gives the answer or gives None, and then the caller
works on the whole body as it always has.  None is the answer to any doubt:
a flat face that came out in two, a body in two pieces, a filled hole that
something else passes through, a size that does not add up.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Builder
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepCheck import BRepCheck_Shell, BRepCheck_Status
from OCP.BRepTools import BRepTools
from OCP.GeomAbs import GeomAbs_Plane
from OCP.TopAbs import (
    TopAbs_COMPOUND, TopAbs_EDGE, TopAbs_FACE, TopAbs_FORWARD, TopAbs_SHELL,
    TopAbs_SOLID, TopAbs_VERTEX, TopAbs_WIRE,
)
from OCP.TopoDS import (
    TopoDS, TopoDS_Iterator, TopoDS_Shell, TopoDS_Solid,
)
from OCP.TopTools import TopTools_IndexedMapOfShape

from . import kernel

HOLES = 8           # wires inside a flat face for it to be worth opening up
SPARED = 48         # faces that must be left out of the work to bother
TOGETHER = 16       # islands rounded in one go
MANY = 64           # islands to round for doing them in goes at all


class _Doubt(Exception):
    """Not the simple case: the whole body is worked on instead."""


def _box(shape) -> Tuple[float, ...]:
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    box.SetGap(0.0)
    if box.IsVoid():
        raise _Doubt("no size")
    return box.Get()


def _wires(face) -> List[Any]:
    out, walk = [], TopoDS_Iterator(face.Oriented(TopAbs_FORWARD))
    while walk.More():
        out.append(walk.Value())
        walk.Next()
    return out


def _normal(face) -> Tuple[float, float, float]:
    """The way the surface itself faces, whichever way the face is turned."""
    plane = BRepAdaptor_Surface(TopoDS.Face_s(face)).Plane()
    way = plane.Axis().Direction()
    turn = 1.0 if plane.Direct() else -1.0
    return way.X() * turn, way.Y() * turn, way.Z() * turn


def _map(shapes) -> TopTools_IndexedMapOfShape:
    held = TopTools_IndexedMapOfShape()
    for s in shapes:
        held.Add(s)
    return held


def _solid(faces) -> Any:
    builder, shell, solid = BRep_Builder(), TopoDS_Shell(), TopoDS_Solid()
    builder.MakeShell(shell)
    for f in faces:
        builder.Add(shell, f)
    shell.Closed(True)
    builder.MakeSolid(solid)
    builder.Add(solid, shell)
    return solid


def _with_wires(face, wires):
    """The flat face with these wires for its own."""
    part = face.Oriented(TopAbs_FORWARD).EmptyCopied()
    builder = BRep_Builder()
    for w in wires:
        builder.Add(part, w)
    return TopoDS.Face_s(part.Oriented(face.Orientation()))


class _Body:
    """A solid as its flat faces full of holes, its core and its islands."""

    def __init__(self, shape) -> None:
        solids = kernel.explore(shape, TopAbs_SOLID)
        if len(solids) != 1 or len(kernel.explore(
                shape, TopAbs_SHELL)) != 1:
            raise _Doubt("not one solid")
        self.solid = solids[0]
        self.faces = kernel.faces(shape)
        if len(kernel.explore(self.solid, TopAbs_FACE)) != len(self.faces):
            raise _Doubt("loose faces")
        self.big: Dict[int, List[Any]] = {}
        for n, f in enumerate(self.faces):
            wires = _wires(f)
            if len(wires) > HOLES and all(
                    w.ShapeType() == TopAbs_WIRE for w in wires) \
                    and BRepAdaptor_Surface(f).GetType() == GeomAbs_Plane:
                self.big[n] = wires
        if not self.big:
            raise _Doubt("no flat face full of holes")
        self._join_up()

    # which faces and wires hang together ----------------------------------
    def _first(self, i: int) -> int:
        lead = self.lead
        while lead[i] != i:
            lead[i] = lead[lead[i]]
            i = lead[i]
        return i

    def _join(self, i: int, j: int) -> None:
        self.lead[self._first(i)] = self._first(j)

    def _join_up(self) -> None:
        corners = TopTools_IndexedMapOfShape()
        owner: Dict[int, int] = {}
        self.lead = list(range(len(self.faces)))
        self.wire_node: Dict[Tuple[int, int], int] = {}

        def meet(node, shape):
            found = kernel.explore(shape, TopAbs_VERTEX)
            if not found:
                raise _Doubt("a wire with no corner")
            for v in found:
                key = corners.Add(v)
                if key in owner:
                    self._join(node, owner[key])
                else:
                    owner[key] = node
        for n, f in enumerate(self.faces):
            if n not in self.big:
                meet(n, f)
        outlines = []
        for n, wires in self.big.items():
            outer = BRepTools.OuterWire_s(self.faces[n])
            for m, w in enumerate(wires):
                node = len(self.lead)
                self.lead.append(node)
                self.wire_node[n, m] = node
                meet(node, w)
                if w.IsSame(outer):
                    outlines.append(node)
        if len(outlines) != len(self.big):
            raise _Doubt("a flat face without an outline")
        self.corners, self.owner = corners, owner
        self.boxes = np.array([_box(f) for f in self.faces])
        for node in outlines[1:]:
            self._join(node, outlines[0])
        self.outline = outlines[0]
        self._keep_what_is_passed_through()
        self._in_one_piece(outlines)

    def _keep_what_is_passed_through(self) -> None:
        """A hole that something else reaches into or through cannot be
        filled in: it stays with the core."""
        own = {n: {self.corners.FindIndex(v) for v in kernel.explore(
            self.faces[n], TopAbs_VERTEX)}
            for n in range(len(self.faces)) if n not in self.big}
        boxes = self.boxes
        middle = (boxes[:, :3] + boxes[:, 3:]) / 2.0
        half = (boxes[:, 3:] - boxes[:, :3]) / 2.0
        roots = np.array([self._first(n) if n not in self.big else -1 - n
                          for n in range(len(self.faces))])
        core = self._first(self.outline)
        keep = []
        for n, wires in self.big.items():
            normal = np.array(_normal(self.faces[n]))
            level = float(middle[n] @ normal)
            reach = half @ np.abs(normal)
            above = middle @ normal + reach - level
            below = middle @ normal - reach - level
            crossing = (above > 1e-4) & (below < -1e-4)
            rim = self._corner_keys(n)
            beside = np.zeros(len(self.faces), bool)
            for s, keys in own.items():
                beside[s] = not rim.isdisjoint(keys)
            for m, w in enumerate(wires):
                root = self._first(self.wire_node[n, m])
                if root == core:
                    continue
                b = np.array(_box(w))
                close = ((boxes[:, :3] <= b[3:] + 1e-6)
                         & (boxes[:, 3:] >= b[:3] - 1e-6)).all(axis=1)
                close &= roots != root
                close[n] = False
                close &= crossing | ~beside
                if close.any():
                    keep.append(self.wire_node[n, m])
        for node in keep:
            self._join(node, self.outline)

    def _corner_keys(self, n: int) -> set:
        return {self.corners.FindIndex(v) for w in self.big[n]
                for v in kernel.explore(w, TopAbs_VERTEX)}

    def _in_one_piece(self, outlines) -> None:
        """The core has to hold together by itself. Two plates on a row of
        posts do not, once the posts are taken for islands."""
        core = self._first(self.outline)
        near: Dict[int, set] = {}
        seen_at: Dict[int, int] = {}
        for n in range(len(self.faces)):
            near[n] = set()
        for n in range(len(self.faces)):
            if n in self.big:
                keys = {self.corners.FindIndex(v)
                        for m, w in enumerate(self.big[n])
                        if self._first(self.wire_node[n, m]) == core
                        for v in kernel.explore(w, TopAbs_VERTEX)}
            elif self._first(n) == core:
                keys = {self.corners.FindIndex(v) for v in kernel.explore(
                    self.faces[n], TopAbs_VERTEX)}
            else:
                continue
            for key in keys:
                if key in seen_at:
                    near[n].add(seen_at[key])
                    near[seen_at[key]].add(n)
                else:
                    seen_at[key] = n
        want = {n for n in range(len(self.faces))
                if n in self.big or self._first(n) == core}
        start = next(iter(self.big))
        found, todo = {start}, [start]
        while todo:
            for other in near[todo.pop()]:
                if other not in found:
                    found.add(other)
                    todo.append(other)
        if found != want:
            raise _Doubt("the core is in pieces")

    # the parts of it ------------------------------------------------------
    def islands(self) -> Dict[int, List[int]]:
        """The small faces of each island, by the island's number."""
        core = self._first(self.outline)
        out: Dict[int, List[int]] = {}
        for n in range(len(self.faces)):
            if n not in self.big and self._first(n) != core:
                out.setdefault(self._first(n), []).append(n)
        return out

    def core_faces(self) -> List[int]:
        core = self._first(self.outline)
        return [n for n in range(len(self.faces))
                if n not in self.big and self._first(n) == core]

    def island_of(self, sub) -> int:
        for v in kernel.explore(sub, TopAbs_VERTEX):
            key = self.corners.FindIndex(v)
            if key in self.owner:
                return self._first(self.owner[key])
        raise _Doubt("an edge that is not the body's")

    def core(self) -> int:
        return self._first(self.outline)

    def reduced(self, keep: set) -> Tuple[Any, Dict[int, Any]]:
        """The solid with only these islands, and its flat faces."""
        keep = keep | {self.core()}
        flats = {n: self.faces[n] if all(
            self._first(self.wire_node[n, m]) in keep
            for m in range(len(wires))) else _with_wires(
                self.faces[n], [w for m, w in enumerate(wires)
                                if self._first(self.wire_node[n, m]) in keep])
            for n, wires in self.big.items()}
        return _solid([flats[n] if n in self.big else f
                       for n, f in enumerate(self.faces)
                       if n in self.big or self._first(n) in keep]), flats

    def wires_of(self, n: int, roots: set) -> List[Any]:
        return [w for m, w in enumerate(self.big[n])
                if self._first(self.wire_node[n, m]) in roots]


def _flat_images(body: _Body, flats, result, hist) -> Dict[int, Any]:
    """What each flat face became, as it is in the result: one face, in the
    same plane and facing the same way, or a doubt."""
    held = _map(kernel.explore(result, TopAbs_FACE))
    out = {}
    for n, flat in flats.items():
        got = hist.image(flat)
        if got is None or len(got) != 1 or not held.Contains(got[0]):
            raise _Doubt("a flat face that is not one face any more")
        now = TopoDS.Face_s(held.FindKey(held.FindIndex(got[0])))
        if BRepAdaptor_Surface(now).GetType() != GeomAbs_Plane \
                or sum(a * b for a, b in zip(_normal(now), _normal(flat))) \
                < 1.0 - 1e-9 or now.Orientation() != flat.Orientation():
            raise _Doubt("a flat face turned over")
        out[n] = now
    return out


def _one_shell(result) -> None:
    if len(kernel.explore(result, TopAbs_SOLID)) != 1 or len(
            kernel.explore(result, TopAbs_SHELL)) != 1:
        raise _Doubt("more than one piece")


def _put_together(body: _Body, faces, grown: float, like) -> Any:
    """The finished solid, once it is shut and weighs what it should."""
    solid = _solid(faces)
    good = BRepCheck_Status.BRepCheck_NoError
    shell = BRepCheck_Shell(TopoDS.Shell_s(
        kernel.explore(solid, TopAbs_SHELL)[0]))
    if shell.Closed(False) != good or shell.Orientation(False) != good:
        raise _Doubt("not shut")
    before, after = kernel._quick_size(like), kernel._quick_size(solid)
    if abs(after - before - grown) > max(1e-5, abs(before) * 1e-8):
        raise _Doubt("the sizes do not add up")
    return kernel.compound([solid]) \
        if like.ShapeType() == TopAbs_COMPOUND else solid


def _history(body: _Body, became: Dict[int, Any], swap, ask: Callable,
             ask_made: Optional[Callable] = None) -> kernel.History:
    """``became``: what a face of the body is now where that is known;
    ``ask`` the history of the work for any other."""
    index = _map(body.faces)
    old = _map([a for a, _b in swap])
    new = [b for _a, b in swap]

    def swapped(got):
        return None if got is None else [
            new[old.FindIndex(f) - 1] if old.Contains(f) else f for f in got]

    def image(face):
        at = index.FindIndex(face) - 1 if index.Contains(face) else -1
        if at in became:
            return [became[at]]
        return swapped(ask(at, face))

    def generated(sub):
        return swapped(ask_made(sub) or [])
    return kernel.History(image=image, generated=generated
                          if ask_made is not None else None)


def boolean(base, tools: Sequence[Any], work: Callable
            ) -> Optional[Tuple[Any, kernel.History]]:
    """``work(solid)``, a cut or a join with ``tools`` that gives a shape and
    its history, done on as much of ``base`` as the tools can reach."""
    try:
        if len(kernel.explore(base, TopAbs_FACE)) < SPARED:
            return None
        body = _Body(base)
        islands = body.islands()
        reach = np.array([_box(t) for t in tools])
        near, spared = set(), 0
        for root, members in islands.items():
            b = body.boxes[members]
            low, high = b[:, :3].min(axis=0), b[:, 3:].max(axis=0)
            if ((reach[:, :3] <= high + 1e-3)
                    & (reach[:, 3:] >= low - 1e-3)).all(axis=1).any():
                near.add(root)
            else:
                spared += len(members)
        if spared < SPARED or spared * 2 < len(body.faces):
            return None
        small, flats = body.reduced(near)
        result, hist = work(small)
        _one_shell(result)
        now = _flat_images(body, flats, result, hist)
        far = set(islands) - near
        became, swap = {}, []
        for n, face in now.items():
            extra = body.wires_of(n, far)
            full = _with_wires(face, _wires(face) + extra) if extra else face
            became[n] = full
            swap.append((face, full))
        for root in far:
            for n in islands[root]:
                became[n] = body.faces[n]
        # in the order the faces had, what is new after them
        made, taken = [], TopTools_IndexedMapOfShape()
        held = _map(kernel.explore(result, TopAbs_FACE))
        for face, _full in swap:
            taken.Add(face)
        for n, face in enumerate(body.faces):
            if n in became:
                made.append(became[n])
                continue
            for f in hist.image(face) or []:
                if held.Contains(f) and not taken.Contains(f):
                    taken.Add(f)
                    made.append(held.FindKey(held.FindIndex(f)))
        made += [f for f in kernel.explore(result, TopAbs_FACE)
                 if not taken.Contains(f)]
        done = _put_together(body, made, kernel._quick_size(result)
                             - kernel._quick_size(small), base)
        if done.ShapeType() == TopAbs_SOLID:
            done = kernel.compound([done])      # as a boolean gives it
        return done, _history(body, became, swap,
                              lambda at, face: hist.image(face))
    except (_Doubt, kernel.KernelError):
        return None


def rounded(base, edges: Sequence[Any], work: Callable
            ) -> Optional[Tuple[Any, kernel.History]]:
    """``work(solid, edges, places, flats)``, a fillet or a chamfer of those
    edges, done on a few islands at a time. ``places`` are the edges' places
    in ``edges`` and ``flats(face)`` is a flat face as that solid has it."""
    try:
        if len(edges) <= MANY:
            return None
        body = _Body(base)
        islands, core = body.islands(), body.core()
        wanted: Dict[int, List[int]] = {}
        for place, e in enumerate(edges):
            wanted.setdefault(body.island_of(e), []).append(place)
        on_core = wanted.pop(core, [])
        roots = list(wanted)
        if len(roots) <= MANY:
            return None
        rounds = [(set(roots[i:i + TOGETHER]),
                   [p for r in roots[i:i + TOGETHER] for p in wanted[r]])
                  for i in range(0, len(roots), TOGETHER)]
        if on_core:
            rounds.insert(0, (set(), on_core))
        core_small = body.core_faces()
        index = _map(body.faces)
        whose: Dict[int, int] = {}      # a face of the body: its round
        hists, grown = [], 0.0
        # each flat face: the wires that come to it, from each round
        wires = {n: body.wires_of(n, {core}) for n in body.big}
        surface = {n: body.faces[n] for n in body.big}
        flat_new: List[Tuple[int, Any]] = []
        fresh: List[Any] = []
        core_now: List[Any] = [body.faces[n] for n in core_small]
        for number, (keep, places) in enumerate(rounds):
            small, flats = body.reduced(keep)

            def as_here(face, flats=flats):
                at = index.FindIndex(face) - 1
                return flats.get(at, face)
            result, hist = work(small, [edges[p] for p in places], places,
                                as_here)
            _one_shell(result)
            grown += kernel._quick_size(result) - kernel._quick_size(small)
            now = _flat_images(body, flats, result, hist)
            hists.append(hist)
            skip = _map(now.values())
            flat_new += list(now.items())
            if not keep:
                # the outside itself: its walls and the outlines are new
                for n, face in now.items():
                    wires[n], surface[n] = _wires(face), face
                core_now = [f for f in kernel.explore(result, TopAbs_FACE)
                            if not skip.Contains(f)]
                for n in core_small:
                    whose[n] = number
                continue
            held = _map(kernel.explore(result, TopAbs_FACE))
            for n in core_small:
                if not held.Contains(body.faces[n]):
                    raise _Doubt("a round that reached the outside")
                skip.Add(body.faces[n])
            for n, face in now.items():
                old = _map([e for w in body.wires_of(n, {core})
                            for e in kernel.explore(w, TopAbs_EDGE)])
                kept = 0
                for w in _wires(face):
                    its = kernel.explore(w, TopAbs_EDGE)
                    same = sum(old.Contains(e) for e in its)
                    if same == len(its):
                        kept += same
                    elif same:
                        raise _Doubt("a round that reached the outline")
                    else:
                        wires[n].append(w)
                if kept != old.Extent():
                    raise _Doubt("an outline that changed")
            fresh += [f for f in kernel.explore(result, TopAbs_FACE)
                      if not skip.Contains(f)]
            for root in keep:
                for n in islands[root]:
                    whose[n] = number
        rest = set(islands) - set(roots)
        became = {n: _with_wires(surface[n], wires[n]
                                 + body.wires_of(n, rest)) for n in body.big}
        swap = [(face, became[n]) for n, face in flat_new]
        for n, face in enumerate(body.faces):
            if n not in became and n not in whose:
                became[n] = face
        spared = [body.faces[n] for r in rest for n in islands[r]]
        done = _put_together(
            body, [became[n] for n in body.big] + core_now + spared + fresh,
            grown, base)
        # two rounds that meet were never in the same solid: this is where
        # that shows, and OpenCASCADE is asked about the whole
        if not kernel.sound(done):
            return None

        def made(sub):
            for hist in hists:
                got = hist.generated(sub)
                if got:
                    return got
            return []
        return done, _history(
            body, became, swap,
            lambda at, face: hists[whose[at]].image(face)
            if at in whose else [face], made)
    except (_Doubt, kernel.KernelError):
        return None
