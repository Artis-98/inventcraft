"""AutoCAD DWG, written here: no converter, nothing to install.

DWG is AutoCAD's own binary format. This writes the AutoCAD 2000 version
(AC1015), the last one before DWG pages got compressed, which every
AutoCAD since 2000 and every DWG viewer still opens. It carries what a
drawing or a flat pattern holds: lines, arcs, circles, ellipses, text and
polylines on named layers, in millimetres.

The layout of the file follows ACadSharp's DWG writer (MIT licence,
Copyright (c) 2021 Albert Domenech, https://github.com/DomCR/ACadSharp),
ported to Python and cut down to the objects InventCraft writes; the field
by field order is that of the Open Design Specification for .dwg files.

A file is, in order: a fixed header naming where each section is, the
auxiliary header, an empty preview, the header variables, the classes, the
objects themselves, the handle map that says where every object starts,
and two small trailing sections. Objects are bit packed: most numbers
take two flag bits and only as many bytes as they need, and each object
ends with its references to other objects as handles.
"""

from __future__ import annotations

import datetime
import math
import struct
import uuid
from typing import Dict, List, Optional, Sequence, Tuple

# handle reference codes
SOFT_OWNER = 2
HARD_OWNER = 3
SOFT_POINTER = 4
HARD_POINTER = 5

# object types fixed by the format
T_TEXT = 0x01
T_BLOCK = 0x04
T_ENDBLK = 0x05
T_ARC = 0x11
T_CIRCLE = 0x12
T_LINE = 0x13
T_SOLID = 0x1F
T_ELLIPSE = 0x23
T_DICTIONARY = 0x2A
T_BLOCK_CONTROL = 0x30
T_BLOCK_HEADER = 0x31
T_LAYER_CONTROL = 0x32
T_LAYER = 0x33
T_STYLE_CONTROL = 0x34
T_STYLE = 0x35
T_LTYPE_CONTROL = 0x38
T_LTYPE = 0x39
T_VIEW_CONTROL = 0x3C
T_UCS_CONTROL = 0x3E
T_VPORT_CONTROL = 0x40
T_VPORT = 0x41
T_APPID_CONTROL = 0x42
T_APPID = 0x43
T_DIMSTYLE_CONTROL = 0x44
T_DIMSTYLE = 0x45
T_VX_CONTROL = 0x46
T_MLINESTYLE = 0x49
T_LWPOLYLINE = 0x4D
# LAYOUT has no fixed number before 2004: it is the first class
T_LAYOUT = 500

BYLAYER = 256
LW_BYLAYER = 29
LW_DEFAULT = 31

_HEADER_START = bytes((0xCF, 0x7B, 0x1F, 0x23, 0xFD, 0xDE, 0x38, 0xA9,
                       0x5F, 0x7C, 0x68, 0xB8, 0x4E, 0x6D, 0x33, 0x5F))
_HEADER_END = bytes((0x30, 0x84, 0xE0, 0xDC, 0x02, 0x21, 0xC7, 0x56,
                     0xA0, 0x83, 0x97, 0x47, 0xB1, 0x92, 0xCC, 0xA0))
_CLASSES_START = bytes((0x8D, 0xA1, 0xC4, 0xB8, 0xC4, 0xA9, 0xF8, 0xC5,
                        0xC0, 0xDC, 0xF4, 0x5F, 0xE7, 0xCF, 0xB6, 0x8A))
_CLASSES_END = bytes((0x72, 0x5E, 0x3B, 0x47, 0x3B, 0x56, 0x07, 0x3A,
                      0x3F, 0x23, 0x0B, 0xA0, 0x18, 0x30, 0x49, 0x75))
_PREVIEW_START = bytes((0x1F, 0x25, 0x6D, 0x07, 0xD4, 0x36, 0x28, 0x28,
                        0x9D, 0x57, 0xCA, 0x3F, 0x9D, 0x44, 0x10, 0x2B))
_PREVIEW_END = bytes((0xE0, 0xDA, 0x92, 0xF8, 0x2B, 0xC9, 0xD7, 0xD7,
                      0x62, 0xA8, 0x35, 0xC0, 0x62, 0xBB, 0xEF, 0xD4))
_FILE_END = bytes((0x95, 0xA0, 0x4E, 0x28, 0x99, 0x82, 0x1A, 0xE5,
                   0x5E, 0x41, 0xE0, 0x5F, 0x9D, 0x3A, 0x4D, 0x00))


# --------------------------------------------------------------------------
# CRC: the 16 bit one DWG uses everywhere (CRC-16/ARC), seeded 0xC0C1
# --------------------------------------------------------------------------

def _crc_table() -> List[int]:
    table = []
    for n in range(256):
        c = n
        for _ in range(8):
            c = (c >> 1) ^ 0xA001 if c & 1 else c >> 1
        table.append(c)
    return table


_CRC = _crc_table()


def crc16(data: bytes, seed: int = 0xC0C1) -> int:
    key = seed
    for byte in data:
        key = (key >> 8) ^ _CRC[(byte ^ key) & 0xFF]
    return key


# --------------------------------------------------------------------------
# the bit stream
# --------------------------------------------------------------------------

