# The work plane, axis and point options' icons (GitHub #59), run inside
# render3d.py after the other models, so its helpers are to hand.
#
# One look for all 26: what the option makes is the accent (an orange
# sheet for a plane, an orange rod for an axis, an orange ball for a
# point); what is picked is dark (rods for edges and lines, balls for
# points) or a see-through sheet for a plane; a grey part where a face of
# one is picked.


def rod(name, a, b, r=0.045, mat="dark"):
    """A round bar from ``a`` to ``b``."""
    a, b = Vector(a), Vector(b)
    d = b - a
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=20, radius1=r,
                          radius2=r, depth=d.length)
    bmesh.ops.translate(bm, vec=(0, 0, d.length / 2.0), verts=bm.verts)
    ob = mesh_object(name, bm, [mat])
    ob.matrix_world = Matrix.Translation(a) @ d.to_track_quat(
        "Z", "Y").to_matrix().to_4x4()
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


def slab(name, centre, normal, sx=1.9, sy=1.5, t=0.05, mat="accent"):
    """A thin sheet square to ``normal``, centred on ``centre``."""
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=(sx, sy, t), verts=bm.verts)
    ob = mesh_object(name, bm, [mat])
    ob.matrix_world = Matrix.Translation(Vector(centre)) @ Vector(
        normal).to_track_quat("Z", "Y").to_matrix().to_4x4()
    return ob


def angle_arc(centre, radius, a0, a1, y, thick=0.035, head=0.09,
              mat="dark"):
    """A thin arc in the XZ plane at ``y``, round ``centre``, from ``a0``
    to ``a1`` degrees (from +X toward +Z), a slim head at each end: an
    angle's dimension, not a motion."""
    def p3(deg):
        t = math.radians(deg)
        return Vector((centre[0] + radius * math.cos(t), y,
                       centre[2] + radius * math.sin(t)))
    gap = math.degrees(head * 2.2 / radius)
    cu = bpy.data.curves.new("Angle", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = thick
    cu.bevel_resolution = 3
    sp = cu.splines.new("POLY")
    n = 32
    sp.points.add(n)
    for i in range(n + 1):
        deg = a0 + gap + (a1 - a0 - 2 * gap) * i / n
        sp.points[i].co = tuple(p3(deg)) + (1.0,)
    ob = bpy.data.objects.new("Angle", cu)
    bpy.context.scene.collection.objects.link(ob)
    cu.materials.append(MATS[mat])
    for tip, back in ((a0, a0 + gap), (a1, a1 - gap)):
        start, end = p3(back), p3(tip)
        d = end - start
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=16, radius1=head,
                              radius2=0.0, depth=d.length)
        bmesh.ops.translate(bm, vec=(0, 0, d.length / 2.0), verts=bm.verts)
        cone = mesh_object("Tip", bm, [mat])
        cone.matrix_world = Matrix.Translation(start) @ d.to_track_quat(
            "Z", "Y").to_matrix().to_4x4()
    return ob


def turn_round(deg=180.0):
    """Every object so far turned about the vertical, so the side that
    says what the icon is faces the camera."""
    m = Matrix.Rotation(math.radians(deg), 4, "Z")
    for ob in bpy.context.scene.objects:
        ob.matrix_world = m @ ob.matrix_world


def dot(name, at, r=0.13, mat="dark"):
    return ball(name, r, at=at, mat=mat)


def pin_ball(name, at, r=0.16):
    """The made point: an orange ball."""
    return ball(name, r, at=at, mat="accent")


def lying_cylinder(r=0.55, length=2.0, z=0.0):
    return cyl("Cylinder", r, length, at=(-length / 2, 0, z + r),
               mat="grey", axis="X")


def torus_obj(name="Torus", R=0.85, r=0.28, z=0.0, mat="grey"):
    bm = bmesh.new()
    n, m = 48, 20
    verts = []
    for i in range(n):
        a = 2 * math.pi * i / n
        row = []
        for j in range(m):
            b = 2 * math.pi * j / m
            x = (R + r * math.cos(b)) * math.cos(a)
            y = (R + r * math.cos(b)) * math.sin(a)
            row.append(bm.verts.new((x, y, z + r * math.sin(b))))
        verts.append(row)
    for i in range(n):
        for j in range(m):
            bm.faces.new((verts[i][j], verts[(i + 1) % n][j],
                          verts[(i + 1) % n][(j + 1) % m],
                          verts[i][(j + 1) % m]))
    ob = mesh_object(name, bm, [mat])
    for p in ob.data.polygons:
        p.use_smooth = True
    return ob


