"""What is drawn in a DWG or DXF, in one form for both.

A file is blocks, each a list of entities, and spaces: model space and the
sheets, which are blocks too. ``read`` opens either kind; core.dwgread
reads the DWG, the DXF is read here. Text is given as plain words, its
formatting codes taken out, and everything is in the file's own units.

These files come from strangers. Every size is held to a bound before it is
believed, and a file that is broken, or is no drawing at all, is refused
with a sentence: ``CadError``.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

Point = Tuple[float, float]
Segment = Tuple[float, float, float, float, float]

MAX_FILE = 200 * 1024 * 1024        # bytes of a file taken on at all
MAX_ENTITIES = 400000               # in one file
MAX_PIECES = 200000                 # lines one sheet may come to
MAX_POINTS = 20000                  # of one polyline or spline
MAX_TEXT = 4000                     # letters of one text
MAX_DEPTH = 8                       # blocks within blocks
FAR = 1.0e7                         # no sheet is this big

# $INSUNITS to millimetres; 0 says nothing
UNITS = {1: 25.4, 2: 304.8, 4: 1.0, 5: 10.0, 6: 1000.0, 14: 100.0}


class CadError(ValueError):
    """Why a file could not be read, in words for whoever picked it."""


@dataclass
class Text:
    """A text by the left, middle or right of its first line's foot."""

    x: float
    y: float
    height: float
    text: str
    align: str = "left"
    turn: float = 0.0
    bold: bool = False
    tag: str = ""               # the attribute it is, "" for plain text
    fixed: bool = False         # an attribute that never changes


@dataclass
class Entity:
    """One thing drawn. ``kind`` is line, poly, circle, arc, ellipse,
    spline, text, solid, insert or view; ``data`` what that kind needs."""

    kind: str
    layer: str = "0"
    width: float = 0.0          # of the pen, in millimetres; 0 as the layer
    data: Dict[str, Any] = field(default_factory=dict)


@dataclass
class Block:
    name: str = ""
    base: Point = (0.0, 0.0)
    entities: List[Entity] = field(default_factory=list)


@dataclass
class Space:
    """Model space, or one sheet of the file."""

    name: str
    block: Block
    paper: bool = False
    order: int = 0
    # the paper, in millimetres, and where its corner is in the sheet's
    # own units; no size when the file does not say
    size: Optional[Tuple[float, float]] = None
    corner: Point = (0.0, 0.0)
    unit: float = 0.0           # millimetres to a drawing unit; 0 unknown


@dataclass
class Layer:
    shown: bool = True
    width: float = 0.0


@dataclass
class CadFile:
    version: str = ""
    unit: float = 0.0
    blocks: Dict[str, Block] = field(default_factory=dict)
    spaces: List[Space] = field(default_factory=list)
    layers: Dict[str, Layer] = field(default_factory=dict)
    skipped: int = 0            # things in it that could not be read


# --------------------------------------------------------------------------
# text
# --------------------------------------------------------------------------

_SPECIAL = {"c": "\u2300", "d": "\u00b0", "p": "\u00b1", "%": "%"}


def plain_text(text: str) -> str:
    """A TEXT's words without its codes: %%c for a diameter, %%u for an
    underline, \\U+00B0 for a letter the file could not hold."""
    def code(match) -> str:
        what = match.group(1)
        if what.isdigit():
            number = int(what)
            return chr(number) if 32 <= number < 256 else ""
        return _SPECIAL.get(what.lower(), "")
    text = re.sub(r"%%(\d{3}|[a-zA-Z%])", code, text[:MAX_TEXT * 4])
    text = re.sub(r"\\U\+([0-9A-Fa-f]{4})",
                  lambda m: _letter(int(m.group(1), 16)), text)
    text = "".join(ch if ch == "\n" or ch >= " " else " " for ch in text)
    return text[:MAX_TEXT].strip()


def _letter(number: int) -> str:
    return "" if 0xD800 <= number < 0xE000 or number < 32 else chr(number)


