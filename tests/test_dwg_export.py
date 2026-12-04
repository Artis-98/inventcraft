"""DWG out, written by InventCraft itself (core.dwgwrite), nothing to
install:

* a drawing (one file per sheet), a sketch's DXF writer and anything else
  that writes DXF save a .dwg path as an AutoCAD 2000 DWG;
* the file reads back as one: its section map, the header and classes
  with their checksums, and every object the handle map points at, whole
  and with a good checksum, of the types written;
* text outside the Windows code page does not stop the save;
* a drawing too big for one handle page still maps every object.

AutoCAD 2027's own audit passed these files with no errors when the writer
was made; this test keeps the structure that made that so.
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from inventcraft.core import drawing as dwg_doc                       # noqa: E402
from inventcraft.core import dwgwrite, dxf                            # noqa: E402
from inventcraft.ui import export_dialog                              # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_dwg_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def read_back(path):
    """What a reader checks first: (sections, objects by handle -> type),
    or an error string."""
    data = open(path, "rb").read()
    if data[:6] != b"AC1015":
        return "not AC1015"
    count = struct.unpack_from("<i", data, 0x15)[0]
    sections = {}
    for i in range(count):
        number, seek, size = struct.unpack_from("<Bii", data, 0x19 + 9 * i)
        sections[number] = (seek, size)
    end = 0x19 + 9 * count
    if struct.unpack_from("<H", data, end)[0] != dwgwrite.crc16(data[:end]):
        return "file header checksum"
    for number, start in ((0, dwgwrite._HEADER_START),
                          (1, dwgwrite._CLASSES_START)):
        seek, _size = sections[number]
        if data[seek:seek + 16] != start:
            return "sentinel %d" % number
        length = struct.unpack_from("<i", data, seek + 16)[0]
        body = data[seek + 16:seek + 20 + length]
        if struct.unpack_from("<H", data, seek + 20 + length)[0] != \
                dwgwrite.crc16(body):
            return "section %d checksum" % number
    seek, size = sections[2]
    at, stop = seek, seek + size
    handle, where, objects = 0, 0, {}
    while at < stop:
        page = (data[at] << 8) | data[at + 1]
        if page == 2:
            break
        crc = (data[at + page] << 8) | data[at + page + 1]
        if crc != dwgwrite.crc16(data[at:at + page]):
            return "handle page checksum"
        p, handle, where = at + 2, 0, 0
        while p < at + page:
            value, shift = 0, 0
            while True:
                byte = data[p]
                p += 1
                value |= (byte & 0x7F) << shift
                shift += 7
                if not byte & 0x80:
                    break
            handle += value
            value, shift = 0, 0
            while True:
                byte = data[p]
                p += 1
                if byte & 0x80:
                    value |= (byte & 0x7F) << shift
                    shift += 7
                    continue
                value |= (byte & 0x3F) << shift
                if byte & 0x40:
                    value = -value
                break
            where += value
            objects[handle] = where
        at += page + 2
    kinds = {}
    for handle, offset in objects.items():
        size = struct.unpack_from("<H", data, offset)[0]
        body = data[offset:offset + 2 + size]
        if struct.unpack_from("<H", data, offset + 2 + size)[0] != \
                dwgwrite.crc16(body):
            return "object %x checksum" % handle
        bits = int.from_bytes(data[offset + 2:offset + 6], "big")
        code = bits >> 30
        if code == 2:
            kind = 0
        elif code == 3:
            kind = 256
        elif code == 1:
            kind = (bits >> 22) & 0xFF
        else:
            kind = struct.unpack("<h", bytes(
                (((bits >> 22) & 0xFF), ((bits >> 14) & 0xFF))))[0]
        kinds[handle] = kind
    return sections, kinds


print("a sketch's geometry")
doc = dxf.DxfDocument()
doc.line((0, 0), (80, 0))
doc.line((80, 0), (80, 40), layer="Visible")
doc.circle((40, 20), 10, layer="Hidden")
doc.arc((40, 20), 15, 30, 150)
doc.ellipse((60, 30), 8, 4, 20, 0, 360)
doc.polyline([(5, 5), (15, 5), (15, 12)], closed=True)
doc.text((2, 45), 3.5, "InventCraft Ø 25 ±0.1 45°")
doc.text((40, -6), 2.5, "centred", align="centre")
written = doc.save(os.path.join(WORK, "sketch.dwg"))
got = read_back(written)
check("a DWG, not a DXF", isinstance(got, tuple), got)
if isinstance(got, tuple):
    sections, kinds = got
    check("all six sections listed", sorted(sections) == list(range(6)))
    values = list(kinds.values())
    for name, kind, want in (("lines", 0x13, 2), ("circle", 0x12, 1),
                             ("arc", 0x11, 1), ("ellipse", 0x23, 1),
                             ("polyline", 0x4D, 1), ("texts", 0x01, 2),
                             ("layers", 0x33, 3), ("a layout pair", 500, 2)):
        check("%s, whole and checked" % name, values.count(kind) == want,
              values.count(kind))
check("a DXF is still a DXF",
      doc.save(os.path.join(WORK, "plain.dxf")).endswith("plain.dxf"))

print("text outside the code page")
odd = dxf.DxfDocument()
odd.text((0, 0), 5, "Šāīū 中")
check("still saves", isinstance(read_back(
    odd.save(os.path.join(WORK, "odd.dwg"))), tuple))

print("a big one")
big = dxf.DxfDocument()
for i in range(3000):
    big.line((i * 0.1, 0), (i * 0.1, 10), layer="L%d" % (i % 5))
got = read_back(big.save(os.path.join(WORK, "big.dwg")))
check("every object mapped across handle pages",
      isinstance(got, tuple) and list(got[1].values()).count(0x13) == 3000)

print("a drawing")
drawing = dwg_doc.DrawingDocument()
drawing.add_sheet()
drawing.add_sheet()
options = export_dialog.ExportOptions()
out = export_dialog.write_drawing(drawing, os.path.join(WORK, "D.dwg"),
                                  "dwg", options, drawing.sheets[0])
check("one DWG a sheet",
      len(out) == 2 and all(isinstance(read_back(p), tuple) for p in out),
      out)
check("DWG is offered with the drawing's formats",
      any(k == "dwg" for k, _l in export_dialog.DRAWING_FORMATS))
check("and in every DXF save box", "*.dwg" in dxf.DXF_FILTER)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
