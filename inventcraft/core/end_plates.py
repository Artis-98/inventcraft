"""Native Frame Generator closure plates. Coordinates follow the section XY axes."""
import math
import os

from . import frames, kernel, sheetmetal
from .constraints3d import Placement, rotation_vector
from .document import Document
from .features import SketchFeature, SheetFaceFeature
from .sketch import Sketch, SketchPlane

CORNERS = {"top_left": (-1, 1), "top_right": (1, 1),
           "bottom_left": (-1, -1), "bottom_right": (1, -1)}
NOTE = ("Static plate. Review after frame edits. Before galvanizing, confirm vent area, "
        "drainage, dip orientation and every enclosed space with the galvanizer.")


def section(geo, offset, pattern, diameter, clearance, corner):
    """Return a centred outline and hole centres. Check against the rolled face."""
    dims, kind = geo.dims, geo.fam.kind
    x0, y0, _, x1, y1, _ = kernel.bounding_box(geo.face)
    cx, cy = (x0+x1)/2, (y0+y1)/2
    a, b = round((x1-x0)/2, 6), round((y1-y0)/2, 6)
    u, v = a+offset, b+offset
    circular = kind in ("round_tube", "pipe", "round_bar")
    box = kind in ("square_tube", "rect_tube")
    radius = max(0, dims.get("ro", 0)+offset) if box else 0
    if min(u, v) <= radius or (box or kind in ("round_tube", "pipe")) and offset <= -dims["t"]:
        raise ValueError("Inset would leave no tube wall contact or no plate.")
    outline = frames._circle(2*u) if circular else frames._filleted(
        [(-u, -v), (u, -v), (u, v), (-u, v)], [radius]*4)
    holes = []
    signs = list(CORNERS.values())
    if kind == "channel":
        side = -1 if geo.member.mirror else 1
        signs = [(side, 1), (side, -1)]
    if pattern == "single":
        if kind == "channel":
            signs = [(side, CORNERS[corner][1])]
        else:
            signs = [CORNERS[corner]]
    if pattern == "none":
        signs = []
    r = diameter/2
    gap = r+clearance
    for sx, sy in signs:
        if circular and kind != "round_bar":
            x = y = (a-dims["t"]-gap)/math.sqrt(2)
        elif box:
            # At a rounded inside corner the hole must also clear the arc.
            t = dims["t"]
            extra = max(0, dims.get("ro", 0)-t-gap)*(1-1/math.sqrt(2))
            x, y = a-t-gap-extra, b-t-gap-extra
        elif kind in ("i_beam", "channel"):
            # Offset the root arc by the hole radius and wall clearance.
            root = dims.get("r", 0)
            step = max(gap, root-(root-gap)/math.sqrt(2))
            x = (dims["tw"]/2 if kind == "i_beam" else -a+dims["tw"])+step
            y = b-dims["tf"]-step
        else:
            raise ValueError("Automatic holes require a tube, pipe, I/H or channel profile.")
        if (x <= 0 and kind != "channel") or y <= 0:
            raise ValueError("Hole and clearance do not fit the section.")
        x, y = sx*x, sy*y
        if kernel.distance_to_point(geo.face, (cx+x, cy+y, 0)) < gap-1e-5:
            raise ValueError("Hole clashes with web, flange or corner radius.")
        if kernel.distance_to_point(outline, (x, y, 0)) <= r or abs(x) >= u or abs(y) >= v:
            raise ValueError("Hole reaches the plate edge.")
        if any(math.hypot(x-p, y-q) <= diameter for p, q in holes):
            raise ValueError("Holes overlap. Reduce diameter or use one hole.")
        holes.append((x, y))
    return outline, (cx, cy), [2*u, 2*v], holes