def rich_text(text: str) -> Tuple[str, float, bool]:
    """An MTEXT's words, one line to a line, with what its codes say of the
    first of them: (words, height or 0, bold)."""
    text = re.sub(r"\\U\+([0-9A-Fa-f]{4})",
                  lambda m: _letter(int(m.group(1), 16)),
                  text[:MAX_TEXT * 4])
    out: List[str] = []
    height, bold = 0.0, False
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in "{}":
            i += 1
            continue
        if ch == "^" and i + 1 < n:         # ^I a tab, ^J a new line
            out.append("\n" if text[i + 1] == "J" else " ")
            i += 2
            continue
        if ch != "\\" or i + 1 >= n:
            out.append(ch)
            i += 1
            continue
        what = text[i + 1]
        i += 2
        if what in "PNX":
            out.append("\n")
        elif what == "~":
            out.append(" ")
        elif what in "\\{}":
            out.append(what)
        elif what in "fFHWQTCcApS":
            end = text.find(";", i)
            end = n if end < 0 else end
            value = text[i:end]
            i = end + 1
            if what == "S":                 # one over the other
                out.append(re.sub(r"[#^/]\s*", "/", value).strip("/"))
            elif what == "H" and not "".join(out).strip():
                found = re.match(r"([0-9.]+)(x?)", value)
                if found and not found.group(2):
                    height = _number(found.group(1))
            elif what in "fF" and not "".join(out).strip():
                bold = "|b1" in value
    # line by line: an empty one at the top moves the rest down
    words = "\n".join(plain_text(line)
                      for line in "".join(out)[:MAX_TEXT].split("\n"))
    return (words if words.strip() else ""), height, bold


def line_heights(raw: str, height: float) -> List[float]:
    """How tall each line of an MTEXT is: \\H sets a height or, with an x,
    changes the one before, to the end of its braces."""
    out, tall, now, kept = [], 0.0, height, []
    for code in re.finditer(r"\\H([0-9.]+)(x?);|\\([PNX])|\^J|(\n)"
                            r"|\\[fFWQTCcApS][^;]*;|\\.|([{}])"
                            r"|([^\\{}])", raw[:MAX_TEXT * 4]):
        if code.group(1):
            size = _number(code.group(1))
            size = size * now if code.group(2) else size
            now = size if 0.0 < size < FAR else now
        elif code.group(3) or code.group(4) or code.group(0) == "^J":
            out.append(tall or now)
            tall = 0.0
        elif code.group(5) == "{":
            kept.append(now)
        elif code.group(5):
            now = kept.pop() if kept else now
        elif (code.group(6) or "").strip():
            tall = max(tall, now)
    return out + [tall or now]