# ------------------------------------------------------------------- planes

@model("wp_offset")
def _wp_offset():
    box_object("Block", 1.8, 1.4, 0.5)
    slab("Plane", (0, 0, 1.35), (0, 0, 1), 1.8, 1.4)
    arrow((0.55, -0.45, 0.55), (0.55, -0.45, 1.25), radius=0.05, head=0.14)


@model("wp_plane_point")
def _wp_plane_point():
    slab("Base", (0, 0, 0), (0, 0, 1), 2.0, 1.6, mat="plane")
    dot("Point", (0.45, 0.25, 1.05))
    slab("Plane", (0, 0, 1.05), (0, 0, 1), 2.0, 1.6)


@model("wp_midplane")
def _wp_midplane():
    slab("Low", (0, 0, 0), (0, 0, 1), 2.0, 1.6, mat="plane")
    slab("High", (0, 0, 1.5), (0, 0, 1), 2.0, 1.6, mat="plane")
    slab("Plane", (0, 0, 0.75), (0, 0, 1), 2.0, 1.6)


@model("wp_torus_mid")
def _wp_torus_mid():
    torus_obj(z=0.0)
    slab("Plane", (0, 0, 0.0), (0, 0, 1), 2.5, 2.5, t=0.04)


@model("wp_line_plane")
def _wp_line_plane():
    # the edge picked is the block's front left top edge (the camera looks
    # from +X +Y); the plane is hinged on it and raised back over the
    # block, and the angle between plane and top face is marked both ways
    box_object("Block", 1.6, 1.6, 0.5)
    hinge_x, top = 0.8, 0.5
    a = math.radians(48)
    length = 1.55
    d = (-math.cos(a), 0, math.sin(a))
    slab("Plane", (hinge_x + d[0] * length / 2, -0.15,
                   top + d[2] * length / 2),
         (math.sin(a), 0, math.cos(a)), length, 1.2)
    rod("Edge", (hinge_x, -0.95, top), (hinge_x, 0.95, top), r=0.07)
    angle_arc((hinge_x, 0, top), 1.0, 180.0 - math.degrees(a), 180.0,
              y=0.6)


@model("wp_three_points")
def _wp_three_points():
    # three points on a sheet that lies nearly flat, so it is seen, not
    # edge on
    pts = [(-0.75, -0.55, 0.1), (0.8, -0.45, 0.25), (0.05, 0.7, 0.55)]
    a, b, c = (Vector(p) for p in pts)
    n = (b - a).cross(c - a).normalized()
    mid = (a + b + c) / 3.0
    slab("Plane", mid, n, 2.1, 1.8, t=0.04)
    for i, p in enumerate(pts):
        dot("P%d" % i, Vector(p) + n * 0.05, r=0.17)


@model("wp_two_lines")
def _wp_two_lines():
    rod("A", (-1.0, -0.5, 0.0), (1.0, -0.5, 0.0), r=0.06)
    rod("B", (-0.6, 0.6, 0.0), (1.0, 0.1, 0.0), r=0.06)
    slab("Plane", (0, 0, -0.04), (0, 0, 1), 2.2, 1.6, t=0.04)


@model("wp_tangent_edge")
def _wp_tangent_edge():
    lying_cylinder()
    rod("Edge", (-1.05, 0, 1.12), (1.05, 0, 1.12), r=0.06)
    slab("Plane", (0, 0, 1.16), (0, 0, 1), 2.2, 1.6, t=0.04)


@model("wp_tangent_point")
def _wp_tangent_point():
    lying_cylinder()
    a = math.radians(50)
    p = (0.2, -0.55 * math.sin(a), 0.55 + 0.55 * math.cos(a))
    dot("Point", p)
    slab("Plane", p, (0, -math.sin(a), math.cos(a)), 2.2, 1.3, t=0.04)
    turn_round()


