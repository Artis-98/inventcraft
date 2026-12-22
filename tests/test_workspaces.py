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
        for p in workspaces.hides(name) if p not in places}
check("in the ribbon as it is now", not gone, gone)


def tabs():
    return [b.text() for b in ribbon._buttons.values() if b.isVisible()]


def panels(key):
    return [p.title for p in ribbon.tab(key).panels if not p.isHidden()]


print("the first start")
check("the start page asks", win.start_page.trade.isVisible()
      and win.status_trade.text() == workspaces.DEFAULT)
check("Metal Fabrication until answered", workspaces.DEFAULT
      == "Metal Fabrication" and "Snap Fit" not in panels("Fabricate")
      and "Clips and Hinges" not in panels("Fabricate"))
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
      and len(whole["General"][1]) == 6, whole["General"])
check("Woodwork keeps the joints", "Joints" in whole["Woodwork"][1]
      and "Prepare" not in whole["Woodwork"][1], whole["Woodwork"])
check("3D Printing keeps all of Fabricate",
      len(whole["3D Printing"][1]) == 6, whole["3D Printing"])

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

print("the Workspace button")
from inventcraft.ui import workspace_ui                          # noqa: E402

view, fab = win._workspace_buttons[1], win._workspace_buttons[0]
check("on Fabricate and on View", {view.parent().title,
                                   fab.parent().title} == {"Workspace"}
      and {b.parent().parent().title for b in (view, fab)}
      == {"Fabricate", "View"})


def tiles():
    menu = view.menu()
    workspace_ui.fill_menu(win, menu)
    return {t.text(): t for t in menu.findChildren(QtWidgets.QToolButton,
                                                   "WorkspaceTile")}


held = tiles()
check("a picture each, the one in use marked",
      list(held) == workspaces.names() and all(
          not t.icon().isNull() for t in held.values())
      and [n for n, t in held.items() if t.isChecked()] == ["3D Printing"])
held["Woodwork"].click()
pump()
check("one picked", prefs.load().workspace == "Woodwork"
      and view.text().replace("\n", " ") == "Woodwork", view.text())

print("one of your own")
mine = prefs.prefs()
win.show_place("Frame/Analysis", True)
workspaces.make(mine, "Doors", "dovetail", "Woodwork")
win.set_trade("Doors")
pump()
check("starts as the other is now, changes and all",
      "Analysis" in panels("Frame") and "Pipe" not in panels("Frame"),
      panels("Frame"))
for bad in ("", "doors", "General", "x" * 41):
    check("refused: %r" % bad[:8], bool(workspaces.problem(
        bad, mine.workspaces_own)))

box = workspace_ui.customize(win)
pump()
win.set_trade("Doors")
box.target.setCurrentIndex(box.target.findData("3D Model"))
box.search.setText("snap fit")
check("searched", box.commands.count() == 1, box.commands.count())
box.commands.item(0).setSelected(True)
box.add()
box.search.setText("rib")
rib = next(i for i in range(box.commands.count())
           if box.commands.item(i).text() == "Rib")
box.commands.item(rib).setSelected(True)
box.add()
box.shift(-1)
kept = prefs.load().workspace_commands["Doors"]["3D Model"]
check("kept, in order", [r["command"] for r in kept] == [
    "Fabricate|Shape|Rib", "Fabricate|Clips and Hinges|Snap Fit"], kept)
win.new_document(prompt=False)
pump()


def user(tab="3D Model"):
    p = [p for p in ribbon.tab(tab).panels if p.title == "User Commands"]
    return p[0].findChildren(QtWidgets.QToolButton) if p else []


check("on the ribbon", [b.command for b in user()] == ["Rib", "Snap Fit"]
      and all(b.isVisible() for b in user()), [b.command for b in user()])
ran = []
source = next(c for c in win._commands() if c.name == "Snap Fit").button
source.clicked.connect(lambda _c=False: ran.append(1))
source.setEnabled(False)
check("grey when the command is", not user()[1].isEnabled())
source.setEnabled(True)
check("and back", user()[1].isEnabled())
user()[1].click()
pump()
check("runs the command", ran == [1], ran)
win.cancel_command() if hasattr(win, "cancel_command") else None
check("search finds each once", len([c for c in win._commands()
                                     if c.name == "Snap Fit"]) == 1)
box.chosen.topLevelItem(0).setCheckState(1, workspace_ui.QtCore.Qt.Unchecked)
box.chosen.topLevelItem(0).setCheckState(2, workspace_ui.QtCore.Qt.Unchecked)
pump()
check("small and without its words", user()[0].toolButtonStyle()
      == workspace_ui.QtCore.Qt.ToolButtonIconOnly
      and user()[0].height() < 30)
if SHOTS:
    win.resize(1700, 900)
    pump(20)
    ribbon.grab().save(os.path.join(SHOTS, "user commands.png"))
    box.grab().save(os.path.join(SHOTS, "customize.png"))
    box.pages.setCurrentIndex(1)
    box.places.expandAll()
    pump()
    box.grab().save(os.path.join(SHOTS, "places.png"))
    box.pages.setCurrentIndex(0)
    menu = view.menu()
    workspace_ui.fill_menu(win, menu)
    menu.popup(win.mapToGlobal(win.rect().center()))
    pump(10)
    menu.grab().save(os.path.join(SHOTS, "menu.png"))
    menu.close()
    new = workspace_ui.NewDialog(win)
    new.show()
    pump(10)
    new.grab().save(os.path.join(SHOTS, "new.png"))
    new.close()
top = next(box.places.topLevelItem(i) for i in range(
    box.places.topLevelItemCount())
    if box.places.topLevelItem(i).text(0) == "Inspect")
top.setCheckState(0, workspace_ui.QtCore.Qt.Unchecked)
pump()
check("a tab unticked goes", "Inspect" not in tabs(), tabs())
workspaces.rename(mine, "Doors", "Doors and drawers")
win.set_trade("Doors and drawers")
check("renamed, with everything it had", len(user()) == 2
      and "Inspect" not in tabs() and "Doors" not in tiles())
again = prefs.load()
check("the next start has it", again.workspaces_own.keys()
      == {"Doors and drawers"} and again.workspace == "Doors and drawers")
win.set_trade("General")
check("the others are as they were", not user() and "Inspect" in tabs())
win.set_trade("Doors and drawers")
box._reset()
check("Reset takes the commands off", not user() and "Inspect" in tabs())
workspaces.remove(mine, "Doors and drawers")
win.set_trade(mine.workspace)
check("deleted", prefs.load().workspaces_own == {}
      and win.status_trade.text() == "General")
check("junk in the file does no harm", workspaces.read_commands(
    {"a": 3, "b": {"c": [1, {"x": 2}, {"command": "k"}]}})
    == {"b": {"c": [{"command": "k", "large": True, "text": True}]}}
    and workspaces.read_own([1]) == {})

print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
