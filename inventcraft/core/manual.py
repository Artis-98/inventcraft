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
import textwrap
from collections import OrderedDict
from typing import Dict, List, Optional, Sequence, Tuple

from . import drawing as dwg
from . import explode, fileformat, hlr, kernel, materials, toolicons
from . import views as viewgen
from .drawing import NOTE, SHADED, Annotation, View

SIZE = "A4"
MARGIN = 12.0
ACTUAL_SIZE = 60.0        # hardware no longer than this is drawn 1:1
NUMBER_SIZE = 16.0        # the step number's height, mm
COUNT_SIZE = 5.0          # "4x"
NAME_SIZE = 2.6
LAYOUTS = ('booklet', 'single_page', 'cards')
# part types in one row of a single-page inventory; it wraps to two
PARTS_PER_ROW = 12
STYLES = ('classic', 'color', 'pastel')
PASTEL_PANELS = ('#f4edf9', '#ecf6f1', '#fff1e8', '#edf4fb')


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
    if text.startswith(("BEND  ", "POINT  ")):
        note.read = text        # a bend table: read off the part, not typed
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


def _step_items(assembly, view, step):
    going = OrderedDict()
    for oid in view.in_step(step):
        occurrence = assembly.occurrence(oid)
        path = assembly.component_path(occurrence) if occurrence is not None else ""
        if path:
            key = os.path.normcase(os.path.abspath(path))
            going.setdefault(key, [path, 0])[1] += 1
    return list(going.values())


def _compact_manual(doc, assembly, assembly_path, view, files, heading,
                    parts_page, style, palette, fill_opacity, part_view, direction, up,
                    library):
    steps = view.steps()
    if not files:
        raise ValueError("The assembly has no visible parts to show.")
    if len(steps) > 11:
        raise ValueError("A single-page manual can show at most 11 steps. "
                         "Use layout='cards' or layout='booklet'.")
    columns = 1 if len(steps) <= 2 else 2 if len(steps) <= 7 else 3
    rows = math.ceil((len(steps) + 1) / columns)
    parts_by_step = {step: _step_items(assembly, view, step) for step in steps}
    step_limit = 8 if columns <= 2 else 5
    if any(len(items) > step_limit for items in parts_by_step.values()):
        raise ValueError("A step has too many part types for a readable single page. "
                         "Split that step or use layout='booklet'.")
    if parts_page and len(files) > 2*PARTS_PER_ROW:
        raise ValueError("A single-page inventory can show at most %d part types. "
                         "Use layout='cards', parts_page=false or layout='booklet'."
                         % (2*PARTS_PER_ROW))
    # the inventory wraps onto a second row past one row's worth
    part_rows = 1 if len(files) <= PARTS_PER_ROW else 2

    sheet = _new_page(doc, "Assembly")
    for kind, width_mm in (("visible", 0.23), ("outline", 0.27), ("smooth", 0.17)):
        doc.styles[kind].line_width = width_mm
    width, height = sheet.extent()
    margin, gap = 9.0, 3.0
    top = height - margin - 14.0
    bottom = margin + ((4.0 + 20.0*part_rows) if parts_page else 0.0)
    usable = width - 2*margin
    card_w = (usable - (columns-1)*gap) / columns
    card_h = min(115.0, (top - bottom - (rows-1)*gap) / rows)
    panel_colours = PASTEL_PANELS if style == "pastel" else ("#f5f6f8",)
    assembly_ref = _ref(doc, assembly_path)
    holder = None

    for index, step in enumerate([*steps, None]):
        col, row = index % columns, index // columns
        x = margin + col*(card_w+gap)
        y = top - row*(card_h+gap)
        sheet.panels.append(dwg.PaperPanel(x, y-card_h, card_w, card_h,
                                          panel_colours[index % len(panel_colours)]))
        items = parts_by_step.get(step, [])
        strip = 15.0 if items else 0.0
        picture_h = card_h-12.0-strip
        shape = explode.exploded_shape(assembly, view, step) if step is not None else assembly.shape
        box = kernel.bounding_box(shape)
        projected = hlr.project(shape, direction, up, hidden=False,
                                tangents=False, fast=True)
        if projected.ok:
            bx0, by0, bx1, by1 = projected.box
            scale = min((card_w-12)/max(bx1-bx0, 1),
                        (picture_h-4)/max(by1-by0, 1))
        else:
            scale = _fit(card_w-12, picture_h-4, box, direction, up, exact=True)

        main = View(kind=dwg.BASE, name="Step %d" % step if step is not None else "Finished",
                    orientation="iso", scale=scale,
                    x=x+card_w/2, y=y-card_h+strip+picture_h/2,
                    display=SHADED, shade_palette=palette, fill_opacity=fill_opacity,
                    label_visible=False,
                    tangents=False, exploded=view.name if step is not None else "",
                    step=step or 0, arrows=True)
        main.ref = assembly_ref
        doc.add_view(sheet, main)
        holder = holder or main
        if step is None:
            _note(doc,sheet,main,"Finished",x+4,y-8,3.8,bold=True)
        else:
            _note(doc,sheet,main,str(step),x+4,y-9.2,6.1,bold=True)
            tools = step_tools(assembly, view, step, library)
            taken = _tool_row(doc, sheet, main, tools, x+card_w-3, y-10.5, 8.0)
            title = view.titles.get(step, "")
            if title:
                line_width = int((card_w-20-taken)/(1.8 if taken else 1.44))
                lines = textwrap.wrap(title, max(12, line_width))
                if len(lines) > 2:
                    lines[1] = textwrap.shorten(" ".join(lines[1:]), width=line_width,
                                                placeholder="...")
                _note(doc,sheet,main,"\n".join(lines[:2]),x+16,y-6,2.7,bold=True)

        if not items:
            continue
        cell = min(23.0, (card_w-8)/len(items))
        strip_x = x+4
        strip_y = y-card_h+2.5
        sheet.panels.append(dwg.PaperPanel(strip_x, strip_y-0.8, card_w-8,
                                          strip-1.6, "#ffffff"))
        for item, (path, count) in enumerate(items):
            left = strip_x+item*cell
            compact = cell < 17
            thumb, _ = part_view(sheet, path,
                                 left+cell*(0.5 if compact else 0.38),
                                 strip_y+(8.3 if compact else 5.5),
                                 cell*(0.82 if compact else 0.58),
                                 6.0 if compact else 8.5, exact=True)
            if thumb is not None:
                count_text = "%dx" % count
                if compact:
                    _note(doc, sheet, thumb, count_text, left+cell/2,
                          strip_y+0.7, min(2.4, cell/len(count_text)),
                          bold=True, align="centre")
                else:
                    _note(doc, sheet, thumb, count_text, left+cell*0.76,
                          strip_y+3.4, min(2.65, cell*0.36/len(count_text)), bold=True)

    _note(doc,sheet,holder,heading,margin,height-margin-8,6.2,bold=True)
    total = sum(len(ids) for ids in files.values())
    _note(doc,sheet,holder,"%d pieces" % total,width-margin,height-margin-8,
          3.1,align="right")
    if parts_page:
        panel_h = 20.0*part_rows
        sheet.panels.append(dwg.PaperPanel(margin,margin,usable,panel_h,"#f5f6f8"))
        _note(doc,sheet,holder,"Parts",margin+4,margin+panel_h-5.0,3.3,bold=True)
        per_row = math.ceil(len(files)/part_rows)
        cell = min((usable-24)/per_row, 22.0)
        for index,(path,ids) in enumerate(files.items()):
            row, col = divmod(index, per_row)
            left = margin+22+col*cell
            base = margin+20.0*(part_rows-1-row)
            thumb,_ = part_view(sheet,path,left+cell/2,base+12.2,cell-3,8.8,exact=True)
            if thumb is not None:
                _note(doc,sheet,thumb,"%dx" % len(ids),left+cell/2,base+2.5,
                      2.5,bold=True,align="centre")
    doc.modified = True
    return [sheet]


