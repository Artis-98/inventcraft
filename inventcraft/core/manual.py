"""Assembly instructions, made from an exploded view: a picture manual.

Nothing here is a new kind of document. A manual is an ordinary drawing,
laid out the way flat pack instructions are: portrait pages with no border
and no title block, line drawings only, and as few words as possible.

    the parts page    every part in the box, each drawn on its own with how
                      many there are ("4x"); small bought hardware, screws
                      and the like, drawn at actual size, so a screw can be
                      held against the page to tell it from its neighbour
    a page per step   a big step number, a box with what goes on in this
                      step and how many, and the assembly as that step of
                      the exploded view shows it: what went on before in
                      place, this step's parts pulled out along dashed
                      trails, arrows showing which way they go

Being a drawing, every page can then be changed like one: views moved,
notes added, dimensions put on, and it goes to PDF with the rest.
"""

from __future__ import annotations

import math
import os
from collections import OrderedDict
from typing import Dict, List, Optional, Sequence, Tuple

from . import drawing as dwg
from . import explode, fileformat, hlr, kernel
from . import views as viewgen
from .drawing import NOTE, SHADED, Annotation, View

SIZE = "A4"
MARGIN = 12.0
ACTUAL_SIZE = 60.0        # hardware no longer than this is drawn 1:1
NUMBER_SIZE = 16.0        # the step number's height, mm
COUNT_SIZE = 5.0          # "4x"
NAME_SIZE = 2.6


def _span(box, direction, up) -> Tuple[float, float]:
    return viewgen.outline(box, direction, up)


def _fit(room_w: float, room_h: float, box, direction, up,
         exact: bool = False) -> float:
    """The scale a model this size is drawn at to fill a space: a standard
    one, or with ``exact`` whatever fits, for pictures where nobody reads
    the scale off."""
    w, h = _span(box, direction, up)
    if w <= 1e-9 or h <= 1e-9:
        return 1.0
    if exact:
        return min(room_w / w, room_h / h)
    return dwg.fit_scale(room_w, room_h, w, h)


def _ref(doc, path: str) -> fileformat.ComponentRef:
    base = doc.base_dir or os.path.dirname(os.path.abspath(path))
    return fileformat.ComponentRef(
        path=fileformat.relative_path(path, base),
        name=os.path.basename(path),
        label=os.path.splitext(os.path.basename(path))[0])


def _note(doc, sheet, view: View, text: str, x: float, y: float,
          size: float, bold: bool = False, align: str = "left",
          box: Optional[Sequence[float]] = None,
          frame: bool = False) -> Annotation:
    """Text on the page, at sheet position (x, y): held by a view, as
    every note is, at its offset from that view's middle."""
    note = Annotation(kind=NOTE, view=view.id,
                      points=[[x - view.x, y - view.y]], offset=[0.0, 0.0],
                      text=text, size=size, bold=bold, align=align)
    if box:
        note.box = [float(box[0]), float(box[1])]
    if frame:
        note.frame = True
    return doc.add_annotation(sheet, note)


def _new_page(doc, name: str):
    sheet = doc.add_sheet(SIZE, dwg.PORTRAIT, name=name)
    sheet.border = ""
    sheet.title_block = ""
    return sheet


def _parts(assembly, view: Optional[explode.ExplodedView]
           ) -> "OrderedDict[str, List[int]]":
    """Each part file the box holds, and its components, in the order
    they go on."""
    order = []
    if view is not None:
        order = [o for o in [occ.id for occ in assembly.occurrences]
                 if view.step_of(o) == 0]
        for step in view.steps():
            order += view.in_step(step)
    seen = set(order)
    order += [o.id for o in assembly.occurrences if o.id not in seen]
    out: "OrderedDict[str, List[int]]" = OrderedDict()
    for oid in order:
        o = assembly.occurrence(oid)
        if o is None or o.suppressed or not o.visible or o.placed() is None:
            continue
        path = assembly.component_path(o) or ""
        if not path:
            continue
        out.setdefault(os.path.normcase(os.path.abspath(path)),
                       []).append(oid)
    return out


