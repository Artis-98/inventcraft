"""Every pocket contributes to the wall. Saved pre-0.7 profiles keep their shape."""
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: F401
from inventcraft.core import features as F, kernel, sketch
from inventcraft.core.document import Document
from inventcraft.core.naming import RefSet


def wall(hole=None, width=20, height=20, bridge=10):
    doc = Document()
    s = F.SketchFeature()
    s.sketch = sketch.Sketch(sketch.STANDARD_PLANES["XY"], "wall")
    a, b, y = width, width + bridge, height / 2
    pts = [(0, 0), (a, 0), (a, y-1), (b, y-1), (b, 0), (a+b, 0),
           (a+b, height), (b, height), (b, y+1), (a, y+1), (a, height), (0, height)]
    for p, q in zip(pts, pts[1:] + pts[:1]):
        s.sketch.add_line(p, q)
    for x in hole or ():
        s.sketch.add_rectangle((x-2, y-2), (x+2, y+2))
    doc.add_feature(s)
    f = F.ExtrudeFeature(sketch_id=s.id, distance="10", thin=True, thickness="2")
    doc.add_feature(f)
    doc.rebuild()
    assert not f.error, f.error
    return doc, f


def downstream(doc, x):
    refs = RefSet()
    picked = [e for e in kernel.edges(doc.shape)
              if all(abs(a-b) < 1e-4 for a, b in zip(kernel.bounding_box(e),
                                                       (x, 6, 0, x, 6, 10)))]
    assert picked
    refs.capture_from(doc.shape, "edge", picked[:1])
    fillet = F.FilletFeature(refs=refs, radius="0.3")
    doc.add_feature(fillet)
    doc.rebuild()
    assert not fillet.error, fillet.error


if __name__ == "__main__":
    for holes in ((), (10,), (40,), (10, 40)):
        doc, f = wall(holes)
        assert abs(kernel.volume(doc.shape) - 10*(308 + 48*len(holes))) < 1e-5
        assert f.field_dict()["thin_version"] == 2
    rng = random.Random(455)
    for i in range(12):
        w, h, gap = (rng.randint(19, 40), rng.randint(19, 40), rng.randint(4, 17))
        holes = [w/2, 1.5*w+gap][:1+i%2]
        doc, f = wall(holes, w, h, gap)
        want = 2*(w*h - (w-4)*(h-4)) + gap*2 + 48*len(holes)
        assert abs(kernel.volume(doc.shape) - want*10) < 1e-5

    doc, f = wall([10])
    f.thin_version = 1
    doc.rebuild()
    assert "older version" in str(doc.last_report.warnings)
    old = kernel.volume(doc.shape)
    assert abs(old - 3560) > 1
    folder = tempfile.mkdtemp()
    path = doc.save(os.path.join(folder, "old.icpart"))
    doc = Document.load(path)
    doc.rebuild()
    assert abs(kernel.volume(doc.shape) - old) < 1e-6
    doc.push_undo()
    doc.features[1].thin_version = 2
    doc.rebuild()
    assert abs(kernel.volume(doc.shape) - 3560) < 1e-6
    assert doc.undo()
    doc.rebuild()
    assert abs(kernel.volume(doc.shape) - old) < 1e-6
    assert "older version" in str(doc.last_report.warnings)

    from inventcraft.core import fileformat as fmt

    def version(doc):
        return fmt.version_for(fmt.PART, doc.to_dict())

    doc, f = wall([10])
    assert version(doc) == fmt.NEEDS_NEWER
    f.thin_version = 1
    doc.rebuild()
    assert version(doc) == fmt.SCHEMA_VERSION
    f.thin_version = 2
    doc.rebuild()
    assert version(doc) == fmt.NEEDS_NEWER
    doc.remove_feature(f.id)
    doc.rebuild()
    assert version(doc) == fmt.SCHEMA_VERSION

    doc, f = wall([10])
    simple = sketch.Sketch(sketch.STANDARD_PLANES["XY"], "plain")
    simple.add_rectangle((0, 0), (40, 20))
    doc.features[0].sketch = simple
    doc.rebuild()
    assert not f.error and version(doc) == fmt.SCHEMA_VERSION
    assert abs(kernel.volume(doc.shape) - 2240) < 1e-6
    f.thin_version = 1
    doc.rebuild()
    assert not doc.last_report.warnings
    f.thin = False
    f.thin_version = 2
    f.fit = "0.4"
    simple.add_rectangle((8, 8), (12, 12))
    doc.rebuild()
    assert not f.error and abs(kernel.volume(doc.shape) - 10*(39.2*19.2-4.8**2)) < 1e-5
    assert version(doc) == fmt.NEEDS_NEWER
