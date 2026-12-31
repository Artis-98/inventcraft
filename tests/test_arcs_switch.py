"""The tick for real arcs in the sheet window: off as it comes, kept with
the process, gone again when it is taken off."""
import json
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import gcode  # noqa: E402
from inventcraft.ui.cam_ui import SheetDialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
THIN, KNIFE = "Plasma, 1 to 3 mm steel", "Drag knife"


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def kept():
    if not os.path.exists(gcode._file()):
        return {}
    with open(gcode._file(), encoding="utf-8") as fp:
        return {p["name"]: p.get("arcs") for p in json.load(fp)}


folder = tempfile.mkdtemp(prefix="ic_arcs_")
with patch.object(gcode, "_file",
                  return_value=os.path.join(folder, "processes.json")):
    win = MainWindow()
    win.show()
    win.new_cam(prompt=False)
    app.processEvents()

    def window():
        d = SheetDialog(win.cam_ui)
        d.process.setCurrentIndex(d.process.findData(THIN))
        return d

    d = window()
    check("off as it comes", not d.arcs.isChecked())
    d.arcs.setChecked(True)
    d.cancel()
    check("cancelled, nothing is written", kept() == {}, kept())
    d = window()
    d.arcs.setChecked(True)
    d.process.setCurrentIndex(d.process.findData(KNIFE))
    check("another process has its own", not d.arcs.isChecked())
    d.process.setCurrentIndex(d.process.findData(THIN))
    check("and the first one still has its tick", d.arcs.isChecked())
    d.commit()
    check("OK keeps it, for that one only", kept() == {THIN: True}, kept())
    check("the sheet is written with arcs",
          win.cam_ui.document.cutting_process().arcs is True)
    check("the process is otherwise what it was", gcode.find(THIN).kerf == 1.2
          and gcode.find(THIN).feed == 3500.0)
    d = window()
    check("opened again it is on", d.arcs.isChecked())
    d.arcs.setChecked(False)
    d.commit()
    check("off again, the built-in one is back", kept() == {}
          and gcode.find(THIN).arcs is False, kept())
    d = SheetDialog(win.cam_ui)
    d.process.setCurrentIndex(0)
    used = win.cam_ui.document.cutting_process().name
    d.arcs.setChecked(True)
    d.commit()
    check("with my own tool it is the process that is used",
          kept() == {used: True}, (used, kept()))

    with open(gcode._file(), "w", encoding="utf-8") as fp:
        fp.write('[{"name": "Mine", "feed": 99}, ')
    d = window()
    d.arcs.setChecked(True)
    with patch.object(QtWidgets.QMessageBox, "warning") as said:
        d.commit()
    with open(gcode._file(), encoding="utf-8") as fp:
        check("a file that cannot be read is not written over",
              "Mine" in fp.read() and said.called)

print("%d failure(s)" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
