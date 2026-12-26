"""What the code puts together, in the language in use: how many are picked,
and the line of facts over a dialog's buttons.

Both used to stay in English whatever the language, since "1 profile" and
"10 · 1 profile · Join" are in no table.  The code still says them in
English, and reads them back so; only what is on screen changes.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                   # noqa: E402

from inventcraft.core.features import ExtrudeFeature, SketchFeature   # noqa: E402
from inventcraft.core.sketch import STANDARD_PLANES, Sketch           # noqa: E402
from inventcraft.ui import i18n                                       # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402
from inventcraft.ui.widgets import SelectionField                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
i18n.install(app, "de")


def pump(n=10):
    for _ in range(n):
        app.processEvents()


print("a line of several facts")
check("each fact on its own, sizes and names as they are",
      i18n.tr("10 \u00b7 2 profiles \u00b7 Join \u00b7 body Lid")
      == "10 \u00b7 2 Profile \u00b7 Verbinden \u00b7 K\u00f6rper Lid",
      i18n.tr("10 \u00b7 2 profiles \u00b7 Join \u00b7 body Lid"))
check("after a tick too", i18n.tr("\u2713  1 face") == "\u2713  1 Fl\u00e4che",
      i18n.tr("\u2713  1 face"))
check("nothing known in it, nothing changed",
      i18n.tr("Lid \u00b7 40 x 30") == "Lid \u00b7 40 x 30")

print("every language has a word for one and for several")
for code in sorted(i18n.languages()):
    if code == i18n.ENGLISH:
        continue
    i18n.load(code)
    left = [t for noun in ("profile", "face", "edge", "point", "curve",
                           "solid", "feature", "surface", "section",
                           "instance")
            for t in ("1 " + noun, "3 %ss" % noun) if i18n.tr(t) == t
            # French and English share these
            and not (code == "fr" and noun in ("face", "point", "surface",
                                               "section", "instance"))
            and not (code == "pt_BR" and noun == "face")]
    check(code, not left, left)
i18n.load("de")

print("a pick field")
field = SelectionField("Select profiles")
field.show()
pump()
check("what it wants", field.button.text() == "Profile w\u00e4hlen",
      field.button.text())
field.set_count(1, "profile")
check("what it has, set while on screen", field.button.text() == "1 Profil",
      field.button.text())
check("still English to the code", field.count.text() == "1 profile"
      and field.filled, field.count.text())
field.set_count(0, "profile")
check("emptied, it wants again", field.button.text() == "Profile w\u00e4hlen"
      and not field.filled, field.button.text())
field.close()

print("the Extrude window")
win = MainWindow()
win.resize(1300, 850)
win.show()
pump()
sketch = Sketch(STANDARD_PLANES["XY"], "Sketch1")
sketch.add_rectangle((0, 0), (40, 30))
feature = SketchFeature()
feature.name = "Sketch1"
feature.sketch = sketch
win.document.add_feature(feature)
win.rebuild()
win.new_feature(ExtrudeFeature)
pump()
dialog = win._active_dialog
dialog.distance.set_text("10")
dialog.preview()
pump()
check("the field counts in German", dialog.profiles.button.text()
      == "1 Profil", dialog.profiles.button.text())
said = dialog.status.text()
check("and so does the line over the buttons",
      "1 Profil" in said and "Verbinden" in said
      and "profile" not in said and "Join" not in said, said)
check("the body keeps its name", dialog.feature.body_name in said, said)
dialog.reject()
pump()
win.document.dirty = False
win.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
