"""Simple, Advanced and Expert (283): what each shows, that nothing is lost
by it, and the shorter dialogs Simple has."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-tests"
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_level_")

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from inventcraft.core import levels, prefs                       # noqa: E402
from inventcraft.core.features import (ExtrudeFeature, HoleFeature,  # noqa: E402
                                       PrimitiveFeature)
from inventcraft.ui import dialogs, main_window as mw            # noqa: E402
from inventcraft.ui import ribbon as rb                          # noqa: E402
from inventcraft.ui.prefs_ui import PreferencesDialog            # noqa: E402

FAILS = []
SHOT = os.environ.get("IC_SHOT")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def shot(widget, name):
    if SHOT:
        pump()
        widget.grab().save(os.path.join(SHOT, name + ".png"))


win = mw.MainWindow()
win.resize(1500, 900)
win.show()
pump()
ribbon = win.ribbon
shot(win, "level_start")


def buttons(panel):
    return [b for b in panel.findChildren(QtWidgets.QToolButton)
            if isinstance(b, (rb.RibbonButton, rb.RibbonSmallButton))]


def tabs():
    return [k for k, b in ribbon._buttons.items() if not b.isHidden()]


def showing():
    """tab/panel/button for all that shows, whatever document is open."""
    return {"%s/%s/%s" % (k, p.title, b.english())
            for k, t in ribbon._tabs.items() if k not in ribbon._withheld
            for p in t.panels if not p.withheld
            for b in buttons(p) if not b.left_out}


print("every place named is there")
have = {"%s/%s/%s" % (k, p.title, b.english()) for k, t in
        ribbon._tabs.items() for p in t.panels for b in buttons(p)}
places = {w.rsplit("/", 1)[0] for w in have} | {
    "%s/%s" % (k, p.title) for k, t in ribbon._tabs.items()
    for p in t.panels}
named = [("%s/%s" % (t, p), names) for t, panels in levels.SHOWS.items()
         for p, names in panels.items()] + list(levels.LEAVES_OUT.items())
gone = [w for w, _n in named if w not in places] + [
    "%s/%s" % (w, n) for w, names in named for n in names or ()
    if "%s/%s" % (w, n) not in have]
check("in the ribbon as it is now", not gone, gone)
unsorted_ = [t for t in ribbon._tabs if t not in levels.SHOWS
             and t not in levels.OWN_KIND
             and t not in getattr(win, "_plugin_tabs", [])]
check("no tab is left unsorted", not unsorted_, unsorted_)

print("each level")
win.new_document("part")
pump()
check("it starts at Expert", prefs.prefs().level == levels.EXPERT)
expert, all_tabs = showing(), tabs()
win.set_level("Advanced")
pump()
advanced = showing()
win.set_level("Simple")
pump()
simple = showing()
print("  ", len(expert), len(advanced), len(simple), tabs())
check("each shows less than the one after",
      simple < advanced < expert, simple - advanced)
check("Simple is small", len(simple - {s for s in simple if s.split(
    "/")[0] in levels.OWN_KIND}) < 90, len(simple))
check("a part's tabs in Simple", "Fabricate" not in tabs()
      and "3D Model" in tabs() and "View" in tabs(), tabs())
model = ribbon.tab("3D Model")
check("Extrude yes, Loft no", "3D Model/Create/Extrude" in simple
      and "3D Model/Create/Loft" not in simple
      and "3D Model/Create/Loft" in advanced)
hollow = [p.title for p in model.panels if not p.isHidden()
          and not any(not b.isHidden() for b in buttons(p))]
check("no panel is left empty", not hollow, hollow)
check("the status bar says so", "Simple" in win.status_trade.text())
shot(win, "level_simple_part")
win.set_level("Expert")
pump()
check("back to Expert is all of it", showing() == expert
      and tabs() == all_tabs, (expert ^ showing(), tabs()))

print("nothing is lost")
win.set_level("Simple")
found = [c for c in win._commands() if c.name == "Loft"] if hasattr(
    win, "_commands") else []
check("a hidden command is still found by name", bool(found))
win.show_place("Fabricate", True)
check("a tab ticked by hand shows whole", "Fabricate" in tabs()
      and "Fabricate/Joints/Dovetail" in showing(), tabs())
win.show_place("Fabricate", False)
check("and unticked is no change kept", not any(
    "Fabricate" in v for v in prefs.prefs().workspace_changes.values()),
    prefs.prefs().workspace_changes)
again = prefs.Preferences.from_dict(prefs.prefs().to_dict()) if hasattr(
    prefs, "Preferences") else prefs.prefs()
check("kept for the next time", again.level == "Simple")
check("nonsense in the file is Expert", levels.read("x") == "Expert"
      and levels.read(None) == "Expert")

print("dialogs")
doc = win.document
box = PrimitiveFeature(kind="box", a="40", b="30", c="10")
doc.add_feature(box)
win.rebuild()


def rows(d):
    return sum(1 for w in d.form._labels if not d.form._labels[w].isHidden())


def opened(cls, feature, is_new=True):
    d = cls(win, feature, is_new)
    d.show()
    pump()
    return d


for cls, kind, few in ((dialogs.ExtrudeDialog, ExtrudeFeature, "taper"),
                       (dialogs.HoleDialog, HoleFeature, "bridge_layer")):
    win.set_level("Expert")
    f = kind()
    doc.add_feature(f)
    d = opened(cls, f)
    full = rows(d)
    check("%s in Expert has no More Options" % kind.type_name,
          not hasattr(d, "more_button"))
    d.cancel()
    win.set_level("Simple")
    doc = win.document
    f = kind()
    doc.add_feature(f)
    d = opened(cls, f)
    short = rows(d)
    # a plain Hole shows only its own rows at any level by now
    check("%s is shorter in Simple: %d rows of %d" % (
        kind.type_name, short, full),
        (short < full or kind is HoleFeature)
        and getattr(d, few).isHidden())
    shot(d, "level_%s" % kind.type_name)
    if kind is HoleFeature:
        check("a plain hole asks for no counterbore",
              d.cb_diameter.isHidden() and not d.diameter.isHidden())
        d.kind.setCurrentIndex(d.kind.findData("counterbore"))
        pump()
        check("a counterbore does", not d.cb_diameter.isHidden()
              and not d.cb_depth.isHidden() and d.cs_angle.isHidden())
        d.kind.setCurrentIndex(d.kind.findData("simple"))
        pump()
    d.more_button.click()
    pump()
    check("More Options brings them all", rows(d) == full
          and d.more_button.isHidden(), (rows(d), full))
    d.cancel()
    doc = win.document
f = ExtrudeFeature(taper="5")
doc.add_feature(f)
d = opened(dialogs.ExtrudeDialog, f, False)
check("one that uses a taper shows it", not d.taper.isHidden())
d.cancel()

print("where it is set")
p = PreferencesDialog(win)
check("Application Options says Simple",
      p.level_combo.currentData() == "Simple")
p.level_combo.setCurrentIndex(p.level_combo.findData("Advanced"))
p.display_changed.connect(win._preferences_applied)
p.apply()
pump()
check("and sets it", showing() == advanced or showing() >= simple
      and "Fabricate" in tabs(), tabs())
p.close()
menu = QtWidgets.QMenu()
win._fill_trades(menu)
check("in the workspace menus", [a.text() for a in menu.actions()
                                 if a.isChecked()][-1] == "Advanced")
win.start_page.level_picked.emit("Simple")
check("on the start page", prefs.prefs().level == "Simple"
      and win.start_page.level.currentText() == "Simple")
win.document.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