def _number(text: str, default: float = 0.0) -> float:
    try:
        value = float(text)
    except (TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


_ACROSS = {0: "left", 1: "centre", 2: "right", 3: "left", 4: "centre",
           5: "left"}


def text_entity(layer: str, at: Point, to: Point, height: float, words: str,
                across: int = 0, up: int = 0, turn: float = 0.0,
                tag: str = "", fixed: bool = False, hidden: bool = False
                ) -> Optional[Entity]:
    """A TEXT, ATTDEF or ATTRIB: ``at`` its foot, ``to`` the point it is
    lined up on when ``across`` or ``up`` say so, ``turn`` in degrees."""
    words = plain_text(words).replace("\n", " ")
    if (not words and not tag) or hidden or not 0.0 < height < FAR:
        return None
    x, y = at
    if across in (1, 2, 4) or (up and across not in (3, 5)):
        x, y = to
        drop = 0.0
        if up == 3:
            drop = height
        elif up == 2 or across == 4:
            drop = height / 2.0
        elif up == 1:
            drop = -height * 0.3
        a = math.radians(turn)
        x, y = x + math.sin(a) * drop, y - math.cos(a) * drop
    return Entity("text", layer, data={"texts": [Text(
        x, y, height, words, _ACROSS.get(across, "left"), turn, False, tag,
        fixed)]})


def mtext_entity(layer: str, at: Point, height: float, raw: str,
                 attach: int = 1, turn: float = 0.0, wide: float = 0.0,
                 spacing: float = 1.0) -> Optional[Entity]:
    """An MTEXT as one text a line, each by its own foot."""
    words, own, bold = rich_text(raw)
    given = line_heights(raw, height)
    height = own or height
    if not words or not 0.0 < height < FAR:
        return None
    attach = attach if 1 <= attach <= 9 else 1
    align = ("left", "centre", "right")[(attach - 1) % 3]
    said = words.split("\n")
    sizes = given if len(given) == len(said) else [height] * len(said)
    lines: List[Tuple[str, float]] = []
    for line, size in zip(said, sizes):
        lines.extend((part, size) for part in _wrapped(line, size, wide))
    while lines and not lines[-1][0]:
        lines.pop()
    if not lines or len(lines) > 400:
        return None
    spread = spacing if 0.25 <= spacing <= 4.0 else 1.0
    # from foot to foot five thirds of the height; between lines of two
    # heights a third of the upper and four of the lower
    feet = [lines[0][1]]
    for (_up, above), (_low, below) in zip(lines, lines[1:]):
        feet.append(feet[-1] + (above + 4.0 * below) / 3.0 * spread)
    tall = feet[-1]
    top = {0: 0.0, 1: tall / 2.0, 2: tall}[(attach - 1) // 3]
    a = math.radians(turn)
    texts = []
    for (line, size), foot in zip(lines, feet):
        if line:
            down = foot - top
            texts.append(Text(at[0] + math.sin(a) * down,
                              at[1] - math.cos(a) * down, size, line,
                              align, turn, bold))
    return Entity("text", layer, data={"texts": texts})


def _wrapped(line: str, height: float, wide: float) -> List[str]:
    """A line broken where its box is full, by the width letters have."""
    room = int(wide / (height * 0.7)) if wide > 0 else 0
    if room < 4 or len(line) <= room * 1.15:
        return [line]
    out, held = [], ""
    for word in line.split(" "):
        if held and len(held) + 1 + len(word) > room:
            out.append(held)
            held = word
        else:
            held = (held + " " + word) if held else word
    return out + [held]


# --------------------------------------------------------------------------
# curves as short straight pieces
# --------------------------------------------------------------------------

def arc_points(cx: float, cy: float, r: float, a0: float, a1: float,
               step: float = 10.0) -> List[Point]:
    """Points on an arc, anticlockwise from a0 to a1, both in degrees."""
    a0, a1 = a0 % 360.0, a1 % 360.0
    if a1 <= a0 + 1e-9:
        a1 += 360.0
    n = max(2, int(math.ceil((a1 - a0) / step)))
    return [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
             cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n)))
            for i in range(n + 1)]


def _bulged(a: Point, b: Point, bulge: float) -> List[Point]:
    """From a to b by the arc a polyline's bulge makes, without a."""
    chord = math.hypot(b[0] - a[0], b[1] - a[1])
    if abs(bulge) < 1e-6 or chord < 1e-12 or abs(bulge) > 1e4:
        return [b]
    sweep = 4.0 * math.atan(bulge)
    # the centre is off the chord's middle by this share of it
    off = (1.0 - bulge * bulge) / (4.0 * bulge)
    cx = (a[0] + b[0]) / 2.0 - (b[1] - a[1]) * off
    cy = (a[1] + b[1]) / 2.0 + (b[0] - a[0]) * off
    start = math.atan2(a[1] - cy, a[0] - cx)
    r = math.hypot(a[0] - cx, a[1] - cy)
    n = max(2, int(math.ceil(abs(math.degrees(sweep)) / 10.0)))
    return [(cx + r * math.cos(start + sweep * i / n),
             cy + r * math.sin(start + sweep * i / n))
            for i in range(1, n)] + [b]


def _spline(data: Dict[str, Any]) -> List[Point]:
    """A spline through its fit points, else by its control points."""
    fit = data.get("fit") or []
    if len(fit) >= 2:
        return list(fit)
    ctrl, knots = data.get("ctrl") or [], data.get("knots") or []
    degree = int(data.get("degree", 3))
    weights = data.get("weights") or []
    n = len(ctrl)
    if n < 2 or not 1 <= degree <= 10 or len(knots) != n + degree + 1 \
            or any(b < a for a, b in zip(knots, knots[1:])):
        return list(ctrl)
    if len(weights) != n or min(weights) <= 0:
        weights = [1.0] * n
    lo, hi = knots[degree], knots[n]
    if hi <= lo:
        return list(ctrl)
    count = min(400, max(8, 6 * n))
    out, span = [], degree
    for i in range(count + 1):
        t = lo + (hi - lo) * i / count
        while span < n - 1 and t >= knots[span + 1]:
            span += 1
        held = [[ctrl[j][0] * weights[j], ctrl[j][1] * weights[j],
                 weights[j]] for j in range(span - degree, span + 1)]
        for r in range(1, degree + 1):
            for j in range(degree, r - 1, -1):
                k = j + span - degree
                room = knots[k + degree - r + 1] - knots[k]
                share = (t - knots[k]) / room if room > 0 else 0.0
                held[j] = [(1 - share) * held[j - 1][m] + share * held[j][m]
                           for m in range(3)]
        x, y, w = held[degree]
        if w > 0:
            out.append((x / w, y / w))
    return out


