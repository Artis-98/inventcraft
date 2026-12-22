"""Workspaces by trade: what each leaves out, what somebody shows or hides
by hand, commands found by name all the same, and the ribbon's own menu.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-tests"
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_trade_")

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from inventcraft.core import prefs, workspaces                   # noqa: E402
from inventcraft.ui import main_window as mw                     # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
SHOTS = os.environ.get("IC_TRADE_SHOTS")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win = mw.MainWindow()
win.resize(1500, 900)
win.show()
pump()
ribbon = win.ribbon

print("every place named is there")
places = set(ribbon._tabs) | {"%s/%s" % (k, p.title)
                              for k, t in ribbon._tabs.items()
                              for p in t.panels}
gone = {p for name in workspaces.names()
        for p in workspaces.WORKSPACES[name][1] if p not in places}
check("in the ribbon as it is now", not gone, gone)


def tabs():
    return [b.text() for b in ribbon._buttons.values() if b.isVisible()]


def panels(key):
    return [p.title for p in ribbon.tab(key).panels if not p.isHidden()]


print("the first start")
check("the start page asks", win.start_page.trade.isVisible()
      and win.status_trade.text() == "General")
win.start_page.workspace_picked.emit("Machining")
pump()
check("once", not win.start_page.trade.isVisible()
      and prefs.load().workspace == "Machining")

print("parts")
win.new_document()
pump()
check("Machining leaves Fabricate out", "Fabricate" not in tabs()
      and "3D Model" in tabs(), tabs())
check("and Convert to Sheet Metal", "Convert" not in panels("3D Model")
      and "Modify" in panels("3D Model"), panels("3D Model"))
whole = {}
for name in workspaces.names():
    win.set_trade(name)
    pump()
    whole[name] = (tabs(), panels("Fabricate"))
    if SHOTS:
        ribbon.show_tab("Fabricate" if "Fabricate" in tabs() else "3D Model")
        pump(10)
        ribbon.grab().save(os.path.join(SHOTS, "trade %s.png" % name))
        ribbon.show_tab("3D Model")
check("General has everything", "Fabricate" in whole["General"][0]
      and len(whole["General"][1]) == 5, whole["General"])
check("Woodwork keeps the joints", "Joints" in whole["Woodwork"][1]
      and "Prepare" not in whole["Woodwork"][1], whole["Woodwork"])
check("3D Printing keeps all of Fabricate",
      len(whole["3D Printing"][1]) == 5, whole["3D Printing"])

print("found by name")
win.set_trade("Machining")
found = next(c for c in win._commands() if c.name == "Teardrop")
check("a tool left out can still be used here",
      win._command_usable(found) == "", win._command_usable(found))
ribbon.show_tab("Fabricate")
check("its tab comes with it", "Fabricate" in tabs())
ribbon.show_tab("3D Model")
check("and goes again", "Fabricate" not in tabs())

print("by hand")
menu = win.ribbon_menu()
named = {a.text(): a.menu() for a in menu.actions() if a.menu()}
check("Inventor's menu on the ribbon",
      list(named) == ["Show Panels", "Show Tabs", "Workspace"], named)
fab = next(a for a in named["Show Tabs"].actions()
           if a.text() == "Fabricate")
check("a tab left out is there, not ticked", not fab.isChecked())
fab.trigger()
pump()
check("ticked, it shows", "Fabricate" in tabs()
      and prefs.load().workspace_changes == {"Machining":
                                             {"Fabricate": True}},
      prefs.load().workspace_changes)
win.show_place("3D Model/Primitives", False)
check("a panel hidden", "Primitives" not in panels("3D Model"))
check("the way to work is never hidden", not next(
    a for a in named["Show Tabs"].actions()
    if a.text() == "3D Model").isEnabled())
win.set_trade("General")
check("in that workspace only", "Primitives" in panels("3D Model"))
win.set_trade("Machining")
win.reset_trade()
check("Reset Ribbon puts it back", "Primitives" in panels("3D Model")
      and "Fabricate" not in tabs())

print("assemblies")
win.new_assembly(prompt=False)
pump()
check("no Frame for a machinist", "Frame" not in tabs()
      and "Assemble" in tabs(), tabs())
win.set_trade("Metal Fabrication")
check("back at once for a fabricator", "Frame" in tabs(), tabs())
check("nothing of the part's comes with it", "Fabricate" not in tabs())
ribbon.show_tab("Frame")
win.set_trade("3D Printing")
check("the tab in front left out: another comes forward",
      ribbon.current_tab() == "Assemble", ribbon.current_tab())
check("the next window has it too", prefs.load().workspace == "3D Printing")

print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