@model("wp_tangent_plane")
def _wp_tangent_plane():
    slab("Base", (0, 0, 0), (0, 0, 1), 2.2, 1.6, mat="plane")
    lying_cylinder(z=0.0)
    slab("Plane", (0, 0, 1.12), (0, 0, 1), 2.2, 1.6, t=0.04)


@model("wp_line_point")
def _wp_line_point():
    rod("Axis", (-1.1, 0, 0.6), (1.1, 0, 0.6), r=0.06)
    dot("Point", (0.25, 0.4, 1.0))
    slab("Plane", (0.25, 0, 0.6), (1, 0, 0), 1.6, 1.4)


@model("wp_normal_curve")
def _wp_normal_curve():
    # an arc of edge, a point on it, the plane square to it there
    cu = bpy.data.curves.new("Arc", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.06
    sp = cu.splines.new("POLY")
    n = 40
    sp.points.add(n)
    for i in range(n + 1):
        t = math.radians(200 + 140 * i / n)
        sp.points[i].co = (1.1 * math.cos(t), 1.1 * math.sin(t) + 0.9, 0, 1)
    ob = bpy.data.objects.new("Arc", cu)
    bpy.context.scene.collection.objects.link(ob)
    cu.materials.append(MATS["dark"])
    t = math.radians(270)
    p = (1.1 * math.cos(t), 1.1 * math.sin(t) + 0.9, 0)
    dot("Point", p)
    slab("Plane", p, (1, 0, 0), 1.4, 1.4)


# --------------------------------------------------------------------- axes

@model("wa_on_line")
def _wa_on_line():
    box_object("Block", 1.8, 1.4, 0.6)
    rod("Axis", (-1.3, 0.7, 0.6), (1.3, 0.7, 0.6), r=0.07, mat="accent")


@model("wa_line_point")
def _wa_line_point():
    box_object("Block", 1.8, 1.2, 0.45)
    rod("Line", (-0.95, -0.6, 0.45), (0.95, -0.6, 0.45), r=0.08)
    dot("Point", (0.0, 0.45, 1.05), r=0.18)
    rod("Axis", (-1.2, 0.45, 1.05), (1.2, 0.45, 1.05), r=0.1, mat="accent")
    turn_round()


@model("wa_two_points")
def _wa_two_points():
    box_object("Block", 1.8, 1.2, 0.45)
    a, b = (-0.9, -0.6, 0.45), (0.9, 0.6, 0.45)
    dot("A", a, r=0.18)
    dot("B", b, r=0.18)
    d = Vector(b) - Vector(a)
    rod("Axis", Vector(a) - d * 0.25, Vector(b) + d * 0.25, r=0.1,
        mat="accent")


@model("wa_two_planes")
def _wa_two_planes():
    slab("Flat", (0, 0, 0), (0, 0, 1), 2.0, 1.6, mat="plane")
    slab("Up", (0, 0, 0.75), (0, 1, 0), 2.0, 1.5, mat="plane")
    rod("Axis", (-1.25, 0, 0.0), (1.25, 0, 0.0), r=0.08, mat="accent")


@model("wa_plane_point")
def _wa_plane_point():
    slab("Base", (0, 0, 0), (0, 0, 1), 2.0, 1.6, mat="plane")
    dot("Point", (0.2, 0.1, 0.9))
    rod("Axis", (0.2, 0.1, -0.3), (0.2, 0.1, 1.7), r=0.07, mat="accent")


@model("wa_centre")
def _wa_centre():
    cyl("Cylinder", 0.65, 0.9, mat="grey")
    rod("Axis", (0, 0, -0.5), (0, 0, 1.6), r=0.07, mat="accent")


# ------------------------------------------------------------------- points

@model("wpt_on_point")
def _wpt_on_point():
    box_object("Block", 1.8, 1.4, 0.8)
    pin_ball("Point", (0.9, -0.7, 0.8), r=0.2)


@model("wpt_three_planes")
def _wpt_three_planes():
    slab("XY", (0, 0, 0), (0, 0, 1), 1.6, 1.6, mat="plane")
    slab("XZ", (0, -0.8, 0.8), (0, 1, 0), 1.6, 1.6, mat="plane")
    slab("YZ", (-0.8, 0, 0.8), (1, 0, 0), 1.6, 1.6, mat="plane")
    pin_ball("Point", (-0.8, -0.8, 0.0), r=0.2)


@model("wpt_two_lines")
def _wpt_two_lines():
    rod("A", (-1.0, -0.6, 0), (1.0, 0.6, 0), r=0.06)
    rod("B", (-1.0, 0.6, 0), (1.0, -0.6, 0), r=0.06)
    pin_ball("Point", (0, 0, 0), r=0.2)


@model("wpt_plane_line")
def _wpt_plane_line():
    slab("Base", (0, 0, 0), (0, 0, 1), 2.0, 1.6, mat="plane")
    rod("Line", (-0.5, -0.2, -0.9), (0.5, 0.2, 0.9), r=0.06)
    pin_ball("Point", (0, 0, 0), r=0.2)


@model("wpt_centre")
def _wpt_centre():
    plate_with_holes("Plate", 2.0, 2.0, 0.35, [(0, 0)], 0.6,
                     hole_mat="grey")
    ring("Loop", 0.6, 0.35, thick=0.05, mat="dark")
    pin_ball("Point", (0, 0, 0.35), r=0.2)


@model("wpt_torus_centre")
def _wpt_torus_centre():
    torus_obj()
    pin_ball("Point", (0, 0, 0), r=0.2)


@model("wpt_grounded")
def _wpt_grounded():
    # the point, pinned where it was put: a big pushpin pressed into it
    box_object("Plate", 1.7, 1.7, 0.3)
    p = Vector((0.0, 0.0, 0.3))
    pin_ball("Point", tuple(p), r=0.24)
    d = Vector((0.35, -0.25, 1.0)).normalized()
    rod("Needle", p, p + d * 0.75, r=0.035, mat="dark")
    rod("Flange", p + d * 0.7, p + d * 0.8, r=0.3, mat="dark")
    rod("Body", p + d * 0.8, p + d * 1.25, r=0.15, mat="dark")
    rod("Head", p + d * 1.25, p + d * 1.45, r=0.34, mat="dark")


# --------------------------------------------------- a coordinate system

@model("ucs")
def _ucs():
    # three stout arrows out of one ball, standing on a small plane: the
    # UCS command's own shape
    slab("XY", (0.75, -0.75, -0.02), (0, 0, 1), 1.5, 1.5, mat="plane")
    for name, axis, at in (("X", "X", (0, 0, 0)), ("Y", "Y", (0, 0, 0)),
                           ("Z", "Z", (0, 0, 0))):
        far = {"X": (1, 0, 0), "Y": (0, -1, 0), "Z": (0, 0, 1)}[name]
        turn = Vector((0, 0, 1)).rotation_difference(
            Vector(far)).to_matrix().to_4x4()
        for part, r1, r2, z0, z1 in (("Rod", 0.13, 0.13, 0.0, 1.35),
                                     ("Tip", 0.34, 0.0, 1.35, 2.05)):
            bm = bmesh.new()
            bmesh.ops.create_cone(bm, cap_ends=True, segments=48,
                                  radius1=r1, radius2=r2, depth=z1 - z0)
            bmesh.ops.translate(bm, vec=(0, 0, (z0 + z1) / 2),
                                verts=bm.verts)
            ob = mesh_object("%s %s" % (name, part), bm, [
                "accent" if part == "Tip" else "grey"])
            ob.matrix_world = turn
    ball("Origin", 0.3, mat="dark")


@model("make_check")
def _make_check():
    # a machined block with a bold tick stood in front: can it be made
    ob = box_object("Block", 1.9, 1.5, 1.1, bevel=0)
    boolean(ob, cutter("Pocket", bm_box(1.1, 0.8, 0.8, (0, 0.1, 1.0)),
                       "dark"))
    bevel_mod(ob, 0.04)
    pts = [(-0.75, 0.62), (-0.42, 0.95), (-0.12, 0.62), (0.78, 1.55),
           (1.1, 1.2), (-0.12, -0.06)]
    tick = prism("Tick", pts, 0.3, mats_=("accent",))
    tick.matrix_world = Matrix.Translation((0.05, -1.05, 0.15)) \
        @ Matrix.Rotation(math.radians(90), 4, "X")
    turn_round(180.0)


@model("stackup")
def _stackup():
    # blocks in a row, the gap left at the end of them in the accent
    box_object("Tray", 2.5, 1.3, 0.22, (0, 0, -0.11))
    box_object("End A", 0.22, 1.3, 1.5, (-1.36, 0, 0.53))
    box_object("End B", 0.22, 1.3, 0.5, (1.36, 0, 0.03))
    x = -1.25
    for i, (w, h) in enumerate(((0.55, 1.15), (0.7, 1.15), (0.5, 1.15))):
        box_object("Block %d" % i, w - 0.04, 1.0, h,
                   (x + w / 2, 0, h / 2), mat="dark" if i == 1 else "grey")
        x += w
    box_object("Gap", 1.25 - x - 0.02, 1.0, 1.15,
               ((x + 1.25) / 2, 0, 0.575), mat="accent")


# ------------------------------------------------ display separate colours

_SEP = ("#f2b632", "#4cb8d4", "#e0635c", "#7cbf5a", "#a06cd0", "#f08a3c")


def _separate(tints, halves=False):
    # three things in a row, the last two alike: a tall one of two parts,
    # then two shorter; each block a part, or cut in two bodies
    for i, c in enumerate(_SEP):
        MATS["sep%d" % i] = material("Sep%d" % i, c, metallic=0.05,
                                     roughness=0.45)
    k = 0
    for i, (x, h) in enumerate(((0.95, 0.95), (0.0, 0.62), (-0.95, 0.62))):
        for level in range(2):
            for half in range(2 if halves else 1):
                w = 0.8 / (2 if halves else 1)
                y = (half - 0.5) * w * 1.04 if halves else 0.0
                box_object("B%d%d%d" % (i, level, half), 0.86, w * 1.25, h,
                           (x, y * 1.25, h / 2 + level * (h + 0.03)),
                           mat="sep%d" % tints[k])
                k += 1


@model("sep_unique_component")
def _sep1():
    _separate((0, 0, 1, 1, 1, 1))


@model("sep_component")
def _sep2():
    _separate((0, 0, 1, 1, 2, 2))


@model("sep_unique_part")
def _sep3():
    _separate((0, 3, 1, 4, 1, 4))


@model("sep_part")
def _sep4():
    _separate((0, 3, 1, 4, 2, 5))


@model("sep_unique_body")
def _sep5():
    _separate((0, 3, 2, 5, 1, 4, 4, 1, 1, 4, 4, 1), True)


@model("sep_body")
def _sep6():
    _separate((0, 3, 2, 5, 1, 4, 3, 0, 2, 5, 1, 4), True)


# ------------------------------------------------------- face pattern


@model("face_pattern")
def _face_pattern():
    # a tube with hexagons in its wall, their walls in the accent: one
    # cutter, and only the side the camera is on
    tube = cyl("Tube", 1.0, 1.9, mat="grey", segments=64)
    boolean(tube, cutter("Bore", _bm_rod(0.72, 0.8, (0, 0, 1.9)), "grey"))
    whole = bmesh.new()
    for j, z in enumerate((0.4, 0.95, 1.5)):
        for i in range(-2, 3):
            a = math.pi / 4 + (i + (j % 2) / 2.0) * 0.72
            one = bpy.data.meshes.new("Hex")
            bm = _bm_hex(0.29, 0.5, a, z)
            bm.to_mesh(one)
            whole.from_mesh(one)
    boolean(tube, cutter("Cells", whole, "accent"))


def _bm_rod(r, h, at):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=96, radius1=r,
                          radius2=r, depth=h)
    bmesh.ops.translate(bm, vec=at, verts=bm.verts)
    return bm


