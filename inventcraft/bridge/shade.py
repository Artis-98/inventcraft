"""Shaded pictures of a model, made without a screen.

``render`` draws the lines of a hidden line removal, which is what to read
an edge off. What something looks like (a flat spot in a loft, a part in
the wrong colour, a window floating off its body) only shows shaded. So
the model is meshed and drawn here by a small numpy rasteriser: a depth
buffer, a normal per pixel, the part's own appearance, outlines found in
the picture itself, see-through parts laid over what is behind, and a
section plane. No Qt and no graphics card, so it works in a headless host.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from ..core import hlr, kernel
from ..core.raster import Buffer, png
from .errors import BridgeError

SKY = ((246, 248, 251), (212, 219, 228))        # top and bottom of the picture
CUT_FACE = np.array((214, 92, 70), float) / 255.0
HIGHLIGHT = "#e66e14"
EDGE = 0.42             # what an outline leaves of the colour under it
LAYERS = 24             # see-through parts drawn one by one, at most


def _unit(v: np.ndarray) -> np.ndarray:
    n = np.linalg.norm(v, axis=-1, keepdims=True)
    return v / np.where(n < 1e-12, 1.0, n)


# solids already meshed, by what they are and how finely: the frames of an
# animation, and the twelve screws of a plate, are one mesh put in place
_MESHED: "OrderedDict[tuple, tuple]" = OrderedDict()
MESHED_KEPT = 400


def mesh(shape, deflection: float, angle: float = 0.3):
    """Triangles of a solid where it sits: (points, normals, triangles
    wound outwards)."""
    place = shape.Location()
    move = place.Transformation()
    if move.IsNegative() or abs(move.ScaleFactor() - 1.0) > 1e-12:
        return _mesh(shape, deflection, angle)
    # steps of a fifth: a size that is all but the same is the same mesh
    fine = 1.25 ** math.floor(math.log(max(deflection, 1e-4), 1.25))
    bare = shape.Located(TopLoc_Location())
    key = (hash(bare), bare.Orientation(), fine, angle)
    held = _MESHED.get(key)
    if held is None or not held[0].IsSame(bare):
        held = _MESHED[key] = (bare, _mesh(bare, fine, angle))
        while len(_MESHED) > MESHED_KEPT:
            _MESHED.popitem(last=False)
    else:
        _MESHED.move_to_end(key)
    got = held[1]
    if got is None or place.IsIdentity():
        return got
    turn = np.array([[move.Value(r, c) for c in (1, 2, 3)]
                     for r in (1, 2, 3)])
    off = np.array([move.Value(r, 4) for r in (1, 2, 3)])
    return got[0].dot(turn.T) + off, got[1].dot(turn.T), got[2]


def _mesh(shape, deflection: float, angle: float):
    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(work, max(deflection, 1e-4), False, angle, True)
    all_p: List[np.ndarray] = []
    all_n: List[np.ndarray] = []
    all_t: List[np.ndarray] = []
    base = 0
    for face in kernel.explore(work, kernel.TopAbs_FACE):
        loc = TopLoc_Location()
        net = BRep_Tool.Triangulation_s(TopoDS.Face_s(face), loc)
        if net is None or not net.NbTriangles():
            continue
        move = loc.Transformation()
        pts = np.array([
            (q.X(), q.Y(), q.Z()) for q in
            (net.Node(i).Transformed(move)
             for i in range(1, net.NbNodes() + 1))])
        tri = np.array([net.Triangle(i).Get()
                        for i in range(1, net.NbTriangles() + 1)],
                       dtype=np.int64) - 1
        if (face.Orientation() == TopAbs_REVERSED) != move.IsNegative():
            tri = tri[:, [0, 2, 1]]
        flat = np.cross(pts[tri[:, 1]] - pts[tri[:, 0]],
                        pts[tri[:, 2]] - pts[tri[:, 0]])
        normals = np.zeros_like(pts)
        for k in range(3):
            # Max's weights: right on a sphere however thin the triangles,
            # which a loft's are, and by area alone they came out mottled
            out = pts[tri[:, (k + 1) % 3]] - pts[tri[:, k]]
            back = pts[tri[:, (k + 2) % 3]] - pts[tri[:, k]]
            spread = (out * out).sum(axis=1) * (back * back).sum(axis=1)
            np.add.at(normals, tri[:, k],
                      flat / np.maximum(spread, 1e-24)[:, None])
        all_p.append(pts)
        all_n.append(_unit(normals))
        all_t.append(tri + base)
        base += len(pts)
    if not all_p:
        return None
    return np.vstack(all_p), np.vstack(all_n), np.vstack(all_t)


def light(normal: np.ndarray, looks: np.ndarray, who: np.ndarray,
          up: np.ndarray, lighting="default") -> np.ndarray:
    """Colour per pixel, from normals as the camera sees them."""
    n = _unit(normal.astype(np.float64))
    n[n[:, 2] < 0] *= -1.0              # both sides of a face are lit
    base, rough, metal = looks[who, :3], looks[who, 3], looks[who, 4]
    key = _unit(np.array((-0.45, 0.7, 0.65)))
    fill = _unit(np.array((0.75, 0.05, 0.6)))
    rim = _unit(np.array((0.2, -0.8, 0.3)))
    sky = 0.5 + 0.5 * n.dot(up)
    lit = (0.22 + 0.2 * sky + 0.5 * np.clip(n.dot(key), 0, 1)
           + 0.2 * np.clip(n.dot(fill), 0, 1)
           + 0.07 * np.clip(n.dot(rim), 0, 1))
    if lighting == "soft":
        lit = 0.42 + 0.62 * lit
    elif lighting == "contrast":
        lit = np.clip(1.38 * lit - 0.25, 0.12, 1.15)
    half = _unit(key + np.array((0.0, 0.0, 1.0)))
    sharp = 6.0 + 110.0 * (1.0 - rough) ** 2
    shine = np.clip(n.dot(half), 0, 1) ** sharp * (0.08 + 0.38 * (1 - rough))
    edge_on = (1.0 - n[:, 2]) ** 4 * 0.1 * (1 - rough)
    tint = np.where(metal[:, None] > 0.5, 0.45 + 0.55 * base, 1.0)
    return np.clip(base * lit[:, None]
                   + tint * (shine + edge_on)[:, None], 0.0, 1.0)


def outlines(buf: Buffer, pixel: float) -> np.ndarray:
    """Where the picture has an edge: a silhouette, a crease or a step."""
    who = buf.who.reshape(buf.h, buf.w)
    depth = np.where(np.isfinite(buf.depth), buf.depth,
                     0.0).reshape(buf.h, buf.w)
    normal = _unit(buf.normal).reshape(buf.h, buf.w, 3)
    seen = who >= 0
    out = np.zeros(who.shape, bool)
    for axis in (0, 1):
        a = [slice(None), slice(None)]
        b = [slice(None), slice(None)]
        a[axis], b[axis] = slice(None, -1), slice(1, None)
        a, b = tuple(a), tuple(b)
        both = seen[a] & seen[b]
        other = who[a] != who[b]
        crease = both & (np.abs((normal[a] * normal[b]).sum(axis=-1)) < 0.86)
        # further apart than the slope of either face explains
        slope = np.minimum(np.abs(normal[a][..., 2]),
                           np.abs(normal[b][..., 2]))
        jump = both & (np.abs(depth[a] - depth[b])
                       > pixel * (3.0 + 2.5 / np.maximum(slope, 0.06)))
        out[a] |= other | crease | jump
    return out.ravel()


def section_plane(spec: Any, towards: np.ndarray
                  ) -> Tuple[np.ndarray, float]:
    """(normal, distance): what is further along the normal is taken away,
    which is the half towards the viewer unless flipped."""
    if isinstance(spec, str):
        spec = {"plane": spec}
    if not isinstance(spec, dict) or (set(spec) - {
            "plane", "offset", "origin", "normal", "flip"}):
        raise BridgeError(
            "BAD_VALUE", "a section is a plane to cut at, not %r" % (spec,),
            ['"XZ", {"plane": "YZ", "offset": 120}, or {"origin": [x,y,z], '
             '"normal": [x,y,z]}; "flip": true keeps the other half.'])
    named = {"XY": (0, 0, 1), "XZ": (0, 1, 0), "YZ": (1, 0, 0)}
    normal = spec.get("normal", named.get(str(spec.get("plane", "")).upper()))
    if normal is None:
        raise BridgeError("BAD_VALUE", "a section needs plane (XY, XZ or "
                          "YZ) or a normal")
    n = np.asarray(normal, float)
    origin = np.asarray(spec.get("origin", (0, 0, 0)), float)
    if (n.shape != (3,) or origin.shape != (3,)
            or np.linalg.norm(n) < 1e-9):
        raise BridgeError("BAD_VALUE", "a section's origin and normal are "
                          "[x, y, z], and the normal has a length")
    n = _unit(n)
    at = float(origin.dot(n)) + float(spec.get("offset", 0.0))
    if (n.dot(towards) < 0) != bool(spec.get("flip")):
        n, at = -n, -at
    return n, at


def decal_colours(face, picture: str, points: np.ndarray) -> np.ndarray:
    """What a decal's picture shows at points of its face, which is flat or
    round, its parameters running with the picture: u across, v up."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cylinder
    from ..core.printjoints import decal_pixels
    s = BRepAdaptor_Surface(TopoDS.Face_s(face))
    round_it = s.GetType() == GeomAbs_Cylinder
    base = (s.Cylinder() if round_it else s.Plane()).Position()
    o, x, y, z = (np.array([v.X(), v.Y(), v.Z()]) for v in (
        base.Location(), base.XDirection(), base.YDirection(),
        base.Direction()))
    off = points - o
    u0, u1 = s.FirstUParameter(), s.LastUParameter()
    v0, v1 = s.FirstVParameter(), s.LastVParameter()
    if round_it:
        u = np.arctan2(off.dot(y), off.dot(x))
        u = u0 + np.mod(u - u0 + 1e-6, 2 * math.pi) - 1e-6
        v = off.dot(z)
    else:
        u, v = off.dot(x), off.dot(y)
    got = decal_pixels(picture)
    high, wide = got.shape[:2]
    # the mean of what each point covers would be better; the picture is
    # drawn twice the size and brought down, which comes to nearly that
    col = np.clip((u - u0) / (u1 - u0) * wide, 0, wide - 1).astype(np.int64)
    row = np.clip((v1 - v) / (v1 - v0) * high, 0, high - 1).astype(np.int64)
    return got[row, col]


