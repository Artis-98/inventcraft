"""Decals in assemblies: a part's decal shows where the assembly puts the
part, through a sub-assembly too, and still shows when the part's bodies
come back from the results cache instead of being built (the decal was
missing then, because only the bodies were restored)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_asmdecals_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from PIL import Image  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.constraints3d import Placement  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.parts import PartLibrary  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


Image.new("RGBA", (200, 100), (255, 0, 0, 255)).save(
    os.path.join(WORK, "sticker.png"))
h = InProcessHost()
d = h.call("new_document", {})["doc"]
print(h.call("build", {"doc": d, "ops": [
    {"op": "primitive", "kind": "box", "a": 100, "b": 50, "c": 20},
    {"op": "decal", "refs": {"faces": {"normal": "+z", "largest": True}},
     "image": os.path.join(WORK, "sticker.png"), "width": "60"}]}).get("summary"))
part = h.call("save_document", {"doc": d, "path": os.path.join(
    WORK, "Plate.icpart")})["path"]

print("a part")
from inventcraft.core import document as _document  # noqa: E402
_document.DISK_AFTER = 0.0     # every build kept, so the second open restores
doc = Document.load(part)
doc.rebuild()
decal = doc.features[-1]
check("the decal builds", decal.patch is not None and decal.image_path,
      decal.error)
doc2 = Document.load(part)
doc2.rebuild()
check("opened again from the results cache, the decal still draws",
      doc2.features[-1].patch is not None, doc2.features[-1].error)

print("in assemblies")
sub = AssemblyDocument()
sub.path = os.path.join(WORK, "Sub.icasm")
occ = sub.place(part, "Plate")
occ.placement = Placement([0.0, 0.0, 100.0], [0.0, 0.0, 0.0])
sub.save(sub.path)
top = AssemblyDocument()
top.path = os.path.join(WORK, "Top.icasm")
o2 = top.place(sub.path, "Sub")
o2.placement = Placement([1000.0, 0.0, 0.0], [0.0, 0.0, 0.0])
top.save(top.path)

lib = PartLibrary()
stickers = lib.decals(part)
check("the library finds the part's decal", len(stickers) == 1, stickers)
at = lib.decals(top.path)
check("and the assembly's, through the sub-assembly", len(at) == 1, at)
if at:
    box = kernel.bounding_box(at[0][0])
    check("where the assembly puts the part, on its top face",
          abs((box[0] + box[3]) / 2 - 1050) < 1
          and abs(box[2] - 120) < 0.5, [round(v, 2) for v in box])
hidden = AssemblyDocument.load(sub.path)
hidden.occurrences[0].visible = False
hidden.save(sub.path)
check("a hidden part's decal is not shown", PartLibrary().decals(top.path)
      == [])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