# --------------------------------------------------- adaptive step cards
# A page is a grid of 2 columns by 8 half rows. A card is one column or
# both, and 2 to 8 half rows tall: whatever its step's picture needs at the
# one scale the manual is drawn at, so a part is the same size on every
# card and a card grows only because the model grows. Only a step too big
# for a whole page is drawn smaller.
CARD_SIZES = ((1, 2), (1, 3), (1, 4), (2, 2), (2, 3), (2, 4), (2, 5),
              (2, 6), (2, 8))                     # (columns, half rows)
HALF_ROWS = 8


def _cards_manual(doc, assembly, assembly_path, view, files, heading,
                  parts_page, style, palette, fill_opacity, part_view,
                  direction, up, library):
    steps = view.steps()
    if not files:
        raise ValueError("The assembly has no visible parts to show.")
    for kind, width_mm in (("visible", 0.23), ("outline", 0.27), ("smooth", 0.17)):
        doc.styles[kind].line_width = width_mm
    first = _new_page(doc, "Assembly")
    width, height = first.extent()
    margin, gap, head, strip_h, label_h = 9.0, 3.0, 14.0, 15.0, 12.0
    top = height - margin - head
    usable = width - 2*margin
    cell_w = (usable - gap) / 2
    # a half row with its share of the gap under it
    cell_h = (top - margin + gap) / HALF_ROWS

    def card_box(cols, rows):
        return (cols*cell_w + (cols-1)*gap, rows*cell_h - gap)

    # every step's picture, its size on paper at scale 1
    cards = []
    for step in [*steps, None]:
        shape = (explode.exploded_shape(assembly, view, step)
                 if step is not None else assembly.shape)
        projected = hlr.project(shape, direction, up, hidden=False,
                                tangents=False, fast=True)
        if projected.ok:
            bx0, by0, bx1, by1 = projected.box
            span = (max(bx1-bx0, 1.0), max(by1-by0, 1.0))
        else:
            box = kernel.bounding_box(shape)
            span = _span(box, direction, up)
        items = _step_items(assembly, view, step) if step is not None else []
        cards.append({"step": step, "shape": shape, "span": span, "items": items})

    def room(size, card):
        w, h = card_box(*size)
        strip = strip_h if card["items"] else 0.0
        return w - 12.0, h - label_h - strip - 4.0

    def fit(size, card):
        rw, rh = room(size, card)
        return min(rw/card["span"][0], rh/card["span"][1])

    # the manual's one scale: what lets a typical step sit in one cell.
    # A step too big for a whole page at it is drawn smaller, alone on its
    # page; the steps before it keep their size (a big model's late steps)
    small = sorted(fit(CARD_SIZES[0], c) for c in cards[:-1]) or [fit(CARD_SIZES[0], cards[-1])]
    scale = small[len(small)//2]
    for card in cards:
        card["size"] = next((size for size in CARD_SIZES
                             if fit(size, card) >= scale*0.999), CARD_SIZES[-1])
        card["scale"] = min(scale, fit(card["size"], card))
    # the finished model is the picture on the box: at least half a page,
    # and drawn to fill its card
    finished = cards[-1]
    if finished["size"][0] < 2 or finished["size"][1] < 4:
        finished["size"] = (2, max(4, finished["size"][1]))
    finished["scale"] = fit(finished["size"], finished)

    # place cards in reading order, each in the first free space at or
    # after the one before it; a new page when it does not fit
    pages, page, used, last = [], [], set(), 0

    def cells(pos, size):
        row, col = divmod(pos, 2)
        cols, rows = size
        if col + cols > 2 or row + rows > HALF_ROWS:
            return None
        return {(row + r, col + c) for r in range(rows) for c in range(cols)}

    def first_free(size):
        for pos in range(last, 2*HALF_ROWS):
            want = cells(pos, size)
            if want is not None and not want & used:
                return pos, want
        return None

    for card in cards:
        spot = first_free(card["size"])
        if spot is None and page and card is not cards[-1]:
            # rather than leave the end of a page empty, a step may be
            # drawn up to a fifth smaller to fit what is left
            for size in sorted(CARD_SIZES, key=lambda z: -z[0]*z[1]):
                if (size[0]*size[1] < card["size"][0]*card["size"][1]
                        and fit(size, card) >= 0.8*scale):
                    spot = first_free(size)
                    if spot is not None:
                        card["size"] = size
                        card["scale"] = min(card["scale"], fit(size, card))
                        break
        if spot is None:
            pages.append(page)
            page, used = [], set()
            spot = 0, cells(0, card["size"])
        last, want = spot
        used |= want
        page.append((card, last // 2, last % 2))
    pages.append(page)
    lowest = max(r for r, c in used) + 1
    free_rows = HALF_ROWS - lowest      # half rows left on the last page

    strip_parts = parts_page and len(files) <= 2*PARTS_PER_ROW
    part_rows = (1 if len(files) <= PARTS_PER_ROW else 2) if strip_parts else 0
    needed = math.ceil((20.0*part_rows + gap) / cell_h) if part_rows else 0
    # the finished card gives up half rows (down to half a page) so the
    # parts fit under it rather than on a page of their own
    if part_rows and free_rows < needed and finished["size"][1] - (needed - free_rows) >= 4:
        finished["size"] = (2, finished["size"][1] - (needed - free_rows))
        finished["scale"] = fit(finished["size"], finished)
        free_rows = needed
    parts_fit_last = part_rows and free_rows >= needed
    # and takes whatever the last page has left under it
    spare = free_rows - (needed if parts_fit_last else 0)
    if spare > 0 and pages[-1][-1][0] is finished:
        finished["size"] = (2, finished["size"][1] + spare)
        finished["scale"] = fit(finished["size"], finished)

    panel_colours = PASTEL_PANELS if style == "pastel" else ("#f5f6f8",)
    assembly_ref = _ref(doc, assembly_path)
    total = sum(len(ids) for ids in files.values())
    sheets, index = [], 0
    for number, placed in enumerate(pages):
        sheet = first if number == 0 else _new_page(doc, "Assembly %d" % (number + 1))
        sheets.append(sheet)
        holder = None
        for card, row, col in placed:
            w, h = card_box(*card["size"])
            x = margin + col*(cell_w + gap)
            y = top - row*cell_h
            step, items = card["step"], card["items"]
            sheet.panels.append(dwg.PaperPanel(
                x, y-h, w, h, panel_colours[index % len(panel_colours)]))
            index += 1
            strip = strip_h if items else 0.0
            picture_h = h - label_h - strip
            main = View(kind=dwg.BASE,
                        name="Step %d" % step if step is not None else "Finished",
                        orientation="iso", scale=card["scale"],
                        x=x+w/2, y=y-h+strip+picture_h/2,
                        display=SHADED, shade_palette=palette,
                        fill_opacity=fill_opacity, label_visible=False,
                        tangents=False,
                        exploded=view.name if step is not None else "",
                        step=step or 0, arrows=True)
            main.ref = assembly_ref
            doc.add_view(sheet, main)
            holder = holder or main
            if step is None:
                _note(doc, sheet, main, "Finished", x+4, y-8, 3.8, bold=True)
            else:
                _note(doc, sheet, main, str(step), x+4, y-9.2, 6.1, bold=True)
                tools = step_tools(assembly, view, step, library)
                taken = _tool_row(doc, sheet, main, tools, x+w-3, y-10.5, 8.0)
                title = view.titles.get(step, "")
                if title:
                    line_width = int((w-20-taken)/(1.8 if taken else 1.44))
                    lines = textwrap.wrap(title, max(12, line_width))
                    if len(lines) > 2:
                        lines[1] = textwrap.shorten(" ".join(lines[1:]),
                                                    width=line_width, placeholder="...")
                    _note(doc, sheet, main, "\n".join(lines[:2]), x+16, y-6,
                          2.7, bold=True)
            if not items:
                continue
            per_row = max(len(items), 1)
            cell = min(23.0, (w-8)/per_row)
            strip_x, strip_y = x+4, y-h+2.5
            sheet.panels.append(dwg.PaperPanel(strip_x, strip_y-0.8, w-8,
                                              strip-1.6, "#ffffff"))
            for item, (path, count) in enumerate(items):
                left = strip_x + item*cell
                compact = cell < 17
                thumb, _ = part_view(sheet, path,
                                     left+cell*(0.5 if compact else 0.38),
                                     strip_y+(8.3 if compact else 5.5),
                                     cell*(0.82 if compact else 0.58),
                                     6.0 if compact else 8.5, exact=True)
                if thumb is None:
                    continue
                text = "%dx" % count
                if compact:
                    _note(doc, sheet, thumb, text, left+cell/2, strip_y+0.7,
                          min(2.4, cell/len(text)), bold=True, align="centre")
                else:
                    _note(doc, sheet, thumb, text, left+cell*0.76, strip_y+3.4,
                          min(2.65, cell*0.36/len(text)), bold=True)
        if number == 0:
            _note(doc, sheet, holder, heading, margin, height-margin-8, 6.2, bold=True)
            _note(doc, sheet, holder, "%d pieces" % total, width-margin,
                  height-margin-8, 3.1, align="right")
        else:
            _note(doc, sheet, holder, heading, margin, height-margin-8, 3.6, bold=True)
        _note(doc, sheet, holder, "%d" % (number + 1), width/2, margin-5.5,
              2.8, align="centre")

    if not parts_page:
        doc.modified = True
        return sheets
    entries = list(files.items())
    if parts_fit_last:
        sheet = sheets[-1]
        panel_h = 20.0*part_rows
        holder = None
        per_row = math.ceil(len(entries)/part_rows)
        cell = min((usable-24)/per_row, 22.0)
        sheet.panels.append(dwg.PaperPanel(margin, margin, usable, panel_h, "#f5f6f8"))
        for i, (path, ids) in enumerate(entries):
            r, c = divmod(i, per_row)
            left = margin + 22 + c*cell
            base = margin + 20.0*(part_rows-1-r)
            thumb, _ = part_view(sheet, path, left+cell/2, base+12.2, cell-3, 8.8,
                                 exact=True)
            if thumb is not None:
                holder = holder or thumb
                _note(doc, sheet, thumb, "%dx" % len(ids), left+cell/2, base+2.5,
                      2.5, bold=True, align="centre")
        if holder is not None:
            _note(doc, sheet, holder, "Parts", margin+4, margin+panel_h-5.0, 3.3,
                  bold=True)
    else:
        # many part types: a grid on pages of their own
        per_row, row_h = 8, 24.0
        cell = usable/per_row
        rows_fit = int((top - margin) // row_h)
        for start in range(0, len(entries), per_row*rows_fit):
            sheet = _new_page(doc, "Parts %d" % (start // (per_row*rows_fit) + 1))
            sheets.append(sheet)
            holder = None
            for i, (path, ids) in enumerate(entries[start:start + per_row*rows_fit]):
                r, c = divmod(i, per_row)
                cx = margin + (c + 0.5)*cell
                cy = top - r*row_h - row_h/2 + 2.0
                thumb, _ = part_view(sheet, path, cx, cy, cell-4, row_h-9, exact=True)
                if thumb is None:
                    continue
                holder = holder or thumb
                _note(doc, sheet, thumb, "%dx" % len(ids), cx, cy-row_h/2+1.0,
                      2.5, bold=True, align="centre")
            if holder is not None:
                _note(doc, sheet, holder, "Parts", margin, height-margin-8, 3.6,
                      bold=True)
    doc.modified = True
    return sheets


def build(doc, assembly_path: str, view_name: str, library=None,
          parts_page: bool = True, title: str = "",
          layout: str = "booklet", style: str = "classic",
          fill_opacity: float = 1.0, font: str = "") -> List:
    """As _build; ``font`` (a family name, "" for the drawing's own
    lettering) is used for every word and number on the pages."""
    sheets = _build(doc, assembly_path, view_name, library, parts_page,
                    title, layout, style, fill_opacity)
    if font:
        for sheet in sheets:
            for note in sheet.annotations:
                note.font = font
    return sheets


def _build(doc, assembly_path: str, view_name: str, library=None,
           parts_page: bool = True, title: str = "",
           layout: str = "booklet", style: str = "classic",
           fill_opacity: float = 1.0) -> List:
    """Pages for an assembly manual, added to the drawing ``doc`` (whose
    path is set, so the model can be found from it): the parts page and
    one page per step of the exploded view. Returns the sheets made."""
    from .assembly import AssemblyDocument
    from .parts import PartLibrary

    if layout not in LAYOUTS:
        raise ValueError("layout must be booklet, single_page or cards")
    if style not in STYLES:
        raise ValueError("style must be classic, color or pastel")
    if not 0.0 <= fill_opacity <= 1.0:
        raise ValueError("fill_opacity must be between 0.0 and 1.0")
    palette = "" if style == "classic" else "color"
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
                 display=SHADED, shade_palette=palette, fill_opacity=fill_opacity,
                 label_visible=False, tangents=False)
        v.ref = _ref(doc, path)
        doc.add_view(sheet, v)
        return v, scale

    if layout == "cards":
        return _cards_manual(doc, assembly, assembly_path, view, files,
                             heading, parts_page, style, palette, fill_opacity,
                             part_view, direction, up, library)
    if layout == "single_page":
        return _compact_manual(doc, assembly, assembly_path, view, files,
                               heading, parts_page, style, palette, fill_opacity,
                               part_view, direction, up, library)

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
                    display=SHADED, shade_palette=palette, fill_opacity=fill_opacity,
                    label_visible=False,
                    tangents=False, exploded=view.name, step=step,
                    arrows=True)
        main.ref = _ref(doc, assembly_path)
        doc.add_view(sheet, main)
        # a note sits on its first line's foot
        _note(doc, sheet, main, str(step), MARGIN,
              height - MARGIN - NUMBER_SIZE, NUMBER_SIZE, bold=True)
        title = view.titles.get(step) or ""
        if len(title) > 36:
            # in lines beside the parts box, not pushing it off the page
            title = "\n".join(textwrap.wrap(title, 30)[:3])
        if title:
            _note(doc, sheet, main, title, MARGIN,
                  height - MARGIN - NUMBER_SIZE - 8.0, 3.5)

        # what goes on in this step, counted, in a box
        going = _step_items(assembly, view, step)
        if going:
            # clear of the step's title, which runs out from under the
            # number (about 0.6 of its 3.5 mm height a character)
            title_w = 2.1 * max(map(len, title.split("\n")))
            left = MARGIN + max(30.0, title_w + 6.0)
            right = width - MARGIN
            shown = going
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
        # the tools this step takes, and how they are used (#136, #439)
        tools = step_tools(assembly, view, step, library)
        if tools:
            wide = 14.0 * 1.2 * len(tools)
            _note(doc, sheet, main, "", MARGIN, MARGIN + 22.0, 3.0,
                  box=(wide + 2.0, 22.0), frame=True)
            _tool_row(doc, sheet, main, tools, MARGIN + wide - 0.6,
                      MARGIN + 6.0, 14.0)
        # a close-up of the small hardware going on, in a corner (#136)
        try:
            _inset(doc, sheet, main, assembly, view, step, scale, drawn,
                   direction, up, library, width)
        except Exception:
            pass
    doc.modified = True
    return made


# the hex keys there are; a socket is a touch over its key (4.06 for a 4)
HEX_KEYS = (0.7, 0.9, 1.3, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10, 12, 14, 17, 19,
            22, 24, 27, 32, 36)
HEAVY = 25.0              # kg: what one person should not lift alone


# the tool a part is put in with, from what the library made it as
def tool_of(path: str) -> Tuple[str, str]:
    """(picture, size): ("hex", "4") for a socket head screw, ("spanner",
    "8") for a hex bolt or nut, ("screwdriver", "") for a slotted or cross
    one; ("", "") for a part that is not a fastener."""
    try:
        from . import standard_parts as sp
        spec = sp.spec_of(path)
        if not spec or not spec.get("family"):
            return "", ""
        fam = sp.family(spec["family"])
        dims = fam.row(spec["size"])
    except Exception:
        return "", ""
    across = "%g" % dims.get("s", 0)
    if fam.kind in ("socket_head", "set_screw", "button", "shoulder") or (
            fam.drive == "hex" and "s" in dims):
        return "hex", "%g" % min(HEX_KEYS, key=lambda k: abs(
            k - dims.get("s", 0)))
    if fam.kind in ("hex_bolt", "nut", "lock_nut", "cap_nut", "square_bolt",
                    "square_nut"):
        return "spanner", across
    if fam.drive == "torx":
        return "torx", ""
    if fam.drive in ("cross", "slot"):
        return "screwdriver", ""
    return "", ""


def tool_for(path: str) -> str:
    """The same in words: "Hex key 4 mm", or "" for no tool."""
    name, size = tool_of(path)
    return (toolicons.NAMES.get(name, "")
            + (" %s mm" % size if size else ""))


def _facts(path: str, cache={}) -> Tuple[str, float]:
    """A part file's material category and density, g/cm3."""
    key = (path, os.path.getmtime(path) if os.path.isfile(path) else 0)
    if key not in cache:
        try:
            held = fileformat.read(path).geometry or {}
            made = materials.library().material(held.get("material", ""))
            cache[key] = (made.category if made else "",
                          float(held.get("density") or
                                (made.density if made else 1.0)))
        except Exception:                               # noqa: BLE001
            cache[key] = ("", 1.0)
    return cache[key]


def _mass(path: str, library) -> float:
    """A component's mass in kg."""
    if fileformat.is_assembly(path):
        from .assembly import AssemblyDocument
        try:
            inner = AssemblyDocument.load(path)
            inner.library = library
            inner.rebuild(os.path.dirname(os.path.abspath(path)))
            return inner.mass_properties().get("mass_g", 0.0) / 1000.0
        except Exception:                               # noqa: BLE001
            return 0.0
    shape = library.shape(path)
    if shape is None:
        return 0.0
    return kernel.volume(shape) / 1e6 * _facts(path)[1]


def step_tools(assembly, view, step, library) -> List[Tuple[str, str]]:
    """The pictures a step shows: the tools it takes, two people for a
    part over 25 kg, and care where a screw goes into plastic."""
    out: List[Tuple[str, str]] = []
    screws = []
    heavy = False
    for oid in view.in_step(step):
        occurrence = assembly.occurrence(oid)
        path = assembly.component_path(occurrence) if occurrence else ""
        if not path:
            continue
        tool = tool_of(path)
        if tool[0]:
            screws.append(occurrence)
            if tool not in out:
                out.append(tool)
        elif not heavy and _mass(path, library) > HEAVY:
            heavy = True
    if screws and _into_plastic(assembly, screws):
        out.append(("gentle", ""))
    if heavy:
        out.insert(0, ("people", ""))
    return out


def _into_plastic(assembly, screws) -> bool:
    soft = []
    for occurrence in assembly.occurrences:
        path = assembly.component_path(occurrence)
        if (path and not fileformat.is_assembly(path)
                and _facts(path)[0] in ("Plastic", "Glass")
                and not tool_of(path)[0]):
            placed = occurrence.placed()
            if placed is not None:
                soft.append(kernel.bounding_box(placed))
    if not soft:
        return False
    for occurrence in screws:
        placed = occurrence.placed()
        if placed is None:
            continue
        a = kernel.bounding_box(placed)
        if any(all(a[i] < b[i + 3] - 0.05 and b[i] < a[i + 3] - 0.05
                   for i in range(3)) for b in soft):
            return True
    return False


def _tool_row(doc, sheet, main, tools, right: float, y: float,
              size: float) -> float:
    """The pictures side by side, ending at ``right``, each with its size
    under it; how wide they are together."""
    step = size * 1.2
    for k, (name, label) in enumerate(reversed(tools)):
        x = right - size - k * step
        doc.add_annotation(sheet, Annotation(
            kind=dwg.TOOL, view=main.id, text=name, size=size,
            points=[[x - main.x, y - main.y]], offset=[0.0, 0.0]))
        if label:
            _note(doc, sheet, main, label, x + size / 2,
                  y - size * 0.32, max(1.8, size * 0.26), bold=True,
                  align="centre")
    return step * len(tools)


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
    for sheet in sheets or doc.live_sheets():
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
        out += _views_and_tables(doc, sheet, boxes)
        out += _off_the_page(sheet)
        out += _labels_on_dimensions(sheet)
        out += _words_in_the_way(doc, sheet, boxes)
    return out


def _views_and_tables(doc, sheet, views):
    """Views over the parts list or the title block, and views and tables
    that run out of the sheet's frame."""
    from .balloons import _frame
    out = []
    frame = _frame(doc, sheet)
    fixed = [("the parts list" if t.kind == "parts" else "a table", t.box())
             for t in sheet.parts_lists]
    held = list(fixed)
    block = doc.title_blocks.get(sheet.title_block)
    if block is not None:
        fixed.append(("the title block", (
            frame[2] - block.width, frame[1], frame[2],
            frame[1] + block.height)))
    for name, _view, box in views:
        out += [(sheet.name, name, what) for what, there in fixed
                if min(box[2], there[2]) - max(box[0], there[0]) > 0.5
                and min(box[3], there[3]) - max(box[1], there[1]) > 0.5]
    for name, box in [(n, b) for n, _v, b in views] + held:
        if box[0] < frame[0] - 0.5 or box[1] < frame[1] - 0.5 \
                or box[2] > frame[2] + 0.5 or box[3] > frame[3] + 0.5:
            out.append((sheet.name, name, "the edge of the sheet"))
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
    off = (list(note.offset or []) + [0.0, 0.0])[:2]
    x, y = note.points[0][0] + off[0], note.points[0][1] + off[1]
    if box and note.kind != dwg.LEADER:
        return (ox + x, oy + y - box[1], ox + x + box[0], oy + y)
    h = note.size or 3.5
    lines = text.split("\n")
    w = max(len(line) for line in lines) * h * 0.62
    # the first line stands on the point, a leader's a little lower and
    # past its landing
    base = oy + y + (-0.3 * h if note.kind == dwg.LEADER else 1.2)
    left = ox + x + (4.0 if note.kind == dwg.LEADER else 0.0)
    left -= {"centre": w / 2.0, "right": w}.get(note.align or "left", 0.0)
    return (left, base - (len(lines) - 1) * h * 1.5, left + w, base + h)


def _written(doc, sheet):
    """Everything written on a sheet and where: (what it is, its view, the
    kind of annotation or "", (x0, y0, x1, y1)).  As the sheet is painted,
    a letter taken as 0.62 of its height."""
    out = []
    size = getattr(doc.styles.get("dimension"), "text_height", 3.5) or 3.5
    for note in sheet.annotations:
        view = sheet.view(note.view)
        ox, oy = (view.x, view.y) if view is not None else (0.0, 0.0)
        if note.kind in (dwg.NOTE, dwg.LEADER):
            b = _text_box(note, view)
            if b is not None:
                first = note.text.strip().split("\n")[0][:30]
                out.append(('the note "%s"' % first, note.view, note.kind, b))
            continue
        if note.kind not in (dwg.LINEAR, dwg.ALIGNED, dwg.RADIUS,
                             dwg.DIAMETER, dwg.ORDINATE) \
                or len(note.points) < 2:
            continue
        said = note.caption(doc.view_scale(sheet, view)
                            if view is not None else 1.0,
                            doc.styles.get("dimension"))
        h = note.size or size
        w = len(said) * h * 0.62
        x, y = dwg.label_at(note, doc.styles.get("dimension"))
        if note.kind in (dwg.RADIUS, dwg.DIAMETER):
            # along its leader, which may go any way: the box round it
            _at, (ux, uy), _reach = dwg.along_leader(note, w, dwg.Style())
            if ux < -1e-6 or (abs(ux) <= 1e-6 and uy < 0):
                ux, uy = -ux, -uy
            corners = [(x + ux * s - uy * t, y + uy * s + ux * t)
                       for s in (-w / 2, w / 2) for t in (1.2, 1.2 + h)]
            b = (min(c[0] for c in corners), min(c[1] for c in corners),
                 max(c[0] for c in corners), max(c[1] for c in corners))
        elif note.kind == dwg.ORDINATE:
            off = (list(note.offset or []) + [0.0, 0.0])[:2]
            if note.axis == "x":
                mid = y + (1.0 if off[1] >= 0 else -1.0) * (
                    len(said) * h * 0.32 + 1.0)
                b = (x - 0.4 - h, mid - w / 2, x - 0.4, mid + w / 2)
            else:
                mid = x + (1.0 if off[0] >= 0 else -1.0) * (
                    len(said) * h * 0.32 + 1.0)
                b = (mid - w / 2, y - h * 0.4, mid + w / 2, y + h * 0.6)
        else:
            a, c, _at = dwg.dimension_line(note)
            if abs(c[1] - a[1]) <= abs(c[0] - a[0]) * 0.02:
                b = (x - w / 2, y + 1.2, x + w / 2, y + 1.2 + h)
            elif abs(c[0] - a[0]) <= abs(c[1] - a[1]) * 0.02:
                b = (x - 1.2 - h, y - w / 2, x - 1.2, y + w / 2)
            else:
                b = (x - h / 2, y - h / 2, x + h / 2, y + h / 2)
        out.append(("the dimension %s" % said, note.view, note.kind,
                    (b[0] + ox, b[1] + oy, b[2] + ox, b[3] + oy)))
    for v in sheet.views:
        p = getattr(v, "projection", None)
        if p is None or not v.label_visible or not v.label:
            continue
        big = v.kind in (dwg.SECTION, dwg.DETAIL)
        words, h = (v.label, 5.0) if big else (v.name, 3.5)
        if not words:
            continue
        # under the view and whatever of its own hangs lowest there
        low = min([p.box[1]] + [
            q[1] + (list(n.offset or []) + [0.0, 0.0])[1]
            for n in sheet.annotations if n.view == v.id
            for q in n.points if len(q) >= 2])
        half = len(words) * h * 0.62 / 2.0
        y = v.y + low - 6.0
        out.append(("the label %s" % words, v.id, "",
                    (v.x - half, y, v.x + half, y + h)))
    return out


def _crosses(points, box) -> bool:
    """Whether a line drawn on the sheet goes through a box."""
    x0, y0, x1, y1 = box
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        if max(ax, bx) < x0 or min(ax, bx) > x1 or max(ay, by) < y0 \
                or min(ay, by) > y1:
            continue
        t0, t1 = 0.0, 1.0
        for p, q in ((ax - bx, ax - x0), (bx - ax, x1 - ax),
                     (ay - by, ay - y0), (by - ay, y1 - ay)):
            if abs(p) < 1e-12:
                if q < 0:
                    break
            elif p < 0:
                t0 = max(t0, q / p)
            else:
                t1 = min(t1, q / p)
        else:
            if t0 <= t1:
                return True
    return False


def _words_in_the_way(doc, sheet, views):
    """Writing over other writing, over a table or the title block, and
    over the lines of a view."""
    out = []
    words = _written(doc, sheet)

    def over(a, b, least=0.5):
        return (min(a[2], b[2]) - max(a[0], b[0]) > least
                and min(a[3], b[3]) - max(a[1], b[1]) > least)
    solid = [("a table", t.box()) for t in sheet.parts_lists]
    block = doc.title_blocks.get(sheet.title_block)
    if block is not None:
        from .balloons import _frame
        frame = _frame(doc, sheet)
        solid.append(("the title block", (
            frame[2] - block.width, frame[1], frame[2],
            frame[1] + block.height)))
    for i, (name, on, kind, box) in enumerate(words):
        for other, _on, _kind, there in words[i + 1:]:
            if over(box, there):
                out.append((sheet.name, name, other))
        out += [(sheet.name, name, what) for what, there in solid
                if over(box, there)]
        for title, v, there in views:
            # the label under a view is off it; anything else written over
            # a drawn line, a dimension's number too, is hard to read
            if (v.id == on and not kind) or not over(box, there):
                continue
            inner = (box[0] + 0.3 - v.x, box[1] + 0.3 - v.y,
                     box[2] - 0.3 - v.x, box[3] - 0.3 - v.y)
            if any(line.kind in (hlr.VISIBLE, hlr.CUT)
                   and _crosses(line.points, inner)
                   for line in getattr(v.projection, "lines", ())):
                out.append((sheet.name, name, "the lines of " + title))
    said = {(b, c) for _a, b, c in out}
    out += [(sheet.name, b, c) for b, c in _dimension_lines(
        doc, sheet, views) if (b, c) not in said]
    return out


def _dimension_lines(doc, sheet, views):
    """Dimensions whose own line runs over the part in place of beside it:
    along one of its lines, or across them. Where it ends, on what it
    measures, is where it belongs."""
    out = []
    for note in sheet.annotations:
        if note.kind not in (dwg.LINEAR, dwg.ALIGNED) \
                or len(note.points) < 2:
            continue
        for title, v, _box in views:
            if v.id != note.view:
                continue
            a, b, _at = dwg.dimension_line(note)
            long = math.hypot(b[0] - a[0], b[1] - a[1])
            if long < 4.0:
                continue
            ux, uy = (b[0] - a[0]) / long, (b[1] - a[1]) / long
            # a strip as thin as the line, short of its arrows
            if any(line.kind in (hlr.VISIBLE, hlr.CUT)
                   and _meets_strip(line.points, a, (ux, uy), long)
                   for line in getattr(v.projection, "lines", ())):
                out.append(("the dimension %s" % note.caption(
                    doc.view_scale(sheet, v), doc.styles.get("dimension")),
                    "the lines of " + title))
    return out


def _meets_strip(points, a, u, long, half=0.3, ends=1.5) -> bool:
    """Whether a drawn line meets the strip along a dimension's line."""
    turned = [((p[0] - a[0]) * u[0] + (p[1] - a[1]) * u[1],
               (p[1] - a[1]) * u[0] - (p[0] - a[0]) * u[1]) for p in points]
    return _crosses(turned, (ends, -half, long - ends, half))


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
    if note.kind == dwg.LEADER:
        off = (list(note.offset or []) + [0.0, 0.0])[:2]
        note.offset = [off[0] + dx, off[1] + dy]
        return True
    i = 0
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
