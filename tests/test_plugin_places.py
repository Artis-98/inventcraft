"""Plugins on InventCraft's own panels (GitHub issue 99): a button on
Sheet Metal > Create, one under Flange's arrow, both back on the Plugins
tab where their place is not on show, and every place there is held to
the window, so an id a plugin was written against keeps working."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_places_")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft import plugin_api  # noqa: E402
from inventcraft.core import levels, plugins, ribbon_places  # noqa: E402
from inventcraft.ui import plugins_ui, ribbon as rb  # noqa: E402
from inventcraft.ui.command_search import ribbon_commands  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


win = MainWindow()
win.resize(1700, 900)
win.show()
app.processEvents()
r = win.ribbon

print("every place is where the list says")
missing = []
for place, (tab, title, buttons) in ribbon_places.PANELS.items():
    panel = r.tab(tab).panel(title) if r.tab(tab) else None
    if panel is None:
        missing.append(place)
        continue
    there = {ribbon_places.slug(b.english())
             for b in panel.findChildren(QtWidgets.QToolButton)
             if isinstance(b, rb._LeftOut)}
    missing += ["%s/%s" % (place, b) for b in buttons
                if ribbon_places.read("%s/%s" % (place, b))[2] not in there]
check("none went missing or changed its name", not missing, missing)
check("the API lists them",
      "sheet-metal/create/flange" in plugin_api.ribbon_places())

print("a plugin asks for a place")
reg = plugins.registry()
api = plugin_api.PluginAPI("shop", reg, name="Shop")
ran = []
Command = plugin_api.Command
api.add_command(Command("hem", "Safety Hem", lambda c: ran.append("hem"),
                        place="sheet-metal/create"))
api.add_command(Command("jog", "Jog Flange", lambda c: ran.append("jog"),
                        "Two bends at once",
                        place="sheet-metal/create/flange"))
api.add_command(Command("pick", "Quick Plane", lambda c: ran.append("pick"),
                        place="sheet-metal/sketch/start-2d-sketch"))
api.add_command(Command("skin", "Skin", print, place="3d-model/surface"))
api.add_command(Command("way", "Way", print, place="3d-model/create/sweep"))
try:
    api.add_command(Command("no", "No", print, place="sheet-metal/nowhere"))
    refused = ""
except ValueError as exc:
    refused = str(exc)
check("a place there is not is refused, by name",
      "sheet-metal/nowhere" in refused and "shop.no" not in reg.commands,
      refused)

create = r.tab("Sheet Metal").panel("Create")
sketch = r.tab("Sheet Metal").panel("Sketch")


def named(panel, name):
    return [b for b in panel.findChildren(QtWidgets.QToolButton)
            if isinstance(b, rb._LeftOut) and b.english() == name]


def on_plugins():
    return [b.english() for p in r.tab("Plugins").panels
            for b in p.findChildren(rb.RibbonButton) if not b.isHidden()]


before = len(create.findChildren(QtWidgets.QToolButton))
flange = named(create, "Flange")[0]
clicks = []
flange.clicked.connect(lambda: clicks.append(1))
for turn in ("at first", "after a Reload"):
    plugins_ui.build_tabs(win)
    app.processEvents()
    check("one button on the panel, %s" % turn,
          len(named(create, "Safety Hem")) == 1
          and len(create.findChildren(QtWidgets.QToolButton)) == before + 1)
    check("one in Flange's list, %s" % turn,
          [a.text() for a in flange.menu().actions()] == ["Jog Flange"])
check("neither on the Plugins tab as well",
      not {"Safety Hem", "Jog Flange"} & set(on_plugins()), on_plugins())

win.new_document(prompt=False)
named(create, "Safety Hem")[0].click()
flange.menu().actions()[0].trigger()
split = named(sketch, "Start 2D Sketch")[0]
own = split.current
split.menu().actions()[-1].trigger()
check("each runs its command", ran == ["hem", "jog", "pick"], ran)
check("and leaves the button itself as it was",
      split.current == own and flange.popupMode()
      == QtWidgets.QToolButton.MenuButtonPopup and not clicks)
found = [c for c in ribbon_commands(r) if c.name == "Jog Flange"]
check("Search commands finds the one in the list", len(found) == 1
      and found[0].option == "shop.jog", found)

print("a level without the place")
win.set_level(levels.SIMPLE)
app.processEvents()
sweep = named(r.tab("3D Model").panel("Create"), "Sweep")[0]
check("what lost its place waits on the Plugins tab",
      {"Skin", "Way"} <= set(on_plugins()), on_plugins())
check("the rest stays, a plugin's button being nobody's level",
      not named(create, "Safety Hem")[0].isHidden()
      and "Safety Hem" not in on_plugins())
win.set_level(levels.EXPERT)
app.processEvents()
check("and goes back", sweep.menu() is not None
      and not {"Skin", "Way"} & set(on_plugins()), on_plugins())

if len(sys.argv) > 1:
    r.set_tab_visible("Sheet Metal", True)
    r.show_tab("Sheet Metal")
    for _ in range(20):
        app.processEvents()
    r.grab().save(sys.argv[1])

for key in ("shop.hem", "shop.jog", "shop.pick", "shop.skin", "shop.way"):
    del reg.commands[key]
plugins_ui.build_tabs(win)
check("gone with the plugin", flange.menu() is None
      and len(create.findChildren(QtWidgets.QToolButton)) == before
      and split.menu().actions()[-1].text() == "")

print()
print("all passed" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
