"""A company's own sheet, border and title block out of a DWG or DXF.

Who comes from AutoCAD or Inventor has these configured already. ``read``
opens such a file and gives a drawing with one sheet of that size, the
frame round it as a border of its own and the title block as a title block,
its attributes tied to our properties where their name says plainly which
one they are. An attribute nobody here knows becomes a property of the
drawing by its own name, asked for in Edit Sheet.

Nothing in the file says "this is the title block", so it is found the way
a person finds it: the biggest rectangle that fits a sheet of paper is the
frame, and what hangs together in its bottom right corner is the block.
"""

from __future__ import annotations

import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import cadfile
from . import drawing as dwg
from .cadfile import CadError, CadFile, Flat, Segment, Space, Text

Box = Tuple[float, float, float, float]

NEAR = 0.3                      # millimetres that still touch
CLOSE = 15.0                    # that still belong together in a title block
CORNER = (215.0, 160.0)         # where a title block is, from the corner
MAX_LINES = 20000               # one title block may keep
MAX_JOINED = 3000               # lines looked at to see what hangs together

# --------------------------------------------------------------------------
# which property an attribute is, by its name
# --------------------------------------------------------------------------

_NAMES = {
    "Drawing.Title": (
        "title", "drawing title", "title 1", "titel", "titre", "titulo",
        "titolo", "benennung", "designation", "denominacion",
        "denominazione", "nazwa", "nazev", "наименование", "название",
        "名称", "図名", "품명"),
    "Model.PartNumber": (
        "part number", "part no", "part num", "drawing number",
        "drawing no", "drg no", "dwg no", "dwg number", "dwg num",
        "zeichnungsnummer", "zeichnungsnr", "zeichnungs nr", "teilenummer",
        "teilenr", "sachnummer", "artikelnummer", "numero de piece",
        "numero de plan", "no de plan", "numero de pieza",
        "numero de plano", "codice disegno", "numero disegno",
        "numero do desenho", "tekeningnummer", "numer rysunku",
        "nr rysunku", "cislo vykresu", "обозначение", "図番", "图号",
        "도번"),
    "Model.Description": (
        "description", "beschreibung", "descripcion", "descrizione",
        "descricao", "omschrijving", "opis", "popis", "описание"),
    "Model.Material": (
        "material", "werkstoff", "materiau", "matiere", "materiale",
        "materiaal", "материал", "材料", "材质", "材質", "재질"),
    "Model.Mass": (
        "mass", "weight", "masse", "gewicht", "poids", "peso", "massa",
        "masa", "hmotnost", "waga", "масса", "重量", "质量", "중량"),
    "Model.Designer": (
        "designer", "designed by", "konstrukteur", "concepteur",
        "disenador", "progettista", "projetista"),
    "Model.StockNumber": ("stock number", "stock no", "lagernummer"),
    "Model.Vendor": ("vendor", "supplier", "lieferant", "fournisseur"),
    "Drawing.Author": (
        "drawn by", "drawn", "author", "drafter", "drafted by",
        "gezeichnet", "gezeichnet von", "gez", "bearbeiter", "bearbeitet",
        "bearb", "ersteller", "erstellt von", "dessine par", "dessine",
        "dessinateur", "dibujado", "dibujado por", "disegnato",
        "disegnato da", "desenhado", "desenhado por", "getekend",
        "getekend door", "narysowal", "rysowal", "kreslil", "nakreslil",
        "разработал", "разраб", "制图", "製図", "작성"),
    "Drawing.CheckedBy": (
        "checked by", "checked", "checker", "geprueft", "geprüft",
        "geprüft von", "gepr", "verifie par", "verifie", "comprobado",
        "comprobado por", "controllato", "controllato da", "verificado",
        "verificado por", "gecontroleerd", "sprawdzil", "kontroloval",
        "проверил", "пров", "审核", "検図", "검토"),
    "Drawing.Date": (
        "date", "drawn date", "date drawn", "creation date", "datum",
        "fecha", "data", "дата", "日期", "日付", "날짜"),
    "Drawing.Company": (
        "company", "company name", "firma", "firmenname", "societe",
        "entreprise", "empresa", "azienda", "bedrijf", "organization",
        "организация", "公司", "会社名"),
    "Drawing.Revision": (
        "revision", "rev", "revision number", "rev no", "rev number",
        "aenderungsindex", "änderungsindex", "revisione", "revisao",
        "revisie", "rewizja", "revize", "版本", "改訂"),
    "Drawing.FileName": (
        "file name", "file", "dateiname", "datei", "nom du fichier",
        "fichier", "nombre de archivo", "archivo", "nome file",
        "nome do arquivo", "bestandsnaam", "имя файла", "文件名"),
    "Drawing.Tolerances": (
        "tolerances", "general tolerances", "general tolerance",
        "allgemeintoleranz", "allgemeintoleranzen", "freimasstoleranz",
        "tolerances generales", "tolerancias generales",
        "tolleranze generali", "tolerancias gerais"),
    "Drawing.Units": ("units", "unit", "einheit", "einheiten", "unites",
                      "unidades", "unita"),
    "Sheet.Number": (
        "sheet number", "sheet", "sheet no", "page", "blatt", "blattnummer",
        "blatt nr", "feuille", "folio", "hoja", "foglio", "folha", "blad",
        "arkusz", "лист", "页码"),
    "Sheet.Count": (
        "number of sheets", "sheets", "total sheets", "sheet count",
        "of sheets", "blattanzahl", "anzahl blätter", "blätter",
        "nombre de feuilles", "numero de hojas", "numero fogli",
        "numero de folhas", "листов"),
    "Sheet.Size": (
        "sheet size", "paper size", "size", "format", "blattgrösse",
        "blattformat", "papierformat", "formato", "формат", "图幅"),
    "Sheet.Scale": (
        "scale", "massstab", "maßstab", "echelle", "escala", "scala",
        "schaal", "skala", "podzialka", "meritko", "масштаб", "比例",
        "尺度", "척도"),
}