def _is_hardware(path: str, box) -> bool:
    """Small and bought: drawn at actual size."""
    from . import process
    if max(box[3] - box[0], box[4] - box[1], box[5] - box[2]) > ACTUAL_SIZE:
        return False
    try:
        geometry = fileformat.read(path).geometry or {}
    except Exception:
        return False
    picked = process.chosen(geometry.get("properties"))
    how = picked or process.from_geometry(geometry)[0]
    return how == process.BOUGHT


def build(doc, assembly_path: str, view_name: str, library=None,
          parts_page: bool = True, title: str = "") -> List:
    """Pages for an assembly manual, added to the drawing ``doc`` (whose
    path is set, so the model can be found from it): the parts page and
    one page per step of the exploded view. Returns the sheets made."""
    from .assembly import AssemblyDocument
    from .parts import PartLibrary

    library = library or PartLibrary()
    assembly = AssemblyDocument.load(assembly_path)
    assembly.library = library
    assembly.rebuild(os.path.dirname(os.path.abspath(assembly_path)))
    view = explode.find(assembly, view_name)
    if view is None:
        raise ValueError("%s has no exploded view called %s" % (
            os.path.basename(assembly_path), view_name))
    if not view.steps():
        raise ValueError("%s has no moves yet, so no steps to show"
                         % view_name)
    direction, up = hlr.ORIENTATIONS["iso"]
    width, height = dwg.sheet_extent(SIZE, dwg.PORTRAIT, None)
    heading = title or os.path.splitext(os.path.basename(assembly_path))[0]
    made = []
    files = _parts(assembly, view)

    def part_view(sheet, path, x, y, room_w, room_h, exact=False,
                  actual=False):
        shape = library.shape(path)
        if shape is None:
            return None, 1.0
        box = kernel.bounding_box(shape)
        if actual:
            w, h = _span(box, direction, up)
            scale = 1.0 if w <= room_w and h <= room_h else _fit(
                room_w, room_h, box, direction, up)
        else:
            scale = _fit(room_w, room_h, box, direction, up, exact=exact)
        v = View(kind=dwg.BASE, orientation="iso", scale=scale, x=x, y=y,
                 display=SHADED, label_visible=False,
                 tangents=False)
        v.ref = _ref(doc, path)
        doc.add_view(sheet, v)
        return v, scale

    # ------------------------------------------------------- the parts
    if parts_page:
        columns = 3
        cell_w = (width - 2 * MARGIN) / columns
        cell_h = 58.0
        top = height - MARGIN - 18.0
        rows_per_page = max(1, int((top - MARGIN) // cell_h))
        entries = list(files.items())
        page = 0
        while entries:
            sheet = _new_page(doc, "Parts" if page == 0
                              else "Parts %d" % (page + 1))
            made.append(sheet)
            chunk = entries[:columns * rows_per_page]
            entries = entries[columns * rows_per_page:]
            holder = None
            for n, (path, ids) in enumerate(chunk):
                col, row = n % columns, n // columns
                cx = MARGIN + cell_w * (col + 0.5)
                cy = top - cell_h * (row + 0.5)
                shape = library.shape(path)
                if shape is None:
                    continue
                box = kernel.bounding_box(shape)
                actual = _is_hardware(path, box)
                v, scale = part_view(sheet, path, cx, cy + 5.0,
                                     cell_w - 8.0, cell_h - 20.0,
                                     exact=not actual, actual=actual)
                if v is None:
                    continue
                holder = holder or v
                _note(doc, sheet, v, "%dx" % len(ids), cx - cell_w / 2 + 4,
                      cy - cell_h / 2 + 12.0, COUNT_SIZE, bold=True)
                name = os.path.splitext(os.path.basename(
                    assembly.occurrence(ids[0]).ref.name or path))[0]
                _note(doc, sheet, v, name + ("   1:1" if actual and
                                             abs(scale - 1.0) < 1e-9
                                             else ""),
                      cx - cell_w / 2 + 4, cy - cell_h / 2 + 5.5,
                      NAME_SIZE)
            if holder is not None and page == 0:
                _note(doc, sheet, holder, heading, MARGIN,
                      height - MARGIN - 7.0, 7.0, bold=True)
            page += 1

    # ------------------------------------------------------- the steps
    for step in view.steps():
        sheet = _new_page(doc, "Step %d" % step)
        made.append(sheet)
        shape = explode.exploded_shape(assembly, view, step)
        box = kernel.bounding_box(shape)
        header = 46.0
        room_w = width - 2 * MARGIN
        room_h = height - 2 * MARGIN - header
        scale = _fit(room_w, room_h, box, direction, up, exact=True)
        # the box's corners can draw smaller than the outline really does
        # (a lifted sub-assembly drew 10% taller and ran into the header):
        # fit what is drawn, with room left for the arrows
        drawn = None
        try:
            drawn = hlr.project(shape, direction, up, hidden=False,
                                tangents=False, fast=True)
            if drawn.ok:
                dw = drawn.box[2] - drawn.box[0]
                dh = drawn.box[3] - drawn.box[1]
                if dw > 1e-9 and dh > 1e-9:
                    scale = min(scale, 0.97 * room_w / dw,
                                0.97 * room_h / dh)
        except Exception:
            pass
        main = View(kind=dwg.BASE, orientation="iso", scale=scale,
                    x=width / 2, y=MARGIN + room_h / 2,
                    display=SHADED, label_visible=False,
                    tangents=False, exploded=view.name, step=step,
                    arrows=True)
        main.ref = _ref(doc, assembly_path)
        doc.add_view(sheet, main)
        # a note sits on its first line's foot
        _note(doc, sheet, main, str(step), MARGIN,
              height - MARGIN - NUMBER_SIZE, NUMBER_SIZE, bold=True)
        if view.titles.get(step):
            _note(doc, sheet, main, view.titles[step], MARGIN,
                  height - MARGIN - NUMBER_SIZE - 8.0, 3.5)

        # what goes on in this step, counted, in a box
        going = OrderedDict()
        for oid in view.in_step(step):
            o = assembly.occurrence(oid)
            path = assembly.component_path(o) if o is not None else ""
            if path:
                key = os.path.normcase(os.path.abspath(path))
                going.setdefault(key, [path, 0])[1] += 1
        if going:
            # clear of the step's title, which runs out from under the
            # number (about 0.6 of its 3.5 mm height a character)
            title_w = 2.1 * len(view.titles.get(step) or "")
            left = MARGIN + max(30.0, title_w + 6.0)
            right = width - MARGIN
            shown = list(going.values())
            # narrower pictures when many parts go on at once
            cell = max(16.0, min(30.0, (right - left - 4.0) / len(shown)))
            shown = shown[:max(1, int((right - left - 4.0) // cell))]
            box_w = cell * len(shown) + 4.0
            box_top = height - MARGIN
            _note(doc, sheet, main, "", left, box_top, 3.0,
                  box=(box_w, header - 6.0), frame=True)
            for n, (path, count) in enumerate(shown):
                cx = left + 2.0 + cell * (n + 0.5)
                v, _s = part_view(sheet, path, cx, box_top - 17.0,
                                  cell - 6.0, header - 22.0, exact=True)
                if v is None:
                    continue
                _note(doc, sheet, v, "%dx" % count, cx - cell / 2 + 3.0,
                      box_top - header + 9.0, COUNT_SIZE if cell >= 24
                      else COUNT_SIZE * 0.8, bold=True)
        # the tools this step takes, and how they are used (#136)
        tools = []
        for path, _count in going.values():
            t = tool_for(path)
            if t and t not in tools:
                tools.append(t)
        if tools:
            _note(doc, sheet, main, "  ".join(tools), MARGIN, MARGIN + 4.0,
                  4.0, bold=True, box=(min(width - 2 * MARGIN,
                                           12.0 + 3.0 * sum(map(len, tools))),
                                       9.0), frame=True)
        # a close-up of the small hardware going on, in a corner (#136)
        try:
            _inset(doc, sheet, main, assembly, view, step, scale, drawn,
                   direction, up, library, width)
        except Exception:
            pass
    doc.modified = True
    return made


# the tool a part is put in with, from what the library made it as
def tool_for(path: str) -> str:
    """"Hex key 4 mm ↻" for a socket head screw, "Spanner 8 mm ↻" for a
    hex bolt or nut, "Screwdriver ↻" for a slotted or cross one; empty for
    a part that is not a fastener."""
    try:
        from . import standard_parts as sp
        spec = sp.spec_of(path)
        if not spec or not spec.get("family"):
            return ""
        fam = sp.family(spec["family"])
        dims = fam.row(spec["size"])
    except Exception:
        return ""
    turn = " \u21bb"
    if fam.kind in ("socket_head", "set_screw", "button", "shoulder") or (
            fam.drive == "hex" and "s" in dims):
        return "Hex key %g mm%s" % (dims.get("s", 0), turn)
    if fam.kind in ("hex_bolt", "nut", "lock_nut", "cap_nut", "square_bolt",
                    "square_nut"):
        return "Spanner %g mm%s" % (dims.get("s", 0), turn)
    if fam.drive == "torx":
        return "Torx key%s" % turn
    if fam.drive in ("cross", "slot"):
        return "Screwdriver%s" % turn
    return ""


def _inset(doc, sheet, main, assembly, view, step, scale, drawn,
           direction, up, library, width) -> None:
    """A detail of the main picture round the first small part going on
    in this step, three times bigger, in the bottom right corner."""
    if drawn is None:
        return
    frame = hlr.camera(direction, up)
    sizes = explode.sizes(assembly)
    centres = explode.centres(assembly)
    moved = view.transforms(step)
    for oid in view.in_step(step):
        o = assembly.occurrence(oid)
        path = assembly.component_path(o) if o is not None else ""
        if not path:
            continue
        shape = library.shape(path)
        if shape is None or not _is_hardware(path,
                                             kernel.bounding_box(shape)):
            continue
        c = centres.get(oid)
        if c is None:
            continue
        m = moved.get(oid)
        if m is not None:
            c = tuple(float(v) for v in (m[:3, :3] @ list(c) + m[:3, 3]))
        x, y = hlr.to_paper(c, frame, drawn.centre)
        r = max(6.0, sizes.get(oid, 10.0) * scale * 1.2)
        zoom = min(4.0, max(2.0, 18.0 / r))
        inset_r = r * zoom
        v = View(kind=dwg.DETAIL, parent=main.id, x=width - MARGIN - inset_r,
                 y=MARGIN + inset_r + 12.0, scale=scale * zoom,
                 label_visible=False, tangents=False)
        v.centre = [x * scale, y * scale]
        v.radius = r
        v.letter = ""
        v.ref = main.ref
        doc.add_view(sheet, v)
        return


def overlaps(doc, sheets=None):
    """Where a drawing's pages crowd: two views' pictures over each other,
    or a note over a view; [(sheet name, what, what)].  Details over
    their own parent are meant (that is what an inset is)."""
    out = []
    for sheet in sheets or doc.sheets:
        boxes = []
        for v in sheet.views:
            p = getattr(v, "projection", None)
            if p is None:
                continue
            b = p.box
            boxes.append(("view %s" % (v.name or v.id), v,
                          (v.x + b[0], v.y + b[1], v.x + b[2], v.y + b[3])))
        for i, (na, va, a) in enumerate(boxes):
            for nb, vb, b in boxes[i + 1:]:
                if va.parent == vb.id or vb.parent == va.id:
                    continue
                if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] \
                        and b[1] < a[3]:
                    w = min(a[2], b[2]) - max(a[0], b[0])
                    h = min(a[3], b[3]) - max(a[1], b[1])
                    if w > 1.0 and h > 1.0:
                        out.append((sheet.name, na, nb))
        for note in sheet.annotations:
            box = getattr(note, "box", None)
            if not box or not note.points:
                continue
            x, y = note.points[0][:2]
            v = sheet.view(note.view)
            ox, oy = (v.x, v.y) if v is not None else (0.0, 0.0)
            nb = (ox + x, oy + y - box[1], ox + x + box[0], oy + y)
            for na, va, a in boxes:
                if va.id == note.view:
                    continue
                if a[0] < nb[2] and nb[0] < a[2] and a[1] < nb[3] \
                        and nb[1] < a[3]:
                    out.append((sheet.name, "a framed note", na))
        out += _off_the_page(sheet)
        out += _labels_on_dimensions(sheet)
    return out


BORDER = 10.0           # the frame's distance in from the paper's edge


def _text_box(note, view):
    """Where a note's or leader's text sits on the paper, roughly:
    (x0, y0, x1, y1), or None when it has no text of its own."""
    text = (note.text or "").strip()
    if not text or note.kind not in (dwg.NOTE, dwg.LEADER) \
            or not note.points:
        return None
    ox, oy = (view.x, view.y) if view is not None else (0.0, 0.0)
    box = getattr(note, "box", None)
    x, y = note.points[-1 if note.kind == dwg.LEADER else 0][:2]
    if box:
        return (ox + x, oy + y - box[1], ox + x + box[0], oy + y)
    h = note.size or 3.5
    lines = text.split("\n")
    w = max(len(line) for line in lines) * h * 0.62
    tall = len(lines) * h * 1.4
    return (ox + x, oy + y - tall, ox + x + w, oy + y)


def keep_on_sheet(sheet, note) -> bool:
    """Slide a note's or leader's text back inside the border if it runs
    past it; True if it moved.  A leader keeps its arrow where it points."""
    view = sheet.view(note.view)
    b = _text_box(note, view)
    if b is None:
        return False
    try:
        width, height = dwg.sheet_extent(sheet.size, sheet.orientation,
                                         getattr(sheet, "custom", None))
    except Exception:                                   # noqa: BLE001
        return False
    dx = dy = 0.0
    if b[2] > width - BORDER:
        dx = (width - BORDER - 1.0) - b[2]
    if b[0] + dx < BORDER:
        dx = (BORDER + 1.0) - b[0]
    if b[3] > height - BORDER:
        dy = (height - BORDER - 1.0) - b[3]
    if b[1] + dy < BORDER:
        dy = (BORDER + 1.0) - b[1]
    if not dx and not dy:
        return False
    i = -1 if note.kind == dwg.LEADER else 0
    pt = list(note.points[i])
    pt[0] += dx
    pt[1] += dy
    note.points[i] = pt
    return True


def _off_the_page(sheet):
    """Notes and leaders whose text runs past the border."""
    out = []
    try:
        width, height = dwg.sheet_extent(sheet.size, sheet.orientation,
                                         getattr(sheet, "custom", None))
    except Exception:                                   # noqa: BLE001
        return out
    for note in sheet.annotations:
        b = _text_box(note, sheet.view(note.view))
        if b is None:
            continue
        if b[0] < BORDER - 0.5 or b[1] < BORDER - 0.5 \
                or b[2] > width - BORDER + 0.5 \
                or b[3] > height - BORDER + 0.5:
            first = (note.text or "").strip().split("\n")[0][:30]
            out.append((sheet.name, 'the note "%s"' % first,
                        "the edge of the sheet"))
    return out


def _labels_on_dimensions(sheet):
    """A view's label (its name and scale under it) on top of one of the
    view's dimensions."""
    out = []
    dims = (dwg.LINEAR, dwg.ALIGNED, dwg.DIAMETER, dwg.RADIUS,
            dwg.ANGULAR)
    for v in sheet.views:
        p = getattr(v, "projection", None)
        if p is None or not v.label_visible or not v.label:
            continue
        cy = v.y + p.box[1] - 6.0
        half = len(v.label) * 3.5 * 0.62 / 2.0
        label = (v.x - half, cy - 1.0, v.x + half, cy + 3.5)
        for note in sheet.annotations:
            if note.kind not in dims or len(note.points) < 2 \
                    or note.view != v.id:
                continue
            off = list(note.offset or [0.0, 0.0]) + [0.0, 0.0]
            pts = [pt[:2] for pt in note.points[:2]]
            pts += [(q[0] + off[0], q[1] + off[1]) for q in pts]
            xs = [v.x + q[0] for q in pts]
            ys = [v.y + q[1] for q in pts]
            # the dimension's line and its text, a few mm round it
            d = (min(xs) - 1.0, min(ys) - 4.0, max(xs) + 1.0, max(ys) + 4.0)
            if label[0] < d[2] and d[0] < label[2] and label[1] < d[3] \
                    and d[1] < label[3]:
                out.append((sheet.name, "the label of view %s" % (
                    v.name or v.id), "a dimension"))
                break
    return out
