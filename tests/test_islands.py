"""Cuts, joins and rounds done on part of a body (core/islands) give what the
whole body gives: the same size, the same faces, and the same account of what
became of each.  And they are left to the whole body wherever they cannot."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf                # noqa: E402
from OCP.TopLoc import TopLoc_Location                            # noqa: E402

from inventcraft.core import islands, kernel as k                 # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def key(face):
    c, a = k.shape_centre(face), k.face_area(face)
    return tuple(round(v, 2) + 0.0 for v in c) + (round(a, 2),)


def close(a, b):
    """The same faces, by where they are and how big, whatever the order."""
    return len(a) == len(b) and all(
        all(abs(p - q) < 0.02 + 1e-5 * abs(p) for p, q in zip(x, y))
        for x, y in zip(sorted(a), sorted(b)))


def compare(name, base, part, whole, subs=(), used=True):
    """``part`` and ``whole`` as (shape, history) or None."""
    if not used:
        check(name + ": left to the whole body", part is None)
        return
    if part is None:
        check(name + ": done on part of it", False)
        return
    (a, ha), (b, hb) = part, whole
    check(name + ": sound", k._analysed(a))
    check(name + ": the same size", abs(k.volume(a) - k.volume(b))
          < 1e-6 * k.volume(b), (k.volume(a), k.volume(b)))
    fa, fb = k.faces(a), k.faces(b)
    check(name + ": the same faces", close([key(f) for f in fa],
                                           [key(f) for f in fb]),
          (len(fa), len(fb)))
    held = k.TopTools_IndexedMapOfShape()
    for f in fa:
        held.Add(f)
    wrong = []
    for f in list(k.faces(base)) + [g for s in subs
                                    for g in k.explore(s, k.TopAbs_FACE)]:
        x, y = ha.image(f) or [], hb.image(f) or []
        # the whole route may name a face that did not make it
        x = [g for g in x if held.Contains(g)]
        there = k.TopTools_IndexedMapOfShape()
        for g in fb:
            there.Add(g)
        y = [g for g in y if there.Contains(g)]
        if not close([key(g) for g in x], [key(g) for g in y]):
            wrong.append((key(f), [key(g) for g in x], [key(g) for g in y]))
    check(name + ": the same account of every face", not wrong, wrong[:2])


def cut_or_join(name, base, tool, op, used=True):
    part = islands.boolean(base, [tool],
                           lambda p: k._whole_unified(p, tool, op))
    compare(name, base, part, k._whole_unified(base, tool, op)
            if used else None, [tool], used)
    return part


def grid(nx, ny, make):
    return [make(12.5 + 25 * i, 12.5 + 25 * j)
            for i in range(nx) for j in range(ny)]


def plate(nx=10, ny=8, thick=20):
    return k.boolean_many_h(k.box(25 * nx, 25 * ny, thick), grid(
        nx, ny, lambda x, y: k.cylinder(6, thick, (x, y, 0))), "cut",
        part=False)[0]


def cyl(r, h, x, y, z=0):
    return k.cylinder(r, h, (x, y, z))


print("cuts and joins")
holes = plate()
cut_or_join("a hole between holes", holes, cyl(2, 20, 25, 25), "cut")
cut_or_join("a hole into four of them", holes, cyl(14, 20, 25, 25), "cut")
cut_or_join("a blind one", holes, cyl(3, 8, 50, 50, 12), "cut")
cut_or_join("a hole made bigger", holes, cyl(8, 20, 12.5, 12.5), "cut")
cut_or_join("a hole made bigger half way", holes, cyl(8, 9, 12.5, 12.5, 11),
            "cut")
cut_or_join("a hole filled", holes, cyl(6, 20, 37.5, 37.5), "join")
cut_or_join("a stud", holes, cyl(3, 30, 25, 25), "join")
cut_or_join("a corner off", holes, k.box(20, 20, 20, (-10, -10, 0)), "cut")
cut_or_join("a block on the side", holes, k.box(30, 30, 20, (-30, 40, 0)),
            "join")
cut_or_join("a slot along the edge", holes, k.box(250, 3, 5, (0, -1, 15)),
            "cut")
turn = gp_Trsf()
turn.SetRotation(gp_Ax1(gp_Pnt(3, 4, 5), gp_Dir(1, 2, 3)), 0.7)
at = TopLoc_Location(turn)
# boxes say little of a plate that is askew: no harm, only no quicker
cut_or_join("turned in space", holes.Moved(at), cyl(2, 20, 25, 25).Moved(at),
            "cut", used=False)
studs = k.boolean_many_h(k.box(250, 200, 5), grid(
    10, 8, lambda x, y: cyl(8, 6, x, y, 4)), "join", part=False)[0]
cut_or_join("a stud among studs", studs, cyl(3, 9, 25, 25, 3), "join")
cut_or_join("a hole through a stud", studs, cyl(2, 20, 12.5, 12.5, -5), "cut")
under = k.boolean_h(studs, k.box(240, 190, 3, (5, 5, 0)), "cut")[0]
cut_or_join("a brick's plate, hollow below", under, cyl(3, 5, 25, 25, 0),
            "join")
pattern = [cyl(2, 20, 25, 25 + 25 * n) for n in range(3)]
compare("three at once", holes, islands.boolean(
    holes, pattern, lambda p: k.boolean_many_h(p, pattern, "cut", False)),
    k.boolean_many_h(holes, pattern, "cut", False), pattern)

print("where it has to be the whole body")
cut_or_join("cut in two", holes, k.box(3, 300, 40, (23.5, -10, -10)), "cut",
            used=False)
cut_or_join("the top parted by a groove", holes,
            k.box(3, 300, 5, (23.5, -10, 15)), "cut", used=False)
second = k.box(250, 200, 5, (0, 0, 60))
posts = k.boolean_many_h(k.box(250, 200, 5), grid(
    10, 8, lambda x, y: cyl(4, 57, x, y, 4)) + [second], "join", False)[0]
cut_or_join("two plates on posts", posts, cyl(2, 5, 25, 25), "cut",
            used=False)
cut_or_join("a plain box", k.box(10, 10, 10), cyl(2, 10, 5, 5), "cut",
            used=False)
try:
    k.combine_h(holes, k.box(300, 300, 40, (-10, -10, -10)), "cut")
    check("nothing left is still said", False)
except k.KernelError as exc:
    check("nothing left is still said", "removed all" in str(exc), exc)

print("a rod through one of the holes")
# held from the side, so it is part of the outside and not of the hole
bow = k.boolean_many_h(holes, [
    cyl(3, 60, 12.5, 12.5, -20), k.box(40, 6, 6, (-25, 9.5, 34)),
    k.box(6, 6, 40, (-25, 9.5, 0)), k.box(30, 6, 6, (-25, 9.5, 0))],
    "join", False)[0]
cut_or_join("a hole elsewhere", bow, cyl(2, 20, 100, 100), "cut")

print("rounds and bevels")


def rims(body, z, r=6.0):
    return [e for e in k.edges(body)
            if abs(k.edge_length(e) - 6.283185307 * r) < 0.01
            and abs(k.edge_middle(e)[2] - z) < 0.01]


def rounded(name, body, edges, size, used=True, kind="fillet"):
    make = k.fillet_h if kind == "fillet" else k.chamfer_h
    if kind == "fillet":
        def work(p, some, _at, _f):
            return k.fillet_h(p, some, size, None, False, False)
    else:
        def work(p, some, _at, _f):
            return k.chamfer_h(p, some, size, search=False, part=False)
    part = islands.rounded(body, edges, work)
    if not used:
        check(name + ": left to the whole body", part is None)
        return
    whole = make(body, edges, size, search=False, part=False)
    compare(name, body, part, whole)
    bad = [1 for e in edges if part is None or not close(
        [key(f) for f in part[1].generated(e)],
        [key(f) for f in whole[1].generated(e)])]
    check(name + ": the round each edge became", not bad, len(bad))


top = rims(holes, 20)
rounded("every rim", holes, top, 1.0)
rounded("both sides", holes, top + rims(holes, 0), 1.0)
rounded("most of them", holes, top[:70], 1.0)
outside = [e for e in k.edges(holes)
           if abs(k.edge_middle(e)[2] - 20) < 0.01
           and k.edge_length(e) > 100]
check("four edges round the outside", len(outside) == 4)
rounded("the outside with them", holes, top + outside, 1.0)
rounded("bevelled", holes, top, 1.0, kind="chamfer")
rounded("round the studs' feet", studs, rims(studs, 5, 8), 1.0)
rounded("rounds that run into each other", holes, top, 6.6, used=False)
rounded("the outside's into the holes'", holes, top + outside, 3.5,
        used=False)

print("time")
big = k.boolean_many(k.box(1000, 750, 20), grid(
    40, 30, lambda x, y: cyl(6, 20, x, y)), "cut")
start = time.perf_counter()
k.combine_h(big, cyl(2, 20, 25, 25), "cut")
took = time.perf_counter() - start
print("  a hole beside 1200 others: %.2f s" % took)
check("well under what it was (8 s)", took < 3, took)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