def outline(entity: Entity) -> List[Point]:
    """What an entity draws, as the points of one run of straight pieces."""
    d = entity.data
    kind = entity.kind
    if kind == "line":
        return [d["a"], d["b"]]
    if kind == "circle":
        return arc_points(d["c"][0], d["c"][1], d["r"], 0.0, 360.0)
    if kind == "arc":
        return arc_points(d["c"][0], d["c"][1], d["r"], d["a0"], d["a1"])
    if kind == "ellipse":
        (cx, cy), (mx, my), ratio = d["c"], d["axis"], d["ratio"]
        t0, t1 = d["t0"], d["t1"]
        if t1 <= t0 + 1e-9:
            t1 += 2.0 * math.pi
        n = max(4, min(72, int(math.ceil((t1 - t0) / math.radians(10.0)))))
        out = []
        for i in range(n + 1):
            t = t0 + (t1 - t0) * i / n
            c, s = math.cos(t), math.sin(t) * ratio
            out.append((cx + mx * c - my * s, cy + my * c + mx * s))
        return out
    if kind == "poly":
        pts = d["points"]
        if len(pts) < 2:
            return []
        out = [pts[0][0]]
        runs = list(zip(pts, pts[1:]))
        if d.get("closed"):
            runs.append((pts[-1], pts[0]))
        for (a, bulge), (b, _next) in runs:
            out.extend(_bulged(a, b, bulge))
        return out
    if kind == "spline":
        return _spline(d)
    return []


# --------------------------------------------------------------------------
# a block laid flat
# --------------------------------------------------------------------------

Matrix = Tuple[float, float, float, float, float, float]
SAME: Matrix = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def moved(m: Matrix, p: Point) -> Point:
    return (m[0] * p[0] + m[2] * p[1] + m[4],
            m[1] * p[0] + m[3] * p[1] + m[5])


def joined(m: Matrix, n: Matrix) -> Matrix:
    """First ``n``, then ``m``."""
    return (m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
            m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
            m[0] * n[4] + m[2] * n[5] + m[4],
            m[1] * n[4] + m[3] * n[5] + m[5])


def placed(insert: Entity, block: Block) -> Matrix:
    """Where an insert puts its block."""
    d = insert.data
    a = math.radians(d.get("turn", 0.0))
    sx, sy = d.get("scale", (1.0, 1.0))
    c, s = math.cos(a), math.sin(a)
    at: Matrix = (c * sx, s * sx, -s * sy, c * sy, d["at"][0], d["at"][1])
    out = joined(at, (1.0, 0.0, 0.0, 1.0, -block.base[0], -block.base[1]))
    if d.get("mirrored"):
        out = joined((-1.0, 0.0, 0.0, 1.0, 0.0, 0.0), out)
    return out


@dataclass
class Flat:
    """Straight pieces and texts, nothing nested any more."""

    lines: List[Segment] = field(default_factory=list)
    texts: List[Text] = field(default_factory=list)
    fills: List[Tuple[float, float, float, float]] = field(
        default_factory=list)

    def bounds(self) -> Optional[Tuple[float, float, float, float]]:
        xs = [v for s in self.lines for v in (s[0], s[2])] \
            + [t.x for t in self.texts] \
            + [v for f in self.fills for v in (f[0], f[0] + f[2])]
        ys = [v for s in self.lines for v in (s[1], s[3])] \
            + [t.y for t in self.texts] \
            + [v for f in self.fills for v in (f[1], f[1] + f[3])]
        return (min(xs), min(ys), max(xs), max(ys)) if xs else None

    def add(self, other: "Flat") -> None:
        self.lines += other.lines
        self.texts += other.texts
        self.fills += other.fills