def _plain(name: str) -> str:
    """A name without its case, accents, spaces and stops."""
    name = name.casefold().replace("\u0142", "l")
    name = unicodedata.normalize("NFKD", name)
    return "".join(ch for ch in name if ch.isalnum())


_KEYS = {_plain(name): key for key, names in _NAMES.items()
         for name in names}

# kept from the file, since it is the company's and not one drawing's
_LASTING = ("Drawing.Company", "Drawing.Tolerances")

# a block, by what it is called
_TITLED = re.compile(
    r"title|tblock|titel|schrift|stempel|cartouche|cartucho|cajet|"
    r"cartiglio|legenda|carimbo|onderhoek|tabel|razit|rohov|штамп|"
    r"основная|标题|標題|表題", re.I)


def property_for(name: str) -> str:
    """The property of ours an attribute of this name is, or ""."""
    return _KEYS.get(_plain(name), "")


def _spoken(key: str) -> str:
    """A property's key in words: Part Number, Sheet Scale."""
    group, _dot, name = key.partition(".")
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name)
    return "Sheet " + words if group == "Sheet" else words


# --------------------------------------------------------------------------
# what was found
# --------------------------------------------------------------------------

@dataclass
class Found:
    """A file's sheet, as we would have drawn it."""

    document: "dwg.DrawingDocument"
    tied: List[str] = field(default_factory=list)       # properties used
    asked: List[str] = field(default_factory=list)      # named by the file
    left_out: int = 0       # things on the sheet that were not taken

    def summary(self) -> str:
        """What came of it, for whoever loaded the file."""
        sheet = self.document.sheets[0]
        block = self.document.title_blocks[sheet.title_block]
        w, h = sheet.extent()
        said = ["Sheet: %s" % (sheet.size if sheet.size != "Custom"
                               else "%g x %g mm" % (w, h)),
                "Title block: %d lines, %d texts" % (
                    len(block.lines), len(block.fields))]
        if self.tied:
            said.append("Filled in by InventCraft: "
                        + ", ".join(_spoken(k) for k in self.tied))
        if self.asked:
            said.append("To fill in under Edit Sheet: "
                        + ", ".join(self.asked))
        if self.left_out:
            said.append("Left out, as no part of the border or title "
                        "block: %d lines and texts" % self.left_out)
        return "\n".join(said)


# --------------------------------------------------------------------------
# the frame
# --------------------------------------------------------------------------

def _runs(lines: List[Segment], upright: bool, tol: float
          ) -> List[Tuple[float, float, float]]:
    """Level or upright lines, those that carry each other on as one:
    (where, from, to)."""
    held: List[Tuple[float, float, float]] = []
    for x1, y1, x2, y2, _w in lines:
        if upright:
            x1, y1, x2, y2 = y1, x1, y2, x2
        if abs(y1 - y2) <= tol and abs(x1 - x2) > tol:
            held.append(((y1 + y2) / 2.0, min(x1, x2), max(x1, x2)))
    held.sort()
    out: List[Tuple[float, float, float]] = []
    i = 0
    while i < len(held):
        j = i
        while j < len(held) and held[j][0] - held[i][0] <= tol:
            j += 1
        row = sorted((a, b) for _at, a, b in held[i:j])
        start, end = row[0]
        for a, b in row[1:]:
            if a <= end + tol:
                end = max(end, b)
            else:
                out.append((held[i][0], start, end))
                start, end = a, b
        out.append((held[i][0], start, end))
        i = j
    return out


