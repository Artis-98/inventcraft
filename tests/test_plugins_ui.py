"""Plugins in the window: the Cabinet button opens its questions, OK
makes an assembly of panels and opens it (or one part); Manage Plugins
makes a New Plugin that shows at once, Reload picks up an edit, a
plugin's own tab and icon (run hidden).  Pictures when given a folder."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_pluginsui_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
QtGui.QDesktopServices.openUrl = staticmethod(lambda *_a: True)
from inventcraft.core import plugins  # noqa: E402
# the built-in plugins start switched off; these tests use Cabinet
plugins.switch("cabinet", True)
from inventcraft.ui import plugins_ui  # noqa: E402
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


def shot(name, look=None):
    if not OUT:
        return
    pump(20)
    img = win.grab().toImage()
    p = QtGui.QPainter(img)
    view = os.path.join(WORK, "vp.png")
    vp = win.viewport
    if vp.isVisible() and vp.grab_image(view):
        p.drawImage(QtCore.QRect(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                 vp.size()), QtGui.QImage(view))
    if look is not None:
        p.fillRect(img.width() - look.width() - 26, 118, look.width() + 4,
                   look.height() + 4, QtGui.QColor("#2b3540"))
        p.drawImage(img.width() - look.width() - 24, 120, look)
    p.end()
    img.save(os.path.join(OUT, name + ".png"))


def buttons(tab):
    return {b.text().replace("\n", " "): b
            for b in win.ribbon._tabs[tab].findChildren(
                QtWidgets.QToolButton) if b.isVisibleTo(
                    win.ribbon._tabs[tab])}


win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
win.project_folder = lambda: WORK
win.new_document(prompt=False)
pump()
r = win.ribbon
check("a Plugins tab in a part", r._buttons["Plugins"].isVisible())
r.show_tab("Plugins")
pump()
b = buttons("Plugins")
check("with the Cabinet Builder's button, its own icon, and Manage",
      "Cabinet" in b and "Manage Plugins" in b
      and not b["Cabinet"].icon().isNull(), list(b))
found = [c for c in win._commands() if c.name == "Cabinet"]
check("Search commands finds it", found and found[0].tab == "Plugins")
b["Cabinet"].click()
pump()
dlg = win._plugin_dialog
check("its questions open", dlg.isVisible() and "assembly" in dlg.widgets)
dlg.widgets["width"].setValue(900)
dlg.widgets["shelves"].setValue(2)
look = dlg.grab().toImage()
dlg.build()
pump(40)
check("OK makes an assembly of panels and opens it", win.in_assembly
      and len(win.assembly.occurrences) == 7,
      win.in_assembly and [o.label for o in win.assembly.occurrences])
check("the Plugins tab is there in assemblies too",
      r._buttons["Plugins"].isVisible())
if OUT:
    win.viewport.set_view("iso")
    win.viewport.fit_all()
    shot("plugin_cabinet_assembly", look)
    win.explode_panel.new_view()
    pump(30)
    win.viewport.fit_all()
    shot("plugin_cabinet_exploded")

win.new_document(prompt=False)
pump()
r.show_tab("Plugins")
buttons("Plugins")["Cabinet"].click()
pump()
dlg = win._plugin_dialog
dlg.widgets["assembly"].setChecked(False)
dlg.build()
pump(20)
check("or one part of named panels", win.in_part
      and len(win.document.bodies) == 6, win.in_part
      and [x.name for x in win.document.bodies])

print("Manage Plugins")
buttons("Plugins")["Manage Plugins"].click()
pump()
m = win._plugin_dialog
folder = m.new_plugin("Shelf Maker")
pump(10)
names = buttons("Plugins")
check("New Plugin: written, trusted, on the tab at once",
      folder and os.path.isfile(os.path.join(folder, "plugin.py"))
      and "Shelf Maker" in names and "Cube" in names, list(names))
rows = [m.table.item(i, 0).text() for i in range(m.table.rowCount())]
check("and listed, loaded", "Shelf Maker" in rows)
path = os.path.join(folder, "plugin.py")
with open(path, encoding="utf-8") as fh:
    text = fh.read()
with open(path, "w", encoding="utf-8") as fh:
    fh.write(text.replace('title="Shelf Maker"', 'title="Shelf"').replace(
        'api.add_command(Command(id="hello", title="Cube", run=hello,',
        'api.add_command(Command(id="hello", title="Cube", run=hello, '
        'tab="Woodwork",'))
m.reload()
pump(10)
check("Reload: the edit shows, and its own tab is made",
      "Shelf" in buttons("Plugins") and "Plugin: Woodwork" in r._tabs
      and r._buttons["Plugin: Woodwork"].isVisible()
      and "Cube" in buttons("Plugin: Woodwork"), list(r._tabs))
if OUT:
    r.show_tab("Plugins")
    shot("plugin_manage", m.grab().toImage())
from inventcraft.core import plugins as _pl                         # noqa: E402
shipped = [p for p in _pl.registry().plugins.values() if p.shipped]
check("every shipped plugin has a logo, light and dark", all(
    p.logo() and p.logo(True).endswith("logo.dark.png")
    for p in shipped), [p.id for p in shipped if not p.logo()])


def picture(p):
    image = plugins_ui.logo(p).pixmap(64, 64).toImage()
    return bytes(image.constBits())


drawn = [_pl.Plugin(id=i, name=n, folder="") for i, n in (
    ("a_one", "Gear Box"), ("a_two", "Gear Box"), ("b", "Shelf"))]
pictures = [picture(p) for p in shipped + drawn]
check("no two logos are the same, drawn ones neither",
      len(set(pictures)) == len(pictures))
check("the list shows them", not m.table.item(0, 0).icon().isNull()
      and not m.picture.pixmap().isNull())
g = m.show_guide()
pump()
check("the guide opens", g.isVisible() and "builder" in g.findChild(
    QtWidgets.QTextBrowser).toPlainText().lower())
g.close()
m.close()

for entry in list(win.session.documents):
    try:
        entry.document.modified = False
    except Exception:                                   # noqa: BLE001
        pass
print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
