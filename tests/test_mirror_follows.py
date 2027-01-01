"""A mirrored part follows its original, however long it takes to build.
One that took more than a moment has its finished shape in its file, and
that was known by everything but the original: the old shape came back,
with the old weight, and nothing said so."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_mirror_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import asmtools, finished, kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
finished.WORTH = 0.0            # every part is one that takes its time


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %r" % (extra,)), flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b):
    return a is not None and abs(a - b) < 1


def wedge(width):
    """A part that is not its own mirror image."""
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=str(width), b="50",
                                     c="10"))
    doc.add_feature(PrimitiveFeature(kind="box", a="10", b="20", c="30",
                                     origin=("5", "7", "0")))
    doc.rebuild()
    doc.save(os.path.join(WORK, "Side.icpart"))
    return kernel.volume(doc.shape)


small = wedge(100)
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "A.icasm")
one = asm.place(os.path.join(WORK, "Side.icpart"), "Side")
asm.rebuild()
asmtools.mirror_components(asm, [one.id], (0, 0, 0), (1, 0, 0))
asm.rebuild()
asm.save(asm.path)
MIRRORED = os.path.join(WORK, "Side Mirrored.icpart")
check("the mirrored part is a file of its own", os.path.isfile(MIRRORED))

held = Document.load(MIRRORED)
check("it starts as big as its original", near(kernel.volume(held.shape),
                                               small))
host = InProcessHost()
opened = host.call("open_document", {"path": MIRRORED})["doc"]

big = wedge(200)
check("the original is bigger now", big > small + 1000, (small, big))
fresh = Document.load(MIRRORED)
check("opened, it is as its original is now",
      near(kernel.volume(fresh.shape), big), kernel.volume(fresh.shape))
held.rebuild()
check("held open, a rebuild brings it there too",
      near(kernel.volume(held.shape), big), kernel.volume(held.shape))
again = AssemblyDocument.load(asm.path)
again.rebuild()
volumes = [kernel.volume(o.shape) for o in again.occurrences]
check("and the assembly has both new", all(near(v, big) for v in volumes),
      volumes)
got = host.call("inspect", {"doc": opened})
check("looked at, an open one catches up", near(got.get("volume"), big), got)
twice = host.call("inspect", {"doc": opened})
check("once, not at every look", twice.get("revision") == got.get("revision")
      and not twice.get("brought_up_to_date"), twice)
check("and has nothing to say", not fresh.last_report.warnings,
      fresh.last_report.warnings)

# its original cannot be read: that is said, and tried again
side = os.path.join(WORK, "Side.icpart")
with open(side, "rb") as f:
    good = f.read()
with open(side, "wb") as f:
    f.write(b"not a part")
broken = Document.load(MIRRORED)
check("one that cannot be read is an error, not the old shape",
      not broken.last_report.ok and "Side.icpart" in str(
          broken.last_report.errors), broken.last_report)
with open(side, "wb") as f:
    f.write(good)
broken.rebuild()
check("and is tried again", broken.last_report.ok
      and near(kernel.volume(broken.shape), big), broken.last_report)

os.rename(side, os.path.join(WORK, "gone"))
alone = Document.load(MIRRORED)
check("without its original it still has a body, and says which",
      alone.last_report.ok and alone.shape is not None
      and any("Side.icpart is not there" in w
              for w in alone.last_report.warnings),
      alone.last_report.warnings)

print("%d failure(s)" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