def rectangles(lines: List[Segment]) -> List[Box]:
    """The big rectangles standing in the lines, the biggest first: paper
    edge, frame, and a frame within that."""
    if not lines:
        return []
    xs = [v for s in lines for v in (s[0], s[2])]
    ys = [v for s in lines for v in (s[1], s[3])]
    span = max(max(xs) - min(xs), max(ys) - min(ys))
    if span <= 0:
        return []
    tol = span * 2e-4
    level, upright = _runs(lines, False, tol), _runs(lines, True, tol)
    longest = [max([r[2] - r[1] for r in rows] or [0.0])
               for rows in (level, upright)]
    rows = sorted((r for r in level if r[2] - r[1] > 0.6 * longest[0]),
                  key=lambda r: r[1] - r[2])[:24]
    cols = sorted((c for c in upright if c[2] - c[1] > 0.6 * longest[1]),
                  key=lambda c: c[1] - c[2])[:24]
    out: List[Box] = []
    for low in rows:
        for high in rows:
            if high[0] <= low[0] + tol:
                continue
            for left in cols:
                for right in cols:
                    if right[0] <= left[0] + tol:
                        continue
                    if all(r[1] <= left[0] + tol and r[2] >= right[0] - tol
                           for r in (low, high)) and all(
                            c[1] <= low[0] + tol and c[2] >= high[0] - tol
                            for c in (left, right)):
                        out.append((left[0], low[0], right[0], high[0]))
    out.sort(key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))
    return out


def _size(box: Box) -> Tuple[float, float]:
    return box[2] - box[0], box[3] - box[1]


def _paper(w: float, h: float, off: float = 1.5
           ) -> Optional[Tuple[str, str]]:
    """The sheet of this size, and which way it is turned."""
    for name in dwg.SHEET_ORDER:
        wide, tall = dwg.SHEET_SIZES[name]
        if abs(w - wide) <= off and abs(h - tall) <= off:
            return name, dwg.LANDSCAPE
        if abs(w - tall) <= off and abs(h - wide) <= off:
            return name, dwg.PORTRAIT
    return None


def _around(w: float, h: float) -> Optional[Tuple[str, str]]:
    """The smallest sheet a frame this big sits on with the margins a
    frame has, or None when it is the frame of no sheet."""
    best = None
    for name in dwg.SHEET_ORDER:
        for way in (dwg.LANDSCAPE, dwg.PORTRAIT):
            wide, tall = dwg.SHEET_SIZES[name]
            if way == dwg.PORTRAIT:
                wide, tall = tall, wide
            dx, dy = wide - w, tall - h
            room = 50.0 + 0.02 * wide
            if 4.0 <= dx <= room and 4.0 <= dy <= room:
                if best is None or dx + dy < best[0]:
                    best = (dx + dy, name, way)
    return best[1:] if best else None


def _odd(w: float, h: float) -> bool:
    """Whether both sides are those of sheets, if not of one sheet: two A3
    side by side, or a long one."""
    sides = {round(v) for name in dwg.SHEET_ORDER[:5]
             for v in dwg.SHEET_SIZES[name]}
    sides |= {k * side for side in (210, 297) for k in range(1, 9)}
    return all(any(abs(v - side) <= 1.0 for side in sides) for v in (w, h))


def _unit(space: Space, file: CadFile, boxes: List[Box]) -> float:
    """Millimetres to a unit of the space: what makes its frame that of a
    sheet of paper, asked in the order it is likely."""
    said = [u for u in (space.unit, file.unit) if u]
    order = said + [u for u in (1.0, 25.4, 10.0, 1000.0, 304.8)
                    if u not in said]
    for unit in order:
        for box in boxes[:6]:
            w, h = _size(box)
            if _paper(w * unit, h * unit):
                return unit
    for unit in said or [1.0]:
        for box in boxes[:6]:
            w, h = _size(box)
            if _odd(w * unit, h * unit):
                return unit
    for unit in order:
        for box in boxes[:6]:
            w, h = _size(box)
            if _around(w * unit, h * unit):
                return unit
    # a sheet drawn bigger, for a plot that makes it smaller again
    for unit in order:
        for times in (5.0, 10.0, 20.0, 25.0, 50.0, 100.0, 200.0):
            for box in boxes[:6]:
                w, h = _size(box)
                if _paper(w * unit / times, h * unit / times, 1.0):
                    return unit / times
    return said[0] if said else 1.0


