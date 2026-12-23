"""The project page (210) and getting a model ready to publish (211)."""
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtGui, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import (  # noqa: E402
    assembly, comments, project, projectpage, publish)
from inventcraft.ui import desktop, publish_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


work = tempfile.mkdtemp(prefix="ic_page_")
host = InProcessHost()


def part(name, size, material=""):
    h = host.call("new_document", {"type": "part"})["doc"]
    host.call("build", {"doc": h, "ops": [
        {"op": "primitive", "kind": "box", "a": size, "b": 30, "c": 8}]})
    d = host.workspace.get(h).document
    if material:
        d.material = material
    path = os.path.join(work, name + ".icpart")
    host.call("save_document", {"doc": h, "path": path})
    return h, d, path


h1, plate, plate_path = part("Plate", 60, "Aluminium")
comments.add(plate, "Is <b>this</b> thick enough?", "Anna")
host.call("save_document", {"doc": h1, "path": plate_path})
_h2, foot, foot_path = part("Foot", 20)
os.makedirs(os.path.join(work, "OldVersions"), exist_ok=True)
with open(os.path.join(work, "OldVersions", "Old.icpart"), "wb") as f:
    f.write(b"")
with open(os.path.join(work, "Build & use.pdf"), "wb") as f:
    f.write(b"%PDF-1.4")
a = host.call("new_document", {"type": "assembly"})["doc"]
top = os.path.join(work, "Stand.icasm")
host.call("save_document", {"doc": a, "path": top})
host.call("place_component", {"doc": a, "file": plate_path})
for i in range(4):
    host.call("place_component", {"doc": a, "file": foot_path, "transform": {
        "position": [i * 30, 0, -20]}})
host.call("save_document", {"doc": a, "path": top})

print("the page")
held = projectpage.look(work)
check("the files, not the old versions", sorted(i.name for i in held.items)
      == ["Foot", "Plate", "Stand"], [i.name for i in held.items])
check("the top assembly", os.path.basename(held.main) == "Stand.icasm")
check("the PDF beside them", held.papers == ["Build & use.pdf"])
about = "A stand.\nIt <script>holds</script> things."
path = projectpage.write(work, "Stand", about)
with open(path, encoding="utf-8") as f:
    page = f.read()
check("parts and how many", ">4</td><td>Foot<" in page, page[-1500:])
check("the comment, escaped", "Is &lt;b&gt;this&lt;/b&gt; thick" in page
      and "Anna on Plate" in page)
check("no scripts get in", "<script" not in page)
check("links are links", 'href="Build%20%26%20use.pdf"' in page)
check("no folder of this computer", work not in page
      and work.replace("\\", "/") not in page
      and os.path.basename(work) not in page)
check("the material", "Aluminium" in page)
empty = tempfile.mkdtemp(prefix="ic_empty_")
try:
    projectpage.write(empty)
    check("an empty folder is refused", False)
except ValueError:
    check("an empty folder is refused", not os.listdir(empty))
proj = project.Project.create("Stand", work)
proj.about = "Kept words"
proj.save()
check("the project keeps its words",
      project.Project.load(proj.path).about == "Kept words")
r = host.call("export", {"path": os.path.join(work, "page.html")})
with open(r["path"], encoding="utf-8") as f:
    check("an agent makes one, with the project's words",
          "Kept words" in f.read())
os.remove(r["path"])

print("publishing")
doc = assembly.AssemblyDocument.load(top)
done = publish.prepare(doc, work, "Stand", "Holds things.",
                       publish.split_tags("stand, workshop, Stand"),
                       pictures=[("1 Cover", b"png")])
names = sorted(os.path.basename(p) for p in done.models)
check("one file a part, with how many", names == ["Foot x4.3mf",
                                                  "Plate.3mf"], names)
check("they are 3MFs", all(zipfile.is_zipfile(p) for p in done.models))
check("the words", "- 4 x Foot" in done.text and "Licence: CC BY 4.0"
      in done.text and "Tags: stand, workshop\n" in done.text, done.text)
check("in a Publish folder", done.folder == os.path.join(
    work, "Publish", "Stand") and sorted(os.listdir(done.folder)) == sorted(
        names + ["1 Cover.png", "Description.txt"]))
stl = publish.prepare(plate, work, "Plate: only", fmt="stl")
check("a part as STL, a name a folder can have", os.path.getsize(
    stl.models[0]) > 200 and stl.folder.endswith("Plate_ only"), stl)
check("the page leaves the Publish folder out", all(
    not i.path.startswith("Publish") for i in projectpage.look(work).items))

print("in the window")
opened, sites, told = [], [], []
desktop.open_path = lambda p: opened.append(p) or True
desktop.open_folder = lambda p: opened.append(p) or True
QtGui.QDesktopServices.openUrl = staticmethod(
    lambda u: sites.append(u.toString()) or True)
QtWidgets.QMessageBox.information = staticmethod(
    lambda *a, **k: told.append(a[2]))
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(top)
for _ in range(20):
    app.processEvents()
shots = os.environ.get("IC_SHOT")


def accept(self):
    self.title.setText("Stand")
    self.about.setPlainText("Made in the window")
    if shots:
        self.show()
        app.processEvents()
        self.grab().save(os.path.join(
            shots, type(self).__name__ + ".png"))
        self.hide()
    return QtWidgets.QDialog.Accepted


publish_ui.ProjectPageDialog.exec = accept
publish_ui.PublishDialog.exec = accept
os.remove(path)
made = win.publisher.project_page()
check("the button writes it and opens it", made == path
      and opened == [path], (made, opened))
with open(path, encoding="utf-8") as f:
    page = f.read()
check("with the words and a picture", "Made in the window" in page
      and "class=\"hero\"" in page)
camera = win.viewport.camera_state()
done = win.publisher.publish()
check("Publish gets it ready", done is not None and len(done.models) == 2)
check("with pictures", len(done.pictures) == (
    4 if win.viewport._ready else 0), done.pictures)


def same_view(a, b):
    """To rounding: ARM works the eye out one last digit differently."""
    if a is None or b is None:
        return a is b
    flat = [[v for part in s[:3] for v in part] + [s[3]] for s in (a, b)]
    return a[4] == b[4] and all(
        abs(p - q) <= 1e-6 * max(1.0, abs(p)) for p, q in zip(*flat))


now = win.viewport.camera_state()
check("the view is as it was", same_view(now, camera), (now, camera))
check("and opens the site", sites == [publish.SITES["printables"][1]], sites)
check("saying what is next", told and "2 files" in told[-1], told)
if shots:
    import shutil
    shutil.copy(path, os.path.join(shots, "page.html"))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
