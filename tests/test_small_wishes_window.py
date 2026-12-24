"""The same small things in the window: letter height in the Text window,
an origin plane picked in the tree for Measure, Update Links, and Keep
position in Export All."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation_window.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index('print("a part")')], "test_simulation_window",
             "exec"))
from inventcraft.core import paramlink  # noqa: E402
from inventcraft.ui.dialogs import SketchTextDialog  # noqa: E402

pump()
print("the Text window")
d = SketchTextDialog({"text": "H", "font": "Arial", "size": 100.0,
                      "bold": True})
seen = []
d.changed.connect(seen.append)
d.caps.setCurrentIndex(1)
d.caps.activated.emit(1)
got = d.values()
check("the same letters, said by their height", got["caps"]
      and abs(got["size"] - 71.58) < 0.1, got)
d.caps.setCurrentIndex(0)
d.caps.activated.emit(0)
check("and back", abs(d.values()["size"] - 100) < 0.01
      and not d.values()["caps"], d.values())
check("shown as it changes", len(seen) >= 2)
if SHOTS:
    d.show()
    pump(5)
    d.grab().save(os.path.join(SHOTS, "text_height.png"))
d.close()

print("measuring to an origin plane")
path = box("Block", (30, 20, 10))
win.open_path(path)
pump()
win.open_measure()
m = win.measure_dialog
win.browser.item_clicked.emit("plane", "XY")
top = next(f for f in kernel.faces(win.document.shape)
           if kernel.shape_centre(f)[2] > 9.9)
m.take(top)
text = m.readout.toPlainText()
check("a click in the tree is the first pick, the face the second",
      "XY Plane" in text and "10" in text.split("Distance")[1].split(
          "\n")[0], text)
check("no size is made up for the plane", "Area" not in text.split(
    "Second")[0], text)
win.browser.item_clicked.emit("axis", "Z")
check("a third starts again", len(m.picks) == 1 and "Z Axis"
      in m.readout.toPlainText(), m.readout.toPlainText())
m.close()
pump()

print("Update Links")
master = Document()
master.params.add("W", "40")
master_path = master.save(os.path.join(WORK, "Master.icpart"))
user = Document()
user_path = user.save(os.path.join(WORK, "User.icpart"))
paramlink.link(user, master_path, ["W"])
f = PrimitiveFeature()
f.kind, f.a, f.b, f.c = "box", "W", "10", "10"
user.add_feature(f)
user.rebuild()
user.save(user_path)
win.open_path(user_path)
pump()
master.params.set_expression("W", "55")
os.utime(master.save(master_path), (time.time() + 5,) * 2)
win.update_links()
pump()
size = kernel.bounding_box(win.document.shape)
check("the part follows the other file", abs(size[3] - size[0] - 55) < 1e-3,
      size)
check("and it is said", "User" in win.status_message.text()
      and "W" in win.status_message.text(), win.status_message.text())
win.update_links()
check("nothing to do the second time", "up to date"
      in win.status_message.text(), win.status_message.text())

print("Export All")
from inventcraft.ui.print_ui import ExportAllDialog  # noqa: E402
e = ExportAllDialog(win)
check("it offers to keep the position", not e.keep.isChecked()
      and e.keep.isEnabled())
e.boxes["3mf"].setChecked(False)
check("only with a 3MF", not e.keep.isEnabled())
e.close()

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