# --------------------------------------------------------------------------
# the title block
# --------------------------------------------------------------------------

def _inside(box: Box, x: float, y: float, off: float = NEAR) -> bool:
    return box[0] - off <= x <= box[2] + off \
        and box[1] - off <= y <= box[3] + off


def _holds(box: Box, line: Segment, off: float = NEAR) -> bool:
    return _inside(box, line[0], line[1], off) \
        and _inside(box, line[2], line[3], off)


def _on_frame(line: Segment, frame: Box) -> bool:
    """Whether a line is one of the frame's own four."""
    for i, j in ((0, 2), (1, 3)):
        for at in (frame[i], frame[i + 2]):
            if abs(line[i] - at) <= NEAR and abs(line[j] - at) <= NEAR \
                    and abs(line[1 - i] - line[3 - i]) \
                    > 0.9 * (frame[3 - i] - frame[1 - i]):
                return True
    return False


def clusters(lines: List[Segment]) -> List[List[int]]:
    """Lines that touch or cross each other, by their number."""
    import numpy as np

    count = len(lines)
    parent = list(range(count))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    if not count:
        return []
    held = np.array([s[:4] for s in lines], dtype=float)
    a, b = held[:, :2], held[:, 2:]
    low, high = np.minimum(a, b) - NEAR, np.maximum(a, b) + NEAR
    for i in range(count):
        # those whose boxes meet, then those that truly come near
        near = np.nonzero(np.all(low[i + 1:] <= high[i], axis=1)
                          & np.all(high[i + 1:] >= low[i], axis=1))[0] + i + 1
        if not len(near):
            continue
        d = b[i] - a[i]
        long = math.hypot(*d) or 1e-9
        n = np.array((-d[1], d[0])) / long
        sa = (a[near] - a[i]) @ n
        sb = (b[near] - a[i]) @ n
        e = b[near] - a[near]
        el = np.maximum(np.hypot(e[:, 0], e[:, 1]), 1e-9)
        m = np.stack((-e[:, 1], e[:, 0]), axis=1) / el[:, None]
        ta = np.sum((a[i] - a[near]) * m, axis=1)
        tb = np.sum((b[i] - a[near]) * m, axis=1)
        meet = ((np.minimum(sa, sb) <= NEAR) & (np.maximum(sa, sb) >= -NEAR)
                & (np.minimum(ta, tb) <= NEAR)
                & (np.maximum(ta, tb) >= -NEAR))
        for j in near[meet]:
            p, q = root(i), root(int(j))
            if p != q:
                parent[q] = p
    groups: Dict[int, List[int]] = {}
    for i in range(count):
        groups.setdefault(root(i), []).append(i)
    return list(groups.values())


def _bounds(lines: List[Segment]) -> Box:
    return (min(min(s[0], s[2]) for s in lines),
            min(min(s[1], s[3]) for s in lines),
            max(max(s[0], s[2]) for s in lines),
            max(max(s[1], s[3]) for s in lines))


def _merged(boxes: List[Box]) -> List[Box]:
    """Boxes that lie over each other made one, until none do."""
    out = list(boxes)
    again = True
    while again:
        again = False
        for i in range(len(out)):
            for j in range(i + 1, len(out)):
                p, q = out[i], out[j]
                if p[0] <= q[2] + NEAR and q[0] <= p[2] + NEAR \
                        and p[1] <= q[3] + NEAR and q[1] <= p[3] + NEAR:
                    out[i] = (min(p[0], q[0]), min(p[1], q[1]),
                              max(p[2], q[2]), max(p[3], q[3]))
                    del out[j]
                    again = True
                    break
            if again:
                break
    return out


def _tables(flat: Flat, frame: Box) -> List[Box]:
    """Where lines hang together inside the frame, and touch its edge."""
    loose = [s for s in flat.lines
             if _holds(frame, s) and not _on_frame(s, frame)
             and math.hypot(s[2] - s[0], s[3] - s[1]) > 2.0]
    loose.sort(key=lambda s: -math.hypot(s[2] - s[0], s[3] - s[1]))
    loose = loose[:MAX_JOINED]
    w, h = _size(frame)
    out = []
    for group in clusters(loose):
        box = _bounds([loose[i] for i in group])
        bw, bh = _size(box)
        edge = (box[0] - frame[0] <= 1.0 or box[1] - frame[1] <= 1.0
                or frame[2] - box[2] <= 1.0 or frame[3] - box[3] <= 1.0)
        # one that is most of the sheet is what is drawn on it
        if edge and len(group) > 1 and bw * bh < 0.6 * w * h \
                and bw > 3.0 and bh > 3.0:
            out.append(box)
    return _merged(out)


