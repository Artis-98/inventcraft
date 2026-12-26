"""Search commands: every ribbon button found by typing, typing slips
forgiven ("dical" finds Decal), the words people use, and a command from
another kind of document said, not run.  The ribbon's new layout too
(run hidden).  A picture when given a folder."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_search_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import command_search as cs  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
OUT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


check("a slip is one edit", cs._distance("dical", "decal") == 1)
check("two letters swapped are one", cs._distance("flilet", "fillet") <= 2
      and cs._distance("chmafer", "chamfer") == 1)

win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
win.new_document(prompt=False)
from inventcraft.core import features as F  # noqa: E402
block = F.PrimitiveFeature()
win.document.add_feature(block)
win.rebuild()
pump()
commands = win._commands()
check("every ribbon button is there to find", len(commands) > 250,
      len(commands))


def top(query):
    got = cs.find(query, commands)
    return got[0].name if got else None


for query, want in (("decal", "Decal"), ("dical", "Decal"),
                    ("decla", "Decal"), ("filet", "Fillet"),
                    ("fillet", "Fillet"), ("chamfr", "Chamfer"),
                    ("extr", "Extrude"), ("revolv", "Revolve"),
                    ("sticker", "Decal"), ("bayonet", "Twist Lock"),
                    ("gear", "Spur Gears"), ("centre of grav",
                                             "Centre of Gravity"),
                    ("twist lock", "Twist Lock"), ("snapfit", "Snap Fit"),
                    ("lightning", "Lightening"), ("interferance",
                                                  "Interference")):
    check("%r finds %s" % (query, want), top(query) == want,
          [c.name for c in cs.find(query, commands)][:4])
check("nonsense finds nothing", not cs.find("qqxzv", commands))

box = win.command_search
check("it starts folded, with its arrow there", box.isHidden()
      and box.arrow.isVisible())
box.arrow.click()
pump()
check("the box sits up on the title row", box.isVisible()
      and box.parent() is win.ribbon.qat_bar)
win.find_command()
pump()
check("Ctrl+F puts the cursor in it", box.hasFocus())
QtTest.QTest.keyClicks(box, "dical")
pump(5)
check("the list shows Decal first", box.found and
      box.found[0].name == "Decal" and box.popup.isVisible())
look = None
if OUT:
    pump(5)
    img = win.grab().toImage()
    p = QtGui.QPainter(img)
    pop = box.popup.grab().toImage()
    at = win.mapFromGlobal(box.popup.mapToGlobal(QtCore.QPoint(0, 0)))
    p.drawImage(at, pop)
    p.end()
    img.save(os.path.join(OUT, "command_search.png"))
QtTest.QTest.keyClick(box, QtCore.Qt.Key_Return)
pump(20)
dlg = getattr(win, "_active_dialog", None)
check("Enter runs it: the Decal dialog is open",
      dlg is not None and dlg.isVisible()
      and "Decal" in dlg.windowTitle(), dlg and dlg.windowTitle())
if dlg is not None:
    dlg.close()
    pump()

box.setText("")
QtTest.QTest.keyClicks(box, "bolted")
pump(5)
bolted = box.found[0] if box.found else None
check("an assembly's command is found in a part, and says where",
      bolted is not None and win._command_usable(bolted) == "in an assembly",
      bolted and win._command_usable(bolted))
said = []
box._said = said.append
box.run(0)
check("and is not run, but said", said and "assembly" in said[0], said)

# the new layout
tabs = win.ribbon._tabs
check("a Fabricate tab, next to 3D Model", "Fabricate" in tabs
      and win.ribbon._buttons["Fabricate"].isVisible())
names = [c.name for c in commands if c.tab == "Fabricate"]
check("printed features moved there", all(n in names for n in (
    "Print Check", "Split for Bed", "Snap Fit", "Joint Between Bodies",
    "Twist Lock", "Knurl", "Export All")), names)
check("and out of Manage", not [c for c in commands if c.tab == "Manage"
                                and c.name in ("Snap Fit", "Knurl")])
check("Explode and Frame tabs for assemblies",
      "Explode" in tabs and "Frame" in tabs
      and not win.ribbon._buttons["Explode"].isVisible())
check("one Check button holds every check",
      [c.option for c in commands if c.tab == "Inspect"
       and c.panel == "Check"][:2] == ["all", "interference"])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
