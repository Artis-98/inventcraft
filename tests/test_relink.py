"""Files found again after their folder moved somewhere nothing can guess,
as a drive mounted at another place (GitHub #36): one found by hand, and
every other missing one from the same old folder follows it."""
import json
import os
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import fileformat                                  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402
from inventcraft.core.project import Project                             # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("where a folder went, from one file")
roots = fileformat.moved_roots("/mnt/a/v1/parts/bolt.icpart",
                               "/run/media/b/v1/parts/bolt.icpart")
check("the shared end is taken off both",
      roots == (os.path.normpath("/mnt/a"), os.path.normpath("/run/media/b")),
      roots)
check("different names say nothing",
      fileformat.moved_roots("/a/x.icpart", "/b/y.icpart") is None)

root = tempfile.mkdtemp(prefix="ic_relink_")
old = os.path.join(root, "mntA", "store", "v1")
os.makedirs(os.path.join(old, "parts"))
paths = []
for name in ("plate", "post", "rib"):
    d = Document()
    d.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
    d.rebuild()
    paths.append(d.save(os.path.join(old, "parts", name)))

# an assembly elsewhere whose parts were placed by their full path, which
# is what nothing can mend on its own once the drive is somewhere else
asm_dir = os.path.join(root, "work")
os.makedirs(asm_dir)
asm = AssemblyDocument()
asm.path = os.path.join(asm_dir, "Bench.icasm")
for p in paths:
    asm.place(p)
asm.save(asm.path)
for o in asm.occurrences:
    o.ref.path = paths[[os.path.basename(x) for x in paths].index(
        o.ref.name)].replace("\\", "/")
asm.save(asm.path)

project = Project(name="version1", path=os.path.join(old, "version1.icproj"))
project.save()
json.dump({"inventcraft_project": 1, "name": "version1", "recent": [
    {"path": p, "type": "part"} for p in paths]}, open(project.path, "w"))

new = os.path.join(root, "mntB", "drive", "v1")
os.makedirs(os.path.dirname(new))
shutil.move(old, new)
shutil.rmtree(os.path.join(root, "mntA"))
# and the work folder far from it, so no guess by the path's tail reaches
far = os.path.join(root, "x", "y", "z", "q", "r", "s")
os.makedirs(far)
shutil.move(asm_dir, far)

print("the assembly")
moved_asm = os.path.join(far, "work", "Bench.icasm")
doc = AssemblyDocument.load(moved_asm)
report = doc.rebuild()
check("all three parts are missing to start with",
      len(report.missing) == 3, report.missing)
first = doc.occurrences[0]
new_first = os.path.join(new, "parts", first.ref.name)
mended = fileformat.relink([o.ref for o in doc.occurrences], doc.base_dir,
                           first.ref, new_first)
check("finding one finds all three", mended == 3, mended)
report = doc.rebuild()
check("and they all load", not report.missing
      and all(o.shape is not None for o in doc.occurrences), report.missing)

print("the project's recent list")
loaded = Project.load(os.path.join(new, "version1.icproj"))
gone = [e["path"] for e in loaded.recent if not os.path.exists(e["path"])]
check("the project file moved with them mends its own list", not gone, gone)
loaded.recent = [{"path": p, "type": "part"} for p in paths]
n = loaded.relink(paths[0], os.path.join(new, "parts", "plate.icpart"))
check("Find Missing File on one entry finds all three", n == 3, n)
check("and they exist", all(os.path.exists(e["path"])
                            for e in loaded.recent))

print("a part's imported STEP file, by its full path, on a drive that moved")
from inventcraft.core import fileio, kernel                              # noqa: E402
from inventcraft.core.features import ImportFeature                      # noqa: E402
disk = os.path.join(root, "run", "media", "user1", "Disk")
os.makedirs(os.path.join(disk, "Watch", "downloaded components"))
os.makedirs(os.path.join(disk, "Watch", "v1"))
step = os.path.join(disk, "Watch", "downloaded components", "esp32.step")
fileio.write_step(kernel.make_box(10, 20, 3) if hasattr(kernel, "make_box")
                  else doc.occurrences[0].shape, step)
part = Document()
part.add_feature(ImportFeature(path=step))
part.rebuild()
saved = part.save(os.path.join(disk, "Watch", "v1", "esp32"))
mounted = os.path.join(root, "mnt", "Disk")
os.makedirs(os.path.dirname(mounted))
shutil.move(disk, mounted)
shutil.rmtree(os.path.join(root, "run"))
fileio.forget()
moved = Document.load(os.path.join(mounted, "Watch", "v1", "esp32.icpart"))
moved.rebuild()
errors = [f.error for f in moved.features if f.error]
check("the import finds its STEP where the drive is now", not errors
      and moved.shape is not None, errors)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