def _reach(text: Text) -> Box:
    """About where a text is, its letters' width guessed."""
    wide = len(text.text) * text.height * 0.7
    back = {"centre": wide / 2.0, "right": wide}.get(text.align, 0.0)
    a = math.radians(text.turn)
    c, s = math.cos(a), math.sin(a)
    at = [(text.x + c * u - s * v, text.y + s * u + c * v)
          for u in (-back, wide - back) for v in (0.0, text.height)]
    return (min(p[0] for p in at), min(p[1] for p in at),
            max(p[0] for p in at), max(p[1] for p in at))


def _apart(p: Box, q: Box) -> float:
    """How far two boxes are from each other, the longer way."""
    return max(p[0] - q[2], q[0] - p[2], p[1] - q[3], q[1] - p[3], 0.0)


def _in_corner(box: Box, frame: Box) -> bool:
    return box[0] >= frame[2] - CORNER[0] and box[3] <= frame[1] + CORNER[1] \
        and _inside(frame, box[0], box[1]) and _inside(frame, box[2], box[3])


def _grown(box: Box, others: List[Box]) -> Box:
    """A box with all that is close to it, and close to that."""
    rest = list(others)
    again = True
    while again:
        again = False
        for other in rest[:]:
            if _apart(box, other) <= CLOSE:
                box = (min(box[0], other[0]), min(box[1], other[1]),
                       max(box[2], other[2]), max(box[3], other[3]))
                rest.remove(other)
                again = True
    return box


def _loose_block(flat: Flat, frame: Box) -> Optional[Box]:
    """A title block whose rules meet neither each other nor the frame:
    the level and upright lines and the words near each other in the
    bottom right corner."""
    rules = []
    for s in flat.lines:
        level = abs(s[1] - s[3]) <= NEAR or abs(s[0] - s[2]) <= NEAR
        box = _bounds([s])
        if not level or _on_frame(s, frame) or not _in_corner(box, frame):
            continue
        # a short one that starts on the frame marks the sheet's middle
        edge = min(box[0] - frame[0], box[1] - frame[1],
                   frame[2] - box[2], frame[3] - box[3])
        if edge <= 1.0 and math.hypot(s[2] - s[0], s[3] - s[1]) <= 20.5:
            continue
        rules.append(box)
    words = [_reach(t) for t in flat.texts if t.text or t.tag]
    words = [b for b in words if _in_corner(b, frame)]
    if len(rules) > MAX_JOINED or len(words) > MAX_JOINED:
        return None
    corner = (frame[2] - 2.0 * CLOSE, frame[1], frame[2],
              frame[1] + 2.0 * CLOSE)
    near = [b for b in rules if _apart(b, corner) <= 0.0]
    if not near:
        return None
    box = _grown(near[0], rules + words)
    held = [sum(1 for b in some if _overlap(b, box) > 0
                or _inside(box, b[0], b[1])) for some in (rules, words)]
    return box if held[0] >= 2 and held[1] >= 2 else None


def _score(box: Box, frame: Box, texts: List[Text]) -> float:
    """How much a table looks like the title block: words in it, and
    nearness to the corner a title block is in."""
    w, h = _size(frame)
    words = sum(3 if t.tag else 1 for t in texts if _inside(box, t.x, t.y))
    off = (frame[2] - box[2]) / w + (box[1] - frame[1]) / h
    return min(words, 30) + (25.0 if off < 0.01 else 10.0 * (1.0 - off))


# --------------------------------------------------------------------------
# all of it
# --------------------------------------------------------------------------

def _scaled(flat: Flat, unit: float) -> Flat:
    return Flat(
        [(s[0] * unit, s[1] * unit, s[2] * unit, s[3] * unit, s[4])
         for s in flat.lines],
        [Text(t.x * unit, t.y * unit, t.height * unit, t.text, t.align,
              t.turn, t.bold, t.tag, t.fixed) for t in flat.texts],
        [tuple(v * unit for v in f) for f in flat.fills])


def _title_insert(file: CadFile, space: Space, unit: float,
                  frame: Optional[Box]) -> Optional[Box]:
    """Where the block stands that is the title block by its name or by
    its attributes, when one is and is not the whole sheet."""
    best = None
    beside: List[Box] = []
    for e in space.block.entities:
        if e.kind != "insert":
            continue
        name = e.data["block"]
        flat = _scaled(cadfile.flatten(file, [e]), unit)
        box = flat.bounds()
        if box is None or not flat.lines:
            continue
        score = sum(1 for t in flat.texts if t.tag) \
            + (20 if _TITLED.search(name) else 0)
        if frame is not None:
            w, h = _size(frame)
            bw, bh = _size(box)
            if bw * bh > 0.6 * w * h or not _inside(
                    frame, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2):
                continue
            if _in_corner(box, frame):
                beside.append(box)
        if score >= 2 and (best is None or score > best[0]):
            best = (score, _bounds(flat.lines))
    if best is None:
        return None
    # one made of several blocks side by side is all of them
    return _grown(best[1], beside) \
        if frame is not None and _in_corner(best[1], frame) else best[1]


