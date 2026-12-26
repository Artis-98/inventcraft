"""One English word, two in another language, by where it stands.

Inventor's View tab is "Visualizar" in Portuguese and a view on a sheet
"Vista"; Insert is a panel and a constraint, Home a tab and a view.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from inventcraft.ui import i18n                                       # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
i18n.install(app, "pt_BR")
from inventcraft.ui.main_window import MainWindow                     # noqa: E402
from inventcraft.ui.ribbon import RibbonPanel                         # noqa: E402

win = MainWindow()
win.resize(1400, 900)
win.show()
win.new_document(prompt=False)
for _ in range(20):
    app.processEvents()

tab = win.ribbon._buttons["View"]
check("the View tab has its own word", tab.text() == "Visualizar", tab.text())
label = QtWidgets.QLabel("View")
i18n.apply(label)
check("a label for a view keeps the plain one", label.text() == "Vista",
      label.text())
panel = RibbonPanel("Insert")
panel.show()
app.processEvents()
title = panel.findChild(QtWidgets.QLabel, "RibbonPanelTitle")
check("the Insert panel too", title.text() == "Inserir", title.text())
check("not the constraint", i18n.tr("Insert") == "Inser\u00e7\u00e3o")
check("the start page's tab", win.doc_tabs.tabText(0) == "In\u00edcio",
      win.doc_tabs.tabText(0))
check("read back in English without the place",
      i18n.english("Visualizar") == "View", i18n.english("Visualizar"))
i18n.load("de")
label = QtWidgets.QLabel("View")
label.setObjectName("RibbonTabButton")
i18n.apply(label)
check("a table with no word for the place gives its plain one",
      label.text() == i18n.tr("View") != "View", label.text())
check("and leaves the start page's tab as it was",
      i18n.placed("Home", " (start page)") == "Home")
win.document.modified = False
win.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
