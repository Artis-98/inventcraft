"""The File menu: commands on the left, their pages and the recent documents
on the right, and every action it had still in it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtTest, QtWidgets                       # noqa: E402

from inventcraft.core.project import MAX_RECENT, Project            # noqa: E402
from inventcraft.ui import icons, theme                             # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyleSheet(theme.stylesheet())
win = MainWindow()
win.resize(1300, 900)
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


pump()
menu = win.file_menu
folder = tempfile.mkdtemp(prefix="ic_file_")


def opened():
    menu.popup(win.ribbon.file_button.mapToGlobal(QtCore.QPoint(0, 30)))
    pump()
    return {c.text: r for c, r in menu.rows}


print("every line leads somewhere")
known = [c for c in menu.commands if c]
asked = [c.does for c in known if c.does] + [
    e.does for c in known for e in c.page if isinstance(e.does, str)]
check("each names an action of the menu",
      all(menu.named(n) is not None for n in asked),
      [n for n in asked if menu.named(n) is None])
left_out = [a.text().split("\t")[0] for a in menu.actions()
            if a.text() and a.text().split("\t")[0] not in asked
            + ["Application Options...", "Exit"]]
check("and no action is out of reach", not left_out, left_out)
pictures = [c.icon for c in known] + [e.icon for c in known for e in c.page]
check("each has its picture", all(
    not icons.pixmap(n, 24).toImage().allGray()
    or icons.pixmap(n, 24).toImage().pixelColor(12, 12).alpha()
    for n in pictures), pictures)

from inventcraft.ui import i18n                                     # noqa: E402
i18n.load("de")
for a in menu.actions():
    a.setText(i18n.tr(a.text()))
check("found by the same names in another language",
      all(menu.named(n) is not None for n in asked),
      [n for n in asked if menu.named(n) is None])
i18n.load(i18n.ENGLISH)

print("on the home page")
rows = opened()
check("it opens on the recent documents",
      menu.shown_page == "Recent Documents")
check("nothing to save, print or close",
      not any(rows[n].isEnabled() for n in ("Save", "Print", "Close")))
check("New and Open all the same",
      rows["New"].isEnabled() and rows["Open"].isEnabled())
menu.close()

print("with a part open")
win.new_document(prompt=False)
part = win.document
path = os.path.join(folder, "Plate.icpart")
part.save(path)
win.start_page.remember(path)
pump()
rows = opened()
check("Save and Close can be used, Print waits for a drawing",
      rows["Save"].isEnabled() and rows["Close"].isEnabled()
      and not rows["Print"].isEnabled())
check("the document is among the recent ones",
      any(r.text() == "Plate.icpart" for r in menu.entries))
size, tall = menu.size(), max(
    r.mapTo(menu, r.rect().bottomRight()).y() for r in rows.values())
check("everything fits in it", tall < size.height(), (tall, size))
QtTest.QTest.mouseMove(rows["Export"])
at = [c.text for c, _r in menu.rows].index("Export")
menu._over(at)
check("passing over a line does not change the page at once",
      menu.shown_page == "Recent Documents")
QtTest.QTest.qWait(260)
check("resting on it does", menu.shown_page == "Export", menu.shown_page)
named = {r.text(): r for r in menu.entries}
check("Save Copy As Part is grey in a part",
      not named["Save Copy As Part"].isEnabled()
      and named["Pack and Go"].isEnabled())
menu.point_at([c.text for c, _r in menu.rows].index("icProperties"))
check("one without a page goes back to the recent documents",
      menu.shown_page == "Recent Documents")

ran = []
menu.named("Pack and Go...").triggered.disconnect()
menu.named("Pack and Go...").triggered.connect(lambda: ran.append(1))
menu.point_at(at)
QtTest.QTest.mouseClick({r.text(): r for r in menu.entries}["Pack and Go"],
                        QtCore.Qt.LeftButton)
pump()
check("a click runs it and puts the menu away",
      ran == [1] and not menu.isVisible(), (ran, menu.isVisible()))
opened()
QtTest.QTest.mouseClick(menu, QtCore.Qt.LeftButton,
                        pos=QtCore.QPoint(320, menu.height() - 80))
pump()
check("a click on nothing does nothing", menu.isVisible() and ran == [1])
QtTest.QTest.keyClick(menu, QtCore.Qt.Key_Down)
QtTest.QTest.keyClick(menu, QtCore.Qt.Key_Down)
check("the arrow keys go down it",
      menu.rows[menu.at][0].text == "Open", menu.at)
QtTest.QTest.keyClick(menu, QtCore.Qt.Key_Escape)
check("Esc closes it", not menu.isVisible())

print("Close All and Save All")
win.new_document(prompt=False)
for entry in win.session.documents:
    entry.document.modified = False
menu.named("Close All").trigger()
pump()
check("Close All closes every one", not win.session.documents)

print("nothing left behind")
reached = {c.does for c in menu.commands if c} | {
    e.does for c in menu.commands if c for e in c.page} | {
    "Application Options...", "Exit"}
lost = [menu.name_of(x) for x in menu.actions() if not x.isSeparator()
        and menu.name_of(x) not in reached]
check("every command of the menu is on it", not lost, lost)
menu.build()
check("shortcuts are shown", {r.keys for _c, r in menu.rows} >= {
    "Ctrl+N", "Ctrl+O", "Ctrl+S"}, [r.keys for _c, r in menu.rows])

print("pins")
p = Project(path=os.path.join(folder, "P.icproj"), name="P")
for i in range(MAX_RECENT):
    p.remember(os.path.join(folder, "%d.icpart" % i))
first = os.path.join(folder, "0.icpart")
p.pin(first)
check("a pinned one comes first", p.recent_in_order()[0]["path"] == first)
p.remember(os.path.join(folder, "new.icpart"))
check("and is not the one to make room", len(p.recent) == MAX_RECENT
      and any(e["path"] == first for e in p.recent))
p.remember(first)
check("opened again it is still pinned", p.recent[0].get("pinned"))
p.pin(first, False)
check("and let go it takes its turn", not any(
    e.get("pinned") for e in p.recent))

print()
print("FAILED: " + ", ".join(FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
