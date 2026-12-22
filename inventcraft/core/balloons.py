"""Where a view's balloons go.

They stand in straight rows round the view, each as near its part as the
rows allow, which is also what keeps leaders from crossing.  Seats on top
of another view, a table, the title block or a dimension, or off the
border, are not used.  Small parts that sit together, a bolt with its
washer and nut, share one leader with their balloons side by side, as
Inventor's Attach Balloon draws them.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .drawing import BALLOON, Annotation, label_at
from .views import nearest_corner

GAP = 14.0          # from the view's outline to the first row
STEP = 10.0         # from one balloon to the next, and row to row
RADIUS = 4.2        # room a balloon needs round its middle
SMALL = 14.0        # a part this big on the paper or less may share
GROUP = 5           # balloons on one leader, at the most
LABEL = 8.0         # a view's name under it

Box = Tuple[float, float, float, float]


def attach_way(offset: Sequence[float]) -> Tuple[float, float]:
    """Which way attached balloons go on from the first: straight on, away
    from the part."""
    x, y = (list(offset) + [0.0, 0.0])[:2]
    if abs(x) >= abs(y):
        return (1.0 if x >= 0 else -1.0, 0.0)
    return (0.0, 1.0 if y >= 0 else -1.0)


def _frame(doc, sheet) -> Box:
    width, height = sheet.extent()
    border = doc.borders.get(sheet.border)
    if border is not None:
        return tuple(border.frame(width, height))
    return (5.0, 5.0, width - 5.0, height - 5.0)


def taken(doc, sheet, view) -> List[Box]:
    """What is on the sheet already, apart from the view itself: boxes, in
    the view's own millimetres."""
    out: List[Box] = []
    frame = _frame(doc, sheet)
    block = doc.title_blocks.get(sheet.title_block)
    if block is not None:
        out.append((frame[2] - block.width, frame[1], frame[2],
                    frame[1] + block.height))
    out += [table.box() for table in sheet.parts_lists]
    for other in sheet.views:
        if other.projection is None:
            continue
        b = other.projection.box
        under = LABEL if other.label_visible else 0.0
        if other.id == view.id:
            if under:
                out.append((view.x + b[0], view.y + b[1] - under,
                            view.x + b[2], view.y + b[1]))
            continue
        out.append((other.x + b[0], other.y + b[1] - under, other.x + b[2],
                    other.y + b[3]))
    for note in sheet.annotations:
        on = sheet.view(note.view)
        try:
            at = label_at(note)
        except Exception:                               # noqa: BLE001
            continue
        if on is None or at is None:
            continue
        half = 4.0 if note.kind == BALLOON else 5.0
        reach = [(0.0, 0.0)]
        if note.kind == BALLOON and note.attached:
            way = attach_way(note.offset)
            reach.append((way[0] * 2 * RADIUS * len(note.attached),
                          way[1] * 2 * RADIUS * len(note.attached)))
        xs = [on.x + at[0] + r[0] for r in reach]
        ys = [on.y + at[1] + r[1] for r in reach]
        out.append((min(xs) - half, min(ys) - half, max(xs) + half,
                    max(ys) + half))
    return [(a - view.x, b - view.y, c - view.x, d - view.y)
            for a, b, c, d in out]


def _hits(at, box: Box, room: float = RADIUS) -> bool:
    return (box[0] - room < at[0] < box[2] + room
            and box[1] - room < at[1] < box[3] + room)


