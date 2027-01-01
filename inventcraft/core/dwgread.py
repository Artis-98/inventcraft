"""AutoCAD DWG, read here: no converter, nothing to install.

Reads what a title block and a border are made of, lines, arcs, circles,
ellipses, splines, polylines, text, attributes and the blocks they stand
in, from the versions R13 to 2018, the newest there is. Inventor's own
drawings saved as .dwg are such files too, and what their DWG part holds is
read the same way; what is Inventor's own in them is not looked at.

How the file is laid out follows ACadSharp's DWG reader, ported to Python
and cut down to these objects (https://github.com/DomCR/ACadSharp):

    MIT License, Copyright (c) 2021 Albert Domenech

    Permission is hereby granted, free of charge, to any person obtaining a
    copy of this software and associated documentation files (the
    "Software"), to deal in the Software without restriction, including
    without limitation the rights to use, copy, modify, merge, publish,
    distribute, sublicense, and/or sell copies of the Software, and to
    permit persons to whom the Software is furnished to do so, subject to
    the following conditions:

    The above copyright notice and this permission notice shall be included
    in all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
    OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
    MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT.
    IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY
    CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT,
    TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
    SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

Until 2000 the sections of a file lie in it as they are. From 2004 they are
cut into pages, each compressed on its own, found through two maps; 2007
spreads the pages' bytes over each other besides, and has a compression of
its own. The objects are the same underneath: bit packed, each with its
references apart at its end, and from 2007 its texts apart as well.

Nothing a file says of itself is believed before it is checked: no size
makes memory be taken that the file could not fill, no offset leaves the
file, and an object that does not add up is left out and counted.
"""

from __future__ import annotations

import math
import struct
from typing import Any, Dict, List, Optional, Tuple

from . import cadfile
from .cadfile import Block, CadError, CadFile, Entity, Layer, Point, Space

R13, R14, R2000, R2004, R2007, R2010, R2013, R2018 = (
    1012, 1014, 1015, 1018, 1021, 1024, 1027, 1032)
NAMES = {R13: "R13", R14: "R14", R2000: "2000", R2004: "2004",
         R2007: "2007", R2010: "2010", R2013: "2013", R2018: "2018"}

MAX_SECTION = 256 * 1024 * 1024     # bytes a section may unpack to
MAX_RATIO = 1200                    # times smaller a page can be packed
MAX_OBJECTS = 2000000

BROKEN = "the DWG is broken and cannot be read"

# the code pages a DWG names by number
_PAGES = {2: "latin-1", 3: "iso8859-2", 4: "iso8859-3", 5: "iso8859-4",
          6: "iso8859-5", 7: "iso8859-6", 8: "iso8859-7", 9: "iso8859-8",
          10: "iso8859-9", 11: "cp437", 12: "cp850", 13: "cp852",
          14: "cp855", 15: "cp857", 16: "cp860", 17: "cp861", 18: "cp863",
          19: "cp864", 20: "cp865", 21: "cp869", 22: "cp932",
          23: "mac-roman", 24: "big5", 25: "cp949", 26: "johab",
          27: "cp866", 28: "cp1250", 29: "cp1251", 30: "cp1252",
          31: "gb2312", 32: "cp1253", 33: "cp1254", 34: "cp1255",
          35: "cp1256", 36: "cp1257", 37: "cp874", 38: "cp932",
          39: "gbk", 40: "cp949", 41: "cp950", 42: "johab", 44: "cp1258"}

# a pen's width by its number in the file, in hundredths of a millimetre
_WEIGHTS = (0, 5, 9, 13, 15, 18, 20, 25, 30, 35, 40, 50, 53, 60, 70, 80, 90,
            100, 106, 120, 140, 158, 200, 211)


def _weight(number: int) -> float:
    return _WEIGHTS[number] / 100.0 if number < len(_WEIGHTS) else 0.0


# --------------------------------------------------------------------------
# bits
# --------------------------------------------------------------------------