def _tidy(text: str) -> str:
    """A name for a property out of an attribute's."""
    return re.sub(r"[<>:]", "", text).strip()[:60]


def _field(text: Text, x: float, y: float, found: Found
           ) -> Optional["dwg.TextField"]:
    """One text as a title block's field, its name looked up."""
    out = dwg.TextField(
        text.tag or "text", dwg.STATIC, text.text, x=round(x, 4),
        y=round(y, 4), height=round(text.height, 3), bold=text.bold,
        align=text.align, turn=round(text.turn, 3) % 360.0)
    # a placeholder typed as words, <TITLE>, is as good as an attribute
    typed = re.fullmatch(r"<([^<>]{1,60})>", text.text)
    name = _tidy(text.tag or (typed.group(1) if typed else ""))
    if not name or text.fixed:
        return out if text.text else None
    key = property_for(name)
    if not key and not text.tag:
        return out
    if key == "Sheet.Number":
        both = re.fullmatch(r"\s*\d+\s*(/|[^\W\d]{1,4})\s*\d+\s*", text.text)
        if both:
            out.text = "<Sheet.Number> %s <Sheet.Count>" % both.group(1)
            for one in ("Sheet.Number", "Sheet.Count"):
                if one not in found.tied:
                    found.tied.append(one)
            return out
    out.kind = dwg.PROPERTY
    if key:
        out.text = key
        if key not in found.tied:
            found.tied.append(key)
        if key in _LASTING and text.text and not typed:
            found.document.properties[key.split(".", 1)[1]] = text.text
    else:
        out.text = "Drawing." + name
        # what it says now stands there until it is answered
        out.value = text.text
        if name not in found.asked:
            found.asked.append(name)
            found.document.properties.setdefault(name, "")
    return out


def _spaces(file: CadFile) -> List[Space]:
    """Where to look, in order: the sheets, then model space."""
    sheets = sorted((s for s in file.spaces if s.paper),
                    key=lambda s: s.order)
    return sheets + [s for s in file.spaces if not s.paper]


def read(path: str) -> Found:
    """The border and title block a DWG or DXF holds, on a sheet of its
    size. Raises ``CadError`` with what to tell the user."""
    file = cadfile.read(path)
    best = None
    for space in _spaces(file):
        flat = cadfile.flatten(file, space.block.entities)
        if len(flat.lines) < 4:
            continue
        boxes = rectangles(flat.lines)
        unit = _unit(space, file, boxes)
        flat = _scaled(flat, unit)
        boxes = [tuple(v * unit for v in box) for box in boxes]
        good = any(_paper(*_size(b)) or _odd(*_size(b))
                   or _around(*_size(b)) for b in boxes[:6])
        if best is None or (good and not best[0]):
            best = (good, space, flat, boxes, unit)
        if good:
            break
    if best is None:
        raise CadError("there is no border and no title block in it")
    good, space, flat, boxes, unit = best
    return _made(path, file, space, flat, boxes if good else [], unit)


