"""A mirrored part follows what its original is made from, before the
original itself has been opened and saved again: a linked parameter, a part
it is derived from, a part it is itself the mirror image of.  Every part
here has its finished shape in its file, as one that takes its time."""
import json
import os
import subprocess
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ALONE = len(sys.argv) > 1
if not ALONE:
    WORK = tempfile.mkdtemp(prefix="ic_far_")
    os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401
from inventcraft.core import asmtools, finished, kernel  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.derive import DeriveFeature  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

finished.WORTH = 0.0            # every part is one that takes its time


def size(path):
    """(volume, grams) of a part opened from its file."""
    doc = Document.load(path)
    assert doc.last_report.ok, doc.last_report
    return [kernel.volume(doc.shape), doc.mass_properties()["mass_g"]]


def placed(path):
    """The volumes in an assembly opened from its file."""
    doc = AssemblyDocument.load(path)
    doc.rebuild()
    return [kernel.volume(o.shape) for o in doc.occurrences]


if ALONE:                       # a program just started, nothing in hand
    print("SEEN" + json.dumps([size(sys.argv[1]), placed(sys.argv[2])]),
          flush=True)
    os._exit(0)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %r" % (extra,)), flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1.0):
    return abs(a - b) < tol


def file(folder, name):
    os.makedirs(os.path.join(WORK, folder), exist_ok=True)
    return os.path.join(WORK, folder, name + ".icpart")


def wedge(path, width, doc=None):
    """A part that is not its own mirror image."""
    doc = doc or Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=str(width), b="50",
                                     c="10"))
    doc.add_feature(PrimitiveFeature(kind="box", a="10", b="20", c="30",
                                     origin=("5", "7", "0")))
    doc.rebuild()
    doc.save(path)


def skeleton(path, width):
    doc = Document()
    doc.params.add("W", str(width), "mm", "")
    doc.save(path)


def mirrored(part, assembly):
    """An assembly of the part and its mirror image; that one's file."""
    asm = AssemblyDocument()
    asm.path = assembly
    one = asm.place(part, "Part")
    asm.rebuild()
    asmtools.mirror_components(asm, [one.id], (0, 0, 0), (1, 0, 0))
    asm.rebuild()
    asm.save(assembly)
    return asm, part[:-len(".icpart")] + " Mirrored.icpart"


def linked(folder):
    skeleton(file(folder, "M"), 100)
    doc = Document()
    doc.path = file(folder, "Side")
    doc.params.add("W", "100", "mm", "")
    p = next(p for p in doc.params if p.name == "W")
    p.link_file, p.link_name = "M.icpart", "W"
    wedge(doc.path, "W", doc)
    return lambda: skeleton(file(folder, "M"), 200)


def derived(folder):
    wedge(file(folder, "Base"), 100)
    doc = Document()
    doc.path = file(folder, "Side")
    doc.add_feature(DeriveFeature(name="Base", source="Base.icpart",
                                  source_name="Base"))
    doc.rebuild()
    doc.save(doc.path)
    return lambda: wedge(file(folder, "Base"), 200)


def twice(folder):
    wedge(file(folder, "Third"), 100)
    _asm, made = mirrored(file(folder, "Third"),
                          os.path.join(WORK, folder, "First.icasm"))
    os.replace(made, file(folder, "Side"))
    return lambda: wedge(file(folder, "Third"), 200)


for folder, what, make in (
        ("linked", "a linked parameter", linked),
        ("derived", "the part it is derived from", derived),
        ("twice", "the part it is a mirror image of", twice)):
    print(what, flush=True)
    change = make(folder)
    part = file(folder, "Side")
    home = os.path.join(WORK, folder, "A.icasm")
    held, image = mirrored(part, home)
    for path in (part, image):
        with zipfile.ZipFile(path) as z:
            check("its finished shape is in %s" % os.path.basename(path),
                  any(finished.NAME in n for n in z.namelist()), z.namelist())
    was = size(image)
    check("it starts right", near(was[0], 54000), was)
    with open(part, "rb") as f:
        before = f.read()
    change()
    got = size(image)
    check("the mirrored part follows", near(got[0], 104000), got)
    check("and its weight", near(got[1] / got[0], was[1] / was[0], 1e-6)
          and got[1] > was[1] * 1.9, (was, got))
    held.rebuild()
    now = [kernel.volume(o.shape) for o in held.occurrences]
    check("in an assembly held open", all(near(v, 104000) for v in now), now)
    out = subprocess.run([sys.executable, os.path.abspath(__file__), image,
                          home], capture_output=True, text=True,
                         encoding="utf-8", errors="replace")
    said = [line for line in out.stdout.splitlines()
            if line.startswith("SEEN")]
    seen = json.loads(said[0][4:]) if said else out.stderr[-500:]
    check("in a program just started, alone and in the assembly",
          bool(said) and near(seen[0][0], 104000)
          and all(near(v, 104000) for v in seen[1]), seen)
    with open(part, "rb") as f:
        check("and the original was not written", f.read() == before)

print("%d failure(s)" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