def plate_part(outline, holes, diameter, thickness):
    doc = Document()
    sketch = Sketch(SketchPlane(), "End plate")
    frames._fixed_sketch(sketch, frames._face(outline))
    for xy in holes:
        sketch.add_circle(xy, diameter/2)
    for point in sketch.points.values():
        point.fixed = True
    profile = doc.add_feature(SketchFeature(name="Outline and vents"))
    profile.sketch = sketch
    doc.material = "Steel, Mild"
    sheetmetal.convert(doc, thickness=str(thickness))
    doc.add_feature(SheetFaceFeature(name="End plate face", sketch_id=profile.id))
    report = doc.rebuild()
    if not report.ok or doc.shape is None:
        raise ValueError("Cannot build end plate: %s" % report.errors)
    return doc


def plan(frame, args):
    import numpy as np
    keys = {"members", "end", "thickness", "offset", "pattern", "diameter", "clearance", "corner"}
    if set(args)-keys:
        raise ValueError("Unknown end plate setting. Expected "+", ".join(sorted(keys)))
    ids = args.get("members")
    if (not isinstance(ids, list) or not 1 <= len(ids) <= 50 or
            any(type(i) is not int for i in ids) or len(set(ids)) != len(ids)):
        raise ValueError("Pick 1 to 50 distinct member IDs.")
    end = args.get("end", "both")
    pattern = args.get("pattern", "none")
    corner = args.get("corner", "top_left")
    if end not in ("start", "end", "both") or pattern not in ("none", "corners", "single") or corner not in CORNERS:
        raise ValueError("Choose start/end/both, none/corners/single and a valid corner.")
    thickness = float(args.get("thickness", 3))
    offset = float(args.get("offset", 0))
    clearance = float(args.get("clearance", 1))
    diameter = float(args.get("diameter", 16 if pattern == "single" else 8))
    if not all(math.isfinite(x) for x in (thickness, offset, clearance, diameter)) or (
            min(thickness, diameter) <= 0 or clearance < 0):
        raise ValueError("Check thickness, offset, hole diameter and clearance in mm.")
    errors = []
    sketches = frames.skeleton_sketches(frames.skeleton_path(frame))
    geos = frames.straight(frames.member_geometries(frame.frame, sketches, errors))
    ends = frames.resolve(frame.frame, geos, errors)
    if errors:
        raise ValueError(str(errors))
    parts = []
    for mid in ids:
        geo, info = geos.get(mid), ends.get(mid)
        if geo is None or geo.member.error or not info or info["notches"]:
            raise ValueError("Member %s needs straight ends with no notches." % mid)
        occ = frame.occurrence(geo.member.occurrence)
        if not occ or occ.suppressed:
            raise ValueError("Member %s is unavailable." % mid)
        outline, (cx, cy), size, holes = section(geo, offset, pattern, diameter, clearance, corner)
        for label, z, sign in (("start", -info["extend_a"], -1),
                               ("end", geo.length+info["extend_b"], 1)):
            if end not in ("both", label):
                continue
            # a cut across the end is square; one leaning over takes no plate
            for cut in info["cuts"]:
                if cut[5]*sign <= 0:
                    continue
                if abs(cut[5]) < 1-1e-6:
                    raise ValueError("Member %s is not cut square at its %s." % (mid, label))
                z = min(z*sign, cut[2]*sign)*sign
            name = "End plate %d %s" % (mid, label)
            if any(o.label.split(":")[0] == name for o in frame.occurrences):
                raise ValueError(name+" already exists.")
            matrix = geo.m @ np.diag([1, sign, sign])
            at = Placement(list(geo.to_world((cx, cy, z))), list(rotation_vector(matrix)))
            part = plate_part(outline, [(x, sign*y) for x, y in holes], diameter, thickness)
            row = dict(name=name, member=mid, end=label, size_mm=size, thickness=thickness,
                       offset=offset, holes_xy_diameter_mm=[[x, y, diameter] for x, y in holes],
                       placement_in_frame=at.to_dict())
            parts.append((part, at, row))
    return parts


def install(frame, parts, folder):
    os.mkdir(folder)
    for part, placement, row in parts:
        path = os.path.join(folder, row["name"]+".icpart")
        part.save(path)
        occ = frame.place(path, label=row["name"])
        occ.placement, occ.grounded = placement, True
        row["path"] = path
    report = frame.rebuild()
    if not report.ok:
        raise ValueError(str(report.errors))
    frame.save(frame.path)
