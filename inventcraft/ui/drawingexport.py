"""Getting a sheet off the screen: PDF, SVG, DXF and the printer.

Three of these four are the same drawing routine handed a different
QPainter, which is the whole reason a sheet is painted rather than rendered
through the 3D viewport.  What comes out is vector, at true size, and the
same as what was on screen.

DXF is the exception: it has no painter, so the lines are written out
directly.  It is also the only one that loses something - a DXF carries
geometry and text, not pen weights or paper.
"""

from __future__ import annotations

import math
import os
from typing import Callable, List, Optional, Sequence, Union

from PySide6 import QtCore, QtGui, QtPrintSupport
from PySide6.QtSvg import QSvgGenerator

from ..core import drawing as dwg
from ..core import hlr, titleblocks
from ..core.drawing import DrawingDocument, Sheet
from . import sheetpaint

PDF_FILTER = "PDF document (*.pdf)"
SVG_FILTER = "SVG drawing (*.svg)"

MM_PER_INCH = 25.4
PDF_DPI = 1200.0      # fine enough that nothing is quantised out of place

Properties = Union[None, dict, Callable[[Sheet], dict]]


def _sheets(doc: DrawingDocument,
            which: Optional[Sequence[Sheet]]) -> List[Sheet]:
    return list(which) if which is not None else doc.live_sheets()


def _props(properties: Properties, sheet: Sheet):
    """Per-sheet model properties, however the caller chose to supply them."""
    if properties is None:
        return None
    if callable(properties):
        return properties(sheet)
    return properties


def _page_size(writer: QtGui.QPdfWriter, width: float, height: float) -> None:
    size = QtGui.QPageSize(QtCore.QSizeF(width, height),
                           QtGui.QPageSize.Millimeter, "Sheet",
                           QtGui.QPageSize.ExactMatch)
    writer.setPageSize(size)
    writer.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0),
                          QtGui.QPageLayout.Millimeter)


def to_pdf(doc: DrawingDocument, path: str,
           sheets: Optional[Sequence[Sheet]] = None,
           properties: Properties = None) -> str:
    """Every sheet, one page each, at true size."""
    pages = _sheets(doc, sheets)
    if not pages:
        raise ValueError("there are no sheets to export")

    writer = QtGui.QPdfWriter(path)
    writer.setResolution(int(PDF_DPI))
    writer.setTitle(doc.properties.get("Title") or doc.title)
    writer.setCreator("InventCraft")

    painter = QtGui.QPainter()
    started = False
    try:
        for index, sheet in enumerate(pages):
            width, height = sheet.extent()
            _page_size(writer, width, height)
            if not started:
                if not painter.begin(writer):
                    raise ValueError("could not write %s"
                                     % os.path.basename(path))
                started = True
            elif not writer.newPage():
                break
            scale = PDF_DPI / MM_PER_INCH
            sheetpaint.paint(painter, doc, sheet,
                             sheetpaint.exact(height, scale),
                             model_properties=_props(properties, sheet),
                             with_paper=False)
    finally:
        if started:
            painter.end()
    return path


def to_svg(doc: DrawingDocument, sheet: Sheet, path: str,
           properties: Properties = None) -> str:
    """One sheet, as vector, at true size."""
    width, height = sheet.extent()
    scale = 96.0 / MM_PER_INCH          # SVG's notional 96 dpi
    generator = QSvgGenerator()
    generator.setFileName(path)
    generator.setSize(QtCore.QSize(int(width * scale), int(height * scale)))
    generator.setViewBox(QtCore.QRectF(0, 0, width * scale, height * scale))
    generator.setTitle(sheet.name)
    generator.setDescription(doc.properties.get("Title") or doc.title)

    painter = QtGui.QPainter()
    if not painter.begin(generator):
        raise ValueError("could not write %s" % os.path.basename(path))
    try:
        sheetpaint.paint(painter, doc, sheet, sheetpaint.exact(height, scale),
                         model_properties=_props(properties, sheet),
                         with_paper=False)
    finally:
        painter.end()
    return path


def to_printer(doc: DrawingDocument, printer: QtPrintSupport.QPrinter,
               sheets: Optional[Sequence[Sheet]] = None,
               properties: Properties = None) -> None:
    """The same drawing, on paper, at 1:1."""
    pages = _sheets(doc, sheets)
    painter = QtGui.QPainter()
    if not pages or not painter.begin(printer):
        return
    try:
        for index, sheet in enumerate(pages):
            if index:
                printer.newPage()
            height = sheet.extent()[1]
            scale = printer.resolution() / MM_PER_INCH
            sheetpaint.paint(painter, doc, sheet,
                             sheetpaint.exact(height, scale),
                             model_properties=_props(properties, sheet),
                             with_paper=False)
    finally:
        painter.end()


