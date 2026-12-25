"""A part's file carries its finished shape: on a computer that never saw
it, it opens without building, the same solid with the same names; and a
file that says something else than its shape is built."""
import json
import os
import shutil
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
WORK = tempfile.mkdtemp(prefix="ic_finished_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import bodycache, fileformat, finished  # noqa: E402
from inventcraft.core import gittree, kernel, parts, provenance  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.sketch import SketchPlane  # noqa: E402

FAILS = []
finished.WORTH = 0.0            # however quick this computer is


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if str(extra) and not cond else ""))
    if not cond:
        FAILS.append(name)


def cold(path):
    """Opened as on another computer: nothing remembered."""
    shutil.rmtree(bodycache.folder(), ignore_errors=True)
    return Document.load(path)


def swapped(path, out, change):
    """The file with its model data changed and the shape left in."""
    with zipfile.ZipFile(path) as a, zipfile.ZipFile(out, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            if name == fileformat.GEOMETRY_NAME:
                data = change(data)
            b.writestr(name, data)
    return out


PART = os.path.join(WORK, "Bracket.icpart")
h = InProcessHost()
d = h.call("new_document", {})["doc"]
r = h.call("build", {"doc": d, "ops": [
    {"op": "parameter", "name": "w", "value": 80},
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": ["w", 40]}}]},
    {"op": "extrude", "name": "Base", "sketch": "$s", "distance": 10},
    {"op": "sketch", "id": "c", "plane": "XY", "entities": [
        {"circle": {"center": [10, 0], "diameter": 9}}]},
    {"op": "extrude", "name": "Hole", "sketch": "$c", "distance": 30,
     "operation": "cut", "extent": "symmetric"}]})
check("the part is built", r.get("ok", True), r)
h.call("save_document", {"doc": d, "path": PART})

print("in the file")
blob = fileformat.read(PART).blobs.get(finished.NAME)
check("the finished shape is saved with the part", bool(blob))
first = Document.load(PART, build=False)
first._finished = None
shutil.rmtree(bodycache.folder(), ignore_errors=True)
first.rebuild()
volume = kernel.volume(first.shape)
faces = len(kernel.explore(first.shape, kernel.TopAbs_FACE))
roles = [provenance.dump(b.shape) for b in first.bodies]

print("on another computer")
doc = cold(PART)
check("nothing is built", doc._built_now == [], doc._built_now)
check("and it is the same solid",
      abs(kernel.volume(doc.shape) - volume) < 1e-6 and len(
          kernel.explore(doc.shape, kernel.TopAbs_FACE)) == faces)
check("whose faces know which feature made them", all(roles)
      and [provenance.dump(b.shape) for b in doc.bodies] == roles)
from inventcraft.core import document as docmod  # noqa: E402
docmod._results_to_disk(first._chain, docmod.BuildContext({}))
left = docmod.BuildContext({})
left.bodies = first.bodies
docmod._results_to_disk(first._chain, left)
warm = Document.load(PART, build=False)
warm._finished = None
warm.rebuild()
check("and so it is when this computer remembers it", warm._built_now == []
      and [provenance.dump(b.shape) for b in warm.bodies] == roles)
check("its sketches are there", len(doc.all_sketches()) == 2)
doc.params.get("w").expression = "100"
doc.rebuild()
check("a change builds as ever",
      abs(kernel.volume(doc.shape) - volume - 20 * 40 * 10) < 1e-3)
other = os.path.join(WORK, "Longer.icpart")
doc.save(other)
again = cold(other)
check("and is saved with its own shape", again._built_now == []
      and abs(kernel.volume(again.shape) - kernel.volume(doc.shape)) < 1e-6)
doc.params.get("w").expression = "120"
doc.save(other)
check("changed and not rebuilt, no shape is saved",
      finished.NAME not in fileformat.read(other).blobs)
check("and it opens as the recipe says", abs(kernel.volume(
    cold(other).shape) - volume - 40 * 40 * 10) < 1e-3)

print("never believed when it is not so")
got = cold(swapped(PART, os.path.join(WORK, "Edited.icpart"),
                   lambda b: b.replace(b'"80"', b'"60"').replace(
                       b'"expression": "80.0"', b'"expression": "60"')))
check("a recipe changed by another program is built", got._built_now
      and abs(got.params.get("w").value - 60) < 1e-9
      and abs(kernel.volume(got.shape) - volume + 20 * 40 * 10) < 1e-3,
      (got.params.get("w").expression, got._built_now))
key = json.loads(__import__("zlib").decompress(blob[16:])[
    :int.from_bytes(blob[8:16], "little")])["key"]
check("this one is good", finished.unpack(blob, key) is not None)
check("cut short, it is passed over",
      finished.unpack(blob[:len(blob) // 2], key) is None)
bodycache.CACHE_VERSION += 1
check("and so is one from another version", finished.unpack(
    blob, key) is None)
bodycache.CACHE_VERSION -= 1

print("what it weighs is remembered too")
weighed = Document.load(PART)
want = kernel.volume_and_centre(weighed.shape), kernel.total_area(
    weighed.shape)
sized = os.path.join(WORK, "Sized.icpart")
weighed.save(sized)
real, asked = kernel._integrate, []
kernel._integrate = lambda *a: asked.append(a) or real(*a)
kernel.forget()
new = cold(sized)
check("by the file, on another computer", (
    kernel.volume_and_centre(new.shape), kernel.total_area(new.shape))
    == want and not asked, len(asked))
library = parts.PartLibrary()
first_look = library.shape(PART)
kernel.volume(first_look)
kernel.forget()
del asked[:]
got = kernel.volume(parts.PartLibrary().shape(PART))
check("and by this computer, for a file that does not say",
      abs(got - want[0][0]) < 1e-6 and not asked, len(asked))
kernel.sizes_given(new.shape, [[9, "volume", [1.0, [0, 0, 0]]],
                               [0, "volume", [float("nan"), [0, 0, 0]]]])
kernel._integrate = real

print("round about")
check("git's text folder leaves it out", not any(
    finished.NAME in name for name in gittree._archive_parts(PART)[3]))
drifting = 0
for n in range(1, 200):
    one = SketchPlane((0, 0, 0), (n, 3.7, 1.0 / n), (0.3, n * 0.7, 2))
    two = SketchPlane.from_dict(json.loads(json.dumps(one.to_dict())))
    drifting += one.to_dict() != two.to_dict()
check("a plane read back is exactly the plane saved", not drifting, drifting)
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
