"""Automatic dimensions for a view, by what each one is for.

What a workshop needs off a plate or a bracket, in the order it uses
them: the overall size (to cut the blank), where the holes are (from one
corner, the way the part is set up and marked out), and what each hole
is (one note per size, counted, with the screw it is for).  Laid out to
ISO 129: the overall sizes on the first row 10 mm off the outline, hole
positions as ordinate sets along the bottom and the left.

Works on what a view knows: its outline box and the holes seen end on.
"""
from __future__ import annotations

from typing import List, Sequence, Tuple

from . import drawing as dwg

Point = Tuple[float, float]


def _round_key(p: Point) -> Tuple[float, float]:
    return (round(p[0], 3), round(p[1], 3))


GAP = 3.5          # sheet mm two ordinate values need between them


def _apart(values, datum: float) -> List[float]:
    """Positions far enough from the datum and from each other for their
    numbers to be read."""
    out: List[float] = []
    last = datum
    for v in sorted(values):
        if abs(v - last) >= GAP:
            out.append(v)
            last = v
    return out


def plan(box: Sequence[float], holes: Sequence[Tuple[Point, str]] = (),
         overall: bool = True, positions: bool = True,
         notes: bool = True) -> List[dwg.Annotation]:
    """The annotations for one view: ``box`` its outline (x0, y0, x1, y1)
    and ``holes`` [(centre, note label)] in the view's millimetres."""
    x0, y0, x1, y1 = box
    out: List[dwg.Annotation] = []
    row = dwg.FIRST_ROW
    if overall:
        out.append(dwg.Annotation(kind=dwg.LINEAR, axis="x",
                                  points=[[x0, y0], [x1, y0]],
                                  follow=["x0,y0", "x1,y0"],
                                  offset=[0.0, -row]))
        out.append(dwg.Annotation(kind=dwg.LINEAR, axis="y",
                                  points=[[x0, y0], [x0, y1]],
                                  follow=["x0,y0", "x0,y1"],
                                  offset=[-row, 0.0]))
    if positions and holes:
        datum = (x0, y0)
        xs = sorted({round(c[0], 3) for c, _l in holes
                     if abs(c[0] - x0) > 1e-3})
        ys = sorted({round(c[1], 3) for c, _l in holes
                     if abs(c[1] - y0) > 1e-3})
        # values closer than their text is wide run into each other on
        # the sheet: the first of each such bunch stands for it
        xs, ys = _apart(xs, x0), _apart(ys, y0)
        # the ordinates on the next rows out, past the overall sizes; a
        # datum 0 only where there are positions from it, never alone
        across = row + (dwg.ROW_STEP if overall else 0.0)
        if xs:
            out.append(dwg.Annotation(kind=dwg.ORDINATE, axis="x",
                                      points=[list(datum), list(datum)],
                                      follow=["x0,y0", "x0,y0"],
                                      offset=[0.0, -across]))
        for x in xs:
            out.append(dwg.Annotation(kind=dwg.ORDINATE, axis="x",
                                      points=[list(datum), [x, y0]],
                                      follow=["x0,y0", ",y0"],
                                      offset=[0.0, -across]))
        if ys:
            out.append(dwg.Annotation(kind=dwg.ORDINATE, axis="y",
                                      points=[list(datum), list(datum)],
                                      follow=["x0,y0", "x0,y0"],
                                      offset=[-across, 0.0]))
        for y in ys:
            out.append(dwg.Annotation(kind=dwg.ORDINATE, axis="y",
                                      points=[list(datum), [x0, y]],
                                      follow=["x0,y0", "x0,"],
                                      offset=[-across, 0.0]))
    if notes and holes:
        done = set()
        for centre, label in holes:
            if label in done:
                continue
            done.add(label)
            # the note up and to the right of the first hole of its size,
            # out past the outline
            tip = [centre[0], centre[1]]
            reach = [max(8.0, x1 - centre[0] + 6.0),
                     max(8.0, y1 - centre[1] + 6.0) + 5.0 * len(done)]
            out.append(dwg.Annotation(kind=dwg.LEADER, points=[tip],
                                      offset=reach, text=label))
    return out


def _tie(note: dwg.Annotation, holes, shape, direction, up, middle,
         scale: float) -> None:
    """Tie a hole's position or note to the hole, so that it moves and is
    counted again with the part.  The outline's own follow the outline."""
    from . import views as viewgen
    if note.kind == dwg.LEADER:
        viewgen.tie_hole_note(note, shape, direction, up, note.points[0],
                              middle, scale)
        return
    k = {",y0": 0, "x0,": 1}.get(note.follow[1] if len(note.follow) > 1
                                 else "")
    if k is None:
        return
    for centre, _label in holes:
        if abs(centre[k] - note.points[1][k]) < 2e-3:
            found = viewgen.snap_centre(shape, direction, up, centre, middle,
                                        scale)
            if found is not None:
                note.anchors = [None, found[1]]
                return


def for_view(doc, sheet, view, generator, overall: bool = True,
             positions: bool = True, notes: bool = True
             ) -> List[dwg.Annotation]:
    """A drawing view's automatic dimensions, worked out from its model."""
    from . import views as viewgen
    projection = getattr(view, "projection", None)
    if projection is None:
        return []
    holes: List[Tuple[Point, str]] = []
    shape = None
    try:
        shape = generator.model_of(doc, sheet, view)
        direction, up = generator.orientation(doc, sheet, view)
        scale = doc.view_scale(sheet, view)
        if shape is not None:
            found: list = []
            viewgen.hole_notes(shape, direction, up, projection.centre,
                               scale, centres_out=found,
                               threads=generator.threads_of(
                                   doc, sheet, view))
            holes = [((float(p[0]), float(p[1])), label)
                     for p, label in found]
    except Exception:                                   # noqa: BLE001
        holes = []
    made = plan(projection.box, holes, overall, positions, notes)
    for note in made:
        note.view = view.id
        if shape is not None and holes:
            _tie(note, holes, shape, direction, up, projection.centre, scale)
        try:
            note.value = note.measure()
        except Exception:                               # noqa: BLE001
            pass
    return made
