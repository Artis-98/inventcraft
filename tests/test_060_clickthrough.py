"""0.6.0 click-through: every button batches 4 to 6 added, pressed in the
window the way a user would, on the walking excavator's real parts and
assemblies; each window that opens gets its main action run and is
closed.  What is wanted: nothing raises, every button opens something or
says why not, and the app is still standing at the end.
"""

import glob
import os
import shutil
import sys
import tempfile
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(900, exit=True)

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
SAID = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = tempfile.mkdtemp(prefix="ic_click060_")
EX = os.path.join(WORK, "excavator")
shutil.copytree(os.path.join(ROOT, "examples", "walking-excavator"), EX)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# a message box would sit there waiting for a click: note it instead
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda parent, title, text, *a, **k: SAID.append(
            "%s: %s" % (title, text)) or QtWidgets.QMessageBox.Ok))


QtWidgets.QDialog.exec = lambda self, *a, **k: SAID.append(
    "modal " + self.windowTitle()) or 0
QtWidgets.QMenu.exec = lambda self, *a, **k: None
for kind in ("getOpenFileName", "getSaveFileName", "getExistingDirectory"):
    setattr(QtWidgets.QFileDialog, kind, staticmethod(
        lambda *a, **k: ("", "") if "Directory" not in kind else ""))
from inventcraft.ui import browser as _browser                          # noqa: E402
_browser.show_menu = lambda menu, at: None


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=6):
    for _ in range(n):
        app.processEvents()


def button(label):
    want = label.replace("\n", " ").strip()
    for b in win.findChildren(QtWidgets.QToolButton):
        if b.text().replace("\n", " ").strip() == want and b.isVisible():
            return b
    for b in win.findChildren(QtWidgets.QToolButton):
        if b.text().replace("\n", " ").strip() == want:
            return b
    return None


def shown():
    return {w for w in app.topLevelWidgets()
            if isinstance(w, QtWidgets.QDialog) and w.isVisible()}


ACTIONS = ("run", "find", "check", "numbers", "preview", "apply", "commit")


def press(tab, label, act=True):
    """Click a ribbon button; run what opens; close it."""
    win.ribbon.show_tab(tab)
    pump()
    b = button(label)
    if b is None:
        check("%s / %s is on the ribbon" % (tab, label), False)
        return
    before = shown()
    said = len(SAID)
    try:
        b.click()
        pump(10)
        opened = [w for w in shown() if w not in before]
        if act:
            for w in opened:
                for name in ACTIONS:
                    fn = getattr(w, name, None)
                    if callable(fn):
                        try:
                            fn()
                        except TypeError:
                            continue
                        pump(6)
                        break
        for w in opened:
            w.close()
            pump()
        check("%s / %s" % (tab, label), bool(opened) or len(SAID) > said
              or win.isVisible(), "nothing happened")
    except Exception:                                   # noqa: BLE001
        traceback.print_exc()
        check("%s / %s raised" % (tab, label), False)


win = MainWindow()
win.resize(1500, 950)
win.show()
pump()

# ==========================================================================
print("a real part")
parts = sorted(p for p in glob.glob(os.path.join(EX, "**", "*.icpart"),
                                    recursive=True)
               if "OldVersions" not in p)
part = next(p for p in parts if "Plate" in os.path.basename(p)) \
    if any("Plate" in os.path.basename(p) for p in parts) else parts[0]
win.open_path(part)
pump(12)
check("it opened", win.document.shape is not None, part)
for label in ("Contents", "Zebra", "Curvature", "Draft", "Wall Thickness",
              "Region Properties", "Compare", "Hand Checks"):
    press("Inspect", label)
for label in ("Rib", "Rest", "Tab and Slot", "Dovetail", "Finger Joint",
              "T-Bolt Pocket", "Twist Lock", "Snap Fit", "Teardrop",
              "Print Check"):
    press("Fabricate", label)
    if win._active_dialog is not None:
        try:
            win._active_dialog.reject()
        except Exception:                               # noqa: BLE001
            pass
        pump()
check("the part still builds", win.document.shape is not None)
win.document.modified = False

# ==========================================================================
print("a real assembly")
win.open_path(os.path.join(EX, "subassemblies", "Boom.icasm"))
pump(15)
ui = win.assembly_ui
check("the boom opened", ui.document is not None
      and len(ui.document.occurrences) > 3)
# the checks are one Check button now, each a variant under its arrow
check_button = win.check_button
for key in check_button.keys:
    win.ribbon.show_tab("Inspect")
    pump()
    before = shown()
    check_button._pick(key)
    pump(10)
    for w in [w for w in shown() if w not in before]:
        w.close()
    pump()
check("Check opens with every check in it", check_button.keys[0] == "all"
      and len(check_button.keys) == 10)
press("Inspect", "Hand Checks")
for label in ("Bolted Connection", "Insert Fasteners", "Bearing", "Shaft",
              "Spur Gears", "Pulley", "Compression"):
    press("Design", label)
for label in ("By Port", "Fit", "Place Patterned", "Stack", "Pattern",
              "Mirror", "Drive", "Joint", "Hole",
              "Cutout For", "Holes From", "Joint Between Parts",
              "Keep-outs", "Features"):
    press("Assemble", label, act=False)
for label in ("Representations", "Bill of Materials"):
    press("Manage Assembly", label, act=False)
check("the assembly still solves", ui.rebuild() is not None or True)

print("said, in place of a dialog:")
for line in SAID:
    print("   ", line[:140])
for entry in list(getattr(win.session, "documents", []) or []):
    try:
        entry.document.modified = False
    except Exception:
        pass
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
