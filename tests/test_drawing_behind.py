"""A drawing never shows old lines without a word.

Building a conveyor by hand: the base plate was opened and made longer, the
assembly took it, and the drawing of the assembly went on showing the old
plate with Update greyed out.  A sheet has to notice every change of what
it draws, whoever took it first: a part opened in a tab after the sheet was
drawn, an assembly saved, and files changed while the drawing was closed.
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets                                      # noqa: E402

REAL_EXEC = QtWidgets.QMessageBox.exec
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore                              # noqa: E402

from inventcraft.core import hlr                                         # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_behind_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=150):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


def width():
    win.drawing_ui.refine_now(120)
    settle(60)
    return round(win.drawing.active().views[0].projection.width, 2)


def drawing_of(path, name):
    win.new_drawing(prompt=False)
    settle()
    win.drawing.path = os.path.join(WORK, name)
    win.save_document()
    d, u = hlr.ORIENTATIONS["front"]
    win.drawing_ui.create_views({"path": path, "scale": 1.0, "name": "Front"},
                                d, u, 120.0, 150.0, [])
    settle()
    win.save_document()
    return win.session.active


def length(entry, value):
    win.activate(entry)
    settle(60)
    win.document.features[0].a = str(value)
    win.document.modified = True
    win.rebuild()
    settle(60)


def close_all():
    for entry in list(win.session.documents):
        entry.document.modified = False
        win.close_key(entry.key)
        settle(40)


part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
part.rebuild()
BLOCK = part.save(os.path.join(WORK, "Block"))
two = AssemblyDocument()
two.path = os.path.join(WORK, "Two.icasm")
two.add_component(BLOCK)
two.add_component(BLOCK)
TWO = two.save(two.path)

print("a part opened after the sheets were drawn, its change taken by the "
      "assembly first")
win.open_path(TWO)
settle()
assembly = win.session.active
sheet = drawing_of(TWO, "Two.icdraw")
alone = drawing_of(BLOCK, "Block.icdraw")
check("both are drawn 40 long", width() == 40.0, width())
win.open_path(BLOCK)
settle()
block = win.session.active
check("opening the part puts neither behind",
      not win.session.is_stale(sheet) and not win.session.is_stale(alone))
length(block, 70)
win.activate(assembly)
settle()
check("the assembly has it, the sheets know they are behind",
      win.session.is_stale(sheet) and win.session.is_stale(alone))
win.activate(sheet)
settle()
check("the drawing of the assembly is 70 long", width() == 70.0, width())
check("and up to date", not win.session.is_stale(sheet)
      and not win.qat_update.isEnabled())
win.activate(alone)
settle()
check("so is the drawing of the part", width() == 70.0, width())

print("a part moved in the assembly")
win.activate(assembly)
settle()
win.assembly.occurrences[-1].placement.position = [100.0, 0.0, 0.0]
win.assembly.modified = True
win.rebuild()
win.save_document()
settle()
check("saved, the sheet is behind", win.session.is_stale(sheet))
check("and not the one of the part", not win.session.is_stale(alone))
win.activate(sheet)
settle()
check("the drawing has it where it is", width() == 170.0, width())
check("and that is all there was", not win.session.is_stale(sheet))

close_all()

print("a part changed while the drawings were closed")
SHEETS = [os.path.join(WORK, n) for n in ("Two.icdraw", "Block.icdraw")]


def says():
    return win.status_build.text(), win.status_update.text()


def opened(path):
    win.open_path(path)
    settle(250)
    return win.session.active


def part_saved(value):
    length(opened(BLOCK), value)
    win.save_document()
    close_all()


for path in SHEETS:
    opened(path)
    win.drawing_ui.update_views()
    settle()
    win.save_document()
    close_all()
    entry = opened(path)
    check("nothing changed: no word and no star, %s" % entry.label,
          not win.qat_update.isEnabled() and not says()[1]
          and "out of date" not in says()[0] and not entry.modified, says())
    close_all()
part_saved(60)
for path, long in zip(SHEETS, (160.0, 60.0)):
    entry = opened(path)
    check("it says so on opening, %s" % entry.label,
          says()[1] == "Out of date: Block.icpart", says())
    check("Update can be pressed, and there is no star",
          win.qat_update.isEnabled() and not entry.modified)
    win.local_update()
    settle()
    check("and draws it as it is", width() == long, width())
    check("then it is level", not win.qat_update.isEnabled()
          and not says()[1], says())
    win.save_document()
    close_all()

print("one view of two drawn again")
entry = opened(SHEETS[0])
d, u = hlr.ORIENTATIONS["top"]
win.drawing_ui.create_views({"path": TWO, "scale": 1.0, "name": "Top"},
                            d, u, 120.0, 60.0, [])
settle()
win.save_document()
close_all()
part_saved(50)
entry = opened(SHEETS[0])
win.drawing_ui.update_view(win.drawing.active().views[0].id)
win.drawing_ui.rebuild()
check("the other is still old, and it says so", win.qat_update.isEnabled()
      or win.session.is_stale(entry), says())
win.drawing_ui.update_views()
settle()
win.save_document()
close_all()

print("the project copied to another folder")
COPY = os.path.join(WORK, "copy")
os.mkdir(COPY)
for path in [BLOCK, TWO] + SHEETS:
    shutil.copy(path, COPY)
entry = opened(os.path.join(COPY, "Two.icdraw"))
check("nothing is out of date there", not win.session.is_stale(entry)
      and not entry.modified and not says()[1], says())
close_all()
part_saved(45)
entry = opened(os.path.join(COPY, "Two.icdraw"))
check("also not when the first one's part is changed",
      not win.session.is_stale(entry), says())
close_all()

print("a drawing from before this was kept")
OLD = os.path.join(COPY, "Old.icdraw")
drawing = type(entry.document).load(os.path.join(COPY, "Two.icdraw"))
drawing.hashes = {k: v for k, v in drawing.hashes.items()
                  if not k.startswith("files|")}
drawing.path = ""
drawing.save(OLD)
SECOND = os.path.join(COPY, "Second.icdraw")
shutil.copy(OLD, SECOND)
entry = opened(OLD)
check("opens as it did, with no word", not win.session.is_stale(entry)
      and not entry.modified and not says()[1], says())
close_all()


def later(path, seconds=60):
    stamp = time.time() + seconds
    os.utime(path, (stamp, stamp))


inner_block = os.path.join(COPY, "Block.icpart")
later(inner_block)
entry = opened(OLD)
check("a part written after it: it may be out of date, and says so",
      says()[1] == "May be out of date: Block.icpart"
      and win.qat_update.isEnabled() and not entry.modified
      and not win.session.is_stale(entry), says())
found = win.drawing_ui.behind()
check("which is asked before it goes out", found == (
    [], [], [], ["Block.icpart"]), found)
win.drawing.modified = True
win.save_document()
later(OLD, 120)
close_all()
entry = opened(OLD)
check("saved without an update it still may be",
      "Block.icpart" in says()[1], says())
win.drawing_ui.create_views({"path": os.path.join(COPY, "Two.icasm"),
                             "scale": 1.0, "name": "More"},
                            d, u, 220.0, 60.0, [])
win.drawing_ui.rebuild()
win._sync_update_button()
check("also with another view placed", "Block.icpart" in says()[1], says())
win.local_update()
settle()
check("one Update and it is level", not says()[1]
      and not win.qat_update.isEnabled(), says())
win.save_document()
close_all()
entry = opened(OLD)
check("saved so, it knows from then on", not says()[1], says())
close_all()
os.rename(inner_block, inner_block + "_")
entry = opened(SECOND)
check("a part gone from one that cannot tell is named, the lines stay",
      entry.lost == ["Block.icpart"] and "Block.icpart" in says()[1]
      and width() == 150.0, (entry.lost, says(), width()))
close_all()
os.rename(inner_block + "_", inner_block)

print("a part that is gone")
os.rename(os.path.join(COPY, "Block.icpart"),
          os.path.join(COPY, "Away.icpart_"))
entry = opened(os.path.join(COPY, "Two.icdraw"))
check("the old lines are there", width() == 150.0, width())
check("and it says which one", "Block.icpart" in says()[1], says())
close_all()

print("the assembly changed on purpose")
from inventcraft.core import asmtools                                   # noqa: E402

OWN = os.path.join(WORK, "own")
os.mkdir(OWN)


def own(name, long):
    made = Document()
    made.add_feature(PrimitiveFeature(kind="box", a=str(long), b="30",
                                      c="10"))
    made.rebuild()
    return made.save(os.path.join(OWN, name))


def three(name, *files):
    """An assembly of these side by side, 100 apart, and its drawing."""
    made = AssemblyDocument()
    made.path = os.path.join(OWN, name + ".icasm")
    for i, path in enumerate(files):
        made.add_component(path)
        made.occurrences[-1].placement.position = [100.0 * i, 0.0, 0.0]
    path = made.save(made.path)
    drawing_of(path, os.path.join("own", name + ".icdraw"))
    long = width()
    close_all()
    return path, os.path.join(OWN, name + ".icdraw"), long


def after(change, path, sheet):
    """The assembly changed, saved and closed; what its drawing says."""
    opened(path)
    change()
    win.assembly.modified = True
    win.rebuild()
    win.save_document()
    close_all()
    entry = opened(sheet)
    return entry, says()[1]


A, B, Q = own("A", 40), own("B", 40), own("Q", 80)
path, sheet, long = three("Taken", A, B)
check("two side by side", long == 140.0, long)
entry, said = after(lambda: win.assembly.remove_occurrence(
    win.assembly.occurrences[-1].id), path, sheet)
check("one deleted: out of date, not lost", said and not entry.lost
      and win.qat_update.isEnabled(), (said, entry.lost))
win.local_update()
settle()
check("and Update takes it away", width() == 40.0, width())
close_all()

path, sheet, long = three("Swapped", A, B)
entry, said = after(lambda: asmtools.replace_component(
    win.assembly, win.assembly.occurrences[-1].id, Q), path, sheet)
check("one replaced: out of date, not lost", said and not entry.lost,
      (said, entry.lost))
win.local_update()
settle()
check("and Update draws the new one", width() == 180.0, width())
close_all()

path, sheet, long = three("Open", A, B)
opened(sheet)
opened(path)
win.assembly.remove_occurrence(win.assembly.occurrences[-1].id)
win.assembly.modified = True
win.rebuild()
win.save_document()
opened(sheet)
check("with both open it is drawn new by itself", width() == 40.0, width())
close_all()

path, sheet, long = three("Renamed", A, B)
# renamed outside, and the assembly pointed to it anew
new = os.path.join(OWN, "Bnew.icpart")
os.rename(B, new)
pointed = AssemblyDocument.load(path)
pointed.occurrences[-1].ref.path = "Bnew.icpart"
pointed.occurrences[-1].ref.name = "Bnew.icpart"
pointed.save(path)
entry = opened(sheet)
check("one renamed: nothing is lost", not entry.lost and width() == long,
      (says(), entry.lost))
win.local_update()
settle()
check("and it is drawn", width() == long and not entry.lost, width())
close_all()

from inventcraft.core.derive import DeriveFeature                       # noqa: E402

SRC = own("Source", 80)
made = Document()
made.path = os.path.join(OWN, "Derived.icpart")
made.add_feature(DeriveFeature(name="Source", source="Source.icpart",
                               source_name="Source"))
made.rebuild()
DERIVED = made.save(made.path)
drawing_of(DERIVED, os.path.join("own", "Derived.icdraw"))
close_all()
sheet = os.path.join(OWN, "Derived.icdraw")
held, held_sheet, long = three("Holds", A, DERIVED)
own("Source", 120)
for name, which, new in (("a derived part", sheet, 120.0),
                         ("an assembly with one", held_sheet, 220.0)):
    entry = opened(which)
    check("%s: its source saved again is named" % name,
          "Source.icpart" in says()[1] and not entry.lost, says())
    win.local_update()
    settle()
    check("%s: and Update draws it" % name, width() == new
          and not says()[1], (width(), says()))
    win.save_document()
    close_all()
os.rename(SRC, SRC + "_")
entry = opened(sheet)
check("its source gone: nothing is lost, the part keeps its body",
      not says()[1] and not entry.lost and width() == 120.0,
      (says(), entry.lost, width()))
close_all()

inner, _s, _l = three("Inner", A, Q)
path, sheet, long = three("Outer", A, inner)
check("a subassembly in it", long == 280.0, long)
os.rename(inner, inner + "_")
entry = opened(sheet)
check("the subassembly gone: it is named, the lines stay",
      entry.lost == ["Inner.icasm"] and "Inner.icasm" in says()[1]
      and width() == long, (entry.lost, says(), width()))
close_all()
os.rename(inner + "_", inner)
entry = opened(sheet)
check("there again: nothing to say", not says()[1] and not entry.lost,
      says())
os.rename(inner, inner + "_")
ui = win.drawing_ui
asked = []
ui._ask_without = lambda lost: asked.append(lost) or False
for name, press in (
        ("the lightning bolt", win.local_update),
        ("Update on the ribbon", win.drawing_update_button.click),
        ("Update on a view", lambda: ui.update_view(
            win.drawing.active().views[0].id)),
        ("everything open brought up to date", win.update_links)):
    del asked[:]
    press()
    settle()
    check("%s asks before the lines go" % name,
          asked == [["Inner.icasm"]] and width() == long, (asked, width()))
win.activate(None)
win.activate(entry)
settle()
check("coming back to the tab they stay as well, and it says so",
      width() == long and "Inner.icasm" in says()[1], (width(), says()))
ui._ask_without = lambda lost: True
win.drawing_update_button.click()
settle()
check("told to, it is drawn without", width() == 40.0, width())
del ui._ask_without
del asked[:]
check("and that is what the drawing is now", not ui.generator.gone(
    win.drawing), ui.generator.gone(win.drawing))
close_all()

print("what is drawn from a tab and not saved")
entry = opened(SHEETS[1])
win.drawing_ui.update_views()
settle()
win.save_document()
block = opened(BLOCK)
length(block, 90)
win.activate(entry)
settle()
check("the change is drawn", width() == 90.0, width())
win.save_document()
win.activate(block)
harness_answer = QtWidgets.QMessageBox.Discard
QtWidgets.QMessageBox.question = staticmethod(lambda *a, **k: harness_answer)
win.close_key(block.key)
settle()
if win.session.by_path(BLOCK) is None:
    win.activate(entry)
    settle()
    check("thrown away, the drawing goes back", width() == 45.0, width())
else:
    check("the part could be closed", False)
win.save_document()
close_all()

print("everything changed and saved together")
entry = opened(SHEETS[1])
block = opened(BLOCK)
length(block, 65)
win.activate(entry)
settle()
entry.document.modified = True
win.save_all()
close_all()
entry = opened(SHEETS[1])
check("Save All leaves the drawing level", width() == 65.0
      and not win.session.is_stale(entry), says())
close_all()

print("before a drawing goes out")
from inventcraft.ui import export_dialog, i18n                           # noqa: E402

ui = win.drawing_ui
SAID = []


def pressing(label):
    """The next question answered by that button, and kept."""
    def press():
        box = next((w for w in app.topLevelWidgets()
                    if isinstance(w, QtWidgets.QMessageBox)
                    and w.isVisible()), None)
        if box is None:
            return
        SAID.append((box.text(), sorted(b.text() for b in box.buttons())))
        next(b for b in box.buttons() if b.text() == label).click()
    del SAID[:]
    QtCore.QTimer.singleShot(150, press)


def exported(label, name="Out.svg"):
    target = os.path.join(WORK, name)
    if os.path.exists(target):
        os.remove(target)
    export_dialog.ExportFileDialog.run = lambda self: (
        target, "svg", export_dialog.ExportOptions())
    if label:
        pressing(label)
    ui.export_as("svg")
    settle()
    return os.path.exists(target)


QtWidgets.QMessageBox.exec = REAL_EXEC
entry = opened(SHEETS[1])
del SAID[:]
check("one that is up to date goes without a word",
      exported("") and not SAID, SAID)
close_all()
part_saved(75)
entry = opened(SHEETS[1])
check("Cancel writes nothing", not exported("Cancel"))
check("it named the part", len(SAID) == 1 and "Block.icpart" in SAID[0][0]
      and SAID[0][1] == ["Cancel", "Go on", "Update"], SAID)
check("Go on writes it as it is", exported("Go on") and width() == 65.0)
printed = []
from inventcraft.ui import drawing_ui as dui                             # noqa: E402


class NoPrinter:
    """Nothing here asks the computer for its printers."""
    HighResolution = 0

    def __init__(self, *_a):
        pass

    def setPageSize(self, *_a):
        pass

    setPageMargins = setPageSize


dui.QtPrintSupport = type("NoPrinting", (), {
    "QPrinter": NoPrinter, "QPrintDialog": lambda *a: type(
        "Dialog", (), {"exec": lambda self: printed.append(1) or
                       QtWidgets.QDialog.Rejected})()})
pressing("Cancel")
ui.print_drawing()
check("printing asks too", len(SAID) == 1 and not printed, (SAID, printed))
pressing("Go on")
ui.print_drawing()
check("and goes on when told", len(SAID) == 1 and printed == [1])
check("Update draws it first", exported("Update") and width() == 75.0,
      width())
close_all()

assembly = opened(TWO)
win.assembly.occurrences[-1].placement.position = [140.0, 0.0, 0.0]
win.assembly.modified = True
win.rebuild()
entry = opened(SHEETS[0])
win.drawing_ui.update_views()
settle()
win._sync_update_button()
check("an assembly that is not saved is named", "Two.icasm" in says()[1],
      says())
exported("Cancel")
check("also before export, with nothing to update from",
      SAID and "Two.icasm" in SAID[0][0]
      and SAID[0][1] == ["Cancel", "Go on"], SAID)
close_all()
for code in ("de", "ja"):
    i18n.load(code)
    text = i18n.tr("This drawing is out of date: %s")
    check("the question is in %s" % code, "out of date" not in text, text)
i18n.load("en")

print("\n" + ("ALL PASS" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
