# 0.5.6's 3D icons: the commands that show a solid, run inside render3d.py
# after models3d.py and models060.py, whose helpers (cyl, ball, hollow,
# screw, plate_with_holes, gear_obj, square_tube, sheet, arrow, prism,
# box_object, cutter, boolean, bevel_mod, place, curved_arrow, model) are
# to hand.  Same house style: grey part, accent on what the command makes
# or finds, dark arrows.


def _round3d(points, radius, steps=10):
    """A 3D polyline's corners bent to ``radius``."""
    out = [tuple(points[0])]
    for i in range(1, len(points) - 1):
        p0, p1, p2 = (Vector(points[i - 1]), Vector(points[i]),
                      Vector(points[i + 1]))
        u, v = (p1 - p0).normalized(), (p2 - p1).normalized()
        turn = math.acos(max(-1.0, min(1.0, u.dot(v))))
        if turn < 1e-3:
            out.append(tuple(p1))
            continue
        back = radius * math.tan(turn / 2.0)
        a, b = p1 - u * back, p1 + v * back
        # the arc's centre: in from a, square to u, towards v
        inward = (v - u * u.dot(v)).normalized()
        c = a + inward * radius
        ra, rb = a - c, b - c
        for k in range(steps + 1):
            t = k / steps
            w = ra.slerp(rb, t) if hasattr(ra, "slerp") else                 (ra * (1 - t) + rb * t).normalized() * radius
            out.append(tuple(c + w))
    out.append(tuple(points[-1]))
    return out


def _tube_path(name, points, r=0.16, mat="grey", bend=0.35):
    """A round tube along a polyline, its corners bent."""
    pts = _round3d(points, bend) if bend else points
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = r
    cu.bevel_resolution = 6
    cu.use_fill_caps = True
    sp = cu.splines.new("POLY")
    sp.points.add(len(pts) - 1)
    for spt, p in zip(sp.points, pts):
        spt.co = (p[0], p[1], p[2], 1.0)
    ob = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(MATS[mat])
    return ob


