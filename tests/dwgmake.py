"""DWG files made for the tests, in every version the reader takes.

What a CadFile holds written as R14 to 2018, with the two compressions and
the page maps of 2004 and 2007. Only what core.dwgread looks at is in them:
AutoCAD would not open one, and no checksum is filled in.
"""
import math
import struct

from inventcraft.core import dwgread
from inventcraft.core.dwgwrite import Bits, _Writer, _modular_size

PAGE = 0x7400


def _across(bits, other):
    """One stretch of bits after another, not made whole bytes between."""
    bits.bits(other.value, other.n) if other.n else None


class Obj:
    def __init__(self, v, kind, handle, drawn):
        self.v, self.kind, self.handle, self.drawn = v, kind, handle, drawn
        self.head, self.size, self.main = Bits(), None, Bits()
        self.refs = Bits()
        self.texts = Bits() if v >= 1021 else None
        if v >= 1024:
            self.head.bb(0 if kind < 256 else 2)
            self.head.rc(kind) if kind < 256 else self.head.rs(kind)
        else:
            self.head.bs(kind)
        late = self.head if v < 1015 else self.main
        late.h(0, handle)
        late.bs(3)                      # something a program hung on it
        late.h(5, 0x12)
        late.raw(b"abc")
        late.bs(0)

    def text(self, words):
        if self.texts is not None:
            raw = words.encode("utf-16-le")
            self.texts.bs(len(raw) // 2)
            self.texts.raw(raw)
        else:
            raw = words.encode("cp1252", "replace")
            self.main.bs(len(raw))
            self.main.raw(raw)

    def extrusion(self, z=1.0):
        if self.v < 1015:
            self.main.bd3((0.0, 0.0, z))
        else:
            self.main.be((0.0, 0.0, z))

    def thick(self):
        self.main.bd(0.0) if self.v < 1015 else self.main.bt()

    def finish(self):
        v, out = self.v, Bits()
        _across(out, self.head)
        if v < 1024:
            at = out.n
            out.rl(0)
        _across(out, self.main)
        if self.texts is not None:
            _across(out, self.texts)
            if self.texts.n:
                n = self.texts.n
                if n >= 0x8000:
                    out.rs(n >> 15)
                    out.rs(n & 0x7FFF | 0x8000)
                else:
                    out.rs(n)
            out.b(self.texts.n > 0)
        end = out.n
        if v < 1024:
            out.patch(at, struct.pack("<I", end))
        _across(out, self.refs)
        out.pad()
        data = out.bytes()
        body = _modular_size(len(data))
        if v >= 1024:
            n = len(data) * 8 - end
            while n >= 0x80:
                body += bytes((n & 0x7F | 0x80,))
                n >>= 7
            body += bytes((n,))
        return body + data + b"\0\0"


class Maker:
    def __init__(self, file, v, layout=None):
        self.file, self.v, self.layout = file, v, layout
        self.objects, self.next = [], 0x20
        self.names = {}

    def new(self):
        self.next += 1
        return self.next

    def plain(self, kind, handle, owner):
        o = Obj(self.v, kind, handle, False)
        o.refs.h(4, owner)
        o.main.bl(0)
        if self.v >= 1018:
            o.main.b(1)
        else:
            o.refs.h(3, 0)
        if self.v >= 1027:
            o.main.b(0)
        return o

    def flags(self, o):
        if self.v >= 1021:
            o.main.bs(0)
        else:
            o.main.b(0)
            o.main.bs(0)
            o.main.b(0)

    def entity(self, kind, owner, e, mode=0):
        v, o = self.v, Obj(self.v, kind, self.new(), True)
        self.objects.append(o)
        target = o.head if v < 1015 else o.main
        target.b(0)
        o.main.bb(mode)
        if mode == 0:
            o.refs.h(4, owner)
        o.main.bl(1)
        o.refs.h(4, 0x12)               # somebody watches it
        if v >= 1018:
            o.main.b(1)
        else:
            o.refs.h(3, 0)
        if v >= 1027:
            o.main.b(0)
        layer = self.layers[e.layer]
        if v < 1015:
            o.refs.h(5, layer)
            o.main.b(1)
        if v < 1018:
            o.main.b(1)
        if v >= 1018:                   # a colour of its own, see-through
            o.main.bs(0xA000 - 0x10000)
            o.main.bl(0xC2FF0000 - (1 << 32))
            o.main.bl(0x02000080)
        else:
            o.main.bs(256)
        o.main.bd(1.0)
        if v < 1015:
            o.main.bs(0)
            return o
        o.refs.h(5, layer)
        o.main.bb(3)
        o.refs.h(5, 0x13)
        if v >= 1021:
            o.main.bb(0)
            o.main.rc(0)
        o.main.bb(0)
        if v >= 1024:
            for _ in range(3):
                o.main.b(0)
        o.main.bs(0)
        weight = round(e.width * 100)
        o.main.rc(dwgread._WEIGHTS.index(weight) if weight else 29)
        return o

    def words(self, o, t):
        """What TEXT, ATTRIB and ATTDEF have in common."""
        m, across = o.main, {"left": 0, "centre": 1, "right": 2}[t.align]
        turn = math.radians(t.turn)
        if self.v < 1015:
            m.bd(0.0)
            m.rd2((t.x, t.y))
            m.rd2((t.x, t.y))
            o.extrusion()
            m.bd(0.0)
            m.bd(0.0)
            m.bd(turn)
            m.bd(t.height)
            m.bd(1.0)
            o.text(t.text)
            m.bs(0)
            m.bs(across)
            m.bs(0)
            return
        flags = 1 | 4 | 16 | 32 | 128 | (0 if turn else 8) \
            | (0 if across else 2 | 64)
        m.rc(flags)
        m.rd2((t.x, t.y) if not across else (t.x - 3.0, t.y))
        if across:
            m.dd(t.x, t.x - 3.0)
            m.dd(t.y, t.y)
        o.extrusion()
        o.thick()
        if turn:
            m.rd(turn)
        m.rd(t.height)
        o.text(t.text)
        if across:
            m.bs(across)

    def draw(self, e, owner, mode):
        k, d = e.kind, e.data
        if k == "line":
            o = self.entity(0x13, owner, e, mode)
            (x0, y0), (x1, y1) = d["a"], d["b"]
            if self.v < 1015:
                o.main.bd3((x0, y0, 0.0))
                o.main.bd3((x1, y1, 0.0))
            else:
                o.main.b(1)
                o.main.rd(x0)
                o.main.dd(x1, x0)
                o.main.rd(y0)
                o.main.dd(y1, y0)
            o.thick()
            o.extrusion()
        elif k in ("circle", "arc"):
            o = self.entity(0x12 if k == "circle" else 0x11, owner, e, mode)
            o.main.bd3(tuple(d["c"]) + (0.0,))
            o.main.bd(d["r"])
            o.thick()
            o.extrusion()
            if k == "arc":
                o.main.bd(math.radians(d["a0"]))
                o.main.bd(math.radians(d["a1"]))
        elif k == "poly" and self.v < 1015:
            o = self.entity(0x0F, owner, e, mode)
            o.main.bs(int(d["closed"]))
            o.main.bs(0)
            o.main.bd(0.0)
            o.main.bd(0.0)
            o.thick()
            o.main.bd(0.0)
            o.extrusion()
            for (x, y), bulge in d["points"]:
                p = self.entity(0x0A, o.handle, e)
                p.main.rc(0)
                p.main.bd3((x, y, 0.0))
                p.main.bd(0.0)
                p.main.bd(0.0)
                p.main.bd(bulge)
                p.main.bd(0.0)
        elif k == "poly":
            o = self.entity(0x4D, owner, e, mode)
            bent = any(b for _p, b in d["points"])
            o.main.bs((0x200 if d["closed"] else 0) | (0x10 if bent else 0))
            o.main.bl(len(d["points"]))
            if bent:
                o.main.bl(len(d["points"]))
            last = None
            for (x, y), _b in d["points"]:
                if last is None:
                    o.main.rd2((x, y))
                else:
                    o.main.dd(x, last[0])
                    o.main.dd(y, last[1])
                last = (x, y)
            if bent:
                for _p, b in d["points"]:
                    o.main.bd(b)
        elif k == "text":
            for t in d["texts"]:
                if t.tag:
                    self.attribute(t, e, owner, mode, 3)
                else:
                    o = self.entity(0x01, owner, e, mode)
                    self.words(o, t)
        elif k == "mtext":
            o = self.entity(0x2C, owner, e, mode)
            self.mtext(o, d)
        elif k == "insert":
            o = self.entity(0x07, owner, e, mode)
            o.main.bd3(tuple(d["at"]) + (0.0,))
            sx, sy = d["scale"]
            if self.v < 1015:
                o.main.bd3((sx, sy, 1.0))
            elif sx == sy == 1.0:
                o.main.bb(3)
            else:
                o.main.bb(0)
                o.main.rd(sx)
                o.main.dd(sy, sx)
                o.main.dd(1.0, sx)
            o.main.bd(math.radians(d["turn"]))
            o.main.bd3((0.0, 0.0, 1.0))
            o.main.b(bool(d["attribs"]))
            if d["attribs"] and self.v >= 1018:
                o.main.bl(len(d["attribs"]))
            o.refs.h(5, self.names[d["block"]])
            for a in d["attribs"]:
                for t in a.data["texts"]:
                    self.attribute(t, a, o.handle, 0, 2)

    def mtext(self, o, d):
        m = o.main
        m.bd3(tuple(d["at"]) + (0.0,))
        m.bd3((0.0, 0.0, 1.0))
        m.bd3((1.0, 0.0, 0.0))
        m.bd(d["wide"])
        if self.v >= 1021:
            m.bd(0.0)
        m.bd(d["height"])
        m.bs(d["attach"])
        m.bs(1)
        m.bd(0.0)
        m.bd(0.0)
        o.text(d["raw"])
        o.refs.h(5, 0x14)
        if self.v >= 1015:
            m.bs(1)
            m.bd(1.0)
            m.b(0)
        if self.v >= 1018:
            m.bl(0)
        if self.v >= 1032:
            m.b(0)                      # not annotative, so it says more
            m.bs(0)
            m.b(1)
            o.refs.h(5, 0x15)
            m.bl(1)
            m.bd3((1.0, 0.0, 0.0))
            m.bd3((0.0, 0.0, 0.0))
            for _ in range(4):
                m.bd(0.0)
            m.bs(0)

    def attribute(self, t, e, owner, mode, kind):
        o = self.entity(kind, owner, e, mode)
        self.words(o, t)
        m = o.main
        if self.v >= 1024:
            m.rc(0)
        if self.v >= 1032:
            # in 2018 it can hold a text of several lines
            many = t.text.startswith("Old")
            m.rc((4 if t.fixed else 2) if many else 1)
            if many:
                m.bb(0)
                o.refs.h(4, 0)
                m.bl(0)
                m.b(1)
                m.b(0)
                m.bs(256)
                m.bd(1.0)
                o.refs.h(5, self.layers[e.layer])
                m.bb(0)
                m.bb(0)
                m.rc(0)
                m.bb(0)
                for _ in range(3):
                    m.b(0)
                m.bs(0)
                m.rc(29)
                self.mtext(o, {"at": (t.x, t.y + t.height), "wide": 0.0,
                               "height": t.height, "attach": 1,
                               "raw": t.text})
                m.bs(0)
        o.text(t.tag)
        m.bs(0)
        m.rc(2 if t.fixed else 0)
        if self.v >= 1021:
            m.b(0)
        if kind == 3:
            if self.v >= 1024:
                m.rc(0)
            o.text("Say " + t.tag)
        o.refs.h(5, 0x14)

    def build(self):
        v, file = self.v, self.file
        control = self.new()
        self.layers = {}
        for name, layer in (file.layers or {"0": None}).items():
            self.layers[name] = h = self.new()
            o = self.plain(0x33, h, 0x10)
            self.objects.append(o)
            o.text(name)
            self.flags(o)
            shown = layer is None or layer.shown
            if v < 1015:
                o.main.b(0)
                o.main.b(not shown)
                o.main.b(0)
                o.main.b(0)
            else:
                width = round((layer.width if layer else 0.0) * 100)
                o.main.bs((0 if shown else 2) | 16
                          | dwgread._WEIGHTS.index(width) << 5)
            o.main.bs(7)
        for name in file.blocks:
            self.names[name] = self.new()
        o = self.plain(0x30, control, 0)
        self.objects.append(o)
        ends = ("*MODEL_SPACE", "*PAPER_SPACE")
        inner = [h for n, h in self.names.items() if n not in ends]
        o.main.bl(len(inner))
        for h in inner + [self.names[n] for n in ends]:
            o.refs.h(2, h)
        sheet = self.new() if self.layout else 0
        for name, block in file.blocks.items():
            o = self.plain(0x31, self.names[name], control)
            self.objects.append(o)
            o.text(block.name)
            self.flags(o)
            for _ in range(4):
                o.main.b(0)
            if v >= 1015:
                o.main.b(0)
            if v >= 1018:
                o.main.bl(1)
            o.main.bd3(tuple(block.base) + (0.0,))
            o.text("")
            if v >= 1015:
                o.main.rc(1)
                o.main.rc(0)
                o.text("a block")
                o.main.bl(2)
                o.main.raw(b"\1\2")
            if v >= 1021:
                o.main.bs(4)
                o.main.b(1)
                o.main.rc(0)
            o.refs.h(5, 0)
            o.refs.h(3, 0x16)
            for _ in range(2 if v < 1018 else 1):
                o.refs.h(4, 0x17)
            o.refs.h(3, 0x18)
            if v >= 1015:
                o.refs.h(4, 0x19)
                o.refs.h(5, sheet if name == ends[1] else 0)
            mode = {ends[0]: 2, ends[1]: 1}.get(name, 0)
            for e in block.entities:
                self.draw(e, self.names[name], mode)
        if self.layout and v >= 1015:
            self.sheet(sheet)
        data, where = bytearray(b"\xca\x0d\0\0"), {}
        for o in self.objects:
            where[o.handle] = len(data)
            data += o.finish()
        return bytes(data), where

    def sheet(self, handle):
        """A LAYOUT: its paper, in millimetres, its corner off by the
        printer's margin."""
        o = self.plain(0x52, handle, 0)
        self.objects.append(o)
        m, (name, w, h, units) = o.main, self.layout
        o.text("")
        o.text("none")
        m.bs(0)
        for value in (5.0, 6.0, 5.0, 6.0, w, h):
            m.bd(value)
        o.text("A3")
        m.bd(0.0)
        m.bd(0.0)
        m.bs(units)
        m.bs(0)
        m.bs(5)
        for _ in range(4):
            m.bd(0.0)
        if self.v < 1018:
            o.text("")
        m.bd(1.0)
        m.bd(1.0)
        o.text("")
        m.bs(16)
        for _ in range(3):
            m.bd(0.0)
        if self.v >= 1018:
            for _ in range(3):
                m.bs(0)
        o.text(name)
        m.bl(1)


# ------------------------------------------------------------ compressing

def _matches(data, least, far):
    """A page as (bytes as they are, how many to repeat, from how far
    back)."""
    seen, out, at, start = {}, [], 0, 0
    while at < len(data):
        key = data[at:at + least]
        back = at - seen.get(key, -far - 1)
        seen[key] = at
        if len(key) == least and back <= far and (at - start) != 0 or (
                len(key) == least and back <= far and out):
            size = least
            while at + size < len(data) and size < 1500 \
                    and data[at + size] == data[at + size - back]:
                size += 1
            out.append((data[start:at], size, back))
            at += size
            start = at
        else:
            at += 1
    return out, data[start:]


def _long(value, most, head):
    """A count over what its bits hold: a zero, then 255 for each zero."""
    if value <= most:
        return bytes((head | value,))
    out, value = bytes((head,)), value - most
    while value > 255:
        out += b"\0"
        value -= 255
    return out + bytes((value,))


def pack_2004(data):
    runs, rest = _matches(data, 5, 0xBFFF)
    out = bytearray()

    def literal(run):
        if not run:
            return
        if not out and len(run) < 4:
            out.append(len(run) + 17)
        elif len(run) > 3:
            out.extend(_long(len(run) - 3, 15, 0))
        out.extend(run)
    for i, (run, size, back) in enumerate(runs):
        literal(run)
        after = runs[i + 1][0] if i + 1 < len(runs) else rest
        low = len(after) if len(after) < 4 else 0
        if size <= 14 and back <= 1024:
            out.append((size + 1) << 4 | ((back - 1) & 3) << 2 | low)
            out.append((back - 1) >> 2)
        else:
            if back <= 0x4000:
                off = back - 1
                out += _long(size - 2, 31, 0x20)
            else:
                off = back - 0x4000
                high, off = off >> 14, off & 0x3FFF
                out += _long(size - 2, 7, 0x10 | high << 3)
            out += bytes(((off & 63) << 2 | low, off >> 6))
    literal(rest)
    return bytes(out) + b"\x11\0\0"


def _mixed(run):
    """Bytes put the way 2007 keeps them: what _unmix puts right."""
    n = len(run)
    out = bytearray(n)
    for at in range(0, n, 32):
        part = run[at:at + 32]
        order = dwgread._unmix(bytes(range(len(part))))
        for i, where in enumerate(order):
            out[at + where] = part[i]
    return bytes(out)


def pack_2007(data):
    runs, rest = _matches(data, 5, 4096)
    out = bytearray()
    first = runs[0][0] if runs else rest
    if len(first) < 8:                  # too short a start has its own way
        out += bytes((0x20, 0, 0, len(first)))

    def literal(run):
        if len(run) > 7:
            n = len(run) - 8
            if n < 15:
                out.append(n)
            else:
                out.append(15)
                n -= 15
                if n < 255:
                    out.append(n)
                else:
                    out.append(255)
                    n -= 255
                    while n >= 0xFFFF:
                        out.extend(b"\xff\xff")
                        n -= 0xFFFF
                    out.extend(struct.pack("<H", n))
        out.extend(_mixed(run))
    last = None
    for i, (run, size, back) in enumerate(runs):
        literal(run)
        after = runs[i + 1][0] if i + 1 < len(runs) else rest
        low = len(after) if len(after) < 8 else 0
        off, straight = back - 1, not run and last is not None
        if size <= 14 and off < 512:
            out += bytes((size << 4 | off & 15, (off >> 4) << 3 | low))
        elif size <= 18:
            out += bytes((0x10 | size - 3, off & 255, (off >> 8) << 3 | low))
        elif size <= 50 and off < 4096:
            n = size - 19
            out += bytes(((0xF0 if straight else 0) | n & 15, off & 255,
                          (n & 16) << 3 | (off >> 8) << 3 | low))
        elif size < 256:
            out += bytes((0x20 | size & 7, back & 255, back >> 8,
                          size & 0xF8 | low))
        else:
            n = size - 256
            out += bytes((0x28 | n & 7, off & 255, off >> 8, n >> 3 & 255,
                          (n >> 11) << 3 | low))
        last = i
    literal(rest)
    return bytes(out)


# ------------------------------------------------------------ the files

def _first(v):
    head = bytearray(0x100)
    head[:6] = b"AC%d" % v
    struct.pack_into("<H", head, 0x13, 30)
    return head


def _sections(data, where):
    return [("AcDb:Handles", _Writer.handle_map(where, 0)),
            ("AcDb:AcDbObjects", data)]


def _as_2000(v, data, where):
    head = _first(v)
    handles = _Writer.handle_map(where, 0x100)
    struct.pack_into("<I", head, 0x15, 1)
    struct.pack_into("<BII", head, 0x19, 2, 0x100 + len(data), len(handles))
    return bytes(head) + data + handles


def _as_2004(v, data, where):
    out = _first(v)
    pages, told = [], b""

    def page(body):
        pages.append((len(pages) + 1, len(body)))
        out.extend(body)
        return len(pages)

    for name, body in _sections(data, where):
        rows = []
        for start in range(0, len(body), PAGE):
            packed = pack_2004(body[start:start + PAGE])
            at = len(out)
            noise = 0x4164536B ^ at
            head = [0x4163043B, 1, len(packed), PAGE, start, 0, 0, 0]
            rows.append((page(struct.pack("<8I", *(w ^ noise for w in head))
                              + packed), len(packed), start))
        told += struct.pack("<Q6I64s", len(body), len(rows), PAGE, 1, 2, 1,
                            0, name.encode())
        for row in rows:
            told += struct.pack("<IIQ", *row)

    def mapped(body):
        packed = pack_2004(body)
        return struct.pack("<5I", 0x41630E3B, len(body), len(packed), 2, 0) \
            + packed
    count = struct.pack("<5I", 2, 2, PAGE, 0, 2)
    sections = page(mapped(count + told))
    at = len(out)
    body = b"".join(struct.pack("<iI", *p) for p in pages)
    out += mapped(body)
    head = bytearray(0x6C)
    head[:12] = b"AcFssFcAJMB\0"
    struct.pack_into("<Q", head, 0x54, at - 0x100)
    struct.pack_into("<I", head, 0x5C, sections)
    out[0x80:0xEC] = bytes(a ^ b for a, b in zip(head, dwgread._mask(0x6C)))
    return bytes(out)


def _spread(data, rows, size):
    """Bytes dealt out over Reed-Solomon blocks, their checks left out."""
    data = data.ljust(rows * size, b"\0")
    out = bytearray(rows * 255)
    for i in range(rows):
        out[i:rows * size:rows] = data[i * size:(i + 1) * size]
    return bytes(out)


def _as_2007(v, data, where):
    out = bytearray()
    pages, told = [], b""

    def page(body):
        pages.append((len(body), len(pages) + 1))
        out.extend(body)
        return len(pages)

    for name, body in _sections(data, where):
        rows = []
        for start in range(0, len(body), PAGE):
            part = body[start:start + PAGE]
            packed = pack_2007(part)
            if len(packed) >= len(part):
                packed = part
            blocks = (((len(packed) + 7) & ~7) + 250) // 251
            number = page(_spread(packed, blocks, 251))
            rows.append((start, len(part), number, len(part), len(packed),
                         0, 0))
        words = name.encode("utf-16-le")
        told += struct.pack("<8Q", len(body), PAGE, 0, 0, len(words), 0, 4,
                            len(rows)) + words
        for row in rows:
            told += struct.pack("<7Q", *row)

    def mapped(body):
        packed = pack_2007(body)
        if len(packed) >= len(body):
            packed = body
        blocks = (((len(packed) + 7) & ~7) * 2 + 238) // 239
        return _spread(packed, blocks, 239), len(packed), len(body)
    raw, spack, sfull = mapped(told)
    sections = page(raw)
    at = len(out)
    raw, ppack, pfull = mapped(b"".join(struct.pack("<qq", *p)
                                        for p in pages))
    out += raw
    say = [0] * 34
    say[3], say[7], say[10], say[11] = 2, at, ppack, pfull
    say[22], say[24], say[25], say[27] = spack, sections, sfull, 2
    packed = pack_2007(struct.pack("<34Q", *say))
    meta = struct.pack("<24xii", len(packed), 0) + packed
    return bytes(_first(v)[:0x80]) + _spread(meta, 3, 239).ljust(
        0x400, b"\0") + bytes(out)


def make(file, v, layout=None):
    """``file``, a CadFile, as the bytes of a DWG of version ``v``."""
    data, where = Maker(file, v, layout).build()
    return (_as_2000 if v <= 1015 else _as_2007 if v == 1021
            else _as_2004)(v, data, where)