class Bits:
    """A stretch of a file read bit by bit, most significant first."""

    __slots__ = ("data", "at", "end")

    def __init__(self, data: bytes, at: int = 0,
                 end: Optional[int] = None) -> None:
        self.data = data
        self.at = at
        self.end = len(data) * 8 if end is None else end
        if not 0 <= at <= self.end <= len(data) * 8:
            raise CadError(BROKEN)

    def bits(self, count: int) -> int:
        at, stop = self.at, self.at + count
        if stop > self.end:
            raise CadError(BROKEN)
        self.at = stop
        last = (stop + 7) >> 3
        value = int.from_bytes(self.data[at >> 3:last], "big")
        return (value >> ((last << 3) - stop)) & ((1 << count) - 1)

    def raw(self, count: int) -> bytes:
        # asked first: a count out of a broken file can be anything
        if count < 0 or self.at + count * 8 > self.end:
            raise CadError(BROKEN)
        if not self.at & 7:
            start = self.at >> 3
            self.at += count * 8
            return self.data[start:start + count]
        return self.bits(count * 8).to_bytes(count, "big")

    def skip(self, count: int) -> None:
        if count < 0 or self.at + count > self.end:
            raise CadError(BROKEN)
        self.at += count

    def b(self) -> int:
        return self.bits(1)

    def bb(self) -> int:
        return self.bits(2)

    def rc(self) -> int:
        return self.bits(8)

    def rs(self) -> int:
        return struct.unpack("<H", self.raw(2))[0]

    def rl(self) -> int:
        return struct.unpack("<I", self.raw(4))[0]

    def rd(self) -> float:
        return struct.unpack("<d", self.raw(8))[0]

    def bs(self) -> int:
        code = self.bb()
        return (self.rs() if code == 0 else self.rc() if code == 1
                else 0 if code == 2 else 256)

    def bl(self) -> int:
        code = self.bb()
        if code == 3:
            raise CadError(BROKEN)
        return self.rl() if code == 0 else self.rc() if code == 1 else 0

    def bll(self) -> int:
        return int.from_bytes(self.raw(self.bits(3)), "little")

    def bd(self) -> float:
        code = self.bb()
        if code == 3:
            raise CadError(BROKEN)
        return self.rd() if code == 0 else 1.0 if code == 1 else 0.0

    def dd(self, default: float) -> float:
        code = self.bb()
        if code == 0:
            return default
        if code == 3:
            return self.rd()
        old = struct.pack("<d", default)
        if code == 1:
            return struct.unpack("<d", self.raw(4) + old[4:])[0]
        new = self.raw(6)
        return struct.unpack("<d", new[2:] + new[:2] + old[6:])[0]

    def bd3(self) -> Tuple[float, float, float]:
        return (self.bd(), self.bd(), self.bd())

    def rd2(self) -> Point:
        return (self.rd(), self.rd())

    def mc(self) -> int:
        """A modular char, without a sign."""
        value = shift = 0
        while True:
            byte = self.rc()
            value |= (byte & 0x7F) << shift
            if not byte & 0x80:
                return value
            shift += 7
            if shift > 63:
                raise CadError(BROKEN)

    def mc_signed(self) -> int:
        value = shift = 0
        while True:
            byte = self.rc()
            if not byte & 0x80:
                value |= (byte & 0x3F) << shift
                return -value if byte & 0x40 else value
            value |= (byte & 0x7F) << shift
            shift += 7
            if shift > 63:
                raise CadError(BROKEN)

    def ms(self) -> int:
        """A modular short."""
        value = shift = 0
        while True:
            short = self.rs()
            value |= (short & 0x7FFF) << shift
            if not short & 0x8000:
                return value
            shift += 15
            if shift > 30:
                raise CadError(BROKEN)

    def h(self, of: int = 0) -> int:
        """A reference: a handle, or how far one is from ``of``."""
        form = self.rc()
        code, size = form >> 4, form & 15
        if size > 8:
            raise CadError(BROKEN)
        value = int.from_bytes(self.raw(size), "big")
        if code <= 5:
            return value
        if code == 6:
            return of + 1
        if code == 8:
            return of - 1
        if code == 0xA:
            return of + value
        if code == 0xC:
            return of - value
        raise CadError(BROKEN)


# --------------------------------------------------------------------------
# the two compressions
# --------------------------------------------------------------------------

def unpack_2004(data: bytes, limit: int) -> bytes:
    """A page of 2004, or 2010 and later, unpacked; never past ``limit``."""
    out = bytearray()
    at = 0

    def count(low: int, full: int) -> int:
        """A length too long for its bits: zeros are 255 each."""
        nonlocal at
        if low:
            return low
        total = full
        while data[at] == 0:
            total += 255
            at += 1
            if total > limit:
                raise CadError(BROKEN)
        total += data[at]
        at += 1
        return total

    def literal(size: int) -> None:
        nonlocal at
        if at + size > len(data) or len(out) + size > limit:
            raise CadError(BROKEN)
        out.extend(data[at:at + size])
        at += size

    code = data[at]
    at += 1
    if code > 0x11:
        literal(code - 17)
        code = data[at]
        at += 1
    if code & 0xF0 == 0:
        literal(count(code & 15, 15) + 3)
        code = data[at]
        at += 1
    while code != 0x11:
        if code >= 0x40:
            size = (code >> 4) - 1
            back = ((code >> 2) & 3 | data[at] << 2) + 1
            at += 1
        elif code >= 0x10:
            if code >= 0x20:
                size, back = count(code & 31, 31) + 2, 1
            else:
                size = count(code & 7, 7) + 2
                back = ((code & 8) << 11) + 0x4000
            code = data[at]
            back += code >> 2 | data[at + 1] << 6
            at += 2
        else:
            raise CadError(BROKEN)
        _repeat(out, size, back, limit)
        size = code & 3
        if size == 0:
            code = data[at]
            at += 1
            if code & 0xF0:
                continue
            size = count(code & 15, 15) + 3
        literal(size)
        code = data[at]
        at += 1
    return bytes(out)


