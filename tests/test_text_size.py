"""The size of text and buttons, a setting of its own (GitHub issue 104):
kept, read before Qt starts, and asked for a restart by."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import prefs, stdlib  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


P = prefs.Preferences
check("100 percent unless somebody chose", P().ui_scale == 100)
kept = P(ui_scale=150)
check("kept in the file", P.from_dict(kept.to_dict()).ui_scale == 150)
for odd, near in ((137, 125), (9000, 200), (0, 100), ("x", 100), (None, 100)):
    check("%r reads as %d" % (odd, near),
          P.from_dict({"ui_scale": odd}).ui_scale == near,
          P.from_dict({"ui_scale": odd}).ui_scale)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402

app.setProperty("ui_scale", 100)
dlg = PreferencesDialog()
sizes = [dlg.scale_combo.itemData(i) for i in range(dlg.scale_combo.count())]
check("100 percent is always offered", sizes[0] == 100, sizes)
check("nothing to restart for yet", dlg.scale_note.isHidden())
dlg.scale_combo.addItem("150%", 150)
dlg.scale_combo.setCurrentIndex(dlg.scale_combo.count() - 1)
check("another size asks for a restart", not dlg.scale_note.isHidden())
app.setProperty("ui_scale", 150)
dlg._show_restart_notes()
check("not when the window has it already", dlg.scale_note.isHidden())
dlg.reject()

# every fastener with a head has one wider than its thread: six ASME tables
# had theirs in inches
folder = os.path.join(os.path.dirname(stdlib.__file__), "..", "stdlib",
                      "fasteners")
small = []
for name in sorted(os.listdir(folder)):
    if not name.endswith(".csv"):
        continue
    t = stdlib.read(os.path.join(folder, name))
    if "dk" in t.columns and "d" in t.columns:
        d, dk = t.columns.index("d") + 1, t.columns.index("dk") + 1
        small += [(name, r[0]) for r in t.rows if r[dk] and r[dk] <= r[d]]
check("every head is wider than its screw", not small, small[:6])

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
