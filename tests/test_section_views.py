"""Quarter and three quarter sections, and sections kept with the file."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_secs_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtWidgets                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import sections                            # noqa: E402
from inventcraft.core.assembly import AssemblyDocument           # noqa: E402
from inventcraft.core.document import Document                   # noqa: E402
from inventcraft.core.features import (                          # noqa: E402
    STANDARD_PLANES, PrimitiveFeature)
from inventcraft.ui import section_ui                            # noqa: E402
from inventcraft.ui.main_window import MainWindow                # noqa: E402

FAILS = []
SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def shot(name):
    if SHOTS:
        pump(20)
        win.viewport.grab_image(os.path.join(SHOTS, name + ".png"))


def menu():
    m = QtWidgets.QMenu()
    section_ui.fill(win, m)
    return {a.text(): a for a in m.actions() if a.text()}, m


win = MainWindow()
win.resize(1300, 850)
win.show()
pump()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(
    kind="cylinder", a="20", b="40", c="8"))
win.rebuild()
win.document.path = ""
vp = win.viewport
vp.set_view("iso")
vp.fit_all()
pump(20)

print("the menu")
acts, _m = menu()
check("Inventor's names", all(n in acts for n in (
    "Half Section View", "Quarter Section View",
    "Three Quarter Section View", "End Section View")), list(acts))
check("nothing to end or save yet", not acts["End Section View"].isEnabled()
      and not acts["Save Section View..."].isEnabled())

print("three quarter")
acts["Three Quarter Section View"].trigger()
check("it waits for a plane", win._section_pick)
win._start_section(STANDARD_PLANES["XZ"])
win._section_ok()
check("OK asks for the second", win._section_pick
      and vp.clip_plane("section") is not None)
win._start_section(STANDARD_PLANES["YZ"])
clip = vp.clip_plane("section")
check("the two are chained", clip.ChainNextPlane() is not None
      and not vp._more_clips["section"])
win._section_ok()
check("then it is done", not win.section_busy()
      and win.section_btn.isChecked())
shot("three_quarter")
section_ui.save(win, "Bore")
check("kept, and the file is changed", win.document.modified
      and len(win.document.section_views["Bore"]["cuts"]) == 2)

print("quarter")
section_ui.start(win, "quarter")
win._start_section(STANDARD_PLANES["XZ"])
win.section_bar.set_offset(5.0)
win._section_ok()
win._start_section(STANDARD_PLANES["YZ"])
check("two planes on the view", vp.view.ClipPlanes().Size() == 2,
      vp.view.ClipPlanes().Size())
check("the first stays where it was moved",
      win._section["second"]["offset"] == 5.0
      and win.section_bar.offset == 0.0)
win._section_ok()
shot("quarter")
section_ui.save(win, "Corner")
win.section_btn.setChecked(False)
check("ended, both gone", vp.view.ClipPlanes() is None
      or vp.view.ClipPlanes().Size() == 0)

print("half is still one plane and OK")
win.section_btn.setChecked(True)
win._start_section(STANDARD_PLANES["XZ"])
win._section_ok()
check("done at once", not win.section_busy() and win._section is not None)

print("kept in the file")
path = win.document.save(os.path.join(WORK, "part"))
again = Document.load(path)
check("both come back", again.section_views == win.document.section_views
      and set(again.section_views) == {"Bore", "Corner"})
check("nonsense in a file is left out", sections.read(
    {"x": {"cuts": [{"origin": [1]}]}, "y": 3}) == {})
acts, m = menu()
check("listed in the menu", "Bore" in acts and "Corner" in acts)
acts["Bore"].trigger()
check("shown by name", win._section["name"] == "Bore"
      and vp.clip_plane("section").ChainNextPlane() is not None)
acts, m = menu()
check("and ticked", acts["Bore"].isChecked()
      and not acts["Corner"].isChecked())
section_ui.forget(win, "Corner")
check("deleted", list(win.document.section_views) == ["Bore"])

print("switching documents keeps it with its tab")
win.new_document(prompt=False)
pump()
check("the new one is whole", vp.clip_plane("section") is None)

print("an assembly")
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Two.icasm")
asm.save(asm.path)
win.open_path(asm.path)
pump(30)
for _ in range(2):
    win.assembly_ui.place_library_file(path)
    pump(20)
shot("assembly_whole")
section_ui.start(win, "quarter")
win._start_section(STANDARD_PLANES["XZ"])
win._section_ok()
win._start_section(STANDARD_PLANES["YZ"])
win._section_ok()
check("each part cut by both", len(vp._part_cuts) == 2
      and len(vp._part_cuts_more) == 2)
check("the pick planes are put away", not vp.plane_picker_active
      and not vp._plane_display, list(vp._plane_display))
shot("assembly_quarter")
section_ui.save(win, "Inside")
win.section_btn.setChecked(False)
check("all cuts gone", not vp._part_cuts and not vp._part_cuts_more)
win.active_document.save(asm.path)
check("kept in the assembly", "Inside" in AssemblyDocument.load(
    asm.path).section_views)

print("agents")
from inventcraft.bridge.host import InProcessHost                # noqa: E402
host = InProcessHost()
doc = host.call("open_document", {"path": path})["doc"]
got = host.call("render_view", {"doc": doc, "style": "shaded",
                                "section": "Bore"})
whole = host.call("render_view", {"doc": doc, "style": "shaded"})
check("a saved section by its name", got["png_base64"]
      != whole["png_base64"])
if SHOTS:
    import base64
    with open(os.path.join(SHOTS, "agent.png"), "wb") as f:
        f.write(base64.b64decode(got["png_base64"]))

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
