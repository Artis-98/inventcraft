"""Edit Sheet left a sheet of a size of its own an A4: its list of sizes
had none for it, and OK took the first."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                     # noqa: E402

from inventcraft.core import drawing as dwg                            # noqa: E402
from inventcraft.ui.drawing_forms import SheetDialog                   # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
doc = dwg.DrawingDocument()
sheet = doc.add_sheet("A3")
sheet.size, sheet.custom = "Custom", [500.0, 300.0]
SheetDialog(None, doc, sheet).apply()
good = sheet.extent() == (500.0, 300.0)
print("  %s  a sheet of its own size is still that after OK  %s"
      % ("PASS" if good else "FAIL", sheet.extent()))
plain = doc.add_sheet("A2")
SheetDialog(None, doc, plain).apply()
same = plain.size == "A2"
print("  %s  an A2 stays an A2" % ("PASS" if same else "FAIL"))
sys.exit(0 if good and same else 1)
