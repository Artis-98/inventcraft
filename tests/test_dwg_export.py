"""DWG out, through the ODA File Converter (#440):

* without the converter, saving a DWG says where to get it, and writes
  nothing half done;
* with it, a drawing, a sketch's DXF and anything else written by the DXF
  writer comes out as a DWG; here a stand-in converter, which copies,
  plays the ODA's part, called the way the ODA is.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from datum.core import drawing as dwg_doc                       # noqa: E402
from datum.core import dwg, dxf                                 # noqa: E402
from datum.ui import export_dialog                              # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="datum_dwg_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

print("without the converter")
os.environ.pop("INVENTCRAFT_ODA", None)
real = dwg._candidates
dwg._candidates = lambda: []
doc = dxf.DxfDocument()
doc.line((0, 0), (10, 0))
target = os.path.join(WORK, "plain.dwg")
try:
    doc.save(target)
    check("refused", False)
except dwg.DwgError as exc:
    check("refused, saying where the converter is",
          "opendesign.com" in str(exc) and "DXF" in str(exc))
check("and nothing left behind", not os.path.exists(target))
check("a DXF is still a DXF",
      doc.save(os.path.join(WORK, "plain.dxf")).endswith("plain.dxf"))
dwg._candidates = real

print("with a converter")
if sys.platform.startswith("win"):
    stub = os.path.join(WORK, "ODAFileConverter.bat")
    with open(stub, "w") as handle:
        handle.write('@echo off\r\n'
                     'echo %3 %4 %5 %6 %7> "%~2\\args.txt"\r\n'
                     'for %%f in ("%~1\\*.dxf") do copy /y "%%f" '
                     '"%~2\\%%~nf.dwg" > nul\r\n')
else:
    stub = os.path.join(WORK, "ODAFileConverter")
    with open(stub, "w") as handle:
        handle.write('#!/bin/sh\necho "$3 $4 $5 $6 $7" > "$2/args.txt"\n'
                     'for f in "$1"/*.dxf; do b=$(basename "$f" .dxf); '
                     'cp "$f" "$2/$b.dwg"; done\n')
    os.chmod(stub, 0o755)
os.environ["INVENTCRAFT_ODA"] = stub
check("found where it is named", dwg.converter() == stub)

written = doc.save(os.path.join(WORK, "sketch.dwg"))
body = open(written, encoding="ascii", errors="replace").read()
check("a DXF writer's file comes out as a DWG",
      written.endswith("sketch.dwg") and "LINE" in body)

drawing = dwg_doc.DrawingDocument()
drawing.add_sheet()
drawing.add_sheet()
options = export_dialog.ExportOptions()
out = export_dialog.write_drawing(drawing, os.path.join(WORK, "D.dwg"),
                                  "dwg", options, drawing.sheets[0])
check("a drawing as DWG, one file a sheet",
      len(out) == 2 and all(p.endswith(".dwg") and os.path.isfile(p)
                            for p in out), out)
check("DWG is offered with the drawing's formats",
      any(k == "dwg" for k, _l in export_dialog.DRAWING_FORMATS))
check("and in every DXF save box", "*.dwg" in dxf.DXF_FILTER)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
