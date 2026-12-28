"""A part that uses the new Derive says it needs a newer InventCraft.

An older one leaves the constraints and the choice of solids unread, and
would show the body at the origin with nothing said.  It opens every other
file as before.
"""
import json
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: F401,E402

from inventcraft.core import derive, fileformat, gittree  # noqa: E402
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_derive_older_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def part(name, *heights):
    doc = Document()
    for height in heights:
        made = PrimitiveFeature()
        made.kind, made.operation = "box", "new"
        made.a, made.b, made.c = "10", "10", str(height)
        doc.add_feature(made)
    doc.rebuild()
    return doc.save(os.path.join(WORK, name))


def derived(name, source, placed, only=None, **more):
    doc = Document()
    doc.path = os.path.join(WORK, name)
    f = DeriveFeature()
    f.source, f.source_name = source, os.path.basename(source)
    f.placed = placed
    f.only = derive.starting(derive.source_solids(source)) \
        if only is None else only
    for key, value in more.items():
        setattr(f, key, value)
    doc.add_feature(f)
    doc.rebuild()
    check("%s builds" % name, not f.error, f.error)
    return doc.save(doc.path)


def says(path):
    with zipfile.ZipFile(path) as z:
        return json.loads(z.read("manifest.json"))["version"]


one = part("one.icpart", 5)
two = part("two.icpart", 5, 8)

print("which files say it")
check("an ordinary part stays as it was", says(one) == 1, says(one))
check("so does one with two solids", says(two) == 1, says(two))
beside = derived("beside.icpart", one, False)
check("so does a body that follows an assembly, whole", says(beside) == 1,
      says(beside))
moved = derived("moved.icpart", one, True, dx="25")
check("a body placed by hand needs the newer one", says(moved) == 2,
      says(moved))
some = derived("some.icpart", two, False,
               only=[derive.source_solids(two)[1].entry()])
check("so does one with a solid left out", says(some) == 2, says(some))

print("read here")
back = Document.load(moved)
back.rebuild()
box = back.shape and fileformat.peek(moved)
check("it opens in this version", box is not None and back.features[0].placed
      and back.features[0].dx == "25")
check("nothing is migrated, nothing to save", back.migrated_from is None
      and not back.modified)
back.features.clear()
back.rebuild()
gone = back.save(os.path.join(WORK, "gone.icpart"))
check("the Derive taken out, any version reads it again", says(gone) == 1,
      says(gone))

print("a project kept as text")
manifest, geometry, extra, binaries, _t = gittree._archive_parts(moved)
kept = json.loads(gittree.tree_of(manifest, geometry, extra, binaries)[
    gittree.MODEL].decode("utf-8"))
check("the text says it too", kept["manifest"]["version"] == 2,
      kept["manifest"])

print("%d failures" % len(FAILS))
sys.exit(1 if FAILS else 0)