def flatten(file: CadFile, entities, matrix: Matrix = SAME, depth: int = 0,
            layer: str = "", into: Optional[Flat] = None) -> Flat:
    """Entities laid flat: blocks opened up, curves broken into pieces,
    what its layer hides left out. An attribute's value stands for its
    definition; a definition nobody filled in stands for itself."""
    out = into if into is not None else Flat()
    for e in entities:
        # what is drawn on layer 0 in a block is on the insert's layer
        own = layer if layer and e.layer == "0" else e.layer
        held = file.layers.get(own)
        if (held is not None and not held.shown) \
                or own.lower() == "defpoints" or e.kind == "view":
            continue
        width = e.width or (held.width if held is not None else 0.0)
        if e.kind == "insert":
            block = file.blocks.get(e.data["block"])
            if block is None or depth >= MAX_DEPTH:
                continue
            at = placed(e, block)
            values = [t for a in e.data.get("attribs", ())
                      for t in a.data["texts"]]
            tags = {t.tag.upper() for t in values}
            inner = [x for x in block.entities if not (
                x.kind == "text" and x.data["texts"][0].tag
                and (x.data["texts"][0].tag.upper() in tags))]
            flatten(file, inner, joined(matrix, at), depth + 1, own, out)
            # an attribute is where it is on the sheet, not in the block
            flatten(file, e.data.get("attribs", ()), matrix, depth, own, out)
            continue
        if e.kind == "text":
            turned = math.degrees(math.atan2(matrix[1], matrix[0]))
            size = math.hypot(matrix[2], matrix[3])
            if not math.isfinite(size) or size <= 0:
                continue
            for t in e.data["texts"]:
                x, y = moved(matrix, (t.x, t.y))
                if abs(x) < FAR and abs(y) < FAR:
                    out.texts.append(Text(
                        x, y, t.height * size, t.text, t.align,
                        (t.turn + turned) % 360.0, t.bold, t.tag, t.fixed))
            continue
        if e.kind == "solid":
            pts = [moved(matrix, p) for p in e.data["points"]]
            if not all(abs(v) < FAR for p in pts for v in p):
                continue
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            box = (min(xs), min(ys), max(xs), max(ys))
            upright = all(min(abs(x - box[0]), abs(x - box[2])) < 1e-6
                          and min(abs(y - box[1]), abs(y - box[3])) < 1e-6
                          for x, y in pts)
            if upright and len(pts) == 4:
                out.fills.append((box[0], box[1], box[2] - box[0],
                                  box[3] - box[1]))
                continue
            run = pts + pts[:1]
        else:
            run = [moved(matrix, p) for p in outline(e)]
        if not all(abs(v) < FAR for p in run for v in p):
            continue
        for a, b in zip(run, run[1:]):
            if math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-9:
                out.lines.append((a[0], a[1], b[0], b[1], width))
        if len(out.lines) + len(out.texts) > MAX_PIECES:
            raise CadError("there is too much drawn in it to be a title "
                           "block: save the empty sheet as a file of its "
                           "own, and load that")
    return out


# --------------------------------------------------------------------------
# DXF
# --------------------------------------------------------------------------

