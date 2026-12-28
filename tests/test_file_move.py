"""Rename or Move File: what uses the file goes on using it.

A bolt in an assembly beside it, in one a folder up, in a drawing, cut out
of a block and inserted in another.  Renamed, moved to another folder and
moved with the assembly that holds it: each file opens again with the bolt
in it, its constraints as they were.  One that cannot be written stops it
all, with every file as it was.
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import fileformat, filemove, gittree  # noqa: E402
from inventcraft.core import packandgo, project  # noqa: E402
from inventcraft.core.assembly import (AssemblyDocument,  # noqa: E402
                                       DrawingDocument)
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_move_")
JOB = os.path.join(WORK, "Trabalho")
PARTS = os.path.join(JOB, "peças")
os.makedirs(PARTS)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def box(path, *size):
    doc = Document()
    made = PrimitiveFeature()
    made.kind = "box"
    for key, value in zip(("a", "b", "c"), size):
        setattr(made, key, str(value))
    doc.add_feature(made)
    doc.rebuild()
    return doc.save(path)


def holding(path, *files):
    doc = AssemblyDocument()
    doc.path = path
    for f in files:
        doc.place(f)
    return doc.save(path)


BOLT = box(os.path.join(PARTS, "Parafuso ç.icpart"), 10, 10, 10)
NUT = box(os.path.join(PARTS, "Porca.icpart"), 5, 5, 5)
NEAR = holding(os.path.join(PARTS, "Perto.icasm"), BOLT, BOLT, NUT)
doc = AssemblyDocument.load(NEAR)
doc.occurrences[1].name = "o meu"
doc.save(NEAR)
FAR = holding(os.path.join(JOB, "Longe.icasm"), BOLT, NEAR)
draw = DrawingDocument()
draw.path = os.path.join(JOB, "Folha.icdraw")
draw.set_source(BOLT)
SHEET = draw.save(draw.path)
block = Document()
block.path = os.path.join(JOB, "Bloco.icpart")
base = PrimitiveFeature()
block.add_feature(base)
taken = DeriveFeature(name="Parafuso ç", source="peças/Parafuso ç.icpart",
                      source_name="Parafuso ç")
block.add_feature(taken)
block.rebuild()
assert not taken.error, taken.error
BLOCK = block.save(block.path)
OTHER = holding(os.path.join(JOB, "Outra.icasm"), NUT)


def names(path):
    return [o.name for o in AssemblyDocument.load(path).occurrences]


def broken(path):
    return packandgo.collect(path).missing


print("who uses it")
users = filemove.users_of(BOLT, [JOB])
check("all four and no other", sorted(map(os.path.basename, users)) == [
    "Bloco.icpart", "Folha.icdraw", "Longe.icasm", "Perto.icasm"], users)
check("found with no project to say where to look",
      len(filemove.users_of(BOLT, [])) == 4)

DEEP = os.path.join(JOB, "a", "b", "c", "d", "e")
os.makedirs(DEEP)
LOW = holding(os.path.join(DEEP, "Fundo.icasm"), BOLT)
found = filemove.users_of(BOLT, [])
check("however deep it is", len(found) == 5 and any(
    os.path.samefile(LOW, p) for p in found), found)
looked = filemove.where_to_look(BOLT, [JOB, PARTS, DEEP])
check("no folder gone through twice", len(looked) == 1
      and looked[0][1] is None, looked)
home = os.path.expanduser("~")
check("a drive and the user's own folders are not a job's", all(
    filemove._everybodys(f) for f in (
        os.path.splitdrive(home)[0] + os.sep, home,
        os.path.dirname(home), os.path.join(home, "Documents"),
        tempfile.gettempdir()))
    and not filemove._everybodys(JOB)
    and not filemove._everybodys(os.path.join(home, "Documents", "Job")))
cloud = os.path.join(home, "OneDrive", "Documentos")
check("one loose in Documents does not go through all of it",
      [d for _f, d in filemove.where_to_look(
          os.path.join(cloud, "x.icpart"), [])] == [3])
told = []


def enough(folder):
    told.append(folder)
    if len(told) == 3:
        raise filemove.Stopped()


try:
    filemove.users_of(BOLT, [JOB], tell=enough)
    stopped = False
except filemove.Stopped:
    stopped = True
check("it can be called off on the way", stopped and len(told) == 3)
shutil.rmtree(os.path.join(JOB, "a"))

print("one that cannot be looked into is said")
SHUT = os.path.join(JOB, "Fechada.icasm")
with open(SHUT, "wb") as f:
    f.write(b"held by another program, or broken")
missed = []
found = filemove.users_of_each([BOLT], [JOB], unread=missed)[0]
check("not among those that use it, and not passed over", len(found) == 4
      and [os.path.basename(p) for p in missed] == ["Fechada.icasm"], missed)
os.remove(SHUT)

print("what is refused")
for name, folder in (("", ""), ("a/b", ""), ("con", ""), ("Porca", ""),
                     ("x", os.path.join(JOB, "nada"))):
    check("refused: %r %s" % (name, os.path.basename(folder)),
          filemove.problem(BOLT, name, folder))
check("its ending may be typed or not", filemove.target_for(
    BOLT, "X.icpart") == filemove.target_for(BOLT, "X"))

print("one that cannot be written stops it")
before = {u: open(u, "rb").read() for u in users + [BOLT]}
new = filemove.target_for(BOLT, "Pino")
was, count = fileformat.swap_in, [0]


def breaks(a, b):
    count[0] += 1
    if count[0] == 3:
        raise PermissionError("in use")
    was(a, b)


fileformat.swap_in = breaks
try:
    filemove.move(BOLT, new, users)
    said = ""
except filemove.MoveError as exc:
    said = str(exc)
fileformat.swap_in = was
check("said so", "in use" in said, said)
check("every file as it was", not os.path.exists(new) and all(
    open(u, "rb").read() == raw for u, raw in before.items()))
check("nothing left lying about", not [
    n for r, _d, ns in os.walk(JOB) for n in ns if n.endswith(".saving")])

print("and one of them cannot be put back either")
before = {u: open(u, "rb").read() for u in users + [BOLT]}
held_one, count[0], real_copy = users[0], 0, shutil.copy2


def held_shut(a, b, **more):
    if count[0] >= 3 and b == held_one:
        raise PermissionError("held")
    return real_copy(a, b, **more)


fileformat.swap_in, shutil.copy2 = breaks, held_shut
try:
    filemove.move(BOLT, new, users)
    said = ""
except Exception as exc:                                    # noqa: BLE001
    said = "%s: %s" % (type(exc).__name__, exc)
fileformat.swap_in, shutil.copy2 = was, real_copy
check("it is named, not a crash", said.startswith("MoveError")
      and os.path.basename(held_one) in said, ascii(said))
check("the others are put back all the same", not os.path.exists(new) and all(
    os.path.exists(u) and open(u, "rb").read() == raw
    for u, raw in before.items() if u != held_one))
kept = said.rsplit(" are in ", 1)[-1]
check("and as it was, it is kept", os.path.isdir(kept) and any(
    open(os.path.join(kept, n), "rb").read() == before[held_one]
    for n in os.listdir(kept)), ascii(kept))
if os.path.isdir(kept):
    shutil.rmtree(kept)
for path, raw in before.items():
    with open(path, "wb") as f:
        f.write(raw)
if os.path.exists(new):
    os.remove(new)

print("another file turns up there meanwhile")
LATE = os.path.join(PARTS, "Chegou.icpart")
os_rename, copy2 = os.rename, shutil.copy2


def read(path):
    with open(path, "rb") as f:
        return f.read()


def arrives(source, target, **more):
    """The last copy made before the file goes: one lands there then."""
    done = copy2(source, target, **more)
    if os.path.basename(target) == "own" and not os.path.exists(LATE):
        with open(LATE, "wb") as f:
            f.write(b"of somebody else")
    return done


def other_drive(source, target, **more):
    raise OSError(18, "another drive")


for said, goes in (("on one drive", os_rename),
                   ("to another drive", other_drive)):
    before = {p: read(p) for p in (BOLT, NEAR, FAR, SHEET, BLOCK)}
    shutil.copy2, os.rename = arrives, goes
    try:
        filemove.move(BOLT, LATE, filemove.users_of(BOLT, [JOB]))
        told = ""
    except filemove.MoveError as exc:
        told = str(exc)
    finally:
        shutil.copy2, os.rename = copy2, os_rename
    check("refused, %s" % said, "there already" in told, told)
    check("that file is left as it is, %s" % said,
          os.path.exists(LATE) and read(LATE) == b"of somebody else")
    check("and so is every one of ours, %s" % said, all(
        os.path.exists(p) and read(p) == was for p, was in before.items()))
    if os.path.exists(LATE):
        os.remove(LATE)
    for p, was in before.items():
        with open(p, "wb") as f:
            f.write(was)

print("to another drive")
AWAY = os.path.join(PARTS, "Longe daqui.icpart")
os.rename = other_drive
try:
    was = read(NUT)
    filemove.move(NUT, AWAY, [])
finally:
    os.rename = os_rename
check("it goes", not os.path.exists(NUT) and read(AWAY) == was)
filemove.move(AWAY, NUT, [])

print("only small and capital letters, and it fails")
swap_in = fileformat.swap_in


def no_swap(*_a):
    raise OSError("no")


CAPITALS = os.path.join(PARTS, os.path.basename(BOLT).upper().replace(
    ".ICPART", ".icpart"))
was = read(BOLT)
fileformat.swap_in = no_swap
try:
    filemove.move(BOLT, CAPITALS, filemove.users_of(BOLT, [JOB]))
    told = ""
except filemove.MoveError as exc:
    told = str(exc)
finally:
    fileformat.swap_in = swap_in
check("told that nothing changed", "Nothing was changed" in told, told)
listed = os.listdir(PARTS)
check("and its name is as it was", os.path.basename(BOLT) in listed
      and os.path.basename(CAPITALS) not in listed, listed)
check("what is in it too", read(BOLT) == was)

print("renamed")
done = filemove.move(BOLT, new, users)
check("the four were written", len(done.users) == 4, done.users)
check("gone from its old name", not os.path.exists(BOLT)
      and os.path.isfile(new))
check("nothing is missing anywhere", not any(
    broken(p) for p in (NEAR, FAR, SHEET, BLOCK, OTHER)))
check("its name in the tree follows, one given stays",
      names(NEAR) == ["Pino:1", "o meu", "Porca:1"], names(NEAR))
check("the drawing's too", DrawingDocument.load(SHEET).source.name
      == "Pino.icpart")
block = Document.load(BLOCK)
block.rebuild()
taken = block.features[-1]
check("still in the block", not taken.error
      and taken.source == "peças/Pino.icpart" and taken.name == "Pino",
      (taken.error, taken.source, taken.name))
check("no word of the old name is left in them", not any(
    "Parafuso" in json.dumps(fileformat.read(p).geometry,
                             ensure_ascii=False)
    for p in (NEAR, FAR, SHEET, BLOCK)))

print("moved")
STOCK = os.path.join(WORK, "estoque")
os.makedirs(STOCK)
far = filemove.target_for(new, "Pino", STOCK)
filemove.move(new, far, filemove.users_of(new, [WORK]))
check("to another folder, all follow", not any(
    broken(p) for p in (NEAR, FAR, SHEET, BLOCK))
    and AssemblyDocument.load(FAR).occurrences[0].ref.path
    == "../estoque/Pino.icpart",
    AssemblyDocument.load(FAR).occurrences[0].ref.path)
where = filemove.target_for(NEAR, "Conjunto", STOCK)
filemove.move(NEAR, where, filemove.users_of(NEAR, [WORK]))
check("an assembly takes its own paths along", not broken(where)
      and not broken(FAR) and [o.ref.path for o in AssemblyDocument.load(
          where).occurrences] == ["Pino.icpart"] * 2
      + ["../Trabalho/peças/Porca.icpart"],
      [o.ref.path for o in AssemblyDocument.load(where).occurrences])
upper = filemove.target_for(far, "PINO")
filemove.move(far, upper, filemove.users_of(far, [WORK]))
check("only its capitals changed", "PINO.icpart" in os.listdir(STOCK)
      and names(where)[0] == "PINO:1", (os.listdir(STOCK), names(where)))
check("its old versions keep to it", all(
    n.startswith(("PINO.", "Conjunto."))
    for n in os.listdir(os.path.join(STOCK, "OldVersions")))
    if os.path.isdir(os.path.join(STOCK, "OldVersions")) else True)
twin = os.path.join(JOB, "Porca.icpart")
shutil.copy2(NUT, twin)
both = holding(os.path.join(JOB, "Duas.icasm"), NUT, upper)
renamed = filemove.target_for(upper, "Porca")
filemove.move(upper, renamed, filemove.users_of(upper, [WORK]))
check("no two components end up with one name",
      names(both) == ["Porca:1", "Porca:2"], names(both))

print("kept as text for git")
ours = tempfile.mkdtemp(prefix="ic_move_git_")
proj = project.Project.create("Cart", ours)
os.makedirs(os.path.join(ours, "Sub"))
one = Document()
one.add_feature(PrimitiveFeature())
one.rebuild()
bolt = one.save(os.path.join(ours, "Bolt.icpart"))
cart = AssemblyDocument()
cart.path = os.path.join(ours, "Cart.icasm")
cart.place(bolt)
cart = cart.save(cart.path)
for each in (bolt, cart):
    proj.remember(each)
project.keep_for_git(proj)


def held(path):
    """What an assembly points to, in its file and in its text."""
    a = AssemblyDocument.load(path)
    b = gittree.load(path + ".src")[1]
    return a.component_path(a.occurrences[0]), json.dumps(b)


screw = os.path.join(ours, "Screw.icpart")
filemove.move(bolt, screw, filemove.users_of(bolt, [ours]))
gittree.sync(ours)
at, text = held(cart)
check("its text goes with it, and the assembly's is written again",
      os.path.isdir(screw + ".src") and not os.path.exists(bolt + ".src")
      and not os.path.exists(bolt) and os.path.samefile(at, screw)
      and "Screw.icpart" in text and "Bolt.icpart" not in text,
      (sorted(os.listdir(ours)), at))
there = os.path.join(ours, "Sub", "Cart.icasm")
filemove.move(cart, there, [])
gittree.sync(ours)
at, text = held(there)
check("an assembly moved still finds its part, and so does its text",
      at and os.path.samefile(at, screw) and "../Screw.icpart" in text
      and not os.path.exists(cart) and not os.path.exists(cart + ".src"),
      (at, sorted(os.listdir(ours))))
check("nothing left to bring up to date", not gittree.differ(there)
      and not gittree.differ(screw))

# somebody's change pulled and not opened yet: the text is the newer
names = [os.path.join(at, n) for at, _d, ns in os.walk(there + ".src")
         for n in ns if n.endswith(".json")]
changed = 0
for name in names:
    with open(name, encoding="utf-8") as f:
        said = f.read()
    if '"Screw:1"' in said:
        with open(name, "w", encoding="utf-8") as f:
            f.write(said.replace('"Screw:1"', '"Pulled:1"'))
        os.utime(name, (time.time() + 5, time.time() + 5))
        changed += 1
back = os.path.join(ours, "Cart.icasm")
filemove.move(there, back, [])
at, text = held(back)
check("a change pulled just before is moved too", changed
      and AssemblyDocument.load(back).occurrences[0].name == "Pulled:1"
      and at and os.path.samefile(at, screw)
      and "Pulled:1" in text and "../Screw" not in text, (changed, at, text))
check("a file by the old name that comes later is a new one",
      "Bolt.icpart" not in gittree.local(ours).get("known", {}))

print("from the tree")
from inventcraft.ui import browser, filemove_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=12):
    for _ in range(n):
        app.processEvents()


win.open_path(FAR)
win.open_path(renamed)
win.open_path(BLOCK)
pump()
win.document.features[0].name = "Changed"
win.document.modified = True
win.activate(win.session.by_path(FAR))
pump()
seen = [e.label for e in win.session.documents]
shown = []
was_menu = browser.show_menu
browser.show_menu = lambda menu, at: shown.append(
    [a.text() for a in menu.actions()])
tree = win.assembly_ui.browser
first = win.assembly.occurrences[0]


def rows(item):
    yield item
    for i in range(item.childCount()):
        yield from rows(item.child(i))


row = next(r for i in range(tree.topLevelItemCount())
           for r in rows(tree.topLevelItem(i))
           if first.label in r.text(0))
tree._menu(tree.visualItemRect(row).center())
browser.show_menu = was_menu
check("on a component's menu", shown
      and "Rename or Move File..." in shown[0], shown)
check("right under Rename, which leaves the file alone",
      shown and shown[0].index("Rename or Move File...")
      == shown[0].index("Rename") + 1, shown)

dialog = filemove_ui.FileMoveDialog(win, renamed)
listed = [dialog.users.item(i).toolTip()
          for i in range(dialog.users.count())]
check("the window says who uses it", sorted(map(
    os.path.basename, listed)) == [
        "Bloco.icpart", "Conjunto.icasm", "Duas.icasm", "Folha.icdraw",
        "Longe.icasm"], listed)
ok = dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok)
check("and what is saved first", "Bloco" in dialog.first.text(),
      dialog.first.text())
check("nothing to do until it is changed", not ok.isEnabled()
      and not dialog.status.text())
check("nothing said of files that could not be read",
      dialog.unknown.isHidden())
shut = os.path.join(JOB, "Fechada.icasm")
with open(shut, "wb") as f:
    f.write(b"held by another program, or broken")
other = filemove_ui.FileMoveDialog(win, renamed)
check("one that could not is named", not other.unknown.isHidden()
      and "Fechada.icasm" in other.unknown.text(), other.unknown.text())
other.close()
os.remove(shut)
dialog.name.setText("Eixo:")
check("a bad name is explained", not ok.isEnabled()
      and dialog.status.text(), dialog.status.text())
dialog.name.setText("Eixo")
check("a good one can go", ok.isEnabled(), dialog.status.text())
target = dialog.target()
dialog.close()
check("done", filemove_ui.move(win, renamed, target))
pump()
check("the tabs stand as they did", [
    e.label for e in win.session.documents] == [
        n.replace("Porca", "Eixo") for n in seen]
    and win.session.active.label == "Longe.icasm",
    [e.label for e in win.session.documents])
check("the assembly in front has it, whole",
      win.assembly.occurrences[0].name == "Eixo:1"
      and not any(o.error for o in win.assembly.occurrences),
      [(o.name, o.error) for o in win.assembly.occurrences])
held = Document.load(BLOCK)
held.rebuild()
check("what was not saved was, and follows",
      held.features[0].name == "Changed" and not held.features[-1].error
      and held.features[-1].source.endswith("Eixo.icpart"),
      (held.features[0].name, held.features[-1].source))
check("nothing is left unsaved", not win.session.modified(),
      [e.label for e in win.session.modified()])

print("with its drawing")
PLATE = box(os.path.join(PARTS, "Placa.icpart"), 40, 30, 5)
from inventcraft.core import drawing as dwg  # noqa: E402

sheet = dwg.DrawingDocument()
sheet.path = os.path.join(PARTS, "Placa.icdraw")
if not sheet.sheets:
    sheet.add_sheet()
sheet.add_view(sheet.active(), dwg.View(
    kind=dwg.BASE, x=100.0, y=100.0, ref=fileformat.ComponentRef(
        path="Placa.icpart", name="Placa.icpart", label="Placa")))
PAPER = sheet.save(sheet.path)
dialog = filemove_ui.FileMoveDialog(win, NUT)
check("a part with no drawing has no box to tick",
      dialog.along.isHidden() and not dialog.with_drawing())
dialog.close()
dialog = filemove_ui.FileMoveDialog(win, PAPER)
check("nor has a drawing itself", dialog.along.isHidden())
dialog.close()
dialog = filemove_ui.FileMoveDialog(win, PLATE)
check("one with a drawing has it, ticked", not dialog.along.isHidden()
      and dialog.along.isChecked() and dialog.with_drawing() == PAPER)
taken = os.path.join(PARTS, "Base.icdraw")
shutil.copy2(PAPER, taken)
dialog.name.setText("Base")
ok = dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok)
check("a drawing by the new name is in the way", not ok.isEnabled()
      and "Base.icdraw" in dialog.status.text(), dialog.status.text())
dialog.along.setChecked(False)
check("not when it stays behind", ok.isEnabled()
      and not dialog.with_drawing(), dialog.status.text())
dialog.close()
os.remove(taken)

win.open_path(PAPER)
pump()


def chosen(name, folder="", along=True):
    """The window answered: this name, this folder."""
    def run(self):
        self.name.setText(name)
        if folder:
            self.folder.setText(folder)
        self.along.setChecked(along)
        return QtWidgets.QDialog.Accepted
    return run


run_it = filemove_ui.FileMoveDialog.exec
AWAY = os.path.join(JOB, "Chapas")
os.makedirs(AWAY)
filemove_ui.FileMoveDialog.exec = chosen("Base", AWAY)
check("done, both", filemove_ui.ask(win, PLATE))
pump()
part, paper = (os.path.join(AWAY, "Base" + e) for e in (".icpart", ".icdraw"))
check("they stand together by the new name", os.path.isfile(part)
      and os.path.isfile(paper) and not os.path.exists(PLATE)
      and not os.path.exists(PAPER), os.listdir(AWAY))
check("the drawing still shows the part", not broken(paper)
      and dwg.DrawingDocument.load(paper).active().views[0].ref.path
      == "Base.icpart")
check("its tab followed, sheet, view and all",
      win.session.active.path == paper
      and len(win.drawing.active().views) == 1
      and win.drawing.active().views[0].ref.path == "Base.icpart",
      win.session.active.path)
win.save_document()
check("and saved from there it is whole", len(
    dwg.DrawingDocument.load(paper).active().views) == 1)
filemove_ui.FileMoveDialog.exec = chosen("Fundo", along=False)
check("not ticked, the drawing stays", filemove_ui.ask(win, part)
      and os.path.isfile(paper)
      and os.path.isfile(os.path.join(AWAY, "Fundo.icpart"))
      and not broken(paper))
filemove_ui.FileMoveDialog.exec = run_it

print("found at once, no progress window comes after")
late = []


def asked():
    """From a click, as in the program: inside the event loop."""
    quick = filemove_ui.FileMoveDialog(win, os.path.join(AWAY, "Fundo.icpart"))
    wait = QtCore.QEventLoop()
    # Qt opens one by itself after 4 seconds
    QtCore.QTimer.singleShot(4600, wait.quit)
    wait.exec()
    late.extend(w for w in QtWidgets.QApplication.topLevelWidgets()
                if isinstance(w, QtWidgets.QProgressDialog)
                and w.isVisible())
    quick.close()
    clicked.quit()


clicked = QtCore.QEventLoop()
QtCore.QTimer.singleShot(0, asked)
clicked.exec()
check("nothing stands over the question", not late, late)
for each in late:
    each.close()

print("called off, in the window")
fundo = os.path.join(AWAY, "Fundo.icpart")
filemove_ui.Searching.AFTER = -1
real = QtWidgets.QProgressDialog.wasCanceled
shown = []


def pressed(box):
    shown.append((box.isVisible(), box.labelText()))
    return True


QtWidgets.QProgressDialog.wasCanceled = pressed
time.sleep(0.06)
filemove_ui.FileMoveDialog.exec = lambda self: shown.append("asked")
slow = filemove.files_in


def slower(*a, **k):
    time.sleep(0.06)
    yield from slow(*a, **k)


filemove.files_in = slower
check("nothing is asked and nothing renamed",
      not filemove_ui.ask(win, fundo) and "asked" not in shown
      and os.path.isfile(fundo), shown)
check("it showed where it was", shown and shown[0][0]
      and "Looking for" in shown[0][1], shown)
check("and says so", "nothing was renamed" in win.status_message.text(),
      win.status_message.text())
check("nor by the name in the tree", not filemove_ui.move(
    win, fundo, os.path.join(AWAY, "Outro.icpart"))
    and os.path.isfile(fundo))
QtWidgets.QProgressDialog.wasCanceled = real
filemove.files_in = slow
filemove_ui.FileMoveDialog.exec = run_it

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