def _repeat(out: bytearray, size: int, back: int, limit: int) -> None:
    """What was written ``back`` bytes ago, again; it may run into
    itself."""
    if not 0 < back <= len(out) or len(out) + size > limit:
        raise CadError(BROKEN)
    start = len(out) - back
    if back >= size:
        out.extend(out[start:start + size])
    else:
        part = bytes(out[start:])
        out.extend((part * (size // back + 1))[:size])


# how the bytes of a short run lie in a 2007 page: from the back, in these
# pieces, one, two and three turned round
_RUNS = {
    1: (1,), 2: (2,), 3: (3,), 4: (4,), 5: (1, 4), 6: (1, 4, 1),
    7: (2, 4, 1), 8: (8,), 9: (1, 8), 10: (1, 8, 1), 11: (2, 8, 1),
    12: (4, 8), 13: (1, 4, 8), 14: (1, 4, 8, 1), 15: (2, 4, 8, 1),
    16: (16,), 17: (8, 1, 8), 18: (1, 16, 1), 19: (3, 16), 20: (4, 8, 8),
    21: (1, 4, 8, 8), 22: (2, 4, 8, 8), 23: (3, 4, 8, 8), 24: (8, 16),
    25: (8, 1, 16), 26: (1, 8, 1, 16), 27: (2, 8, 1, 16), 28: (4, 8, 8, 8),
    29: (1, 4, 8, 8, 8), 30: (2, 4, 8, 8, 8), 31: (1, 4, 8, 8, 8, 2)}


def _piece(data: bytes) -> bytes:
    if len(data) == 16:
        return data[8:] + data[:8]
    return data if len(data) >= 4 else data[::-1]


def _unmix(data: bytes) -> bytes:
    """A run of literal bytes of a 2007 page put in order."""
    out = []
    at = 0
    while len(data) - at >= 32:
        part = data[at:at + 32]
        out += [part[24:], part[16:24], part[8:16], part[:8]]
        at += 32
    rest = data[at:]
    if rest:
        end = len(rest)
        for size in _RUNS[end]:
            out.append(_piece(rest[end - size:end]))
            end -= size
    return b"".join(out)


def unpack_2007(data: bytes, size: int) -> bytes:
    """A page of 2007 unpacked to exactly ``size`` bytes."""
    out = bytearray()
    end = len(data)
    code, at, length, back = data[0], 1, 0, 0
    if code & 0xF0 == 0x20:
        at = 4
        length = data[3] & 7

    def order() -> None:
        """One instruction: how much to repeat, and from how far back."""
        nonlocal at, code, length, back
        kind = code >> 4
        if kind == 0:
            length = (code & 15) + 0x13
            back = data[at]
            code = data[at + 1]
            at += 2
            length += (code >> 3) & 0x10
            back += ((code & 0x78) << 5) + 1
        elif kind == 1:
            length = (code & 15) + 3
            back = data[at]
            code = data[at + 1]
            at += 2
            back += ((code & 0xF8) << 5) + 1
        elif kind == 2:
            back = data[at] | data[at + 1] << 8
            at += 2
            length = code & 7
            if not code & 8:
                code = data[at]
                at += 1
                length += code & 0xF8
            else:
                back += 1
                length += data[at] << 3
                code = data[at + 1]
                at += 2
                length += ((code & 0xF8) << 8) + 0x100
        else:
            length = kind
            back = code & 15
            code = data[at]
            at += 1
            back += ((code & 0xF8) << 1) + 1

    while at < end:
        if length == 0:
            length = code + 8
            if length == 0x17:
                more = data[at]
                at += 1
                length += more
                if more == 0xFF:
                    while True:
                        more = data[at] | data[at + 1] << 8
                        at += 2
                        length += more
                        if more != 0xFFFF:
                            break
                        if length > size:
                            raise CadError(BROKEN)
        if at + length > end or len(out) + length > size:
            raise CadError(BROKEN)
        out += _unmix(data[at:at + length])
        at += length
        if at >= end:
            break
        code = data[at]
        at += 1
        order()
        while True:
            _repeat(out, length, back, size)
            length = code & 7
            if length or at >= end:
                break
            code = data[at]
            at += 1
            if code >> 4 == 0:
                break
            if code >> 4 == 15:
                code &= 15
            order()
    return bytes(out).ljust(size, b"\0")


def _gathered(data: bytes, rows: int, size: int) -> bytes:
    """A 2007 page's bytes, which are spread over ``rows`` Reed-Solomon
    blocks, ``size`` of data in each. What checks them is not used: a file
    that arrived whole needs no repair."""
    if rows < 1 or len(data) < rows * size:
        raise CadError(BROKEN)
    return b"".join(data[i:rows * size:rows] for i in range(rows))


# --------------------------------------------------------------------------
# the sections of a file
# --------------------------------------------------------------------------

def _mask(count: int) -> bytes:
    """The noise 2004 lays over its header."""
    out, seed = bytearray(), 1
    for _ in range(count):
        seed = (seed * 0x343FD + 0x269EC3) & 0xFFFFFFFF
        out.append((seed >> 16) & 0xFF)
    return bytes(out)


def _cut(data: bytes, at: int, size: int) -> bytes:
    if at < 0 or size < 0 or at + size > len(data):
        raise CadError(BROKEN)
    return data[at:at + size]


def _fits(packed: int, full: int) -> None:
    """Whether so few bytes can hold so many."""
    if not 0 <= full <= min(MAX_SECTION, packed * MAX_RATIO + 1024):
        raise CadError(BROKEN)


def _sections_2000(data: bytes) -> Dict[str, Tuple[int, int]]:
    """Where a section starts and how long it is, by its name."""
    count = struct.unpack_from("<I", data, 0x15)[0]
    if count > 64:
        raise CadError(BROKEN)
    out = {}
    for i in range(count):
        number, at, size = struct.unpack_from("<BII", data, 0x19 + 9 * i)
        name = {0: "Header", 1: "Classes", 2: "Handles"}.get(number)
        if name:
            _cut(data, at, size)
            out[name] = (at, size)
    return out


def _map_page(data: bytes, at: int) -> bytes:
    """One of the two maps of a 2004 file."""
    _kind, full, packed, _how, _sum = struct.unpack("<5I",
                                                    _cut(data, at, 20))
    _fits(packed, full)
    return unpack_2004(_cut(data, at + 20, packed), full)


def _sections_2004(data: bytes, wanted) -> Dict[str, bytes]:
    head = bytes(a ^ b for a, b in zip(_cut(data, 0x80, 0x6C),
                                       _mask(0x6C)))
    if head[:11] != b"AcFssFcAJMB":
        raise CadError(BROKEN)
    at = struct.unpack_from("<Q", head, 0x54)[0] + 0x100
    map_id = struct.unpack_from("<I", head, 0x5C)[0]

    pages: Dict[int, int] = {}
    where, held, p = 0x100, _map_page(data, at), 0
    while p + 8 <= len(held):
        number, size = struct.unpack_from("<iI", held, p)
        p += 8
        if number >= 0:
            pages[number] = where
        else:
            p += 16                     # a gap says more of itself
        where += size

    if map_id not in pages:
        raise CadError(BROKEN)
    held = _map_page(data, pages[map_id])
    count, p = struct.unpack_from("<I", held, 0)[0], 20
    out: Dict[str, bytes] = {}
    for _ in range(min(count, 256)):
        size, n, full, _u, packed, _id, secret = struct.unpack_from(
            "<Q6I", held, p)
        name = held[p + 32:p + 96].split(b"\0")[0].decode("latin-1")
        p += 96
        if p + 16 * n > len(held):
            raise CadError(BROKEN)
        chosen = [struct.unpack_from("<IIQ", held, p + 16 * i)
                  for i in range(n)]
        p += 16 * n
        name = name.replace("AcDb:", "")
        if name not in wanted:
            continue
        if secret == 1:
            raise CadError("the DWG has a password. Save it without one in "
                           "AutoCAD, and load that")
        if size > MAX_SECTION or not 0 < full <= 0x1000000:
            raise CadError(BROKEN)
        _fits(sum(c[1] for c in chosen) + 64, size)
        # a page that is nothing but zeros is not in the file
        section = bytearray(size)
        for number, _packed, start in chosen:
            if number not in pages or start > size:
                raise CadError(BROKEN)
            at = pages[number]
            noise = 0x4164536B ^ at
            words = [w ^ noise for w in struct.unpack(
                "<8I", _cut(data, at, 32))]
            if words[0] != 0x4163043B:
                raise CadError("the DWG is broken, or has a password, and "
                               "cannot be read")
            page = _cut(data, at + 32, words[2])
            if packed == 2:
                _fits(len(page), full)
                page = unpack_2004(page, full)
            section[start:start + len(page)] = page[:size - start]
        out[name] = bytes(section)
    return out


def _page_2007(data: bytes, at: int, packed: int, full: int, times: int
               ) -> bytes:
    """One of the two maps of a 2007 file."""
    _fits(packed, full)
    if not 0 < times < 1024:
        raise CadError(BROKEN)
    rows = (((packed + 7) & ~7) * times + 238) // 239
    held = _gathered(_cut(data, 0x480 + at, rows * 255), rows, 239)
    return unpack_2007(held[:packed], full) if packed < full \
        else held[:full]


def _sections_2007(data: bytes, wanted) -> Dict[str, bytes]:
    held = _gathered(_cut(data, 0x80, 3 * 255), 3, 239)
    packed = struct.unpack_from("<i", held, 24)[0]
    head = unpack_2007(_cut(held, 32, packed), 0x110) if packed > 0 \
        else _cut(held, 32, 0x110)
    say = struct.unpack("<34Q", head)
    held = _page_2007(data, say[7], say[10], say[11], say[3])
    pages: Dict[int, Tuple[int, int]] = {}
    where = 0
    for p in range(0, len(held) - 15, 16):
        size, number = struct.unpack_from("<qq", held, p)
        if size < 0:
            raise CadError(BROKEN)
        pages[abs(number)] = (where, size)
        where += size

    if say[24] not in pages:
        raise CadError(BROKEN)
    held = _page_2007(data, pages[say[24]][0], say[22], say[25], say[27])
    out: Dict[str, bytes] = {}
    p = 0
    while p + 64 <= len(held):
        size, _full, secret, _hash, letters, _u, coding, n = \
            struct.unpack_from("<8Q", held, p)
        p += 64
        if p + letters > len(held) or n > len(held):
            raise CadError(BROKEN)
        name = held[p:p + letters].decode("utf-16-le", "replace").replace(
            "\0", "").replace("AcDb:", "")
        p += letters
        if p + 56 * n > len(held):
            raise CadError(BROKEN)
        chosen = [struct.unpack_from("<7Q", held, p + 56 * i)
                  for i in range(n)]
        p += 56 * n
        if name not in wanted:
            continue
        if secret == 1:
            raise CadError("the DWG has a password. Save it without one in "
                           "AutoCAD, and load that")
        if size > MAX_SECTION:
            raise CadError(BROKEN)
        _fits(sum(c[4] for c in chosen) + 64, size)
        section = bytearray(size)
        for start, _room, number, full, packed, _sum, _crc in chosen:
            if number not in pages or start + full > size:
                raise CadError(BROKEN)
            at, room = pages[number]
            page = _cut(data, 0x480 + at, room)
            if coding == 4:
                rows = (((packed + 7) & ~7) + 250) // 251
                page = _gathered(page, rows, 251)
            if packed != full:
                _fits(packed, full)
                page = unpack_2007(_cut(page, 0, packed), full)
            section[start:start + full] = _cut(page, 0, full)
        out[name] = bytes(section)
    return out


def _handles(data: bytes) -> Dict[int, int]:
    """Where every object starts, by its handle."""
    out: Dict[int, int] = {}
    at = 0
    while at + 2 <= len(data):
        size = data[at] << 8 | data[at + 1]
        if size <= 2:
            break
        page = Bits(data, (at + 2) * 8, min(at + size, len(data)) * 8)
        handle = where = 0
        while page.at < page.end:
            step = page.mc()
            where += page.mc_signed()
            handle += step
            if step:
                out[handle] = where
        if len(out) > MAX_OBJECTS:
            raise CadError("there is far more in it than a title block")
        at += size + 2
    return out


# --------------------------------------------------------------------------
# the objects
# --------------------------------------------------------------------------

TEXT, ATTRIB, ATTDEF, BLOCK, ENDBLK, SEQEND, INSERT, MINSERT = range(1, 9)
VERTEX_2D, POLYLINE_2D = 0x0A, 0x0F
ARC, CIRCLE, LINE = 0x11, 0x12, 0x13
SOLID, TRACE, VIEWPORT, ELLIPSE, SPLINE = 0x1F, 0x20, 0x22, 0x23, 0x24
MTEXT = 0x2C
BLOCK_CONTROL, BLOCK_HEADER, LAYER = 0x30, 0x31, 0x33
LWPOLYLINE = 0x4D


class _Common:
    """What every entity says before it says what it is."""

    __slots__ = ("owner", "mode", "layer", "shown", "width")

    def __init__(self) -> None:
        self.owner = self.mode = self.layer = 0
        self.shown = True
        self.width = 0.0


class _Object:
    """One object open to read: its data, its references, its texts."""

    def __init__(self, data: bytes, at: int, version: int,
                 page: str) -> None:
        self.version, self.page = version, page
        head = Bits(data, at * 8)
        size = head.ms()
        apart = head.mc() if version >= R2010 else 0
        self.start = head.at
        self.stop = head.at + size * 8
        self.data = Bits(data, head.at, self.stop)
        self.refs: Optional[Bits] = None
        self.texts: Optional[Bits] = None
        if version >= R2010:
            code = self.data.bb()
            self.kind = (self.data.rc() if code == 0
                         else 0x1F0 + self.data.rc() if code == 1
                         else self.data.rs())
            self._split(size * 8 - apart)
        else:
            self.kind = self.data.bs()

    def _split(self, size: int) -> None:
        """The references start ``size`` bits in, and from 2007 the texts
        end just before them."""
        at = self.start + size
        raw = self.data.data
        if not self.start <= at <= self.stop:
            raise CadError(BROKEN)
        self.refs = Bits(raw, at, self.stop)
        if self.version < R2007:
            return
        self.texts = Bits(raw, at, at)
        flag = at - 1
        if flag < self.start or not Bits(raw, flag, at).b():
            return
        end = flag - 16
        if end < self.start:
            raise CadError(BROKEN)
        length = Bits(raw, end, flag).rs()
        if length & 0x8000:
            end -= 16
            if end < self.start:
                raise CadError(BROKEN)
            length = length & 0x7FFF | Bits(raw, end, end + 16).rs() << 15
        if end - length < self.start:
            raise CadError(BROKEN)
        self.texts = Bits(raw, end - length, end)

    def text(self) -> str:
        if self.texts is not None:
            if self.texts.at >= self.texts.end:
                return ""
            count = self.texts.bs()
            return self.texts.raw(count * 2).decode(
                "utf-16-le", "replace").replace("\0", "")
        count = self.data.bs()
        raw = self.data.raw(count)
        return raw.decode(self.page, "replace").replace("\0", "")

    def _opening(self) -> int:
        """Everything up to the handle and past what programs hung on it;
        the handle."""
        d = self.data
        if R2000 <= self.version < R2010:
            self._split(d.rl())
        handle = d.h()
        while True:
            size = d.bs()
            if not size:
                return handle
            d.h()
            d.skip(size * 8)

    def _reactors(self) -> None:
        d, refs = self.data, self.refs
        count = d.bl()
        if count * 8 > refs.end - refs.at:
            raise CadError(BROKEN)
        for _ in range(count):
            refs.h()
        if self.version < R2004 or not d.b():
            refs.h()
        if self.version >= R2013:
            d.b()

    def open(self) -> Tuple[int, int]:
        """A table's entry or any other object that is not drawn:
        (handle, owner)."""
        handle = self._opening()
        if self.version < R2000:
            self._split(self.data.rl())
        owner = self.refs.h(handle)
        self._reactors()
        return handle, owner

    def open_entity(self) -> Tuple[int, _Common]:
        d, version = self.data, self.version
        handle = self._opening()
        if d.b():                       # a picture of itself
            size = d.bll() if version >= R2010 else d.rl()
            d.skip(size * 8)
        if version < R2000:
            self._split(d.rl())
        return handle, self.mode(handle)

    def mode(self, handle: int) -> _Common:
        """Whose an entity is and how it looks."""
        d, version = self.data, self.version
        out = _Common()
        out.mode = d.bb()
        if out.mode == 0:
            out.owner = self.refs.h(handle)
        self._reactors()
        if version < R2000:
            out.layer = self.refs.h()
            if not d.b():
                self.refs.h()
        if version < R2004 and not d.b():
            self.refs.h(handle)
            self.refs.h(handle)
        colour = d.bs()
        if version >= R2004:
            if colour & 0x4000:
                self.refs.h()
            elif colour & 0x8000:
                d.bl()
            if colour & 0x2000:
                d.bl()
        d.bd()                          # the scale of its line type
        if version < R2000:
            out.shown = not d.bs() & 1
            return out
        out.layer = self.refs.h()
        if d.bb() == 3:
            self.refs.h()
        if version >= R2007:
            if d.bb() == 3:
                self.refs.h()
            d.rc()
        if d.bb() == 3:
            self.refs.h()
        if version >= R2010:
            for _ in range(3):
                if d.b():
                    self.refs.h()
        out.shown = not d.bs() & 1
        out.width = _weight(d.rc())
        return out

    def table_flags(self) -> None:
        if self.version >= R2007:
            self.data.bs()
        else:
            self.data.b()
            self.data.bs()
            self.data.b()

    def thickness(self) -> None:
        if self.version < R2000 or not self.data.b():
            self.data.bd()

    def flipped(self) -> bool:
        """Whether it is drawn on the back of the sheet."""
        if self.version >= R2000 and self.data.b():
            return False
        return self.data.bd3()[2] < 0


def _line(o: _Object) -> Tuple[Point, Point]:
    d = o.data
    if o.version < R2000:
        a, b = d.bd3(), d.bd3()
        return a[:2], b[:2]
    d.b()
    x0 = d.rd()
    x1 = d.dd(x0)
    y0 = d.rd()
    y1 = d.dd(y0)
    return (x0, y0), (x1, y1)


def _flip(p: Point, flipped: bool) -> Point:
    return (-p[0], p[1]) if flipped else (p[0], p[1])


def _text_data(o: _Object) -> Dict[str, Any]:
    """A TEXT, and the same part of an ATTRIB and an ATTDEF."""
    d = o.data
    out: Dict[str, Any] = {"turn": 0.0, "across": 0, "up": 0}
    if o.version < R2000:
        d.bd()
        out["at"], out["to"] = d.rd2(), d.rd2()
        flipped = d.bd3()[2] < 0
        d.bd()
        d.bd()
        out["turn"], out["height"] = d.bd(), d.bd()
        d.bd()
        out["words"] = o.text()
        d.bs()
        out["across"], out["up"] = d.bs(), d.bs()
    else:
        flags = d.rc()
        if not flags & 1:
            d.rd()
        at = out["at"] = out["to"] = d.rd2()
        if not flags & 2:
            out["to"] = (d.dd(at[0]), d.dd(at[1]))
        flipped = o.flipped()
        o.thickness()
        if not flags & 4:
            d.rd()
        if not flags & 8:
            out["turn"] = d.rd()
        out["height"] = d.rd()
        if not flags & 16:
            d.rd()
        out["words"] = o.text()
        if not flags & 32:
            d.bs()
        if not flags & 64:
            out["across"] = d.bs()
        if not flags & 128:
            out["up"] = d.bs()
    out["turn"] = math.degrees(out["turn"]) * (-1.0 if flipped else 1.0)
    out["at"], out["to"] = _flip(out["at"], flipped), _flip(out["to"],
                                                            flipped)
    return out


def _mtext_data(o: _Object) -> Dict[str, Any]:
    d = o.data
    at = d.bd3()
    d.bd3()
    along = d.bd3()
    wide = d.bd()
    if o.version >= R2007:
        d.bd()
    height = d.bd()
    attach = d.bs()
    d.bs()
    d.bd()
    d.bd()
    raw = o.text()
    spacing = 1.0
    if o.version >= R2000:
        d.bs()
        spacing = d.bd()
        d.b()
    return {"at": at[:2], "height": height, "raw": raw, "attach": attach,
            "turn": math.degrees(math.atan2(along[1], along[0])),
            "wide": wide, "spacing": spacing}


def _mtext_rest(o: _Object) -> None:
    """What follows in an MTEXT of 2004 and later: an attribute of more
    than one line has its tag after it."""
    d = o.data
    if o.version >= R2004:
        fill = d.bl()
        if fill & 1 or (o.version >= R2018 and fill & 0x10):
            d.bd()
            d.bs()
            d.bl()
            named = d.rc()
            for bit in (1, 2):
                if named & bit:
                    o.text()
            d.bl()
    if o.version >= R2018 and d.b():
        d.bs()
        d.b()
        o.refs.h()
        d.bl()
        d.bd3()
        d.bd3()
        for _ in range(4):
            d.bd()
        kind = d.bs()
        if kind:
            count = d.bl()
            d.bd()
            d.bd()
            auto = d.b()
            d.b()
            if not auto and kind == 2:
                if count > cadfile.MAX_POINTS:
                    raise CadError(BROKEN)
                for _ in range(count):
                    d.bd()


def _attribute(o: _Object, layer: str) -> Optional[Entity]:
    held = _text_data(o)
    d = o.data
    lines = 1
    block = None
    if o.version >= R2010:
        d.rc()
    if o.version >= R2018:
        lines = d.rc()
    if lines in (2, 4):
        # more than one line: a whole MTEXT stands in it
        o.mode(0)
        block = _mtext_data(o)
        _mtext_rest(o)
        size = d.bs()
        if size:
            d.skip(size * 8)
            o.refs.h()
            d.bs()
    tag = o.text().strip()
    d.bs()
    flags = d.rc()
    if flags & 1:
        return None
    if block is not None and block["raw"]:
        made = cadfile.mtext_entity(
            layer, block["at"], block["height"], block["raw"],
            block["attach"], block["turn"], block["wide"], block["spacing"])
        if made is not None:
            for text in made.data["texts"]:
                text.tag, text.fixed = tag, bool(flags & 2)
            return made
    return cadfile.text_entity(layer, held["at"], held["to"], held["height"],
                               held["words"], held["across"], held["up"],
                               held["turn"], tag, bool(flags & 2))


def _polyline(o: _Object) -> Dict[str, Any]:
    d = o.data
    flags = d.bs()
    if flags & 4:
        d.bd()
    if flags & 8:
        d.bd()
    if flags & 2:
        d.bd()
    flipped = bool(flags & 1) and d.bd3()[2] < 0
    count = d.bl()
    bulges = d.bl() if flags & 0x10 else 0
    numbers = d.bl() if flags & 0x400 else 0
    widths = d.bl() if flags & 0x20 else 0
    if max(count, bulges, numbers, widths) > cadfile.MAX_POINTS:
        raise CadError(BROKEN)
    points: List[Point] = []
    for i in range(count):
        if i == 0 or o.version < R2000:
            points.append(d.rd2())
        else:
            x, y = points[-1]
            points.append((d.dd(x), d.dd(y)))
    bent = [d.bd() for _ in range(bulges)] + [0.0] * (count - bulges)
    sign = -1.0 if flipped else 1.0
    return {"points": [(_flip(p, flipped), b * sign)
                       for p, b in zip(points, bent)],
            "closed": bool(flags & 0x200)}


def _spline(o: _Object) -> Dict[str, Any]:
    d = o.data
    kind = d.bl()
    if o.version >= R2013:
        flags, knot = d.bl(), d.bl()
        kind = 1 if knot == 15 or not flags & 1 else 2
    out: Dict[str, Any] = {"degree": d.bl(), "ctrl": [], "fit": [],
                           "knots": [], "weights": []}
    knots = points = fits = weighted = 0
    if kind == 1:
        for _ in range(3):
            d.b()
        d.bd()
        d.bd()
        knots, points, weighted = d.bl(), d.bl(), d.b()
    elif kind == 2:
        d.bd()
        d.bd3()
        d.bd3()
        fits = d.bl()
    if max(knots, points, fits) > cadfile.MAX_POINTS:
        raise CadError(BROKEN)
    out["knots"] = [d.bd() for _ in range(knots)]
    for _ in range(points):
        out["ctrl"].append(d.bd3()[:2])
        if weighted:
            out["weights"].append(d.bd())
    out["fit"] = [d.bd3()[:2] for _ in range(fits)]
    return out


def _insert(o: _Object) -> Dict[str, Any]:
    d = o.data
    at = d.bd3()
    sx = sy = 1.0
    if o.version < R2000:
        sx, sy, _sz = d.bd3()
    else:
        how = d.bb()
        if how == 0:
            sx = d.rd()
            sy = d.dd(sx)
            d.dd(sx)
        elif how == 1:
            sy = d.dd(1.0)
            d.dd(1.0)
        elif how == 2:
            sx = sy = d.rd()
    turn = d.bd()
    flipped = d.bd3()[2] < 0
    if d.b() and o.version >= R2004:
        d.bl()
    return {"block": o.refs.h(), "at": (at[0], at[1]), "scale": (sx, sy),
            "turn": math.degrees(turn), "mirrored": flipped, "attribs": []}


class _BlockHeader:
    def __init__(self, o: _Object) -> None:
        o.open()
        self.name = o.text()
        o.table_flags()
        d = o.data
        d.b()
        d.b()
        outside = d.b() | d.b()
        if o.version >= R2000:
            d.b()
        owned = d.bl() if o.version >= R2004 and not outside else 0
        base = d.bd3()
        self.base: Point = (base[0], base[1])
        o.text()
        inserts = 0
        if o.version >= R2000:
            while d.rc():
                inserts += 1
            o.text()
            d.skip(d.bl() * 8)
        refs = o.refs
        refs.h()
        refs.h()
        if o.version < R2004:
            if not outside:
                refs.h()
                refs.h()
        else:
            if owned * 8 > refs.end - refs.at:
                raise CadError(BROKEN)
            for _ in range(owned):
                refs.h()
        refs.h()
        self.layout = 0
        if o.version >= R2000:
            for _ in range(inserts):
                refs.h()
            self.layout = refs.h()


def _layout(o: _Object, block: Block) -> Space:
    o.open()
    d = o.data
    o.text()
    o.text()
    d.bs()
    left, bottom, _right, _top = d.bd(), d.bd(), d.bd(), d.bd()
    size = (d.bd(), d.bd())
    o.text()
    origin = (d.bd(), d.bd())
    units, turned = d.bs(), d.bs()
    d.bs()
    for _ in range(4):
        d.bd()
    if o.version < R2004:
        o.text()
    d.bd()
    d.bd()
    o.text()
    d.bs()
    d.bd()
    d.bd()
    d.bd()
    if o.version >= R2004:
        d.bs()
        d.bs()
        d.bs()
    name = o.text().strip()
    order = d.bl()
    return cadfile.paper_space(name or "Sheet", block, order, size,
                               (left, bottom), origin, units, turned)


class _Reader:

    def __init__(self, data: bytes, version: int, page: str,
                 where: Dict[int, int]) -> None:
        self.data, self.version, self.page = data, version, page
        self.where = where
        self.file = CadFile(version="AC%d" % version)
        self.layers: Dict[int, str] = {}
        self.headers: Dict[int, _BlockHeader] = {}
        self.blocks: Dict[int, Block] = {}
        self.found: List[Tuple[int, _Common, Entity]] = []
        self.corners: Dict[int, List[Tuple[int, Point, float]]] = {}
        self.model = self.paper = 0

    def object(self, handle: int) -> _Object:
        return _Object(self.data, self.where[handle], self.version,
                       self.page)

    def read(self) -> CadFile:
        kinds: Dict[int, int] = {}
        for handle in self.where:
            try:
                kinds[handle] = self.object(handle).kind
            except (CadError, IndexError, struct.error):
                self.file.skipped += 1
        for handle, kind in kinds.items():
            if kind in (LAYER, BLOCK_HEADER, BLOCK_CONTROL):
                self._try(self._table, handle, kind)
        if not self.headers:
            raise CadError(BROKEN)
        for handle, kind in kinds.items():
            if kind in _DRAWN:
                self._try(self._entity, handle, kind)
        self._put_together()
        return self.file

    def _try(self, what, handle: int, kind: int) -> None:
        try:
            what(self.object(handle), handle, kind)
        except (CadError, ValueError, IndexError, KeyError, struct.error,
                OverflowError, LookupError):
            self.file.skipped += 1

    def _table(self, o: _Object, handle: int, kind: int) -> None:
        if kind == BLOCK_CONTROL:
            o.open()
            count = o.data.bl()
            if count * 8 > o.refs.end - o.refs.at:
                raise CadError(BROKEN)
            for _ in range(count):
                o.refs.h()
            self.model, self.paper = o.refs.h(), o.refs.h()
            return
        if kind == BLOCK_HEADER:
            self.headers[handle] = _BlockHeader(o)
            return
        o.open()
        name = o.text() or "0"
        o.table_flags()
        if self.version < R2000:
            frozen, off = o.data.b(), o.data.b()
            layer = Layer(not (frozen or off))
        else:
            values = o.data.bs()
            # frozen, off, and not plotted are all not on the sheet
            layer = Layer(not values & 3 and bool(values & 16),
                          _weight(values >> 5 & 31))
        self.layers[handle] = name
        self.file.layers[name] = layer

    def _entity(self, o: _Object, handle: int, kind: int) -> None:
        number, common = o.open_entity()
        if number != handle:
            raise CadError(BROKEN)
        if kind == VERTEX_2D:
            d = o.data
            flags = d.rc()
            at = d.bd3()
            if d.bd() >= 0:
                d.bd()
            if not flags & 16:
                self.corners.setdefault(common.owner, []).append(
                    (handle, (at[0], at[1]), d.bd()))
            return
        if not common.shown:
            return
        layer = self.layers.get(common.layer, "0")
        entity = self._drawn(o, kind, layer, common.width)
        if entity is not None:
            self.found.append((handle, common, entity))

    def _drawn(self, o: _Object, kind: int, layer: str, width: float
               ) -> Optional[Entity]:
        d = o.data
        if kind == LINE:
            a, b = _line(o)
            return Entity("line", layer, width, {"a": a, "b": b})
        if kind in (CIRCLE, ARC):
            c, r = d.bd3(), d.bd()
            o.thickness()
            flipped = o.flipped()
            a0 = a1 = 0.0
            if kind == ARC:
                a0, a1 = math.degrees(d.bd()), math.degrees(d.bd())
            return cadfile.round_entity(kind == ARC, layer, width, c[:2], r,
                                        a0, a1, flipped)
        if kind == ELLIPSE:
            c, axis, up = d.bd3(), d.bd3(), d.bd3()
            ratio, t0, t1 = d.bd(), d.bd(), d.bd()
            return cadfile.ellipse_entity(layer, width, c[:2], axis[:2],
                                          ratio, t0, t1, up[2] < 0)
        if kind == LWPOLYLINE:
            held = _polyline(o)
            return cadfile.poly_entity(layer, width, held["points"],
                                       held["closed"])
        if kind == POLYLINE_2D:
            flags = d.bs()
            d.bs()
            d.bd()
            d.bd()
            o.thickness()
            d.bd()
            return Entity("poly", layer, width, {
                "points": [], "closed": bool(flags & 1),
                "flipped": o.flipped()})
        if kind == SPLINE:
            return Entity("spline", layer, width, _spline(o))
        if kind in (SOLID, TRACE):
            o.thickness()
            d.bd()
            a, b, c, e = d.rd2(), d.rd2(), d.rd2(), d.rd2()
            flipped = o.flipped()
            return Entity("solid", layer, width, {
                "points": [_flip(p, flipped) for p in (a, b, e, c)]})
        if kind == TEXT:
            held = _text_data(o)
            return cadfile.text_entity(
                layer, held["at"], held["to"], held["height"],
                held["words"], held["across"], held["up"], held["turn"])
        if kind in (ATTRIB, ATTDEF):
            entity = _attribute(o, layer)
            if entity is not None and kind == ATTRIB:
                entity.data["value"] = True
            return entity
        if kind == MTEXT:
            held = _mtext_data(o)
            return cadfile.mtext_entity(
                layer, held["at"], held["height"], held["raw"],
                held["attach"], held["turn"], held["wide"], held["spacing"])
        if kind in (INSERT, MINSERT):
            return Entity("insert", layer, width, _insert(o))
        return Entity("view", layer, width, {})

    def _put_together(self) -> None:
        file = self.file
        names = set()
        for handle, header in self.headers.items():
            name = header.name or "*"
            # blocks without a name of their own all write the same one
            if name.upper() in names:
                name = "%s|%X" % (name, handle)
            names.add(name.upper())
            block = Block(name, header.base)
            self.blocks[handle] = block
            file.blocks[name.upper()] = block
        for handle, name in ((self.model, "*MODEL_SPACE"),
                             (self.paper, "*PAPER_SPACE")):
            if handle not in self.blocks:
                block = next((b for b in self.blocks.values()
                              if b.name.upper() == name), None)
                if block is not None:
                    self.blocks[handle] = block

        inserts = {h: e for h, _c, e in self.found if e.kind == "insert"}
        for handle, common, entity in self.found:
            if entity.kind == "poly" and "flipped" in entity.data:
                flipped = entity.data.pop("flipped")
                sign = -1.0 if flipped else 1.0
                entity.data["points"] = [
                    (_flip(p, flipped), bulge * sign) for _h, p, bulge
                    in sorted(self.corners.get(handle, []))]
                if not 2 <= len(entity.data["points"]) \
                        <= cadfile.MAX_POINTS:
                    continue
            if entity.data.pop("value", False):
                if common.owner in inserts:
                    inserts[common.owner].data["attribs"].append(entity)
                continue
            owner = {1: self.paper, 2: self.model}.get(common.mode,
                                                       common.owner)
            block = self.blocks.get(owner)
            if block is not None:
                block.entities.append(entity)
        for entity in inserts.values():
            held = self.blocks.get(entity.data["block"])
            entity.data["block"] = held.name.upper() if held else ""

        model = self.blocks.get(self.model)
        if model is not None:
            file.spaces.append(Space("Model", model))
        for handle, header in self.headers.items():
            block = self.blocks[handle]
            if handle == self.model or block is model:
                continue
            if header.layout in self.where:
                try:
                    file.spaces.append(_layout(self.object(header.layout),
                                               block))
                    continue
                except (CadError, ValueError, IndexError, struct.error,
                        LookupError):
                    file.skipped += 1
            if handle == self.paper and block.entities:
                file.spaces.append(Space("Layout1", block, True, 1))


_DRAWN = {TEXT, ATTRIB, ATTDEF, INSERT, MINSERT, VERTEX_2D, POLYLINE_2D, ARC,
          CIRCLE, LINE, SOLID, TRACE, VIEWPORT, ELLIPSE, SPLINE, MTEXT,
          LWPOLYLINE}


def read(data: bytes) -> CadFile:
    """What is drawn in a DWG, given as its bytes."""
    name = data[:6].decode("latin-1")
    version = int(name[2:]) if name[:2] == "AC" and name[2:].isdigit() else 0
    if version not in NAMES:
        raise CadError(
            "it is a DWG of a version InventCraft does not read (%s). Save "
            "it as an AutoCAD 2018 drawing or older, down to R14, and load "
            "that" % "".join(c for c in name if c.isalnum() or c == "."))
    try:
        page = _PAGES.get(struct.unpack_from("<H", data, 0x13)[0], "cp1252")
        b"".decode(page)
        if version <= R2000:
            # an object is found by where it is in the file
            at, size = _sections_2000(data)["Handles"]
            handles, objects = data[at:at + size], data
        else:
            held = (_sections_2007 if version == R2007 else _sections_2004)(
                data, ("Handles", "AcDbObjects"))
            handles, objects = held["Handles"], held["AcDbObjects"]
        return _Reader(objects, version, page, _handles(handles)).read()
    except CadError:
        raise
    except (ValueError, IndexError, KeyError, struct.error, OverflowError,
            LookupError, MemoryError, RecursionError, TypeError) as exc:
        raise CadError(BROKEN) from exc