def render_items(items: Sequence[Dict[str, Any]], direction, up,
                 size: Tuple[int, int] = (800, 600), edges: bool = True,
                 section: Any = None, highlight: Optional[Sequence] = None,
                 focus: Optional[Sequence[float]] = None, lighting="default",
                 frame: Optional[Tuple[Sequence[float], float]] = None,
                 tags: Optional[Sequence[Dict[str, Any]]] = None,
                 decals: Sequence[Tuple[Any, str]] = ()
                 ) -> Tuple[bytes, Dict[str, Any]]:
    """``items`` are {shape, look} (a materials.Appearance); ``focus`` is a
    box [x0, y0, z0, x1, y1, z1] to fill the picture with; ``frame`` instead
    is what the middle of the picture looks at and how many mm high it is.
    ``tags`` are names to write on it: {name, items: [index]} for whole
    items, or {name, shapes: [...]} for faces of them. ``decals`` are
    pictures on faces: (the decal's own face, where it sits; image file)."""
    width, height = size
    over = 2 if width * height <= 2_200_000 else 1
    w, h = width * over, height * over
    axis = hlr.camera(direction, up)
    axes = [axis.XDirection(), axis.YDirection(), axis.Direction()]
    cam = np.array([(d.X(), d.Y(), d.Z()) for d in axes])
    if not items:
        raise BridgeError("NO_BODY", "there is nothing to draw yet")

    def flat(box) -> np.ndarray:
        return np.array([(box[i], box[1 + j], box[2 + k]) for i in (0, 3)
                         for j in (0, 3) for k in (0, 3)]).dot(cam.T)

    def fit(points: np.ndarray) -> Tuple[float, np.ndarray]:
        if frame is not None:
            return (h / float(frame[1]),
                    np.asarray(frame[0], float).dot(cam.T)[:2])
        low, high = points[:, :2].min(axis=0), points[:, :2].max(axis=0)
        room = 1.0 - 2 * 0.035
        scale = min(w * room / max(high[0] - low[0], 1e-6),
                    h * room / max(high[1] - low[1], 1e-6))
        return float(scale), (low + high) / 2.0

    boxes = [kernel.bounding_box(it["shape"]) for it in items]
    rough_scale, rough_middle = fit(flat(focus) if focus is not None
                                    else np.vstack([flat(b) for b in boxes]))
    sag = 0.35 * over / rough_scale     # about a third of a pixel
    meshes = []
    whose = []              # which item each mesh is, for the names on it
    window = np.array((w, h), float) / 2.0 / rough_scale
    for number, (it, box) in enumerate(zip(items, boxes)):
        if focus is not None:
            corners = flat(box)[:, :2] - rough_middle
            if ((corners.min(axis=0) > window).any()
                    or (corners.max(axis=0) < -window).any()):
                continue            # wholly outside what was zoomed to
        # never coarser than a small part needs to look round
        own = max(math.dist(box[:3], box[3:]) * 4e-3, 1e-3)
        got = mesh(it["shape"], min(sag, own))
        if got is not None:
            meshes.append((it["look"], got, 0.0))
            whose.append(number)
    if not meshes:
        raise BridgeError("RENDER_FAILED", "nothing in the model would mesh")
    flats = [got[0].dot(cam.T) for _look, got, _lift in meshes]
    scale, middle = fit(flat(focus) if focus is not None
                        else np.vstack(flats))

    lit_edges = []
    if highlight:
        from ..core import materials
        orange = materials.Appearance(name="highlight", colour=HIGHLIGHT)
        for sub in highlight:
            if kernel.explore(sub, kernel.TopAbs_FACE):
                got = mesh(sub, sag)
                if got is not None:
                    meshes.append((orange, got, 2.0 * over / scale))
                    flats.append(got[0].dot(cam.T))
            else:
                for edge in kernel.edges(sub):
                    lit_edges += list(hlr._flatten_3d(edge))

    cut = None
    if section:
        cut = section_plane(section, cam[2])
    looks = np.array([
        [int(look.colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
        + [look.roughness, float(look.metallic)]
        for look, _got, _lift in meshes])
    solid = Buffer(w, h)
    plane = None
    if cut:
        facing = cut[0].dot(cam.T)
        if facing[2] > 1e-3:        # the open side is towards the viewer
            solid.turns = np.zeros(w * h, np.int16)
            xs = (np.arange(w) + 0.5 - w / 2.0) / scale + middle[0]
            ys = (h / 2.0 - np.arange(h) - 0.5) / scale + middle[1]
            plane = ((cut[1] - facing[0] * xs[None, :]
                      - facing[1] * ys[:, None]) / facing[2]
                     ).astype(np.float32).ravel()
    glass = []
    for who, ((look, (pts, normals, tri), lift), p) in enumerate(
            zip(meshes, flats)):
        xyz = np.column_stack(((p[:, 0] - middle[0]) * scale + w / 2.0,
                               h / 2.0 - (p[:, 1] - middle[1]) * scale,
                               p[:, 2]))
        job = (xyz, normals.dot(cam.T), tri, who,
               pts.dot(cut[0]) - cut[1] if cut else None)
        if look.opacity < 0.995:
            glass.append((float(p[:, 2].mean()), look.opacity, lift, job))
        else:
            solid.draw(*job, lift=lift)
            if plane is not None:
                solid.cap(plane, facing, who)

    down = np.linspace(0.0, 1.0, h)[:, None]
    top, bottom = (np.array(c, float) / 255.0 for c in SKY)
    image = np.repeat(top * (1 - down) + bottom * down, w, axis=0)
    world_up = cam[:, 2]
    seen = np.nonzero(solid.who >= 0)[0]
    if len(seen):
        image[seen] = light(solid.normal[seen], looks, solid.who[seen],
                            world_up, lighting)
        if cut:
            shown = seen[solid.inside[seen]]
            stripe = ((shown % w + shown // w) // (4 * over)) % 2
            image[shown] = CUT_FACE * (1.0 - 0.14 * stripe)[:, None]
        if edges:
            image[outlines(solid, 1.0 / scale)] *= EDGE

    stuck = 0
    for face, picture in decals:
        try:
            got = mesh(face, sag)
            if got is None:
                continue
            p = got[0].dot(cam.T)
            layer = Buffer(w, h)
            layer.draw(np.column_stack((
                (p[:, 0] - middle[0]) * scale + w / 2.0,
                h / 2.0 - (p[:, 1] - middle[1]) * scale, p[:, 2])),
                got[1].dot(cam.T), got[2], 0,
                got[0].dot(cut[0]) - cut[1] if cut else None,
                behind=solid, lift=1.0 * over / scale)
            at = np.nonzero(layer.who >= 0)[0]
            if not len(at):
                continue
            where = np.column_stack((
                (at % w + 0.5 - w / 2.0) / scale + middle[0],
                (h / 2.0 - at // w - 0.5) / scale + middle[1],
                layer.depth[at] - 1.0 * over / scale)).dot(cam)
            rgba = decal_colours(face, picture, where)
            # as bright as white paint would be there
            paper = light(layer.normal[at], np.array([[1, 1, 1, 0.9, 0.0]]),
                          np.zeros(len(at), np.int64), world_up, lighting)
            a = rgba[:, 3:]
            image[at] = image[at] * (1 - a) + rgba[:, :3] * paper * a
            stuck += 1
        except Exception:                               # noqa: BLE001
            continue

    through: Dict[int, List[np.ndarray]] = {}
    # see-through parts, the furthest first
    glass.sort(key=lambda g: g[0])
    for n, (_z, opacity, lift, job) in enumerate(glass[-LAYERS:]):
        layer = Buffer(w, h)
        layer.draw(*job, behind=solid, lift=lift)
        at = np.nonzero(layer.who >= 0)[0]
        if len(at):
            if tags:
                through.setdefault(job[3], []).append(at)
            colour = light(layer.normal[at], looks, layer.who[at], world_up, lighting)
            a = max(float(opacity), 0.12)
            image[at] = image[at] * (1 - a) + colour * a
            if edges:
                image[outlines(layer, 1.0 / scale)] *= 0.8

    paint = np.array([int(HIGHLIGHT[i:i + 2], 16) / 255.0 for i in (1, 3, 5)])
    for line in lit_edges:
        p = np.asarray(line, float).dot(cam.T)
        sx = (p[:, 0] - middle[0]) * scale + w / 2.0
        sy = h / 2.0 - (p[:, 1] - middle[1]) * scale
        for i in range(len(p) - 1):
            steps = int(min(math.hypot(sx[i + 1] - sx[i],
                                       sy[i + 1] - sy[i]), 4 * (w + h))) + 2
            xs = np.linspace(sx[i], sx[i + 1], steps).astype(np.int64)
            ys = np.linspace(sy[i], sy[i + 1], steps).astype(np.int64)
            for ox in range(-over, over + 1):
                for oy in range(-over, over + 1):
                    x, y = xs + ox, ys + oy
                    on = (x >= 0) & (x < w) & (y >= 0) & (y < h)
                    image[y[on] * w + x[on]] = paint

    picture = image.reshape(h, w, 3)
    if over > 1:
        picture = picture.reshape(height, over, width, over, 3).mean(
            axis=(1, 3))
    info = {"size": list(size), "px_per_mm": round(scale / over, 4),
            "triangles": int(sum(len(g[2]) for _l, g, _x in meshes)),
            "items": len(items)}
    if len(glass) > LAYERS:
        info["see_through_not_drawn"] = len(glass) - LAYERS
    from . import render
    picture = _mark_axes(picture, render.axis_segments(direction, up, size))
    if tags:
        written, unseen = _find_tags(tags, whose, solid, through, sag, cam,
                                     scale, middle, cut)
        from . import labels
        labels.write(picture, [dict(t, at=[t["at"][0] // over,
                                           t["at"][1] // over])
                               for t in written])
        info["labels"] = [
            {"label": t["text"], "name": t["name"],
             "at": [t["at"][0] // over, t["at"][1] // over]}
            if t["text"] != t["name"] else
            {"name": t["name"], "at": [t["at"][0] // over,
                                       t["at"][1] // over]}
            for t in written]
        info["not_seen_from_here"] = unseen
    info["looking"] = render.describe_view(direction)
    info["axes"] = "marked bottom left: X red, Y green, Z blue"
    return png((picture * 255.0 + 0.5).clip(0, 255).astype(np.uint8)), info


def _find_tags(tags, whose, solid: Buffer, through, sag, cam, scale, middle,
               cut) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Where in the picture each named thing shows, and what does not."""
    from . import labels
    w, h = solid.w, solid.h
    enough = 12             # pixels, or it is a sliver nobody would see
    written, unseen = [], []
    for tag in tags:
        if "items" in tag:
            mine = [n for n, i in enumerate(whose) if i in tag["items"]]
            seen = np.nonzero(np.isin(solid.who, mine))[0] if mine \
                else np.zeros(0, np.int64)
            seen = np.concatenate([seen] + [at for n in mine
                                            for at in through.get(n, [])])
        else:
            layer = Buffer(w, h)
            for shape in tag["shapes"]:
                got = mesh(shape, sag)
                if got is None:
                    continue
                pts, normals, tri = got
                p = pts.dot(cam.T)
                layer.draw(np.column_stack(
                    ((p[:, 0] - middle[0]) * scale + w / 2.0,
                     h / 2.0 - (p[:, 1] - middle[1]) * scale, p[:, 2])),
                    normals.dot(cam.T), tri, 0,
                    pts.dot(cut[0]) - cut[1] if cut else None)
            seen = np.nonzero((layer.who >= 0) & (
                layer.depth >= solid.depth - 3.0 / scale))[0]
        if len(seen) < enough:
            unseen.append(tag["name"])
            continue
        written.append(dict(name=tag["name"], text=tag.get("text")
                            or tag["name"], at=labels.middle_of(seen, w)))
    return written, unseen


def _mark_axes(picture: np.ndarray, segments) -> np.ndarray:
    """The axis marker painted into a finished picture, two pixels wide."""
    height, width = picture.shape[:2]
    for colour, x0, y0, x1, y1 in segments:
        steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
        t = np.linspace(0.0, 1.0, steps)
        xs = x0 + (x1 - x0) * t
        ys = y0 + (y1 - y0) * t
        rgb = np.array(colour, dtype=float) / 255.0
        for ox, oy in ((0, 0), (1, 0), (0, 1)):
            px = np.clip(np.round(xs).astype(int) + ox, 0, width - 1)
            py = np.clip(np.round(ys).astype(int) + oy, 0, height - 1)
            picture[py, px] = rgb
    return picture
