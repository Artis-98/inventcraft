"""What a build did that its numbers do not show: holes and copies of which
some cut nothing, and a solid that came apart.

A cut that misses altogether is said by the rebuild and by build().  One
hole of six beside the plate was not: the volume went down and the answer
was ok, with a hole less in the metal.
"""

from __future__ import annotations

from typing import Any, Collection, Dict, List

from ..core import kernel
from ..core.document import Document

# comparing a piece with the body takes a cut of its own; past these only
# the pieces outside the body's box are found
MOST_PIECES = 24
MOST_FACES = 2000


def _outside(piece, body) -> bool:
    a, b = kernel.bounding_box(piece), kernel.bounding_box(body)
    return any(a[i + 3] < b[i] or b[i + 3] < a[i] for i in range(3))


def lost_cuts(d: Document, closely: Collection[int] = ()) -> Dict[int, str]:
    """By feature: how many of the pieces it cuts with meet no material, in
    words.  ``closely`` are the features looked at beyond their boxes."""
    from ..core.features import CUT, _overlaps
    out: Dict[int, str] = {}
    bodies: List[Any] = []
    for f in d.features:
        held = None if f.suppressed else d._built.get(f.id)
        if not held:
            continue
        state = held[0][1]
        before, bodies = bodies, [s for _n, s in state.bodies
                                  if s is not None and not s.IsNull()]
        tool = state.tools.get(f.id)
        if not before or not tool or tool[1] != CUT:
            continue
        pieces = kernel.solids(tool[0])
        if len(pieces) < 2:
            continue
        exact = (f.id in closely and len(pieces) <= MOST_PIECES
                 and sum(len(kernel.faces(b)) for b in before) <= MOST_FACES)
        gone = [p for p in pieces if all(
            _outside(p, b) or (exact and not _overlaps(b, p))
            for b in before)]
        if not gone or len(gone) == len(pieces):
            continue
        at = []
        for p in gone[:3]:
            box = kernel.bounding_box(p)
            at.append("[%s]" % ", ".join(
                "%g" % (round((box[i] + box[i + 3]) / 2.0, 2) + 0.0)
                for i in range(3)))
        out[f.id] = "%s: %d of its %d cuts meet no material, around %s%s" % (
            f.name, len(gone), len(pieces), ", ".join(at),
            " ..." if len(gone) > 3 else "")
    return out


def pieces_of(d: Document) -> Dict[str, int]:
    """How many separate pieces each solid of the part is."""
    return {b.name: len(kernel.solids(b.shape)) for b in d.bodies if b.valid}


def came_apart(before: Dict[str, int], after: Dict[str, int]) -> List[str]:
    return ["%s came apart: it was one piece and is now %d that do not touch"
            % (name, count) for name, count in after.items()
            if count > 1 and before.get(name) == 1]


def stray_parameters(d: Any, known: Collection[str]) -> List[str]:
    """Parameters made since ``known`` that nothing reads and whose name is
    nearly another's: a mistyped name makes a new one and changes nothing."""
    import difflib
    from ..core import modelparams
    out: List[str] = []
    models = {p.name: p for p in getattr(
        d, "model_parameters", lambda: [])()}
    for name in d.params.names():
        if name in known:
            continue
        if name in models:
            out.append("%s is a dimension of the model: this made a user "
                       "parameter beside it and changed no size; set the "
                       "dimension with build's edit op" % name)
            continue
        if d.params.dependents(name) or _read(modelparams, d, name):
            continue
        plain = _bare(name)
        names = {k.lower(): k for k in known}
        near = difflib.get_close_matches(name.lower(), list(names), 1, 0.8)
        # d1 beside d2 is a name of its own, Thicknes beside Thickness not
        if near and (_bare(near[0]) != plain or near[0] == name.lower()):
            out.append("%s is a new parameter that nothing uses; did you "
                       "mean %s?" % (name, names[near[0]]))
    return out


def _bare(name: str) -> str:
    return "".join(c for c in name.lower() if not c.isdigit())


def _read(modelparams: Any, d: Any, name: str) -> bool:
    try:
        return bool(modelparams.consumers(d, name))
    except AttributeError:                      # an assembly has no features
        return False


def left_out(d: Document, fids: Collection[int]) -> List[str]:
    """What the imported 3MF files among these features hold and a part does
    not get: the reader counts it, the feature keeps only the body."""
    import os
    from ..core import meshimport
    out: List[str] = []
    base = os.path.dirname(os.path.abspath(d.path)) if d.path else ""
    for fid in fids:
        f = d.feature(fid)
        if f is None or f.type_name != "import" or getattr(f, "error", ""):
            continue
        source = f.resolved(base)
        if os.path.splitext(source)[1].lower() != ".3mf":
            continue
        try:
            count = int(getattr(meshimport.read(source), "left_out", 0) or 0)
        except Exception:                               # noqa: BLE001
            continue                    # a part it follows may be there
        if count:
            out.append("%s: %d object%s of %s not imported: made of other "
                       "objects, and the file has plain ones as well"
                       % (f.name, count, "" if count == 1 else "s",
                          os.path.basename(source)))
    return out


def why_not_round(d: Document, feature: Any) -> List[str]:
    """Why Convert Mesh found nothing to make round, from the body it was
    given: the step itself only says that it did not."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopoDS import TopoDS
    from ..core.meshconvert import convert
    try:
        tolerance = d.params.eval(feature.tolerance)
        solids = [s for b in d.bodies if b.valid
                  and (not feature.solids or b.name in feature.solids)
                  for s in kernel.explore(b.shape, TopAbs_SOLID)]
        rings = sum(convert(s, tolerance)[2] for s in solids)
        round_already = any(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()
                            == GeomAbs_Cylinder
                            for s in solids for f in kernel.faces(s))
        hollow = any(len(kernel.explore(s, TopAbs_SHELL)) > 1
                     for s in solids)
    except Exception:                                   # noqa: BLE001
        return []
    if not solids:
        return []
    if hollow:
        return ["The solid is hollow inside; such a one is left alone."]
    if rings:
        return ["%d round edge%s seen, but every one keeps its facets: "
                "fewer than 12 corners, more uneven than the tolerance (%g "
                "mm), or no straight wall square between two flat faces "
                "(chamfered, sloping, crossing, a rounded edge)."
                % (rings, "" if rings == 1 else "s", tolerance)]
    if round_already:
        return ["Its round faces are true cylinders already; there is no "
                "ring of facets left."]
    return ["No ring of facets was seen on a flat face: the body has no "
            "round hole or post, its corners lie further off a circle than "
            "the tolerance (%g mm), or it lies askew in the mesh file."
            % tolerance]


def made_round(d: Document, fids: Collection[int]) -> List[str]:
    """What the Convert Mesh steps among these did.  How many kept their
    facets the rebuild says itself, as a warning."""
    out: List[str] = []
    for fid in fids:
        f = d.feature(fid)
        if f is None or f.type_name != "convert_mesh" or f.suppressed:
            continue
        holes, posts = (tuple(getattr(f, "done", ())) + (0, 0))[:2]
        if holes or posts:
            out.append("%s: %d hole%s and %d post%s made round" % (
                f.name, holes, "" if holes == 1 else "s",
                posts, "" if posts == 1 else "s"))
    return out