def _made(path: str, file: CadFile, space: Space, flat: Flat,
          boxes: List[Box], unit: float) -> Found:
    name = os.path.splitext(os.path.basename(path))[0]
    document = dwg.DrawingDocument()
    found = Found(document)
    # whoever draws on it is the author, not who brought it in
    document.properties["Author"] = ""

    edge = None                 # the paper, when its edge is drawn
    frame: Optional[Box] = None
    size = None
    whole = flat
    if boxes:
        for box in boxes[:6]:
            size = _paper(*_size(box))
            if size:
                edge = box
                break
        edge = edge or next((b for b in boxes[:6] if _odd(*_size(b))), None)
        # two sheets drawn on one: the upper left one with words on it
        outer = _one_of(edge or boxes[0], boxes, flat)
        edge = outer if edge else None
        boxes = [b for b in boxes if _inside(outer, b[0], b[1])
                 and _inside(outer, b[2], b[3])]
        biggest = _size(edge or boxes[0])
        # the frame is the innermost that is still about the whole sheet
        for box in boxes:
            w, h = _size(box)
            if box != edge and w > 0.8 * biggest[0] and h > 0.8 * biggest[1]:
                frame = box
        if edge is None:
            edge, size = _edge(boxes[0], space, unit)
        frame = frame or edge
        flat = Flat([s for s in flat.lines if _holds(edge, s)],
                    [t for t in flat.texts if _inside(edge, t.x, t.y)],
                    [f for f in flat.fills if _inside(edge, f[0], f[1])])

    table = _title_insert(file, space, unit, frame)
    if frame is None:
        # a title block by itself: all there is
        box = table or _bounds(flat.lines)
        w, h = _size(box)
        if not (20.0 <= w <= 450.0 and 5.0 <= h <= 300.0) \
                or not flat.texts:
            raise CadError("no border of a known sheet size and no title "
                           "block was found in it")
        sheet = document.add_sheet("A3" if w <= 390.0 else "A2")
        frame = (box[2] - 1e5, box[1], box[2], box[1] + 1e5)
        tables: List[Box] = []
    else:
        sheet = document.add_sheet(
            size[0] if size else "Custom",
            size[1] if size else dwg.LANDSCAPE)
        if not size:
            sheet.custom = [round(v, 3) for v in _size(edge)]
        tables = _tables(flat, frame)
        if table is not None:
            # the block, and what was drawn on to it
            tables = _merged(tables + [table])
            box = max(tables, key=lambda b: _overlap(b, table))
        elif tables:
            box = max(tables, key=lambda b: _score(b, frame, flat.texts))
        else:
            box = None
        if table is None and (box is None or not _worded(box, flat)
                              or not _apart(box, (frame[2], frame[1],
                                                  frame[2], frame[1])) < 1.0):
            loose = _loose_block(flat, frame)
            if loose is not None:
                tables = [t for t in tables if _overlap(t, loose) <= 0]
                box = loose
    sheet.name = "Sheet1"
    if sheet.size in dwg.SHEET_ORDER[5:]:
        document.standard = "ANSI"          # a sheet in inches

    taken = _fill_block(document, sheet, name, flat, box, frame, found)
    if edge is not None:
        taken += _fill_border(document, sheet, name, flat, box, frame, edge,
                              tables)
    total = len(whole.lines) + len(whole.texts) + len(whole.fills)
    found.left_out = max(0, total - taken)
    if box is None and edge is not None and not document.borders[
            sheet.border].lines:
        raise CadError("there is a frame in it and nothing else")
    return found


def _worded(box: Box, flat: Flat) -> bool:
    return any(_inside(box, t.x, t.y) for t in flat.texts)


def _one_of(chosen: Box, boxes: List[Box], flat: Flat) -> Box:
    """Of the sheets as big as this one and beside it, the one to take."""
    w, h = _size(chosen)
    alike = [chosen] + [
        b for b in boxes if _overlap(b, chosen) <= 0
        and abs(_size(b)[0] - w) <= 1.0 and abs(_size(b)[1] - h) <= 1.0]
    alike.sort(key=lambda b: (not _worded(b, flat), -round(b[3]),
                              round(b[0])))
    return alike[0]


def _overlap(p: Box, q: Box) -> float:
    return max(0.0, min(p[2], q[2]) - max(p[0], q[0])) \
        * max(0.0, min(p[3], q[3]) - max(p[1], q[1]))


def _edge(outer: Box, space: Space, unit: float
          ) -> Tuple[Box, Optional[Tuple[str, str]]]:
    """Where the paper is when its edge is not drawn: as the sheet's own
    setup says, else the smallest sheet the frame fits on, the same margin
    under, over and right of it."""
    w, h = _size(outer)
    if space.size:
        pw, ph = space.size
        x, y = space.corner[0] * unit, space.corner[1] * unit
        if _inside((x, y, x + pw, y + ph), outer[0], outer[1], 1.0) \
                and _inside((x, y, x + pw, y + ph), outer[2], outer[3],
                            1.0) and w > 0.7 * pw and h > 0.7 * ph:
            size = _paper(pw, ph)
            return (x, y, x + pw, y + ph), size
    size = _around(w, h)
    if size is None:
        return outer, None
    wide, tall = dwg.SHEET_SIZES[size[0]]
    if size[1] == dwg.PORTRAIT:
        wide, tall = tall, wide
    low = (tall - h) / 2.0
    right = min(low, (wide - w) / 2.0) if wide - w < 2.0 * low else low
    x = outer[2] + right - wide
    return (x, outer[1] - low, x + wide, outer[1] - low + tall), size