def to_image(doc: DrawingDocument, sheet: Sheet, path: str,
             dpi: float = 150.0, properties: Properties = None) -> str:
    """A picture of a sheet - for a thumbnail, or for looking at."""
    width, height = sheet.extent()
    scale = dpi / MM_PER_INCH
    image = QtGui.QImage(max(1, int(width * scale)),
                         max(1, int(height * scale)),
                         QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor("#ffffff"))
    painter = QtGui.QPainter(image)
    try:
        sheetpaint.paint(painter, doc, sheet, sheetpaint.exact(height, scale),
                         model_properties=_props(properties, sheet),
                         with_paper=False)
    finally:
        painter.end()
    image.save(path)
    return path


DXF_LAYERS = {"visible": "VIEW_VISIBLE", "hidden": "VIEW_HIDDEN",
              "outline": "VIEW_OUTLINE", "smooth": "VIEW_TANGENT",
              "cut": "VIEW_SECTION", "bend": "BEND_CENTERLINE",
              "trail": "EXPLODE_TRAIL", "overlay": "VIEW_OVERLAY", "arrow": "EXPLODE_ARROW",
              "arrowhead": "EXPLODE_ARROW"}


def to_dxf(doc: DrawingDocument, sheet: Sheet, path: str,
           properties: Properties = None) -> str:
    """The sheet's lines as R12 DXF, in millimetres.

    Layers follow the line kinds, so visible and hidden edges stay apart in
    whatever opens it.  Pen weights and paper do not survive: a DXF is
    geometry, and this is the one export that converts rather than copies.
    """
    from ..core.dxf import DxfDocument

    out = DxfDocument()
    width, height = sheet.extent()

    border = doc.borders.get(sheet.border)
    if border is not None and border.own(width, height):
        for line in border.lines:
            out.line(line[:2], line[2:4], "BORDER")
        for item in border.texts:
            out.text((item.x, item.y), item.height, item.text, "BORDER",
                     item.align, item.turn)
    elif border is not None:
        x0, y0, x1, y1 = border.frame(width, height)
        for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)),
                     ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
            out.line(a, b, "BORDER")

    for view in sheet.views:
        if view.projection is None:
            continue
        for line in view.projection.lines:
            layer = DXF_LAYERS.get(line.kind, "VIEW_VISIBLE")
            if line.arc is not None and len(line.arc) == 7 \
                    and not view.breaks:
                cx, cy, rx, ry, turn, a0, sweep = line.arc
                start, end = (a0, a0 + sweep) if sweep > 0 \
                    else (a0 + sweep, a0)
                out.ellipse((view.x + cx, view.y + cy), rx, ry, turn,
                            start, end, layer)
                continue
            if line.arc is not None and not view.breaks:
                # a true circle or arc, as a CAD program wants to find it
                cx, cy, r, a0, sweep = line.arc
                centre = (view.x + cx, view.y + cy)
                if abs(sweep) >= 360.0 - 1e-9:
                    out.circle(centre, r, layer)
                elif sweep > 0:
                    out.arc(centre, r, a0, a0 + sweep, layer)
                else:
                    out.arc(centre, r, a0 + sweep, a0, layer)
                continue
            for p, q in zip(line.points, line.points[1:]):
                for a, b in dwg.broken_segments(view, p, q):
                    out.line((view.x + a[0], view.y + a[1]),
                             (view.x + b[0], view.y + b[1]), layer)
        for points in dwg.break_lines(view):
            moved = [(view.x + x, view.y + y) for x, y in points]
            for a, b in zip(moved, moved[1:]):
                out.line(a, b, "VIEW_VISIBLE")
        # A DXF has no fills here, so hatching goes out as the lines it is
        # actually made of, on their own layer to be turned off easily.
        loops = view.projection.of_kind(hlr.CUT)
        pattern = dwg.hatch_patterns().get(view.projection.hatch or "")
        if loops and pattern is not None:
            for a, b in dwg.hatch_segments(loops, pattern):
                out.line((view.x + a[0], view.y + a[1]),
                         (view.x + b[0], view.y + b[1]), "VIEW_HATCH")

    values = dwg.properties_for(doc, sheet, _props(properties, sheet))
    block = doc.title_blocks.get(sheet.title_block)
    if block is not None and border is not None:
        frame = border.frame(width, height)
        origin = (frame[2] - block.width, frame[1])

        def symbol(x: float, y: float, tall: float) -> None:
            outline, centre = titleblocks.projection_symbol(
                doc.angle, origin[0] + x, origin[1] + y, tall)
            for x1, y1, x2, y2 in outline:
                out.line((x1, y1), (x2, y2), "BORDER")
            for x1, y1, x2, y2 in centre:
                out.line((x1, y1), (x2, y2), "CENTRE")
        if block.sketch is not None:
            pieces, texts = block.drawn()
            for x1, y1, x2, y2 in pieces:
                out.line((origin[0] + x1, origin[1] + y1),
                         (origin[0] + x2, origin[1] + y2), "BORDER")
            from .sheetpaint import cap_ratio, text_width
            for (x, y, size, words, bold, _i, family), turn in zip(
                    texts, block.drawn_turns()):
                if words.strip() == "<%s>" % dwg.SYMBOL_KEY:
                    symbol(x, y, size * cap_ratio(family))
                    continue
                content = block.words_for(words, values)
                if content:
                    x, cap, align, _colour = block.place_text(
                        x, y, size * cap_ratio(family), words, content,
                        bold, pieces, text_width, turn)
                    out.text((origin[0] + x, origin[1] + y), cap, content,
                             "ANNOTATION", align, turn)
        for line in block.lines:
            out.line((origin[0] + line[0], origin[1] + line[1]),
                     (origin[0] + line[2], origin[1] + line[3]), "BORDER")
        from .sheetpaint import text_width
        for item in block.fields:
            if item.text == dwg.SYMBOL_KEY:
                symbol(item.x, item.y, item.height)
                continue
            content = dwg.resolve_field(item, values, sheet)
            if not content:
                continue
            for words, height, up in block.fit(item, content, text_width):
                out.text((origin[0] + item.x, origin[1] + item.y + up),
                         height, words, "ANNOTATION", item.align,
                         item.turn)

    for view in sheet.views:
        if view.projection is None or not view.label_visible:
            continue
        box = view.projection.box
        out.text((view.x, view.y + box[1] - 6.0), 3.5, view.label,
                 "ANNOTATION", "centre")

    drawn = []
    for note in sheet.annotations:
        view = sheet.view(note.view)
        if view is None or not note.points:
            continue
        scale = doc.view_scale(sheet, view)
        anchor = note.points[0]
        if note.kind == dwg.CENTRELINE and len(note.points) >= 2:
            b = note.points[1]
            out.line((view.x + anchor[0], view.y + anchor[1]),
                     (view.x + b[0], view.y + b[1]), "CENTRE")
            continue
        if note.kind == dwg.CENTRE_MARK and note.shape == dwg.RING:
            turns = [math.radians(5.0 * i) for i in range(73)]
            ring = [(view.x + anchor[0] + note.value * math.cos(t),
                     view.y + anchor[1] + note.value * math.sin(t))
                    for t in turns]
            for a, b in zip(ring, ring[1:]):
                out.line(a, b, "CENTRE")
            continue
        if note.kind == dwg.CENTRE_MARK:
            reach = max(3.0, note.value or 6.0)
            for dx, dy in ((reach, 0.0), (0.0, reach)):
                out.line((view.x + anchor[0] - dx, view.y + anchor[1] - dy),
                         (view.x + anchor[0] + dx, view.y + anchor[1] + dy),
                         "CENTRE")
            continue
        drawn.append(note)

    # dimensions, balloons, weld and surface symbols: drawn as the sheet
    # draws them, lines, arrows and values, and caught as geometry
    if drawn:
        from . import vectorcapture

        def paint(painter, layout):
            for note in drawn:
                sheetpaint._annotation(painter, doc, sheet, note, layout)

        width, height = sheet.extent()
        for shape in vectorcapture.capture(paint, width, height):
            kind = shape[0]
            if kind == "line":
                out.line(shape[1], shape[2], "ANNOTATION")
            elif kind == "circle":
                out.circle(shape[1], shape[2], "ANNOTATION")
            elif kind == "poly":
                points, closed, filled = shape[1], shape[2], shape[3]
                if filled and 3 <= len(points) <= 4:
                    out.solid(points, "ANNOTATION")
                elif filled:
                    for i in range(1, len(points) - 1):
                        out.solid((points[0], points[i], points[i + 1]),
                                  "ANNOTATION")
                else:
                    out.polyline(points, closed, "ANNOTATION")
            elif kind == "text":
                out.text(shape[1], shape[2], shape[3], "ANNOTATION",
                         turn=shape[4])

    return out.save(path)
