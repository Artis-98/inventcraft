"""Preferences saved to a file of one's choosing and loaded back
(GitHub #58): the copy holds what the window has; loading it puts it in
use; a file that is not one is refused."""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import prefs as core_prefs                         # noqa: E402
from inventcraft.ui import prefs_ui                                      # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
W = tempfile.mkdtemp(prefix="ic_prefs_copy_")
warned = []
QtWidgets.QMessageBox.warning = staticmethod(
    lambda *a, **k: warned.append(a[2] if len(a) > 2 else ""))

d = prefs_ui.PreferencesDialog()
d.name_edit.setText("Ada Tester")
copy = d.save_copy(os.path.join(W, "mine"))
check("written where asked, as .json", copy.endswith("mine.json")
      and os.path.exists(copy), copy)
with open(copy, encoding="utf-8") as handle:
    data = json.load(handle)
check("with what the window had", data.get("name") == "Ada Tester",
      data.get("name"))
d.reject()

core_prefs.prefs().name = "Someone Else"
core_prefs.prefs().save()
d = prefs_ui.PreferencesDialog()
check("loaded back", d.load_copy(copy))
check("and in use", core_prefs.prefs().name == "Ada Tester",
      core_prefs.prefs().name)

bogus = os.path.join(W, "other.json")
with open(bogus, "w", encoding="utf-8") as handle:
    json.dump({"hello": 1}, handle)
d = prefs_ui.PreferencesDialog()
check("a file that is not one is refused", not d.load_copy(bogus)
      and warned, warned)
d.reject()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
