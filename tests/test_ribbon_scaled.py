"""The title row and the ribbon at display scales and window widths: the
search box, the material pickers, the title and the window buttons never
on top of each other, the search popup on the screen, and which ribbon
buttons lose their captions (run hidden).  python test_ribbon_scaled.py
SCALE [picture folder]; with no scale it runs itself at each."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCALES = ("1", "1.25", "1.5", "2")

if len(sys.argv) < 2 or sys.argv[1] not in SCALES:
    # each scale in a fresh process: Qt reads it once, at start
    out = sys.argv[1] if len(sys.argv) > 1 else ""
    bad = 0
    for scale in SCALES:
        print("== scale %s" % scale, flush=True)
        r = subprocess.run([sys.executable, "-u", os.path.abspath(__file__),
                            scale] + ([out] if out else []))
        bad += r.returncode != 0
    print("FAILED" if bad else "ALL PASS")
    sys.exit(1 if bad else 0)

SCALE = sys.argv[1]
OUT = sys.argv[2] if len(sys.argv) > 2 else ""
os.environ["QT_SCALE_FACTOR"] = SCALE
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
import harness  # noqa: E402,F401
import tempfile  # noqa: E402

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(tempfile.mkdtemp(), "c")
from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

app = QtWidgets.QApplication(sys.argv)
from inventcraft.ui import ribbon as rb  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=12):
    for _ in range(n):
        app.processEvents()


def rect(w):
    return QtCore.QRect(w.mapTo(win, QtCore.QPoint(0, 0)), w.size())


win = MainWindow()
win.show()
pump()
screen = app.primaryScreen().availableGeometry()
r = win.ribbon
box = win.command_search
box.keep_open(True)                 # at its widest


def part():
    win.new_document(prompt=False)
    from inventcraft.core import features as F
    win.document.add_feature(F.PrimitiveFeature())
    win.rebuild()


def sheet_metal():
    part()
    try:
        win.convert_to_sheet_metal()
    except Exception as exc:                            # noqa: BLE001
        print("   sheet metal:", exc)
    # its flat pattern tab, shown to be measured
    r.set_tab_visible("Flat Pattern", True)


def sketch():
    win.new_document(prompt=False)
    win.start_sketch_on_plane("xy")


# every kind of document and the tabs it shows
PLACES = (("part", part, ("3D Model", "Fabricate", "Annotate Model",
                          "Inspect", "Manage", "View")),
          ("sheet metal", sheet_metal, ("Sheet Metal", "Flat Pattern")),
          ("sketch", sketch, ("Sketch",)),
          ("assembly", lambda: win.new_assembly(prompt=False),
           ("Assemble", "Explode", "Frame", "Design", "Inspect",
            "Manage Assembly", "View")),
          ("drawing", lambda: win.new_drawing(prompt=False),
           ("Place Views", "Annotate", "Tools")),
          ("CAM", lambda: win.new_cam(prompt=False), ("CAM", "Inspect",
                                                      "View")))


def strip_fits(tag):
    """The tab names all on the strip, none under Suggest."""
    tabs = [b for t, b in r._buttons.items() if b.isVisible()]
    end = max(rect(b).right() for b in tabs) if tabs else 0
    check("%s: every tab name on the strip, clear of Suggest" % tag,
          end < rect(r.suggest_button).left(), (end,
                                                rect(r.suggest_button)))


def tab_fits(tag, title):
    """A tab's panels inside the ribbon, none off its right end, and
    what lost its caption to the room."""
    r.show_tab(title)
    pump(8)
    tab = r._tabs[title]
    panels = [p for p in tab.findChildren(rb.RibbonPanel) if p.isVisible()]
    right = max((p.geometry().right() for p in panels), default=0)
    check("%s %s: its panels fit the ribbon" % (tag, title),
          right <= tab.width() + 1, (right, tab.width()))
    clipped = []
    for b in tab.findChildren(QtWidgets.QToolButton):
        if not b.isVisible() or not b.text().strip():
            continue
        if isinstance(b, rb._Squeezable) and b.squeezed():
            continue            # shows its icon, says its name on hover
        if b.toolButtonStyle() == QtCore.Qt.ToolButtonIconOnly:
            continue
        need = max(b.fontMetrics().horizontalAdvance(line)
                   for line in b.text().split("\n"))
        if need > b.width() + 2 and not isinstance(b, rb._Squeezable):
            clipped.append(b.text().replace("\n", " "))
    check("%s %s: no caption cut short" % (tag, title), not clipped,
          clipped)
    return [b.text().replace("\n", " ") for b in
            tab.findChildren(QtWidgets.QToolButton)
            if isinstance(b, rb._Squeezable) and b.isVisible()
            and b.squeezed()]


for width in (screen.width(), 1280, 1000):
    width = min(width, screen.width())
    for place, setup, tabs in PLACES:
        setup()
        pump(15)
        win.resize(width, min(800, screen.height()))
        pump(20)
        tag = "%s%% %dpx %s:" % (int(float(SCALE) * 100), win.width(), place)
        others = [w for w in r.qat_bar.findChildren(
            QtWidgets.QWidget, options=QtCore.Qt.FindDirectChildrenOnly)
            if w.isVisible() and w not in (box, r.document_label)]
        hit = [w.objectName() or type(w).__name__ for w in others
               if rect(w).intersects(rect(box))]
        check("%s the search box clear of the rest of its row" % tag,
              box.isVisible() and not hit and rect(box).right()
              <= win.width(), hit)
        label = r.document_label
        if label.isVisible() and label.width() > 0:
            check("%s the title clear of the search box" % tag,
                  not rect(label).intersects(rect(box)))
        strip_fits(tag)
        dropped = {}
        for title in tabs:
            lost = tab_fits(tag, title)
            if lost:
                dropped[title] = lost
            if OUT and width == 1280:
                r.grab().save(os.path.join(OUT, "scaled_%s_%s_%s.png" % (
                    SCALE, place.replace(" ", ""), title.replace(" ", ""))))
        if dropped:
            print("   %s icons only, named on hover: %s" % (tag, dropped))
        # at full width nothing should need to drop its caption
        if width == screen.width() and float(SCALE) <= 1.5:
            check("%s with room, every caption shown" % tag, not dropped,
                  dropped)
        if place == "sketch":
            try:
                win.finish_sketch()
            except Exception:                           # noqa: BLE001
                pass
        if place == "sheet metal":
            r.set_tab_visible("Flat Pattern", False)
    # the search list stays on the screen
    box.setFocus()
    box.clear()
    QtTest.QTest.keyClicks(box, "fil")
    pump(6)
    pop = box.popup.geometry()
    rows = box.popup.count()
    need = sum(box.popup.sizeHintForRow(i) for i in range(min(rows, 12)))
    check("%s at %d: every row of the list shows, or it scrolls"
          % (SCALE, width), box.popup.viewport().height() >= need - 1
          or box.popup.verticalScrollBar().maximum() > 0)
    check("%s at %d: the list under the box, on the screen" % (SCALE, width),
          box.popup.isVisible() and screen.contains(pop)
          and pop.top() >= box.mapToGlobal(QtCore.QPoint(0, 0)).y(),
          (pop, screen))
    QtTest.QTest.keyClick(box, QtCore.Qt.Key_Escape)
    pump()

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