def _fill_block(document, sheet, name: str, flat: Flat, box: Optional[Box],
                frame: Box, found: Found) -> int:
    """The title block, measured from the frame's bottom right corner, as
    that is where it hangs. How many things went into it."""
    document.title_blocks = {}
    if box is None:
        sheet.title_block = ""
        return 0
    x0, y0 = min(box[0], frame[2]), frame[1]
    block = dwg.TitleBlock(name=name, width=round(frame[2] - x0, 4),
                           height=round(box[3] - y0, 4))
    taken = 0
    for s in flat.lines:
        if _holds(box, s) and not _on_frame(s, frame):
            line = [round(s[0] - x0, 4), round(s[1] - y0, 4),
                    round(s[2] - x0, 4), round(s[3] - y0, 4)]
            block.lines.append(line + ([s[4]] if s[4] > 0 else []))
            taken += 1
    if taken > MAX_LINES:
        raise CadError("the title block in it is drawn with %d lines, more "
                       "than InventCraft takes. A logo is often the reason: "
                       "leave it out, and add it here as a picture" % taken)
    for f in flat.fills:
        if _inside(box, f[0], f[1]) and _inside(box, f[0] + f[2],
                                                f[1] + f[3]):
            block.fills.append([round(f[0] - x0, 4), round(f[1] - y0, 4),
                                round(f[2], 4), round(f[3], 4), "#000000"])
            taken += 1
    seen = set()
    for text in flat.texts:
        if not _inside(box, text.x, text.y):
            continue
        taken += 1
        key = property_for(_tidy(text.tag)) if text.tag else ""
        # the lines of one attribute are one value here
        if key and (text.tag, round(text.x, 2)) in seen:
            continue
        seen.add((text.tag, round(text.x, 2)))
        made = _field(text, text.x - x0, text.y - y0, found)
        if made is not None:
            block.fields.append(made)
    document.title_blocks[name] = block
    sheet.title_block = name
    return taken


def _fill_border(document, sheet, name: str, flat: Flat,
                 box: Optional[Box], frame: Box, edge: Box,
                 tables: List[Box]) -> int:
    """The frame, and what belongs to it: what is drawn between it and the
    paper's edge, and tables hung on it beside the title block."""
    w, h = _size(edge)
    border = dwg.Border(name=name, zones=False)
    border.margins = [round(v, 4) for v in (
        frame[0] - edge[0], frame[1] - edge[1], edge[2] - frame[2],
        edge[3] - frame[3])]
    border.size = [round(w, 4), round(h, 4)]
    others = [t for t in tables if box is None or _overlap(t, box) <= 0]
    within = (frame[0] + NEAR, frame[1] + NEAR, frame[2] - NEAR,
              frame[3] - NEAR)

    def belongs(x: float, y: float) -> bool:
        if not _inside(edge, x, y):
            return False
        return not _inside(within, x, y, 0.0) \
            or any(_inside(t, x, y) for t in others)

    taken = 0
    for s in flat.lines:
        in_block = box is not None and _holds(box, s) \
            and not _on_frame(s, frame)
        if in_block:
            continue
        if _on_frame(s, edge) and edge != frame:
            taken += 1                  # the sheet has its own edge
            continue
        # a mark for the middle reaches in from the edge a little
        short = math.hypot(s[2] - s[0], s[3] - s[1]) < 30.0
        ends = (belongs(s[0], s[1]), belongs(s[2], s[3]))
        if all(ends) and not _crosses(s, within, others) \
                or (short and any(ends)):
            border.lines.append(
                [round(s[0] - edge[0], 4), round(s[1] - edge[1], 4),
                 round(s[2] - edge[0], 4), round(s[3] - edge[1], 4)]
                + ([s[4]] if s[4] > 0 else []))
            taken += 1
    for t in flat.texts:
        if box is not None and _inside(box, t.x, t.y):
            continue
        if t.text and belongs(t.x, t.y):
            border.texts.append(dwg.TextField(
                "text", dwg.STATIC, t.text, x=round(t.x - edge[0], 4),
                y=round(t.y - edge[1], 4), height=round(t.height, 3),
                bold=t.bold, align=t.align, turn=round(t.turn, 3) % 360.0))
            taken += 1
    if len(border.lines) > MAX_LINES:
        raise CadError("the border in it is drawn with too many lines")
    document.borders = {name: border}
    sheet.border = name
    return taken


def _crosses(s: Segment, within: Box, others: List[Box]) -> bool:
    """Whether a line with both ends on the border goes over the sheet, as
    a line somebody drew across it does."""
    x, y = (s[0] + s[2]) / 2.0, (s[1] + s[3]) / 2.0
    return _inside(within, x, y, 0.0) \
        and not any(_inside(t, x, y) for t in others)