class Bits:
    """Bits written most significant first, as DWG packs them."""

    def __init__(self) -> None:
        self.value = 0
        self.n = 0

    # raw ------------------------------------------------------------------

    def bits(self, value: int, count: int) -> None:
        self.value = (self.value << count) | (value & ((1 << count) - 1))
        self.n += count

    def raw(self, data: bytes) -> None:
        for byte in data:
            self.bits(byte, 8)

    def pad(self) -> None:
        if self.n % 8:
            self.bits(0, 8 - self.n % 8)

    def patch(self, at: int, data: bytes) -> None:
        """Overwrite bytes already written, starting at bit ``at``."""
        count = 8 * len(data)
        shift = self.n - at - count
        mask = ((1 << count) - 1) << shift
        self.value = (self.value & ~mask) | (
            int.from_bytes(data, "big") << shift)

    def bytes(self) -> bytes:
        self.pad()
        return self.value.to_bytes(self.n // 8, "big") if self.n else b""

    # the DWG types --------------------------------------------------------

    def b(self, value) -> None:                       # B
        self.bits(1 if value else 0, 1)

    def bb(self, value: int) -> None:                 # BB
        self.bits(value, 2)

    def rc(self, value: int) -> None:                 # RC
        self.bits(value, 8)

    def rs(self, value: int) -> None:                 # RS
        self.raw(struct.pack("<h" if value < 0 else "<H", value))

    def rl(self, value: int) -> None:                 # RL
        self.raw(struct.pack("<i" if value < 0 else "<I", value))

    def rd(self, value: float) -> None:               # RD
        self.raw(struct.pack("<d", value))

    def bs(self, value: int) -> None:                 # BS
        if value == 0:
            self.bb(2)
        elif 0 < value < 256:
            self.bb(1)
            self.rc(value)
        elif value == 256:
            self.bb(3)
        else:
            self.bb(0)
            self.raw(struct.pack("<h", value))

    def bl(self, value: int) -> None:                 # BL
        if value == 0:
            self.bb(2)
        elif 0 < value < 256:
            self.bb(1)
            self.rc(value)
        else:
            self.bb(0)
            self.raw(struct.pack("<i", value))

    def bd(self, value: float) -> None:               # BD
        if value == 0.0:
            self.bb(2)
        elif value == 1.0:
            self.bb(1)
        else:
            self.bb(0)
            self.rd(value)

    def dd(self, value: float, default: float) -> None:   # DD
        if value == default:
            self.bb(0)
            return
        new = struct.pack("<d", value)
        old = struct.pack("<d", default)
        same = 0
        while same < 8 and new[7 - same] == old[7 - same]:
            same += 1
        if same >= 4:
            self.bb(1)
            self.raw(new[0:4])
        elif same >= 2:
            self.bb(2)
            self.raw(new[4:6] + new[0:4])
        else:
            self.bb(3)
            self.raw(new)

    def bd2(self, p) -> None:
        self.bd(p[0])
        self.bd(p[1])

    def bd3(self, p) -> None:
        self.bd(p[0])
        self.bd(p[1])
        self.bd(p[2])

    def rd2(self, p) -> None:
        self.rd(p[0])
        self.rd(p[1])

    def tv(self, text: str) -> None:                  # TV, R2000: cp1252
        data = (text or "").encode("cp1252", errors="replace")
        self.bs(len(data))
        self.raw(data)

    def cmc(self, index: int) -> None:                # CMC before 2004
        self.bs(index)

    def be(self, normal=(0.0, 0.0, 1.0)) -> None:     # BE, R2000
        if tuple(normal) == (0.0, 0.0, 1.0):
            self.b(1)
        else:
            self.b(0)
            self.bd3(normal)

    def bt(self, thickness: float = 0.0) -> None:     # BT, R2000
        if thickness == 0.0:
            self.b(1)
        else:
            self.b(0)
            self.bd(thickness)

    def h(self, code: int, handle: int) -> None:      # H
        size = (handle.bit_length() + 7) // 8
        self.rc((code << 4) | size)
        if size:
            self.raw(handle.to_bytes(size, "big"))

    def julian(self, when: datetime.datetime) -> None:
        day, ms = _julian(when)
        self.bl(day)
        self.bl(ms)


def _julian(when: datetime.datetime) -> Tuple[int, int]:
    when = when - datetime.timedelta(hours=12)
    a = (14 - when.month) // 12
    year = when.year + 4800 - a
    month = when.month
    day = (when.day + (153 * (month + 12 * a - 3) + 2) // 5 + 365 * year
           + year // 4 - year // 100 + year // 400 - 32045)
    ms = (when.microsecond // 1000 + when.second * 1000
          + when.minute * 60000 + when.hour * 3600000)
    return day, ms


def _cp1252(text: str) -> str:
    """What the Windows code page cannot hold, as AutoCAD's \\U+XXXX."""
    out = []
    for ch in text:
        try:
            ch.encode("cp1252")
            out.append(ch)
        except UnicodeEncodeError:
            out.append("\\U+%04X" % ord(ch))
    return "".join(out)


def _modular_size(size: int) -> bytes:
    """An object's size in bytes (MS) before its data."""
    if size >= 0x8000:
        return bytes((size & 0xFF, ((size >> 8) & 0x7F) | 0x80,
                      (size >> 15) & 0xFF, (size >> 23) & 0xFF))
    return bytes((size & 0xFF, (size >> 8) & 0xFF))


# --------------------------------------------------------------------------
# one object
# --------------------------------------------------------------------------

class _Object:
    """An object being written: its data bits and, apart, its handles."""

    def __init__(self, kind: int, handle: int) -> None:
        self.main = Bits()
        self.refs = Bits()
        self.handle = handle
        self.main.bs(kind)
        self.size_at = self.main.n
        self.main.rl(0)                   # size in bits, filled in at the end
        self.main.h(0, handle)
        self.main.bs(0)                   # no extended data

    def finish(self) -> bytes:
        end = self.main.n
        self.main.patch(self.size_at, struct.pack("<I", end))
        self.main.raw(self.refs.bytes())
        data = self.main.bytes()
        body = _modular_size(len(data)) + data
        return body + struct.pack("<H", crc16(body))


# --------------------------------------------------------------------------
# the drawing
# --------------------------------------------------------------------------

class _Writer:

    def __init__(self, doc) -> None:
        self.doc = doc
        self.next = 1
        self.objects: List[Tuple[int, bytes]] = []
        self.now = datetime.datetime.now().replace(microsecond=0)
        lo = list(doc.min)
        hi = list(doc.max)
        if lo[0] > hi[0]:
            lo, hi = [0.0, 0.0], [0.0, 0.0]
        self.lo, self.hi = lo, hi

    def new(self) -> int:
        handle = self.next
        self.next += 1
        return handle

    # -- common parts -------------------------------------------------------

    def non_entity(self, kind: int, handle: int, owner: int,
                   reactors: Sequence[int] = ()) -> _Object:
        o = _Object(kind, handle)
        o.refs.h(SOFT_POINTER, owner)
        o.main.bl(len(reactors))
        for r in reactors:
            o.refs.h(SOFT_POINTER, r)
        o.refs.h(HARD_OWNER, 0)           # no extension dictionary
        return o

    def entity(self, kind: int, handle: int, mode: int, owner: int,
               layer: int, prev: int = 0, nxt: int = 0) -> _Object:
        """``mode`` 0 with its owner, 1 paper space, 2 model space."""
        o = _Object(kind, handle)
        o.main.b(0)                        # no proxy graphic
        o.main.bb(mode)
        if mode == 0:
            o.refs.h(SOFT_POINTER, owner)
        o.main.bl(0)                       # no reactors
        o.refs.h(HARD_OWNER, 0)            # no extension dictionary
        linked = prev and nxt and prev == handle - 1 and nxt == handle + 1
        o.main.b(linked)
        if not linked:
            o.refs.h(SOFT_POINTER, prev)
            o.refs.h(SOFT_POINTER, nxt)
        o.main.cmc(BYLAYER)
        o.main.bd(1.0)                     # linetype scale
        o.refs.h(HARD_POINTER, layer)
        o.main.bb(0)                       # linetype by layer
        o.main.bb(0)                       # plot style by layer
        o.main.bs(0)                       # visible
        o.main.rc(LW_BYLAYER)
        return o

    def add(self, o: _Object) -> None:
        self.objects.append((o.handle, o.finish()))

    def xref(self, o: _Object) -> None:
        """The flags every table entry carries before 2007."""
        o.main.b(0)                        # not referenced
        o.main.bs(0)                       # xref index
        o.main.b(0)                        # not xref dependent

    def control(self, kind: int, handle: int, entries: Sequence[int],
                extra: Sequence[Tuple[int, int]] = (),
                count: Optional[int] = None,
                dimstyle: bool = False) -> None:
        o = self.non_entity(kind, handle, 0)
        o.main.bl(len(entries) if count is None else count)
        if dimstyle:
            o.main.rc(0)
        for e in entries:
            o.refs.h(SOFT_OWNER, e)
        for code, e in extra:
            o.refs.h(code, e)
        self.add(o)

    # -- the whole file -----------------------------------------------------

    def build(self) -> bytes:
        doc = self.doc
        h = {}
        for name in ("block_control", "layer_control", "style_control",
                     "ltype_control", "view_control", "ucs_control",
                     "vport_control", "appid_control", "dimstyle_control",
                     "vx_control", "root", "groups", "mlinestyles",
                     "layouts", "model", "paper", "model_block",
                     "model_end", "paper_block", "paper_end",
                     "model_layout", "paper_layout", "standard_mline",
                     "bylayer", "byblock", "continuous", "standard_style",
                     "active_vport", "acad_appid", "standard_dim"):
            h[name] = self.new()
        layers = {name: self.new() for name in doc.layers}
        items = [(self.new(), item) for item in doc.items]
        self.h, self.layers = h, layers

        self.blocks(items)
        self.tables()
        self.model_entities(items)
        self.dictionaries()
        seed = self.next

        aux = self.aux_header(seed)
        preview = (_PREVIEW_START + struct.pack("<i", 1) + b"\x00"
                   + _PREVIEW_END)
        header = self.header(seed)
        classes = self.classes()
        objects = bytearray()
        where: Dict[int, int] = {}
        for handle, data in self.objects:
            where[handle] = len(objects)
            objects += data

        start = 0x61
        at_objects = start + len(aux) + len(preview) + len(header) + len(
            classes)
        handles = self.handle_map(where, at_objects)
        free = self.free_space(len(where))
        template = struct.pack("<hH", 0, 1)        # metric

        order = [("aux", aux), ("preview", preview), ("header", header),
                 ("classes", classes), ("objects", bytes(objects)),
                 ("handles", handles), ("free", free),
                 ("template", template)]
        seek = {}
        pos = start
        for name, data in order:
            seek[name] = (pos, len(data))
            pos += len(data)

        head = bytearray(b"AC1015")
        head += bytes((0, 0, 0, 0, 0, 15, 1))
        head += struct.pack("<i", seek["preview"][0])
        head += bytes((0x1B, 0x19))
        head += struct.pack("<H", 30)               # ANSI_1252
        head += struct.pack("<i", 6)
        for number, name in ((0, "header"), (1, "classes"), (2, "handles"),
                             (3, "free"), (4, "template"), (5, "aux")):
            head += struct.pack("<Bii", number, *seek[name])
        head += struct.pack("<H", crc16(bytes(head)))
        head += _FILE_END
        assert len(head) == start
        return bytes(head) + b"".join(data for _n, data in order)

    # -- blocks and entities ------------------------------------------------

    def blocks(self, items) -> None:
        h = self.h
        self.control(T_BLOCK_CONTROL, h["block_control"], [],
                     extra=[(HARD_OWNER, h["model"]),
                            (HARD_OWNER, h["paper"])])
        first = items[0][0] if items else 0
        last = items[-1][0] if items else 0
        for record, name, block, end, layout, ents in (
                (h["model"], "*Model_Space", h["model_block"],
                 h["model_end"], h["model_layout"], (first, last)),
                (h["paper"], "*Paper_Space", h["paper_block"],
                 h["paper_end"], h["paper_layout"], (0, 0))):
            o = self.non_entity(T_BLOCK_HEADER, record, h["block_control"])
            o.main.tv(name)
            self.xref(o)
            o.main.b(0)               # anonymous
            o.main.b(0)               # has attributes
            o.main.b(0)               # xref
            o.main.b(0)               # overlaid
            o.main.b(0)               # loaded
            o.main.bd3((0.0, 0.0, 0.0))
            o.main.tv("")             # xref path
            o.main.rc(0)              # no inserts
            o.main.tv("")             # description
            o.main.bl(0)              # no preview
            o.refs.h(HARD_POINTER, 0)
            o.refs.h(HARD_OWNER, block)
            o.refs.h(SOFT_POINTER, ents[0])
            o.refs.h(SOFT_POINTER, ents[1])
            o.refs.h(HARD_OWNER, end)
            o.refs.h(HARD_POINTER, layout)
            self.add(o)

        layer0 = self.layers["0"]
        for record, block, end, mode, name in (
                (h["model"], h["model_block"], h["model_end"], 2,
                 "*Model_Space"),
                (h["paper"], h["paper_block"], h["paper_end"], 1,
                 "*Paper_Space")):
            o = self.entity(T_BLOCK, block, mode, record, layer0)
            o.main.tv(name)
            self.add(o)
            o = self.entity(T_ENDBLK, end, mode, record, layer0)
            self.add(o)

    def model_entities(self, items) -> None:
        for index, (handle, item) in enumerate(items):
            prev = items[index - 1][0] if index > 0 else 0
            nxt = items[index + 1][0] if index + 1 < len(items) else 0
            kind = item[0]
            layer = self.layers.get(item[1], self.layers["0"])
            if kind == "line":
                _k, _l, a, b = item
                o = self.entity(T_LINE, handle, 2, 0, layer, prev, nxt)
                o.main.b(1)               # both z are zero
                o.main.rd(a[0])
                o.main.dd(b[0], a[0])
                o.main.rd(a[1])
                o.main.dd(b[1], a[1])
                o.main.bt()
                o.main.be()
            elif kind in ("circle", "arc"):
                c, r = item[2], item[3]
                o = self.entity(T_CIRCLE if kind == "circle" else T_ARC,
                                handle, 2, 0, layer, prev, nxt)
                o.main.bd3((c[0], c[1], 0.0))
                o.main.bd(r)
                o.main.bt()
                o.main.be()
                if kind == "arc":
                    o.main.bd(math.radians(item[4] % 360.0))
                    o.main.bd(math.radians(item[5] % 360.0))
            elif kind == "ellipse":
                _k, _l, c, axis, ratio, a, b = item
                o = self.entity(T_ELLIPSE, handle, 2, 0, layer, prev, nxt)
                o.main.bd3((c[0], c[1], 0.0))
                o.main.bd3((axis[0], axis[1], 0.0))
                o.main.bd3((0.0, 0.0, 1.0))
                o.main.bd(ratio)
                o.main.bd(a)
                o.main.bd(b)
            elif kind == "text":
                _k, _l, at, height, text, justify, turn = item
                o = self.entity(T_TEXT, handle, 2, 0, layer, prev, nxt)
                flags = 0x01 | 0x04 | 0x10 | 0x20 | 0x80
                if not turn:
                    flags |= 0x08
                if not justify:
                    flags |= 0x02 | 0x40
                o.main.rc(flags)
                o.main.rd(at[0])
                o.main.rd(at[1])
                if justify:
                    o.main.dd(at[0], at[0])
                    o.main.dd(at[1], at[1])
                o.main.be()
                o.main.bt()
                if turn:
                    o.main.rd(turn)
                o.main.rd(height)
                o.main.tv(_cp1252(text))
                if justify:
                    o.main.bs(justify)
                o.refs.h(HARD_POINTER, self.h["standard_style"])
            elif kind == "solid":
                corners = item[2]
                o = self.entity(T_SOLID, handle, 2, 0, layer, prev, nxt)
                o.main.bt()
                o.main.bd(0.0)                # elevation
                for p in corners:
                    o.main.rd2(p)
                o.main.be()
            elif kind == "lwpolyline":
                _k, _l, points, closed = item
                o = self.entity(T_LWPOLYLINE, handle, 2, 0, layer, prev,
                                nxt)
                o.main.bs(0x200 if closed else 0)
                o.main.bl(len(points))
                last = points[0]
                o.main.rd2(last)
                for p in points[1:]:
                    o.main.dd(p[0], last[0])
                    o.main.dd(p[1], last[1])
                    last = p
            else:
                continue
            self.add(o)

    # -- tables -------------------------------------------------------------

    def tables(self) -> None:
        h = self.h
        layer_handles = [self.layers[name] for name in self.doc.layers]
        self.control(T_LAYER_CONTROL, h["layer_control"], layer_handles)
        colours = [7, 1, 3, 5, 2, 4, 6]
        for i, name in enumerate(self.doc.layers):
            o = self.non_entity(T_LAYER, self.layers[name],
                                h["layer_control"])
            o.main.tv(name)
            self.xref(o)
            o.main.bs((LW_DEFAULT << 5) | 0x10)     # plotted, on, thawed
            o.main.cmc(colours[i % len(colours)])
            o.refs.h(HARD_POINTER, 0)               # xref block
            o.refs.h(HARD_POINTER, 0)               # plot style
            o.refs.h(HARD_POINTER, h["continuous"])
            self.add(o)

        self.control(T_STYLE_CONTROL, h["style_control"],
                     [h["standard_style"]])
        o = self.non_entity(T_STYLE, h["standard_style"], h["style_control"])
        o.main.tv("Standard")
        self.xref(o)
        o.main.b(0)               # not a shape file
        o.main.b(0)               # not vertical
        o.main.bd(0.0)            # fixed height
        o.main.bd(1.0)            # width factor
        o.main.bd(0.0)            # oblique
        o.main.rc(0)              # generation
        o.main.bd(2.5)            # last height
        o.main.tv("txt")
        o.main.tv("")
        o.refs.h(HARD_POINTER, 0)
        self.add(o)

        self.control(T_LTYPE_CONTROL, h["ltype_control"],
                     [h["continuous"]],
                     extra=[(HARD_OWNER, h["byblock"]),
                            (HARD_OWNER, h["bylayer"])])
        for handle, name, text in ((h["byblock"], "ByBlock", ""),
                                   (h["bylayer"], "ByLayer", ""),
                                   (h["continuous"], "Continuous",
                                    "Solid line")):
            o = self.non_entity(T_LTYPE, handle, h["ltype_control"])
            o.main.tv(name)
            self.xref(o)
            o.main.tv(text)
            o.main.bd(0.0)        # pattern length
            o.main.rc(ord("A"))   # alignment
            o.main.rc(0)          # no dashes
            o.main.raw(bytes(256))
            o.refs.h(HARD_POINTER, 0)
            self.add(o)

        self.control(T_VIEW_CONTROL, h["view_control"], [])
        self.control(T_UCS_CONTROL, h["ucs_control"], [])

        self.control(T_VPORT_CONTROL, h["vport_control"], [h["active_vport"]])
        self.vport()

        self.control(T_APPID_CONTROL, h["appid_control"], [h["acad_appid"]])
        o = self.non_entity(T_APPID, h["acad_appid"], h["appid_control"])
        o.main.tv("ACAD")
        self.xref(o)
        o.main.rc(0)
        o.refs.h(HARD_POINTER, 0)
        self.add(o)

        self.control(T_DIMSTYLE_CONTROL, h["dimstyle_control"],
                     [h["standard_dim"]], dimstyle=True)
        self.dimstyle()

        self.control(T_VX_CONTROL, h["vx_control"], [])

    def vport(self) -> None:
        h = self.h
        width = max(self.hi[0] - self.lo[0], 1.0)
        height = max(self.hi[1] - self.lo[1], 1.0)
        o = self.non_entity(T_VPORT, h["active_vport"], h["vport_control"])
        o.main.tv("*Active")
        self.xref(o)
        view = max(height, width * 0.6) * 1.1
        o.main.bd(view)
        o.main.bd(view * 1.6)
        o.main.rd2(((self.lo[0] + self.hi[0]) / 2,
                    (self.lo[1] + self.hi[1]) / 2))
        o.main.bd3((0.0, 0.0, 0.0))        # target
        o.main.bd3((0.0, 0.0, 1.0))        # direction
        o.main.bd(0.0)                     # twist
        o.main.bd(50.0)                    # lens
        o.main.bd(0.0)
        o.main.bd(0.0)
        for _ in range(4):                 # view mode bits
            o.main.b(0)
        o.main.rc(0)                       # render mode
        o.main.rd2((0.0, 0.0))
        o.main.rd2((1.0, 1.0))
        o.main.b(0)                        # UCSFOLLOW
        o.main.bs(1000)                    # circle zoom
        o.main.b(1)                        # fast zoom
        o.main.b(1)                        # UCS icon on
        o.main.b(0)                        # at origin
        o.main.b(0)                        # grid off
        o.main.rd2((10.0, 10.0))
        o.main.b(0)                        # snap off
        o.main.b(0)
        o.main.bs(0)
        o.main.bd(0.0)
        o.main.rd2((0.0, 0.0))
        o.main.rd2((10.0, 10.0))
        o.main.b(0)
        o.main.b(1)                        # UCS per viewport
        o.main.bd3((0.0, 0.0, 0.0))
        o.main.bd3((1.0, 0.0, 0.0))
        o.main.bd3((0.0, 1.0, 0.0))
        o.main.bd(0.0)
        o.main.bs(0)
        o.refs.h(HARD_POINTER, 0)          # xref block
        o.refs.h(HARD_POINTER, 0)          # named UCS
        o.refs.h(HARD_POINTER, 0)          # base UCS
        self.add(o)

    def dimstyle(self) -> None:
        h = self.h
        o = self.non_entity(T_DIMSTYLE, h["standard_dim"],
                            h["dimstyle_control"])
        m = o.main
        m.tv("Standard")
        self.xref(o)
        m.tv("")                  # DIMPOST
        m.tv("")                  # DIMAPOST
        for v in (1.0, 2.5, 0.625, 3.75, 1.25, 0.0, 0.0, 0.0, 0.0):
            m.bd(v)               # DIMSCALE .. DIMTM
        for v in (0, 0, 0, 0, 0, 0):
            m.b(v)                # DIMTOL .. DIMSE2
        m.bs(1)                   # DIMTAD
        m.bs(8)                   # DIMZIN
        m.bs(0)                   # DIMAZIN
        for v in (2.5, 2.5, 0.0, 25.4, 1.0, 0.0, 1.0, 0.625, 0.0):
            m.bd(v)               # DIMTXT .. DIMALTRND
        m.b(0)                    # DIMALT
        m.bs(3)                   # DIMALTD
        m.b(1)                    # DIMTOFL
        m.b(0)                    # DIMSAH
        m.b(0)                    # DIMTIX
        m.b(0)                    # DIMSOXD
        m.cmc(0)
        m.cmc(0)
        m.cmc(0)
        for v in (0, 2, 2, 2, 3, 0, 0, 2, 46, 0, 0):
            m.bs(v)               # DIMADEC .. DIMJUST
        m.b(0)                    # DIMSD1
        m.b(0)                    # DIMSD2
        for v in (0, 8, 0, 0):
            m.bs(v)               # DIMTOLJ .. DIMALTTZ
        m.b(0)                    # DIMUPT
        m.bs(3)                   # DIMATFIT
        m.bs(-2)                  # DIMLWD
        m.bs(-2)                  # DIMLWE
        m.b(0)
        o.refs.h(HARD_POINTER, 0)                     # xref block
        o.refs.h(HARD_POINTER, h["standard_style"])   # DIMTXSTY
        for _ in range(4):
            o.refs.h(HARD_POINTER, 0)                 # arrow blocks
        self.add(o)

    # -- dictionaries and layouts -------------------------------------------

    def dictionary(self, handle: int, owner: int, entries,
                   reactors=()) -> None:
        o = self.non_entity(T_DICTIONARY, handle, owner, reactors)
        o.main.bl(len(entries))
        o.main.bs(1)              # cloning
        o.main.rc(0)              # not hard owner
        for name, target in entries:
            o.main.tv(name)
            o.refs.h(SOFT_OWNER, target)
        self.add(o)

    def dictionaries(self) -> None:
        h = self.h
        self.dictionary(h["root"], 0, [("ACAD_GROUP", h["groups"]),
                                       ("ACAD_LAYOUT", h["layouts"]),
                                       ("ACAD_MLINESTYLE",
                                        h["mlinestyles"])])
        self.dictionary(h["groups"], h["root"], [], [h["root"]])
        self.dictionary(h["layouts"], h["root"],
                        [("Layout1", h["paper_layout"]),
                         ("Model", h["model_layout"])], [h["root"]])
        self.dictionary(h["mlinestyles"], h["root"],
                        [("Standard", h["standard_mline"])], [h["root"]])
        self.layout(h["model_layout"], "Model", 0, h["model"], model=True)
        self.layout(h["paper_layout"], "Layout1", 1, h["paper"],
                    model=False)

        o = self.non_entity(T_MLINESTYLE, h["standard_mline"],
                            h["mlinestyles"], [h["mlinestyles"]])
        o.main.tv("Standard")
        o.main.tv("")
        o.main.bs(0)
        o.main.cmc(BYLAYER)
        o.main.bd(math.pi / 2)
        o.main.bd(math.pi / 2)
        o.main.rc(2)
        for offset in (0.5, -0.5):
            o.main.bd(offset)
            o.main.cmc(BYLAYER)
            o.main.bs(0)
        self.add(o)

    def layout(self, handle: int, name: str, tab: int, block: int,
               model: bool) -> None:
        h = self.h
        o = self.non_entity(T_LAYOUT, handle, h["layouts"], [h["layouts"]])
        m = o.main
        m.tv("")                          # page setup name
        m.tv("none_device")
        m.bs(1712 if model else 688)      # plot flags
        for v in (7.5, 20.0, 7.5, 20.0):
            m.bd(v)                       # margins
        m.bd(297.0)
        m.bd(210.0)
        m.tv("ISO_A4_(297.00_x_210.00_MM)")
        m.bd(0.0)
        m.bd(0.0)
        m.bs(1)                           # millimetres
        m.bs(0)                           # rotation
        m.bs(1 if model else 5)           # extents / layout
        m.bd(0.0)
        m.bd(0.0)
        m.bd(0.0)
        m.bd(0.0)
        m.tv("")                          # plot view name
        m.bd(1.0)
        m.bd(1.0)
        m.tv("")                          # style sheet
        m.bs(0 if model else 16)          # scale type
        m.bd(1.0)
        m.bd2((0.0, 0.0))
        m.tv(name)
        m.bl(tab)
        m.bs(1)                           # layout flags
        m.bd3((0.0, 0.0, 0.0))
        m.rd2((0.0, 0.0))
        m.rd2((420.0, 297.0))
        m.bd3((0.0, 0.0, 0.0))
        m.bd3((1.0, 0.0, 0.0))
        m.bd3((0.0, 1.0, 0.0))
        m.bd(0.0)
        m.bs(0)
        if model:
            m.bd3((self.lo[0], self.lo[1], 0.0))
            m.bd3((self.hi[0], self.hi[1], 0.0))
        else:
            m.bd3((0.0, 0.0, 0.0))
            m.bd3((0.0, 0.0, 0.0))
        o.refs.h(SOFT_POINTER, block)
        o.refs.h(SOFT_POINTER, 0)         # last active viewport
        o.refs.h(HARD_POINTER, 0)         # base UCS
        o.refs.h(HARD_POINTER, 0)         # named UCS
        self.add(o)

    # -- sections -----------------------------------------------------------

    def aux_header(self, seed: int) -> bytes:
        out = bytearray(b"\xff\x77\x01")
        version, maint = 23, 20
        out += struct.pack("<hh", version, maint)
        out += struct.pack("<ii", 1, -1)
        out += struct.pack("<hhi", 1, 0, 0)
        out += struct.pack("<hhhh", version, maint, version, maint)
        out += struct.pack("<hhhhhh", 5, 2195, 5, 2195, 0, 1)
        out += struct.pack("<iiiii", 0, 0, 0, 0, 0)
        for _ in range(2):
            out += struct.pack("<ii", *_julian(self.now))
        out += struct.pack("<ii", seed, 0)
        out += struct.pack("<hh", 0, 1)
        out += struct.pack("<iiiiiiii", 0, 0, 0, 1, 0, 0, 0, 0)
        return bytes(out)

    def header(self, seed: int) -> bytes:
        h = self.h
        w = Bits()
        w.bd(412148564080.0)
        w.bd(1.0)
        w.bd(1.0)
        w.bd(1.0)
        w.tv("m")
        w.tv("")
        w.tv("")
        w.tv("")
        w.bl(24)
        w.bl(0)
        w.h(HARD_POINTER, 0)          # current viewport entity header
        # DIMASO DIMSHO PLINEGEN ORTHOMODE REGENMODE FILLMODE QTEXTMODE
        # PSLTSCALE LIMCHECK USRTIMER SKPOLY ANGDIR SPLFRAME MIRRTEXT
        # WORLDVIEW TILEMODE PLIMCHECK VISRETAIN DISPSILH PELLIPSE
        for v in (1, 1, 0, 0, 1, 1, 0, 1, 0, 0, 0, 0, 0, 0, 1, 1, 0, 1,
                  0, 0):
            w.b(v)
        w.bs(1)                       # PROXYGRAPHICS
        # TREEDEPTH LUNITS LUPREC AUNITS AUPREC ATTMODE PDMODE USERI1-5
        # SPLINESEGS SURFU SURFV SURFTYPE SURFTAB1 SURFTAB2 SPLINETYPE
        # SHADEDGE SHADEDIF UNITMODE MAXACTVP ISOLINES CMLJUST TEXTQLTY
        for v in (3020, 2, 4, 0, 0, 1, 0, 0, 0, 0, 0, 0, 8, 6, 6, 6, 6, 6,
                  6, 3, 70, 0, 64, 4, 0, 50):
            w.bs(v)
        # LTSCALE TEXTSIZE TRACEWID SKETCHINC FILLETRAD THICKNESS ANGBASE
        # PDSIZE PLINEWID USERR1-5 CHAMFERA-D FACETRES CMLSCALE CELTSCALE
        for v in (1.0, 2.5, 1.0, 1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0,
                  0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.5, 20.0, 1.0):
            w.bd(v)
        w.tv("acad")                  # MENUNAME
        w.julian(self.now)            # TDCREATE
        w.julian(self.now)            # TDUPDATE
        w.bl(0)                       # TDINDWG
        w.bl(0)
        w.bl(0)                       # TDUSRTIMER
        w.bl(0)
        w.cmc(BYLAYER)                # CECOLOR
        w.h(0, seed)                  # HANDSEED
        w.h(HARD_POINTER, self.layers["0"])          # CLAYER
        w.h(HARD_POINTER, h["standard_style"])       # TEXTSTYLE
        w.h(HARD_POINTER, h["bylayer"])              # CELTYPE
        w.h(HARD_POINTER, h["standard_dim"])         # DIMSTYLE
        w.h(HARD_POINTER, h["standard_mline"])       # CMLSTYLE
        w.bd(0.0)                     # PSVPSCALE
        # paper space
        w.bd3((0.0, 0.0, 0.0))        # INSBASE
        w.bd3((0.0, 0.0, 0.0))        # EXTMIN
        w.bd3((0.0, 0.0, 0.0))        # EXTMAX
        w.rd2((0.0, 0.0))             # LIMMIN
        w.rd2((420.0, 297.0))         # LIMMAX
        w.bd(0.0)                     # ELEVATION
        w.bd3((0.0, 0.0, 0.0))
        w.bd3((1.0, 0.0, 0.0))
        w.bd3((0.0, 1.0, 0.0))
        w.h(HARD_POINTER, 0)          # UCSNAME
        w.h(HARD_POINTER, 0)          # PUCSORTHOREF
        w.bs(0)
        w.h(HARD_POINTER, 0)          # PUCSBASE
        for _ in range(6):
            w.bd3((0.0, 0.0, 0.0))
        # model space
        w.bd3((0.0, 0.0, 0.0))
        w.bd3((self.lo[0], self.lo[1], 0.0))
        w.bd3((self.hi[0], self.hi[1], 0.0))
        w.rd2((0.0, 0.0))
        w.rd2((420.0, 297.0))
        w.bd(0.0)
        w.bd3((0.0, 0.0, 0.0))
        w.bd3((1.0, 0.0, 0.0))
        w.bd3((0.0, 1.0, 0.0))
        w.h(HARD_POINTER, 0)
        w.h(HARD_POINTER, 0)
        w.bs(0)
        w.h(HARD_POINTER, 0)
        for _ in range(6):
            w.bd3((0.0, 0.0, 0.0))
        w.tv("")                      # DIMPOST
        w.tv("")                      # DIMAPOST
        for v in (1.0, 2.5, 0.625, 3.75, 1.25, 0.0, 0.0, 0.0, 0.0):
            w.bd(v)                   # DIMSCALE .. DIMTM
        for v in (0, 0, 0, 0, 0, 0):
            w.b(v)                    # DIMTOL .. DIMSE2
        w.bs(1)                       # DIMTAD
        w.bs(8)                       # DIMZIN
        w.bs(0)                       # DIMAZIN
        for v in (2.5, 2.5, 0.0, 25.4, 1.0, 0.0, 1.0, 0.625):
            w.bd(v)                   # DIMTXT .. DIMGAP
        w.bd(0.0)                     # DIMALTRND
        w.b(0)                        # DIMALT
        w.bs(3)                       # DIMALTD
        w.b(1)                        # DIMTOFL
        w.b(0)                        # DIMSAH
        w.b(0)                        # DIMTIX
        w.b(0)                        # DIMSOXD
        w.cmc(0)
        w.cmc(0)
        w.cmc(0)
        for v in (0, 2, 2, 2, 3, 0, 0, 2, 46, 0, 0):
            w.bs(v)                   # DIMADEC .. DIMJUST
        w.b(0)                        # DIMSD1
        w.b(0)                        # DIMSD2
        for v in (0, 8, 0, 0):
            w.bs(v)                   # DIMTOLJ .. DIMALTTZ
        w.b(0)                        # DIMUPT
        w.bs(3)                       # DIMATFIT
        w.h(HARD_POINTER, h["standard_style"])       # DIMTXSTY
        for _ in range(4):
            w.h(HARD_POINTER, 0)      # DIMLDRBLK DIMBLK DIMBLK1 DIMBLK2
        w.bs(-2)                      # DIMLWD
        w.bs(-2)                      # DIMLWE
        for name in ("block_control", "layer_control", "style_control",
                     "ltype_control", "view_control", "ucs_control",
                     "vport_control", "appid_control", "dimstyle_control",
                     "vx_control"):
            w.h(HARD_OWNER, h[name])
        w.h(HARD_POINTER, h["groups"])
        w.h(HARD_POINTER, h["mlinestyles"])
        w.h(HARD_OWNER, h["root"])
        w.bs(1)                       # TSTACKALIGN
        w.bs(70)                      # TSTACKSIZE
        w.tv("")                      # HYPERLINKBASE
        w.tv("")                      # STYLESHEET
        w.h(HARD_POINTER, h["layouts"])
        w.h(HARD_POINTER, 0)          # plot settings
        w.h(HARD_POINTER, 0)          # plot styles
        # CELWEIGHT by layer, LWDISPLAY off, XEDIT on, extended names
        w.bl(LW_BYLAYER | 0x200 | 0x800)
        w.bs(4)                       # INSUNITS: millimetres
        w.bs(0)                       # CEPSNTYPE
        w.tv("{%s}" % str(uuid.uuid4()).upper())
        w.tv("{%s}" % str(uuid.uuid4()).upper())
        w.h(HARD_POINTER, h["paper"])
        w.h(HARD_POINTER, h["model"])
        w.h(HARD_POINTER, h["bylayer"])
        w.h(HARD_POINTER, h["byblock"])
        w.h(HARD_POINTER, h["continuous"])
        for _ in range(4):
            w.bs(-1)
        data = w.bytes()
        sized = struct.pack("<i", len(data)) + data
        return (_HEADER_START + sized + struct.pack("<H", crc16(sized))
                + _HEADER_END)

    def classes(self) -> bytes:
        w = Bits()
        w.bs(T_LAYOUT)
        w.bs(0)
        w.tv("ObjectDBX Classes")
        w.tv("AcDbLayout")
        w.tv("LAYOUT")
        w.b(0)
        w.bs(0x1F3)
        data = w.bytes()
        sized = struct.pack("<i", len(data)) + data
        return (_CLASSES_START + sized + struct.pack("<H", crc16(sized))
                + _CLASSES_END)

    @staticmethod
    def handle_map(where: Dict[int, int], base: int) -> bytes:
        out = bytearray()

        def unsigned(value: int) -> bytes:
            data = bytearray()
            while value >= 0x80:
                data.append((value & 0x7F) | 0x80)
                value >>= 7
            data.append(value)
            return bytes(data)

        def signed(value: int) -> bytes:
            data = bytearray()
            negative = value < 0
            value = abs(value)
            while value >= 0x40:
                data.append((value & 0x7F) | 0x80)
                value >>= 7
            data.append(value | (0x40 if negative else 0))
            return bytes(data)

        def close(page: bytearray) -> bytes:
            size = len(page) + 2
            body = bytes(((size >> 8) & 0xFF, size & 0xFF)) + bytes(page)
            crc = crc16(body)
            return body + bytes(((crc >> 8) & 0xFF, crc & 0xFF))

        page = bytearray()
        last_handle, last_at = 0, 0
        for handle in sorted(where):
            at = where[handle] + base
            pair = unsigned(handle - last_handle) + signed(at - last_at)
            if len(page) + 2 + len(pair) > 2032:
                out += close(page)
                page = bytearray()
                last_handle, last_at = 0, 0
                pair = unsigned(handle) + signed(at)
            page += pair
            last_handle, last_at = handle, at
        out += close(page)
        out += close(bytearray())
        return bytes(out)

    def free_space(self, count: int) -> bytes:
        out = struct.pack("<iI", 0, count)
        out += struct.pack("<ii", *_julian(datetime.datetime.utcnow()))
        out += struct.pack("<I", 0)
        out += bytes((4,))
        out += struct.pack("<IIIIIIII", 0x32, 0, 0x64, 0, 0x200, 0,
                           0xFFFFFFFF, 0)
        return out


def write(doc, path: str) -> str:
    """``doc`` (a dxf.DxfDocument) as an AutoCAD 2000 DWG at ``path``."""
    data = _Writer(doc).build()
    with open(path, "wb") as handle:
        handle.write(data)
    return path
