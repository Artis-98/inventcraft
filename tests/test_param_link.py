"""Parameters linked from another file: a part, an assembly or a CSV holds
the master numbers, and what links to it follows when it is saved."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_plink_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import kernel, packandgo, paramlink        # noqa: E402
from inventcraft.core.assembly import AssemblyDocument           # noqa: E402
from inventcraft.core.document import Document                   # noqa: E402
from inventcraft.core.params import ExpressionError              # noqa: E402
from inventcraft.core.parts import PartLibrary                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
    except (ValueError, ExpressionError) as exc:
        return str(exc)
    return ""


def near(a, b):
    return abs(a - b) < 1e-3 * abs(b)


host = InProcessHost()
shared = Document()
shared.params.add("W", "100", comment="cabinet width")
shared.params.add("H", "W / 2")
shared.params.add("A", "30 deg", unit="deg")
master = shared.save(os.path.join(WORK, "Master.icpart"))

print("linking")
doc = host.call("new_document")["doc"]
got = host.call("build", {"doc": doc, "ops": [
    {"op": "parameter", "link": master},
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"corner": [0, 0], "size": ["W", "H"]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 10}]})
check("all three come over", got["ok"] and near(got["after"]["volume"],
                                                50000), got)
part = os.path.join(WORK, "sub", "Panel.icpart")
os.makedirs(os.path.dirname(part))
host.call("save_document", {"doc": doc, "path": part})
panel = Document.load(part)
w = panel.params["W"]
check("kept as a link, relative", w.link_file == "../Master.icpart"
      and w.link_name == "W" and w.comment == "cabinet width", w)
check("an angle stays one", panel.params["A"].unit == "deg"
      and near(panel.params["A"].value, 30))
check("not changed from here", "Master.icpart" in refused(
    panel.set_parameter, "W", "120"))
other = Document()
other.params.add("W", "7")
check("a name already taken is refused", "prefix" in refused(
    paramlink.link, other, master, ["W"]))
check("  and goes in with a prefix", paramlink.link(
    other, master, ["W"], "m_") == ["m_W"] and other.params["W"].value == 7)

print("following")


def master_width(value):
    held = Document.load(master)
    held.set_parameter("W", str(value))
    time.sleep(0.02)
    held.save(master)


model = AssemblyDocument()
model.library = PartLibrary()
model.place(part)
model.save(os.path.join(WORK, "Box.icasm"))
model.rebuild(WORK)
check("in an assembly", near(kernel.volume(model.shape), 50000))
master_width(200)
panel.rebuild()
check("a rebuild takes the new width, and H worked out of it",
      near(kernel.volume(panel.shape), 200 * 100 * 10))
model.rebuild(WORK)
check("so does an assembly, though the part was not saved again",
      near(kernel.volume(model.shape), 200000), kernel.volume(model.shape))
fresh = AssemblyDocument.load(model.path)
fresh.library = PartLibrary()
fresh.rebuild(WORK)
check("and one opened fresh, past the bodies kept on disk",
      near(kernel.volume(fresh.shape), 200000))

print("a chain, and a circle")
leaf = Document()
leaf.save(os.path.join(WORK, "Leaf.icpart"))
paramlink.link(leaf, part, ["W"], prefix="panel_")
leaf.save()
master_width(300)
leaf.rebuild()
check("two links away", near(leaf.params["panel_W"].value, 300))
top = Document.load(master)
check("round in a circle is refused", "wait on each other" in refused(
    paramlink.link, top, leaf.path, ["panel_W"]))
check("itself too", "itself" in refused(paramlink.link, top, master))
check("a name not there is refused", "no parameter" in refused(
    paramlink.link, leaf, master, ["nope"]))

print("when it goes wrong")
os.rename(master, master + ".away")
report = panel.rebuild()
check("gone: the last value kept, and said", report.ok and near(
    panel.params["W"].value, 200) and any(
    "not there" in x for x in report.warnings), report.warnings)
os.rename(master + ".away", master)
held = Document.load(master)
held.rename_parameter("W", "Width")
held.save(master)
report = panel.rebuild()
check("renamed there: said", any("no parameter W any more" in x
                                 for x in report.warnings), report.warnings)
held.rename_parameter("Width", "W")
held.save(master)
report = panel.rebuild()
check("and well again", not report.warnings and near(
    panel.params["W"].value, 300), report.warnings)
check("Pack and Go takes the master along", any(
    f.endswith("Master.icpart") for f in packandgo.collect(part).files))
elsewhere = os.path.join(WORK, "other", "deep", "Panel.icpart")
os.makedirs(os.path.dirname(elsewhere))
panel.save(elsewhere)
check("Save As elsewhere keeps the link", panel.params["W"].link_file ==
      "../../Master.icpart" and not panel.rebuild().warnings)
check("unlinked: an ordinary one", paramlink.unlink(panel, ["W"]) == ["W"]
      and not refused(panel.set_parameter, "W", "77"))

print("a CSV, and an assembly")
sheet = os.path.join(WORK, "sizes.csv")
with open(sheet, "w") as fp:
    fp.write("name,expression,unit\nGap,2.5,mm\nTwice,Gap*2,mm\n")
paramlink.link(model, sheet)
check("a CSV's rows, sums and all", near(model.params["Twice"].value, 5))
model.save()
again = AssemblyDocument.load(model.path)
time.sleep(0.02)
with open(sheet, "w") as fp:
    fp.write("name,expression,unit\nGap,4,mm\nTwice,Gap*2,mm\n")
again.library = PartLibrary()
again.rebuild(WORK)
check("an assembly follows it", near(again.params["Twice"].value, 8))

doc = host.call("open_document", {"path": model.path})["doc"]
host.call("properties", {"doc": doc, "parameters": {
    "Wide": {"link": master, "of": "W"}}})
got = {p["name"]: p for p in host.call("properties", {"doc": doc})[
    "parameters"]}
check("an agent links one under its own name", got["Wide"]["value"] == 300
      and got["Wide"]["linked"]["name"] == "W", got)

print("in the window")
from PySide6 import QtCore, QtWidgets                            # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.panels import (EXPRESSION,                   # noqa: E402
                                   LinkParametersDialog, ParametersDialog)
mine = Document()
mine.save(os.path.join(WORK, "Mine.icpart"))
dialog = ParametersDialog(mine)
pick = LinkParametersDialog(dialog, master)
check("the named ones are ticked", sorted(pick.chosen()) == ["A", "H", "W"])
dialog.link(master, ["W"])
row = dialog.row_of("W")
check("its row is read only", not dialog.table.item(row, EXPRESSION).flags()
      & QtCore.Qt.ItemIsEditable)
dialog.table.setCurrentCell(row, 0)
check("Unlink offered", dialog.unlink_btn.isEnabled())
dialog._unlink()
check("and does it", not mine.params["W"].link_file)

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
