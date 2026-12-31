"""Ways of working that are not Inventor's are settings: off as they come, each
with its box in Application Options, kept, and to be found by its words in
every language (run hidden)."""
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs  # noqa: E402
from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


WAYS = {"outlines_all": "outlines_box",
        "click_marks_feature": "marks_box",
        "keys_last_variant": "last_variant_box",
        "dimension_to_edges": "edge_dims_box",
        "angle_as_opening": "opening_box"}

tables = {}
for path in glob.glob(os.path.join(ROOT, "inventcraft", "ui", "assets",
                                   "lang", "*.json")):
    with open(path, encoding="utf-8") as f:
        tables[os.path.basename(path)[:-5]] = json.load(f)["strings"]
check("the languages are there", len(tables) >= 10, sorted(tables))

dialog = PreferencesDialog()
for name, box in WAYS.items():
    print(name)
    box = getattr(dialog, box)
    check("off as it comes", not box.isChecked()
          and getattr(prefs.Preferences.from_dict({}), name) is False)
    box.setChecked(True)
    dialog.gather()
    check("its box turns on it alone",
          [n for n in WAYS if getattr(dialog.prefs, n)] == [name],
          [n for n in WAYS if getattr(dialog.prefs, n)])
    check("and it is kept", getattr(prefs.Preferences.from_dict(
        json.loads(json.dumps(dialog.prefs.to_dict()))), name) is True)
    box.setChecked(False)
    dialog.gather()
    check("and off again", getattr(dialog.prefs, name) is False)
    for text in (box.text(), box.toolTip()):
        missing = sorted(k for k, t in tables.items() if not t.get(text))
        check("said in every language: " + text[:40], not missing, missing)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
