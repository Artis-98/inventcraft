"""Every ribbon tab, panel and button, as a markdown list: what is where
(run hidden).  python tools/ribbon_dump.py out.md"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tests"))
import harness  # noqa: E402,F401
import tempfile  # noqa: E402

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(tempfile.mkdtemp(), "c")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import ribbon as rb  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

win = MainWindow()
win.show()
app.processEvents()
r = win.ribbon
out = []
total = 0
for title, tab in r._tabs.items():
    out.append("## %s" % title)
    for panel in tab.findChildren(rb.RibbonPanel):
        names = []
        for b in panel.findChildren(QtWidgets.QToolButton):
            text = (b.text() or "").replace("\n", " ").strip()
            if not text:
                text = "(%s)" % (b.toolTip() or b.objectName())[:40]
            names.append(text)
        total += len(names)
        out.append("- **%s**: %s" % (getattr(panel, "title", "") or
                                      panel.property("title") or "?",
                                      ", ".join(names)))
out.insert(0, "%d buttons" % total)
open(sys.argv[1], "w", encoding="utf-8").write("\n".join(out))
win.close()
os._exit(0)