def _bm_hex(r, h, a, z):
    from mathutils import Matrix, Vector
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=r,
                          radius2=r, depth=h)
    turn = Matrix.Rotation(a, 4, "Z") @ Matrix.Rotation(
        math.pi / 2, 4, "Y")
    bm.transform(Matrix.Translation(Vector((
        1.03 * math.cos(a), 1.03 * math.sin(a), z))) @ turn)
    return bm


@model("customize")
def _customize():
    """A part, and two sliders in front of it."""
    box_object("part", 1.7, 0.7, 1.0, at=(0, -0.5, 0.5))
    for y, at in ((0.12, -0.42), (0.78, 0.42)):
        rod("rail", (-0.95, y, 0.16), (0.95, y, 0.16), 0.085)
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=20,
                                  radius=0.3)
        bmesh.ops.translate(bm, vec=(at, y, 0.2), verts=bm.verts)
        ob = mesh_object("knob", bm, ["accent"])
        for p in ob.data.polygons:
            p.use_smooth = True


def _bubble(name, w, h, d, at, mat, turn=0.0):
    """A speech bubble standing up, its tail at one corner."""
    r, pts = 0.24, []
    for cx, cz, a0 in ((w / 2 - r, h / 2 - r, 0), (-w / 2 + r, h / 2 - r, 90),
                       (-w / 2 + r, -h / 2 + r, 180)):
        pts += [(cx + r * math.cos(math.radians(a0 + k * 15)),
                 cz + r * math.sin(math.radians(a0 + k * 15)))
                for k in range(7)]
    pts += [(-w / 2 + 0.22, -h / 2 - 0.34), (-w / 2 + 0.62, -h / 2)]
    pts += [(w / 2 - r + r * math.cos(math.radians(270 + k * 15)),
             -h / 2 + r + r * math.sin(math.radians(270 + k * 15)))
            for k in range(7)]
    ob = prism(name, pts, d, 0.0, (mat,))
    ob.matrix_world = Matrix.Translation(Vector(at)) @ Matrix.Rotation(
        turn, 4, "Z") @ Matrix.Rotation(math.radians(90), 4, "X")
    return ob