def read(path: str) -> CadFile:
    """A DWG or DXF. What it is, is told by what is in it, not by how it
    is called."""
    name = os.path.basename(path)
    if path.lower().endswith(".idw"):
        raise CadError(IDW)
    size = os.path.getsize(path)
    if size > MAX_FILE:
        raise CadError("%s is %d MB, more than a title block can be"
                       % (name, size // (1024 * 1024)))
    with open(path, "rb") as handle:
        data = handle.read(size)
    if re.match(rb"(AC\d\.|MC|AC[12])", data[:6]):
        from . import dwgread
        return dwgread.read(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise CadError(IDW)
    if data.startswith(b"AutoCAD Binary DXF"):
        raise CadError("it is a binary DXF; save it as a DWG, or as a DXF "
                       "in text, and load that")
    try:
        return _read_dxf(data)
    except CadError:
        raise
    except (ValueError, IndexError, KeyError, OverflowError, TypeError,
            RecursionError) as exc:
        raise CadError("the DXF is broken and cannot be read") from exc


IDW = ("only Inventor opens an .idw. In Inventor, save the drawing as an "
       "Inventor Drawing of the type .dwg, and load that")

_CODEPAGES = re.compile(r"ansi_(\d{3,4})", re.I)


def _dxf_text(data: bytes) -> str:
    head = data[:20000].decode("latin-1")
    version = re.search(r"\$ACADVER\s+1\s+(AC\d+)", head)
    page = re.search(r"\$DWGCODEPAGE\s+3\s+(\S+)", head)
    if page is None or (version and version.group(1) >= "AC1021"):
        # UTF-8 from 2007 on, and where nothing else is said
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    found = _CODEPAGES.match(page.group(1)) if page else None
    try:
        return data.decode("cp" + (found.group(1) if found else "1252"),
                           errors="replace")
    except LookupError:
        return data.decode("cp1252", errors="replace")


Group = Tuple[int, str]


def _groups(text: str) -> Iterator[Group]:
    lines = re.split(r"\r\n|\r|\n", text)
    for i in range(0, len(lines) - 1, 2):
        code = lines[i].strip()
        if not code.lstrip("-").isdigit():
            if not code and not any(s.strip() for s in lines[i:i + 20]):
                return
            raise CadError("it is not a drawing InventCraft can read: "
                           "neither a DWG nor a DXF")
        # a text keeps the spaces before it; a number does not mind them
        yield int(code), lines[i + 1]


class _Record:
    """One thing in a DXF: its type and its groups."""

    __slots__ = ("kind", "groups", "parts")

    def __init__(self, kind: str) -> None:
        self.kind = kind
        self.groups: List[Group] = []
        self.parts: List["_Record"] = []

    def all(self, code: int) -> List[str]:
        return [v for c, v in self.groups if c == code]

    def text(self, code: int, default: str = "") -> str:
        return next((v for c, v in self.groups if c == code), default)

    def num(self, code: int, default: float = 0.0) -> float:
        for c, v in self.groups:
            if c == code:
                return _number(v.strip(), default)
        return default

    def whole(self, code: int, default: int = 0) -> int:
        value = self.num(code, float(default))
        return int(value) if abs(value) < 2 ** 31 else default

    def point(self, code: int) -> Point:
        return (self.num(code), self.num(code + 10))

    def name(self, code: int, default: str = "") -> str:
        return self.text(code, default).strip()

    def after(self, marker: str) -> "_Record":
        """Only what follows a subclass's name."""
        out = _Record(self.kind)
        inside = False
        for c, v in self.groups:
            if c == 100:
                inside = v.strip() == marker
            elif inside:
                out.groups.append((c, v))
        return out


_OWNS = {"POLYLINE": "VERTEX", "INSERT": "ATTRIB"}


def _records(groups: List[Group]) -> List[_Record]:
    """A section's things, a polyline's corners and an insert's attributes
    held by what they belong to."""
    out: List[_Record] = []
    now: Optional[_Record] = None
    owner: Optional[_Record] = None
    for code, value in groups:
        if code != 0:
            if now is not None:
                now.groups.append((code, value))
            continue
        now = _Record(value.strip().upper())
        if owner is not None and now.kind == _OWNS[owner.kind]:
            owner.parts.append(now)
            continue
        owner = now if now.kind in _OWNS else None
        if now.kind != "SEQEND":
            out.append(now)
        if len(out) > MAX_ENTITIES:
            raise CadError("there is far more in it than a title block")
    return out


def _dxf_entity(r: _Record, file: CadFile) -> Optional[Entity]:
    """One of the kinds a sheet is drawn with, None for any other."""
    layer = r.name(8, "0")
    weight = r.whole(370, -1)
    width = weight / 100.0 if 0 < weight <= 211 else 0.0
    if r.whole(60):
        return None
    flip = -1.0 if r.num(230, 1.0) < 0 else 1.0

    def at(code: int) -> Point:
        x, y = r.point(code)
        return (x * flip, y)

    kind = r.kind
    if kind == "LINE":
        return Entity("line", layer, width, {"a": r.point(10),
                                             "b": r.point(11)})
    if kind in ("CIRCLE", "ARC"):
        return round_entity(kind == "ARC", layer, width, r.point(10),
                            r.num(40), r.num(50), r.num(51), flip < 0)
    if kind == "ELLIPSE":
        return ellipse_entity(layer, width, r.point(10), r.point(11),
                              r.num(40, 1.0), r.num(41),
                              r.num(42, 2 * math.pi), flip < 0)
    if kind == "LWPOLYLINE":
        points: List[List[Any]] = []
        for code, value in r.groups:
            number = _number(value.strip()) if code in (10, 20, 42) else 0.0
            if code == 10:
                points.append([[number * flip, 0.0], 0.0])
            elif code == 20 and points:
                points[-1][0][1] = number
            elif code == 42 and points:
                points[-1][1] = number * flip
        return poly_entity(layer, width, [((p[0][0], p[0][1]), p[1])
                                          for p in points],
                           bool(r.whole(70) & 1))
    if kind == "POLYLINE":
        if r.whole(70) & (8 | 16 | 64):      # in space, or a mesh
            return None
        return poly_entity(layer, width, [
            ((v.num(10) * flip, v.num(20)), v.num(42) * flip)
            for v in r.parts if not v.whole(70) & 16], bool(r.whole(70) & 1))
    if kind == "SPLINE":
        data: Dict[str, Any] = {"degree": r.whole(71, 3), "ctrl": [],
                                "fit": [], "knots": [], "weights": []}
        for code, value in r.groups:
            number = _number(value.strip()) \
                if code in (10, 20, 11, 21, 40, 41) else 0.0
            if code in (10, 11):
                data["ctrl" if code == 10 else "fit"].append((number, 0.0))
            elif code in (20, 21):
                held = data["ctrl" if code == 20 else "fit"]
                if held:
                    held[-1] = (held[-1][0], number)
            elif code in (40, 41):
                data["knots" if code == 40 else "weights"].append(number)
        if max(len(data["ctrl"]), len(data["fit"])) > MAX_POINTS:
            return None
        return Entity("spline", layer, width, data)
    if kind in ("SOLID", "TRACE"):
        # the last two corners are the other way round
        return Entity("solid", layer, width,
                      {"points": [at(10), at(11), at(13), at(12)]})
    if kind in ("TEXT", "ATTRIB", "ATTDEF"):
        flags = r.whole(70) if kind != "TEXT" else 0
        # the definition's own words are its default value
        return text_entity(
            layer, at(10), at(11), r.num(40), r.text(1), r.whole(72),
            r.whole(73 if kind == "TEXT" else 74), r.num(50) * flip,
            r.name(2) if kind != "TEXT" else "", bool(flags & 2),
            bool(flags & 1))
    if kind == "MTEXT":
        turn = r.num(50)
        if any(c == 11 for c, _v in r.groups):
            x, y = r.point(11)
            turn = math.degrees(math.atan2(y, x))
        return mtext_entity(layer, r.point(10), r.num(40),
                            "".join(r.all(3)) + r.text(1), r.whole(71, 1),
                            turn, r.num(41), r.num(44, 1.0))
    if kind == "INSERT":
        attribs = [e for e in (_dxf_entity(p, file) for p in r.parts) if e]
        return Entity("insert", layer, width, {
            "block": r.name(2).upper(), "at": r.point(10),
            "scale": (r.num(41, 1.0), r.num(42, 1.0)), "turn": r.num(50),
            "mirrored": flip < 0, "attribs": attribs})
    if kind == "VIEWPORT":
        return Entity("view", layer, width, {})
    return None


def round_entity(arc: bool, layer: str, width: float, c: Point, r: float,
                 a0: float = 0.0, a1: float = 0.0, flipped: bool = False
                 ) -> Optional[Entity]:
    """A circle or an arc, its angles in degrees; ``flipped`` when it is
    seen from behind."""
    if not 0.0 < r < FAR:
        return None
    if flipped:
        c, a0, a1 = (-c[0], c[1]), 180.0 - a1, 180.0 - a0
    if not arc:
        return Entity("circle", layer, width, {"c": c, "r": r})
    return Entity("arc", layer, width, {"c": c, "r": r, "a0": a0, "a1": a1})


def ellipse_entity(layer: str, width: float, c: Point, axis: Point,
                   ratio: float, t0: float, t1: float,
                   flipped: bool = False) -> Optional[Entity]:
    if not 0.0 < math.hypot(*axis) < FAR or not 0.0 < abs(ratio) < 1e3 \
            or not abs(t0) < 100.0 or not abs(t1) < 100.0:
        return None
    return Entity("ellipse", layer, width, {
        "c": c, "axis": axis, "ratio": -ratio if flipped else ratio,
        "t0": t0, "t1": t1})


def poly_entity(layer: str, width: float, points, closed: bool
                ) -> Optional[Entity]:
    if not 2 <= len(points) <= MAX_POINTS:
        return None
    return Entity("poly", layer, width, {"points": points, "closed": closed})


def _read_dxf(data: bytes) -> CadFile:
    file = CadFile()
    sections: Dict[str, List[Group]] = {}
    now: Optional[List[Group]] = None
    started = False
    for code, value in _groups(_dxf_text(data)):
        word = value.strip()
        if code == 0 and word == "SECTION":
            started = True
            continue
        if code == 0 and word == "ENDSEC":
            now = None
            continue
        if started:
            started = False
            if code == 2:
                now = sections.setdefault(word.upper(), [])
                continue
        if now is not None:
            now.append((code, value))
    if "ENTITIES" not in sections and "BLOCKS" not in sections:
        raise CadError("it is not a drawing InventCraft can read: neither "
                       "a DWG nor a DXF")

    head = sections.get("HEADER", [])
    for i, (code, value) in enumerate(head[:-1]):
        if code == 9 and value.strip() == "$INSUNITS":
            file.unit = UNITS.get(int(_number(head[i + 1][1].strip())), 0.0)
        elif code == 9 and value.strip() == "$ACADVER":
            file.version = head[i + 1][1].strip()

    names: Dict[str, str] = {}              # a block record's handle
    for r in _records(sections.get("TABLES", [])):
        if r.kind == "LAYER":
            weight = r.whole(370, -3)
            file.layers[r.name(2)] = Layer(
                not (r.whole(70) & 1 or r.whole(62, 7) < 0
                     or r.whole(290, 1) == 0),
                weight / 100.0 if 0 < weight <= 211 else 0.0)
        elif r.kind == "BLOCK_RECORD":
            names[r.name(5).upper()] = r.name(2).upper()

    def add(block: Block, r: _Record) -> None:
        entity = _dxf_entity(r, file)
        if entity is not None:
            block.entities.append(entity)

    block: Optional[Block] = None
    for r in _records(sections.get("BLOCKS", [])):
        if r.kind == "BLOCK":
            block = Block(r.name(2), r.point(10))
            file.blocks[block.name.upper()] = block
        elif r.kind == "ENDBLK":
            block = None
        elif block is not None:
            add(block, r)

    model = file.blocks.setdefault("*MODEL_SPACE", Block("*Model_Space"))
    paper = file.blocks.setdefault("*PAPER_SPACE", Block("*Paper_Space"))
    for r in _records(sections.get("ENTITIES", [])):
        add(paper if r.whole(67) else model, r)

    file.spaces.append(Space("Model", model, unit=file.unit))
    laid = set()
    for r in _records(sections.get("OBJECTS", [])):
        if r.kind != "LAYOUT":
            continue
        plot, lay = r.after("AcDbPlotSettings"), r.after("AcDbLayout")
        where = names.get(lay.name(330).upper(), "")
        if where not in file.blocks or where == "*MODEL_SPACE":
            continue
        laid.add(where)
        file.spaces.append(paper_space(
            lay.name(1) or "Sheet", file.blocks[where], lay.whole(71),
            (plot.num(44), plot.num(45)), (plot.num(40), plot.num(41)),
            (plot.num(46), plot.num(47)), plot.whole(72, 1),
            plot.whole(73)))
    if "*PAPER_SPACE" not in laid and paper.entities:
        file.spaces.append(Space("Layout1", paper, True, 1))
    return file


def paper_space(name: str, block: Block, order: int, size: Point,
                margin: Point, origin: Point, units: int, turned: int
                ) -> Space:
    """A layout: its paper is given in millimetres and as it goes into the
    printer, its drawing in ``units``, 0 inches and 1 millimetres, from
    where the printer can start."""
    unit = 25.4 if units == 0 else 1.0
    w, h = size
    out = Space(name, block, True, order, unit=unit)
    if 20.0 < w < 20000.0 and 20.0 < h < 20000.0:
        across = turned in (1, 3)
        out.size = (h, w) if across else (w, h)
        if not across and all(abs(v) < 1000.0 for v in margin + origin):
            out.corner = (-(margin[0] + origin[0]) / unit,
                          -(margin[1] + origin[1]) / unit)
    return out
