"""Preferences, AI, Agents on Other Computers: keys and the switch."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_else_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.mcp import access  # noqa: E402
from inventcraft.ui import agents_elsewhere as ae  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402

# this computer only: a test should not make a firewall ask anybody
ae.BIND, ae.PORT = "127.0.0.1", 18765
FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:300]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
prefs = PreferencesDialog(win)
check("a button in Preferences", prefs.elsewhere_btn.text()
      == "Agents on Other Computers...")
dlg = ae.AgentsElsewhereDialog(win, prefs)
dlg.show()
app.processEvents()
dlg.folder.setText(WORK)
dlg.on_box.click()
check("no key: it stays off and says why", not dlg.server.running
      and "key first" in dlg.state.text(), dlg.state.text())

shots = os.environ.get("IC_SHOT")
seen = {}


def fill(box):
    ok = box.findChild(QtWidgets.QDialogButtonBox).button(
        QtWidgets.QDialogButtonBox.Ok)
    seen["empty"] = ok.isEnabled()
    box.name.setText("Laptop")
    seen["named"] = ok.isEnabled()
    return QtWidgets.QDialog.Accepted


def read(box):
    seen["text"] = " ".join(w.toPlainText() for w in
                            box.findChildren(QtWidgets.QPlainTextEdit))
    if shots:
        box.show()
        app.processEvents()
        box.grab().save(shots + ".key.png")
        box.hide()
    return QtWidgets.QDialog.Accepted


# the harness turns dialogs away; these two are answered
ae.NewKeyDialog.exec, ae.KeyMadeDialog.exec = fill, read
dlg.new_btn.click()
check("it wants a name", seen.get("empty") is False
      and seen.get("named") is True)
row = access.keys()[0] if access.keys() else {}
check("New Key makes one and shows it once", row.get("name") == "Laptop"
      and "claude mcp add" in seen.get("text", "")
      and "ic_" + row["id"] in seen["text"], seen)
check("it is in the table", dlg.table.rowCount() == 1
      and dlg.table.item(0, 1).text() == "Everything")
dlg.on_box.click()
check("switched on", dlg.server.running, dlg.state.text())
end = time.time() + 40
while time.time() < end and "On, at" not in dlg.state.text():
    app.processEvents()
    dlg.refresh()
    time.sleep(0.1)
check("and answering, at the address the key gives",
      dlg.state.text().split()[2] in seen["text"],
      dlg.state.text())
if shots:
    dlg.grab().save(shots)
process = dlg.server.process
dlg.close()
check("it goes on with the dialog closed", win.agent_network.running)
again = ae.AgentsElsewhereDialog(win)
check("opened again it says it is on", again.on_box.isChecked()
      and again.folder.text() == WORK)
again.table.selectRow(0)
again.gone_btn.click()
check("Take Back", access.keys() == [] and again.table.rowCount() == 0)
win._confirm_discard = lambda *a, **k: True
win.close()
check("closing the window ends it", process.poll() is not None)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