@model("comment")
def _comment():
    """A speech bubble with two lines in it."""
    _bubble("bubble", 1.95, 1.35, 0.34, (0, 0.17, 0.95), "accent")
    for z, w, x in ((1.17, 1.25, 0.0), (0.8, 0.85, -0.2)):
        box_object("line", w, 0.1, 0.15, at=(x, 0.2, z), mat="dark",
                   bevel=0.03)


@model("comments")
def _comments():
    """Two of them, one answering the other."""
    _bubble("one", 1.45, 1.0, 0.3, (-0.3, -0.45, 1.25), "grey")
    _bubble("two", 1.45, 1.0, 0.3, (0.25, 0.55, 0.75), "accent")


@model("project_page")
def _project_page():
    """A page with a picture and some lines."""
    box_object("page", 1.6, 0.12, 2.1, at=(0, 0, 0), mat="grey",
               bevel=0.03)
    box_object("picture", 1.2, 0.1, 0.8, at=(0, 0.08, 1.1), mat="accent",
               bevel=0.03)
    for z, w, x in ((0.76, 1.2, 0), (0.48, 1.2, 0), (0.2, 0.75, -0.22)):
        box_object("line", w, 0.08, 0.12, at=(x, 0.07, z), mat="dark",
                   bevel=0.02)


