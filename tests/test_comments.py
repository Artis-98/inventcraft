"""Comments pinned to faces (209): they follow the model, are kept in the
file, and can be answered and marked done, in parts and assemblies."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import comments, kernel, prefs  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, by=0.01):
    return a is not None and all(abs(a[i] - b[i]) <= by for i in range(3))


work = tempfile.mkdtemp(prefix="ic_comments_")
host = InProcessHost()
h = host.call("new_document", {"type": "part"})["doc"]
host.call("build", {"doc": h, "ops": [
    {"op": "parameter", "name": "t", "value": 10},
    {"op": "primitive", "kind": "box", "a": 60, "b": 40, "c": "t"}]})
doc = host.workspace.get(h).document


def top(shape):
    return max(kernel.faces(shape), key=lambda f: kernel.shape_centre(f)[2])


print("on a part")
centre = kernel.shape_centre(top(doc.shape))
c = comments.add(doc, "  Too thin here? ", "Anna", top(doc.shape), 0,
                 (centre[0] + 20, centre[1] - 10, centre[2]))
whole = comments.add(doc, "Looks good", "Ben")
check("words tidied, one pinned and one about all of it",
      c.text == "Too thin here?" and c.refs and not whole.refs)
comments.place(doc)
check("the pin is where it was put", near(
    c.point, (centre[0] + 20, centre[1] - 10, centre[2])), c.point)
host.call("build", {"doc": h, "ops": [
    {"op": "parameter", "name": "t", "value": 25}]})
comments.place(doc)
now = kernel.shape_centre(top(doc.shape))
check("it follows the face", near(c.point, (now[0] + 20, now[1] - 10,
                                            now[2])), (c.point, now))
for bad in ("", "   "):
    try:
        comments.add(doc, bad)
        check("an empty one is refused", False)
    except ValueError:
        check("an empty one is refused", True)
comments.reply(doc, c, "Make it 25", "Ben")
comments.settle(doc, whole, True, "Anna")
path = os.path.join(work, "plate.icpart")
doc.save(path)

print("an agent")
said = host.call("model_annotation", {"doc": h, "action": "comments"})
check("reads them", [(r["by"], r["text"], r["done"]) for r in
                     said["comments"]] == [
    ("Anna", "Too thin here?", False), ("Ben", "Looks good", True)], said)
said = host.call("model_annotation", {
    "doc": h, "action": "comment", "text": "Rounded these",
    "refs": [host.call("find_geometry", {
        "doc": h, "what": "face", "where": {"normal": "+x"}})[
            "items"][0]["ref"]]})
mine = said["comments"][-1]
check("writes one on a face", mine["by"] == "Agent" and mine["on"] == "face"
      and mine["at"] is not None, mine)
said = host.call("model_annotation", {
    "doc": h, "action": "reply", "annotation": c.id, "text": "Done"})
check("answers", said["comments"][0]["replies"][-1]["text"] == "Done", said)
said = host.call("model_annotation", {
    "doc": h, "action": "resolve", "annotation": mine["id"]})
check("marks one done", said["comments"][-1]["done"] is True)
doc.save(path)

print("in the window")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
prefs.prefs().name = "Tester"
win = MainWindow()
win.resize(1300, 850)
win.show()
app.processEvents()
win.open_path(path)
app.processEvents()
doc = win.document
check("kept in the file", [(c.by, c.text, len(c.replies), c.done)
                           for c in doc.comments] == [
    ("Anna", "Too thin here?", 2, False), ("Ben", "Looks good", 0, True),
    ("Agent", "Rounded these", 0, True)], doc.comments)
tool = win.comments
check("open ones have a pin", [s[0] for s in tool.spots]
      == [doc.comments[0].id], tool.spots)
answer = {}
QtWidgets.QInputDialog.getMultiLineText = staticmethod(
    lambda *a, **k: (answer["text"], True))
answer["text"] = "Deburr"
steps = len(doc._undo)
tool.start()
check("it asks where", tool.picking)
tool._picked = lambda: (top(doc.shape), 0, None)
check("a click is taken", tool.on_selection() and not tool.picking)
del tool._picked
made = doc.comments[-1]
check("mine, by my name", made.text == "Deburr" and made.by == "Tester")
check("one step to undo", len(doc._undo) == steps + 1)
check("the panel shows the open ones", tool.panel is not None
      and list(tool.panel.cards) == [doc.comments[0].id, made.id])
card = tool.panel.cards[made.id]
card.answer.setText("Which edge?")
tool.draw()
check("a reply being typed survives a redraw",
      tool.panel.cards[made.id] is card)
card._reply()
check("a reply", doc.comments[-1].replies[0]["text"] == "Which edge?")
if os.environ.get("IC_SHOT"):
    win.viewport.fit_all() if hasattr(win.viewport, "fit_all") else None
    app.processEvents()
    win.viewport.redraw()
    app.processEvents()
    win.viewport.grab_image(os.environ["IC_SHOT"])
    tool.panel.grab().save(os.environ["IC_SHOT"] + ".panel.png")
at = win.viewport.project(tool.spots[-1][1])
press = win.viewport.grabber(*at)
check("a pin can be clicked", press is not None)
press.finish()
tool.panel.cards[made.id]._settle()
check("done: off the model and the list", made.id not in [
    s[0] for s in tool.spots] and made.id not in tool.panel.cards)
tool.panel.done_box.setChecked(True)
check("Show done brings them back", len(tool.panel.cards) == 4
      and len(tool.spots) == 3, (len(tool.panel.cards), len(tool.spots)))
win.undo()
check("undo opens it again", not win.document.comments[-1].done)
tool.start()
win._on_escape() if hasattr(win, "_on_escape") else tool.stop()
check("Esc leaves", not tool.picking)
answer["text"] = "In general"
tool.start()
win._viewport_enter()
check("Enter: about the whole document",
      win.document.comments[-1].text == "In general"
      and not win.document.comments[-1].refs)
count = len(win.document.comments)
tool.panel.cards[win.document.comments[-1].id]._delete()
check("Delete", len(win.document.comments) == count - 1)
win.document.modified = False

print("in an assembly")
asm = os.path.join(work, "stand.icasm")
a = host.call("new_document", {"type": "assembly"})["doc"]
host.call("save_document", {"doc": a, "path": asm})
host.call("place_component", {"doc": a, "file": path,
                              "transform": {"position": [100, 0, 0]}})
said = host.call("model_annotation", {
    "doc": a, "action": "comment", "text": "Bolt here",
    "refs": [host.call("find_geometry", {
        "doc": a, "what": "face", "where": {"normal": "+z"}})[
            "items"][0]["ref"]]})
print("   ", str(said)[:300])
host.call("save_document", {"doc": a})
win.open_path(asm)
app.processEvents()
held = win.assembly.comments
check("on a component's face, where it sits", len(held) == 1
      and held[0].component and win.comments.spots
      and win.comments.spots[0][1][0] >= 100, [c.to_dict() for c in held])
if held and win.comments.spots:
    o = win.assembly.occurrence(held[0].component)
    was = win.comments.spots[0][1]
    o.placement.position[1] += 30
    win.comments.draw()
    check("and goes where the component goes", near(
        win.comments.spots[0][1], (was[0], was[1] + 30, was[2])))
    face = top(o.shape).Moved(o.placement.location())
    win.viewport.picked_point = lambda: kernel.shape_centre(face)
    win.viewport.selected_component_shapes = lambda: [(o.id, face)]
    answer["text"] = "Here too"
    tool.start()
    tool.on_selection()
    c = win.assembly.comments[-1]
    comments.place(win.assembly)
    check("picked in the view", c.text == "Here too" and near(
        c.point, kernel.shape_centre(face)), c.to_dict())
win.assembly.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
