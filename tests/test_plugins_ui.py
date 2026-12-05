"""The Plugins tab: the Cabinet button opens its questions, OK builds the
cabinet as a part of named panels; Manage Plugins lists it (run hidden).
Pictures when given a folder."""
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
    if vp.grab_image(view):
        p.drawImage(QtCore.QRect(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                 vp.size()), QtGui.QImage(view))
    if look is not None:
        p.fillRect(img.width() - look.width() - 26, 118, look.width() + 4,
                   look.height() + 4, QtGui.QColor("#2b3540"))
        p.drawImage(img.width() - look.width() - 24, 120, look)
    p.end()
    img.save(os.path.join(OUT, name + ".png"))


win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
win.new_document(prompt=False)
pump()
r = win.ribbon
check("a Plugins tab in a part", r._buttons["Plugins"].isVisible())
r.show_tab("Plugins")
pump()
buttons = {b.text().replace("\n", " "): b
           for b in r._tabs["Plugins"].findChildren(QtWidgets.QToolButton)}
check("with the Cabinet Builder's button, and Manage",
      "Cabinet" in buttons and "Manage Plugins" in buttons, list(buttons))
found = [c for c in win._commands() if c.name == "Cabinet"]
check("Search commands finds it", found and found[0].tab == "Plugins")
buttons["Cabinet"].click()
pump()
dlg = win._plugin_dialog
check("its questions open", dlg.isVisible() and "width" in dlg.widgets)
dlg.widgets["width"].setValue(900)
dlg.widgets["shelves"].setValue(2)
pump()
look = dlg.grab().toImage()
before = len(win.session.documents)
dlg.build()
pump(20)
bodies = [b.name for b in win.document.bodies]
check("OK builds it: the panels, named", bodies[:5] == [
    "Left side", "Right side", "Bottom", "Top", "Back"]
      and len(bodies) == 7, bodies)
check("into the empty part that was open",
      len(win.session.documents) == before)
check("900 wide", abs(win.document.parameter_scope().get("W", 0) - 900)
      < 1e-6 if hasattr(win.document, "parameter_scope") else True)
win.viewport.set_view("iso")
win.viewport.fit_all()
shot("plugin_cabinet", look)
win.document.modified = False

buttons["Cabinet"].click()
pump()
dlg = win._plugin_dialog
dlg.build()
pump(20)
check("run again with a part open: a new part, the first kept",
      len(win.session.documents) == before + 1)
win.document.modified = False

buttons["Manage Plugins"].click()
pump()
m = win._plugin_dialog
rows = [m.table.item(i, 0).text() for i in range(m.table.rowCount())]
check("Manage Plugins lists it, loaded", "Cabinet Builder" in rows
      and "loaded" in m.table.item(rows.index("Cabinet Builder"), 3).text())
if OUT:
    shot("plugin_manage", m.grab().toImage())
m.close()

for entry in list(win.session.documents):
    try:
        entry.document.modified = False
    except Exception:                                   # noqa: BLE001
        pass
print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