@model("publish")
def _publish():
    """A part, on its way up and out."""
    box_object("part", 1.5, 1.5, 0.6, at=(0, 0, 0.3))
    arrow((0, 0, 0.66), (0, 0, 2.05), radius=0.11, head=0.27, mat="accent")


@model("why")
def _why():
    """A block of the tree, and the note tied to it that says what for."""
    box_object("feature", 1.1, 1.1, 0.7, at=(-0.45, -0.2, 0.0))
    _bubble("note", 1.5, 1.05, 0.3, (0.3, 0.3, 1.45), "accent")
    for z, w, x in ((1.62, 0.95, 0.3), (1.32, 0.6, 0.14)):
        box_object("line", w, 0.1, 0.13, at=(x, 0.33, z), mat="dark",
                   bevel=0.03)


@model("bend_part")
def _bend_part():
    """A flat bar going round a bend and up."""
    pts, r0, r1 = [], 0.55, 0.95
    pts += [(-1.15, 0.0), (0.1, 0.0)]
    pts += [(0.1 + r1 * math.sin(math.radians(k * 9)),
             r1 - r1 * math.cos(math.radians(k * 9))) for k in range(1, 11)]
    pts += [(0.1 + r1, 1.75), (0.1 + r0, 1.75)]
    pts += [(0.1 + r0 * math.sin(math.radians(k * 9)),
             r1 - r0 * math.cos(math.radians(k * 9)))
            for k in range(10, -1, -1)]
    pts += [(-1.15, r1 - r0)]
    ob = prism("bar", pts, 1.1, 0.0)
    ob.matrix_world = Matrix.Translation(Vector((0, 0.55, 0.0))) @ \
        Matrix.Rotation(math.radians(90), 4, "X")
    box_object("line", 0.09, 1.14, 0.06, at=(0.1, 0, r1 - r0), mat="accent")