def _rows(box: Box, ring: int) -> List[Tuple[float, float]]:
    """The places round a view at one distance from it."""
    far = GAP + ring * STEP
    x0, y0, x1, y1 = (box[0] - far, box[1] - far, box[2] + far,
                      box[3] + far)
    out = []
    for a, b, spots in ((y0, y1, lambda v: ((x0, v), (x1, v))),
                        (x0, x1, lambda v: ((v, y0), (v, y1)))):
        n = max(1, int((b - a - 2 * STEP) // STEP))
        start = (a + b) / 2 - (n - 1) * STEP / 2
        for k in range(n):
            out += spots(start + k * STEP)
    return out


def _size(target) -> Optional[Box]:
    corners = target[2]
    if not corners:
        return None
    xs, ys = [c[0] for c in corners], [c[1] for c in corners]
    return (min(xs), min(ys), max(xs), max(ys))


def grouped(targets: Sequence) -> List[List[Any]]:
    """Targets, small ones that sit together in a list of their own."""
    groups: List[List[Any]] = []
    boxes: List[Optional[Box]] = []
    for target in targets:
        box = _size(target)
        small = box is not None and max(box[2] - box[0],
                                        box[3] - box[1]) <= SMALL
        home = None
        if small:
            for k, held in enumerate(boxes):
                if (held is not None and len(groups[k]) < GROUP
                        and _hits((box[0], box[1]), (
                            held[0] - (box[2] - box[0]),
                            held[1] - (box[3] - box[1]), held[2], held[3]),
                            0.5)):
                    home = k
                    break
        if home is None:
            groups.append([target])
            boxes.append(box if small else None)
        else:
            groups[home].append(target)
            held = boxes[home]
            joined = (min(held[0], box[0]), min(held[1], box[1]),
                      max(held[2], box[2]), max(held[3], box[3]))
            # a row of small parts is not one place
            boxes[home] = joined if max(
                joined[2] - joined[0], joined[3] - joined[1]) \
                <= 1.5 * SMALL else held
    return groups


def seats(groups: Sequence[Sequence[Any]], box: Box, blocked: Sequence[Box],
          frame: Optional[Box]) -> List[Tuple[Tuple[float, float],
                                              Tuple[float, float]]]:
    """For each group, where its leader points and where its first balloon
    goes."""
    if not groups:
        return []

    def free(at, strict: bool) -> bool:
        if frame is not None and not (
                frame[0] + RADIUS < at[0] < frame[2] - RADIUS
                and frame[1] + RADIUS < at[1] < frame[3] - RADIUS):
            return False
        return not strict or not any(_hits(at, b) for b in blocked)

    spots: List[Tuple[float, float]] = []
    # a second and third row out only when there is no room in the first
    for strict in (True, False):
        for ring in range(4):
            if len(spots) >= len(groups) * 1.5:
                break
            spots += [p for p in _rows(box, ring) if free(p, strict)
                      and p not in spots]
        if len(spots) >= len(groups):
            break
    while len(spots) < len(groups):         # a sheet with no room at all
        spots.append(_rows(box, 4 + len(spots) % 7)[len(spots) % 4])

    costs, tips = [], []
    for group in groups:
        row, points = [], []
        for at in spots:
            tip = nearest_corner(group[0], at)
            cost = math.dist(tip, at)
            way = attach_way((at[0] - tip[0], at[1] - tip[1]))
            for k in range(1, len(group)):
                if not free((at[0] + way[0] * 2 * RADIUS * k,
                             at[1] + way[1] * 2 * RADIUS * k), True):
                    cost += 1000.0
                    break
            row.append(cost)
            points.append(tip)
        costs.append(row)
        tips.append(points)
    order = shortest_matching(costs)
    return [(tips[k][j], spots[j]) for k, j in enumerate(order)]


def add(doc, sheet, view, targets: Sequence) -> List[Annotation]:
    """A balloon for every target that has none on the view yet."""
    have = set()
    for note in sheet.annotations_for(view.id):
        if note.kind == BALLOON:
            have.update([note.component] + list(note.attached))
    groups = grouped([t for t in targets if t[0] not in have])
    frame = _frame(doc, sheet)
    frame = (frame[0] - view.x, frame[1] - view.y, frame[2] - view.x,
             frame[3] - view.y)
    made = []
    for group, (tip, at) in zip(groups, seats(
            groups, view.projection.box, taken(doc, sheet, view), frame)):
        note = Annotation(
            kind=BALLOON, view=view.id, points=[[tip[0], tip[1]]],
            offset=[at[0] - tip[0], at[1] - tip[1]], component=group[0][0],
            attached=[t[0] for t in group[1:]])
        doc.add_annotation(sheet, note)
        made.append(note)
    return made


def shortest_matching(cost: List[List[float]]) -> List[int]:
    """For each row, the column it gets, so that the costs together are
    the least they can be (the Hungarian method; at least as many columns
    as rows)."""
    n = len(cost)
    if n == 0:
        return []
    m = len(cost[0])
    INF = float("inf")
    u = [0.0] * (n + 1)
    v = [0.0] * (m + 1)
    p = [0] * (m + 1)          # p[j]: the row matched to column j
    way = [0] * (m + 1)
    for i in range(1, n + 1):
        p[0] = i
        j0 = 0
        least = [INF] * (m + 1)
        used = [False] * (m + 1)
        while True:
            used[j0] = True
            i0, delta, j1 = p[j0], INF, 0
            for j in range(1, m + 1):
                if used[j]:
                    continue
                cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                if cur < least[j]:
                    least[j], way[j] = cur, j0
                if least[j] < delta:
                    delta, j1 = least[j], j
            for j in range(m + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    least[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break
    out = [0] * n
    for j in range(1, m + 1):
        if p[j]:
            out[p[j] - 1] = j - 1
    return out
