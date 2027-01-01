"""Appearance by persistent face name, including placed and printed copies."""
import os
import sys
import tempfile
import zipfile
from xml.etree import ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.core import fileio, kernel, materials, plugins, threemf
from inventcraft.core.assembly import AssemblyDocument
from inventcraft.core.document import Document
from inventcraft.core.features import ImportFeature, PrimitiveFeature, PatternFeature, MirrorFeature

work = tempfile.mkdtemp()
lib = materials.library()
red = materials.Appearance("Fixture red", colour="#cf1040")
lib.put_appearance(red)
library = lib.save_user(os.path.join(work, "palette.json"))
other = materials.MaterialLibrary()
other.load_user(library)
assert other.appearance(red.name).colour == red.colour


def box():
    d = Document()
    b = PrimitiveFeature()
    b.origin = ("10", "0", "0")
    d.add_feature(b)
    assert d.rebuild().ok
    return d


def top(d):
    return max(kernel.faces(d.shape), key=lambda f: kernel.shape_centre(f)[2])


def painted(d):
    return [(f, look.colour) for f, look in d.painted_faces()]


def check_file(path, count):
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("3D/3dmodel.model"))
    palette = [b.get("displaycolor") for b in root.findall(".//{*}base")]
    ix = str(palette.index("#CF1040FF"))
    tris = root.findall(".//{*}triangle")
    assert len(tris) == 12 * count
    marked = [t for t in tris if t.get("p1") == ix and t.get("pid") == "1"]
    assert len(marked) == 2 * count, len(marked)


d = box()
d.set_face_appearance([top(d)], red.name)
assert len(painted(d)) == 1
assert d.undo() and d.rebuild().ok and not painted(d)
assert d.redo() and d.rebuild().ok
d.features[0].c = "31"
assert d.rebuild().ok and painted(d)[0][0].IsSame(top(d))
path = d.save(os.path.join(work, "paint.icpart"))
d = Document.load(path)
assert painted(d)[0][0].IsSame(top(d))
assert painted(d)[0][1] == red.colour
assert red.name in d.own_looks

for up in ("+Z", "+X"):
    dest = os.path.join(work, up + ".3mf")
    plugins.export_document(d, dest, up)
    check_file(dest, 1)

asm = AssemblyDocument()
asm.place(path)
asm.rebuild()
dest = os.path.join(work, "asm.3mf")
threemf.write_assembly(dest, asm)
check_file(dest, 1)

for feature in (PatternFeature(of="bodies", bodies=[d.bodies[0].name],
                               count1="2", spacing1="70", copies="new"),
                PatternFeature(of="bodies", bodies=[d.bodies[0].name],
                               count1="2", spacing1="70"),
                PatternFeature(parents=[d.features[0].id], count1="2",
                               spacing1="70"),
                MirrorFeature(plane="YZ", scope="features", parents=[d.features[0].id]),
                MirrorFeature(plane="YZ"),
                MirrorFeature(plane="YZ", solids=[d.bodies[0].name])):
    part = Document.load(path)
    part.add_feature(feature)
    assert part.rebuild().ok
    assert len(painted(part)) == 2, feature
    assert all(abs(kernel.shape_centre(f)[2] - 31) < 1e-6 for f, _ in painted(part))
    plugins.export_document(part, dest)
    check_file(dest, 2)

# An imported body has no extrusion/primitive names. A joined copy
# changes its bounding box, but the original face is still there.
brep = os.path.join(work, "source.brep")
fileio.write_brep(d.shape, brep)
imported = Document()
imported.add_feature(ImportFeature(path=brep))
assert imported.rebuild().ok
imported.set_face_appearance([top(imported)], red.name)
imported.add_feature(MirrorFeature(plane="YZ"))
assert imported.rebuild().ok
assert len(painted(imported)) == 2

d.features[0].kind = "sphere"
report = d.rebuild()
assert not painted(d) and any(red.name in w for w in report.warnings)
print("Face appearance passed")