@model("twist")
def _twist():
    """A square bar twisted a quarter turn."""
    n, h, half = 60, 2.3, 0.52
    verts, polys = [], []
    for k in range(n + 1):
        a = math.radians(45 + 110.0 * k / n)
        for q in range(4):
            b = a + q * math.pi / 2
            verts.append((half * 1.414 * math.cos(b),
                          half * 1.414 * math.sin(b), h * k / n))
    for k in range(n):
        for q in range(4):
            i, j = k * 4 + q, k * 4 + (q + 1) % 4
            polys.append((i, j, j + 4, i + 4))
    polys += [(3, 2, 1, 0), tuple(n * 4 + q for q in range(4))]
    bm = bmesh.new()
    made = [bm.verts.new(v) for v in verts]
    for p in polys:
        bm.faces.new([made[i] for i in p])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = mesh_object("bar", bm, ("accent",))
    for p in ob.data.polygons:
        p.use_smooth = True
    ob.data.set_sharp_from_angle(angle=math.radians(35))


def _space_path(at=(0.0, 0.0, 0.0), r=0.095, mat="accent"):
    """A bent wire: along, round a corner, and up."""
    pts = [(-0.95, -0.7, 0.1), (0.35, -0.7, 0.1)]
    pts += [(0.35 + 0.45 * math.sin(math.radians(k * 15)),
             -0.25 - 0.45 * math.cos(math.radians(k * 15)), 0.1)
            for k in range(1, 7)]
    pts += [(0.8, 0.25, 0.1)]
    pts += [(0.8, 0.25 + 0.45 * math.sin(math.radians(k * 15)),
             0.55 - 0.45 * math.cos(math.radians(k * 15)))
            for k in range(1, 7)]
    pts += [(0.8, 0.7, 1.6)]
    pts = [(at[0] - p[0] * 1.15, at[1] + p[1] * 1.15, at[2] + p[2])
           for p in pts]
    for n, (a, b) in enumerate(zip(pts, pts[1:])):
        rod("wire%d" % n, a, b, r, mat)
        dot("joint%d" % n, b, r, mat)
    return pts


@model("sketch3d")
def _sketch3d():
    """A bent path in space over a sheet, a ball at each end."""
    box_object("sheet", 2.3, 2.0, 0.06, at=(0, 0, -0.1))
    pts = _space_path()
    dot("from", pts[0], 0.15)
    dot("to", pts[-1], 0.15)


@model("sketch3d_project")
def _sketch3d_project():
    """A line over a round face, and the same line lying on it."""
    lying_cylinder(r=0.62, length=2.0, z=0.0)
    rod("above", (-0.75, 0.0, 1.75), (0.75, 0.75, 1.75), 0.07, "dark")
    last = None
    for k in range(13):
        x = -0.75 + 1.5 * k / 12
        y = 0.55 * k / 12
        here = (x, y, 0.64 + math.sqrt(0.62 ** 2 - y * y))
        if last is not None:
            rod("on%d" % k, last, here, 0.085, "accent")
            dot("onj%d" % k, here, 0.085, "accent")
        last = here


@model("press_pull")
def _press_pull():
    """A block's top pulled up: the lit face, and an arrow both ways."""
    box_object("block", 1.9, 1.7, 0.7, at=(0, 0, 0))
    box_object("grown", 1.1, 1.0, 0.55, at=(0, 0, 0.7), mat="grey")
    box_object("face", 1.12, 1.02, 0.07, at=(0, 0, 1.25), mat="accent")
    arrow((0, 0, 1.3), (0, 0, 2.35), radius=0.1, head=0.26)