@model("punch")
def _punch():
    # a plate with a D hole punched, the punch above it, coming down
    ob = box_object("Plate", 2.3, 1.7, 0.22, mat="grey", bevel=0)
    pts = []
    for k in range(40):
        a = 2 * math.pi * k / 40
        x, y = 0.42 * math.cos(a), 0.42 * math.sin(a)
        pts.append((min(x, 0.26), y))
    bm = bmesh.new()
    verts = [bm.verts.new((x, y, -0.5)) for x, y in pts]
    f = bm.faces.new(verts)
    ext = bmesh.ops.extrude_face_region(bm, geom=[f])
    bmesh.ops.translate(bm, vec=(0, 0, 1.2), verts=[
        v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    boolean(ob, cutter("D", bm, "accent"))
    bevel_mod(ob, 0.02)
    p = prism("Punch", pts, 0.9, at_z=1.0, mats_=("accent",))
    arrow((0.9, 0, 1.9), (0.9, 0, 0.6), radius=0.06, head=0.16)
    return p


@model("knurl")
def _knurl():
    # a knob with a diamond knurl, the ridges in the accent
    cyl("Knob", 0.8, 1.2, mat="grey", segments=64)
    for hand in (1, -1):
        for k in range(10):
            a0 = 2 * math.pi * k / 10
            pts = []
            for i in range(13):
                t = i / 12.0
                a = a0 + hand * t * 1.1
                pts.append((0.82 * math.cos(a), 0.82 * math.sin(a),
                            0.05 + t * 1.1))
            _tube_path("Groove %d %d" % (hand, k), pts, r=0.035,
                       mat="accent", bend=0)
    cyl("Cap", 0.55, 0.18, at=(0, 0, 1.2), mat="grey")


@model("shaft")
def _shaft():
    # the part feature: a stepped shaft standing up, its keyway lit
    cyl("Bottom", 0.36, 0.55, at=(0, 0, 0), mat="grey")
    body = cyl("Body", 0.6, 1.1, at=(0, 0, 0.55), mat="grey")
    cyl("Top", 0.4, 0.7, at=(0, 0, 1.65), mat="grey")
    bm = bm_box(0.3, 0.5, 0.75, (0, 0.52, 0.72))
    boolean(body, cutter("Key", bm, "accent"))


@model("base_plate")
def _base_plate():
    # a square tube standing on a plate with a hole in each corner
    plate_with_holes("Plate", 2.2, 2.2, 0.22,
                     [(-0.75, -0.75), (0.75, -0.75), (-0.75, 0.75),
                      (0.75, 0.75)], 0.13, mat="accent", hole_mat="dark")
    t = square_tube("Post", 1.6, s=0.7, t=0.1, end_mat="grey", axis="Z")
    t.location = (0, 0, 0.22)


@model("gusset")
def _gusset():
    # two tubes at a right angle and a big triangle plate in the corner
    a = square_tube("Rail", 2.0, s=0.7, t=0.1, end_mat="grey")
    a.location = (-0.9, 0, 0.7)
    b = square_tube("Post", 2.0, s=0.7, t=0.1, end_mat="grey", axis="Z")
    b.location = (-0.9, 0, 0.7)
    tri = prism("Gusset", [(0, 0), (1.25, 0), (0, 1.25)], 0.14,
                mats_=("accent",))
    place(tri, (-0.55, 0.07, 0.7), (90, 0, 0))


@model("welds")
def _welds():
    # a tube standing on a plate, the fillet weld bead round its foot
    box_object("Plate", 2.2, 1.8, 0.25, mat="grey")
    t = square_tube("Post", 1.5, s=0.7, t=0.1, end_mat="grey", axis="Z")
    t.location = (0, 0, 0.25)
    half = 0.35 + 0.06
    for i, (p, q) in enumerate((((-half, -half), (half, -half)),
                                ((half, -half), (half, half)),
                                ((half, half), (-half, half)),
                                ((-half, half), (-half, -half)))):
        _tube_path("Bead %d" % i, [(p[0], p[1], 0.3), (q[0], q[1], 0.3)],
                   r=0.1, mat="accent", bend=0)


@model("corners_intent")
def _corners_intent():
    # a frame corner seen from above: two rails mitred, a gap at the
    # mitre so it reads, the leg under the corner in the accent
    h = 0.6
    a = [(-1.7, -0.35), (0.35, -0.35), (-0.35, 0.35), (-1.7, 0.35)]
    b = [(-0.35, 0.35), (0.35, -0.35), (0.35, 1.7), (-0.35, 1.7)]
    prism("Rail A", a, h, at_z=0.0, mats_=("grey",))
    rb = prism("Rail B", b, h, at_z=0.0, mats_=("grey",))
    rb.location = (0.06, 0.06, 0)
    leg = box_object("Leg", 0.7, 0.7, 1.3, at=(0.03, 0.03, -1.3),
                     mat="accent")


@model("saw_cutlist")
def _saw_cutlist():
    # a stock bar cut into pieces, the last one free and lit
    for i, (x0, length, mat, lift) in enumerate(((-1.5, 1.0, "grey", 0.0),
                                                 (-0.4, 0.9, "grey", 0.0),
                                                 (0.65, 0.85, "accent",
                                                  0.35))):
        t = square_tube("Piece %d" % i, length, s=0.65, t=0.1,
                        mat=mat, end_mat="accent")
        t.location = (x0, 0, 0.65 + lift)


@model("pipe_bends")
def _pipe_bends():
    # a pipe bent twice, the bends in the accent
    pts = [(-1.3, 0, 0.2), (0.0, 0, 0.2), (0.0, 0, 1.4), (1.3, 0.0, 1.4)]
    full = _round3d(pts, 0.5)
    _tube_path("Pipe", full, r=0.26, mat="grey", bend=0)
    for k in range(2):
        seg = full[1 + 11 * k: 12 + 11 * k]
        _tube_path("Bend %d" % k, seg, r=0.28, mat="accent", bend=0)


@model("line_number")
def _line_number():
    # a fat pipe with a big tag on it, and the flow arrow
    _tube_path("Pipe", [(-1.4, 0, 0.3), (1.4, 0, 0.3)], r=0.3, bend=0)
    box_object("Tag", 1.3, 0.1, 0.75, at=(0, 0, 0.95), mat="accent",
               bevel=0.03)
    cyl("Wire", 0.03, 0.4, at=(0, 0, 0.58), mat="dark")
    arrow((-1.1, 0, -0.35), (1.1, 0, -0.35), radius=0.08, head=0.2)


@model("wire_lengths")
def _wire_lengths():
    # a thick cable between two plugs, laid along a rule
    pts = [(-1.1, 0, 0.55), (-0.4, 0, 1.3), (0.4, 0, 0.25), (1.1, 0, 0.95)]
    _tube_path("Cable", pts, r=0.14, mat="accent", bend=0.4)
    box_object("Plug A", 0.5, 0.45, 0.45, at=(-1.1, 0, 0.1), mat="dark",
               bevel=0.03)
    box_object("Plug B", 0.5, 0.45, 0.45, at=(1.1, 0, 0.95), mat="dark",
               bevel=0.03)
    box_object("Rule", 2.6, 0.5, 0.12, at=(0, 0, -0.35), mat="grey",
               bevel=0.02)


@model("sheet_check")
def _sheet_check():
    # a bent bracket, its bend lit: the bend checked against the rules
    sheet("Bracket", [(-1.0, 1.1), (-1.0, 0.0), (0.9, 0.0)], width=1.8,
          thick=0.18, mat="grey")
    sheet("Bend", [(-1.0, 0.32), (-1.0, 0.0), (-0.68, 0.0)], width=1.84,
          thick=0.22, mat="accent")


@model("direct_edit")
def _direct_edit():
    # a block with one face pulled out, that face lit, the arrow pulling
    coloured_box("Block", 1.5, 1.5, 1.2,
                 pick=lambda n: n.x > 0.99)
    arrow((0.8, 0, 0.6), (1.7, 0, 0.6), radius=0.07, head=0.18)
    box_object("Ghost", 0.6, 1.5, 1.2, at=(1.05, 0, 0.0), mat="plane",
               bevel=0)


@model("pattern_component")
def _pattern_component():
    # one component and its copies: a bolt in a row of three
    for i, x in enumerate((-0.9, 0.0, 0.9)):
        screw("S%d" % i, (x, 0, 0.6), d=0.3, length=0.6, head=0.55, k=0.3,
              mat="accent" if i == 0 else "grey")
    box_object("Rail", 2.6, 0.8, 0.2, at=(0, 0, 0.4), mat="grey")


@model("auto_explode")
def _auto_explode():
    # a base, a cap lifted off it, a screw lifted further: exploded
    box_object("Base", 1.6, 1.6, 0.6, mat="grey")
    box_object("Cap", 1.6, 1.6, 0.25, at=(0, 0, 1.05), mat="accent")
    screw("Screw", (0, 0, 2.3), d=0.26, length=0.45, head=0.46, k=0.22,
          mat="grey")
    arrow((1.15, 0, 0.3), (1.15, 0, 1.6), radius=0.05, head=0.14)


@model("add_move")
def _add_move():
    # a part and the step it is moved by, a plus for the step added
    box_object("Part", 1.0, 1.0, 0.7, mat="grey")
    box_object("Moved", 1.0, 1.0, 0.7, at=(0, 0, 1.4), mat="plane",
               bevel=0)
    arrow((0, 0, 0.75), (0, 0, 1.35), radius=0.06, head=0.16)
    box_object("Plus H", 0.7, 0.18, 0.18, at=(1.05, 0, 1.0),
               mat="accent", bevel=0.02)
    box_object("Plus V", 0.18, 0.18, 0.7, at=(1.05, 0, 0.74),
               mat="accent", bevel=0.02)


@model("milling_3d")
def _milling_3d():
    # an end mill over a curved surface, the cut it leaves in the accent
    bm = bmesh.new()
    n = 24
    rows = []
    for j in range(2):
        row = []
        for i in range(n + 1):
            x = -1.2 + 2.4 * i / n
            z = 0.35 * math.cos(x * 1.3)
            row.append(bm.verts.new((x, -0.9 + 1.8 * j, z)))
        rows.append(row)
    for i in range(n):
        bm.faces.new([rows[0][i], rows[0][i + 1], rows[1][i + 1],
                      rows[1][i]])
    surf = mesh_object("Surface", bm, ["grey"])
    s = surf.modifiers.new("Thick", "SOLIDIFY")
    s.thickness = 0.4
    for p in surf.data.polygons:
        p.use_smooth = True
    _tube_path("Pass", [(-1.1, 0, 0.35 * math.cos(-1.1 * 1.3) + 0.03),
                        (-0.4, 0, 0.35 * math.cos(-0.4 * 1.3) + 0.03),
                        (0.2, 0, 0.35 * math.cos(0.2 * 1.3) + 0.03)],
               r=0.06, mat="accent", bend=0)
    cyl("Mill", 0.16, 1.2, at=(0.2, 0, 0.45), mat="dark")
    cyl("Holder", 0.3, 0.5, at=(0.2, 0, 1.65), mat="grey")


@model("print_check")
def _print_check():
    # a part on the print bed, its first layer lit: it will print
    box_object("Bed", 2.4, 2.0, 0.12, mat="dark", bevel=0.01)
    box_object("First", 1.2, 1.0, 0.08, at=(0, 0, 0.12), mat="accent",
               bevel=0)
    pts = [(-0.6, -0.5), (0.6, -0.5), (0.35, 0.5), (-0.35, 0.5)]
    prism("Part", pts, 1.0, at_z=0.2, mats_=("grey",))


@model("decal")
def _decal():
    # a block with a picture stuck on its top: a label in the accent with
    # a hill and a sun on it in dark
    box_object("Block", 1.9, 1.9, 0.9, mat="grey")
    plane_sheet("Label", 1.4, 1.1, at=(0.0, 0.0, 0.915), mat="accent")
    prism("Hill", [(-0.55, 0.45), (-0.1, -0.15), (0.35, 0.45)], 0.02,
          at_z=0.92, mats_=("dark",))
    cyl("Sun", 0.16, 0.02, at=(0.35, -0.25, 0.92), mat="dark")


@model("weld_joints")
def _weld_joints():
    # a whole gate of tube, a bead at each of its joints
    for name, x in (("Left", -0.95), ("Right", 0.95)):
        t = square_tube(name, 2.2, s=0.42, t=0.08, end_mat="grey", axis="Z")
        t.location = (x, 0, 0)
    for k, z in enumerate((0.45, 1.75)):
        r = square_tube("Rail %d" % k, 1.48, s=0.42, t=0.08, end_mat="grey")
        r.location = (-0.74, 0, z)
        for m, x in enumerate((-0.74, 0.74)):
            h = 0.21 + 0.05
            _tube_path("Bead %d%d" % (k, m), [
                (x, -h, z - h), (x, -h, z + h), (x, h, z + h)],
                r=0.1, mat="accent", bend=0)


@model("weld_report")
def _weld_report():
    # the table a report is, lying flat, a bead across the top of it
    box_object("Page", 2.0, 2.4, 0.14, mat="grey")
    for k in range(3):
        box_object("Line %d" % k, 1.4, 0.17, 0.1, mat="dark",
                   at=(0, -0.8 + 0.45 * k, 0.12))
    _tube_path("Bead", [(-0.7, 0.75, 0.2), (0.7, 0.75, 0.2)], r=0.2,
               mat="accent", bend=0)
