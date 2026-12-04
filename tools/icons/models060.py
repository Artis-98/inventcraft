# 0.6.0's 3D icons (batches 5 and 6), run inside render3d.py after
# models3d.py, so its helpers and models3d's (cyl, ball, ring, place,
# coloured_box, curved_arrow, model, MORE) are to hand.
#
# Same house style: a grey part, the accent on what the command makes or
# finds, dark for arrows, see-through for what is not there.


def hollow(name, r_out, r_in, h, at=(0, 0, 0), mat="grey", segments=64):
    """A ring: a tube ``h`` tall from ``at``."""
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=segments,
                          radius1=r_out, radius2=r_out, depth=h)
    bmesh.ops.translate(bm, vec=(0, 0, h / 2.0), verts=bm.verts)
    ob = mesh_object(name, bm, [mat])
    bm2 = bmesh.new()
    bmesh.ops.create_cone(bm2, cap_ends=True, segments=segments,
                          radius1=r_in, radius2=r_in, depth=h * 3)
    tool = cutter(name + " Bore", bm2, mat)
    boolean(ob, tool)
    ob.location = at
    tool.location = at
    for p in ob.data.polygons:
        p.use_smooth = abs(p.normal.z) < 0.9
    return ob


def gear_obj(name, teeth, r, h, at=(0, 0, 0), mat="grey", turn=0.0,
             bore=0.0):
    """A spur gear: a wheel with square-ish teeth, bold enough to read."""
    pts = []
    pitch = 2 * math.pi / teeth
    depth = r * 0.16
    for k in range(teeth):
        a = k * pitch + turn
        for da, rr in ((-0.30, r - depth), (-0.18, r + depth * 0.6),
                       (0.18, r + depth * 0.6), (0.30, r - depth)):
            ang = a + da * pitch
            pts.append((math.cos(ang) * rr, math.sin(ang) * rr))
    ob = prism(name, pts, h, mats_=(mat,))
    if bore:
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=bore,
                              radius2=bore, depth=h * 3)
        boolean(ob, cutter(name + " Bore", bm, "dark"))
    ob.location = at
    return ob


def screw(name, at=(0, 0, 0), d=0.36, length=1.4, head=0.62, k=0.34,
          mat="accent"):
    """A socket head screw standing at ``at``, its head on top."""
    x, y, z = at
    cyl(name + " Shank", d / 2, length, at=(x, y, z - length), mat=mat,
        segments=32)
    ob = cyl(name + " Head", head / 2, k, at=(x, y, z), mat=mat,
             segments=48)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=head * 0.28,
                          radius2=head * 0.28, depth=k)
    bmesh.ops.translate(bm, vec=(x, y, z + k), verts=bm.verts)
    boolean(ob, cutter(name + " Socket", bm, "dark"))
    return ob


def plate_with_holes(name, sx, sy, sz, holes, r, at=(0, 0, 0), mat="grey",
                     hole_mat="accent"):
    ob = box_object(name, sx, sy, sz, at, mat=mat, bevel=0)
    for i, (hx, hy) in enumerate(holes):
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=r,
                              radius2=r, depth=sz * 4)
        bmesh.ops.translate(bm, vec=(at[0] + hx, at[1] + hy, at[2]),
                            verts=bm.verts)
        boolean(ob, cutter("%s Hole %d" % (name, i), bm, hole_mat))
    bevel_mod(ob, 0.025)
    for p in ob.data.polygons:
        p.use_smooth = False
    return ob


# ------------------------------------------------------- batch 5: ports

@model("by_port")
def _by_port():
    # a pin's end and a hole's mouth, each ringed: the two ports
    plate_with_holes("Block", 1.9, 1.9, 0.8, [(0, 0)], 0.42, hole_mat="grey")
    ring("Mouth", 0.5, 0.82, thick=0.07, mat="accent")
    cyl("Pin", 0.36, 1.0, at=(0, 0, 1.35), mat="grey")
    ring("End", 0.44, 1.35, thick=0.07, mat="accent")
    arrow((0.95, 0, 2.2), (0.95, 0, 1.05), radius=0.06, head=0.16)


@model("fit_auto")
def _fit_auto():
    # it goes where it fits: a pin over the one hole its size of three
    plate_with_holes("Plate", 2.3, 1.5, 0.5, [(-0.7, 0), (0.05, 0),
                                              (0.75, 0)], 0.2,
                     hole_mat="grey")
    # the big one is the fit
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.34,
                          radius2=0.34, depth=2.0)
    bmesh.ops.translate(bm, vec=(0.05, 0, 0), verts=bm.verts)
    boolean(bpy.data.objects["Plate"], cutter("Fit", bm, "accent"))
    cyl("Pin", 0.3, 0.9, at=(0.05, 0, 1.05), mat="accent")
    arrow((0.05, 0, 2.6), (0.05, 0, 2.0), radius=0.06, head=0.16)


@model("place_patterned")
def _place_patterned():
    plate_with_holes("Plate", 2.2, 2.2, 0.4,
                     [(-0.6, -0.6), (0.6, -0.6), (-0.6, 0.6), (0.6, 0.6)],
                     0.2, hole_mat="grey")
    for i, (x, y) in enumerate([(-0.6, -0.6), (0.6, -0.6), (-0.6, 0.6),
                                (0.6, 0.6)]):
        screw("S%d" % i, (x, y, 0.4), d=0.3, length=0.5, head=0.5, k=0.28,
              mat="accent" if i else "grey")


@model("stack")
def _stack():
    for i in range(3):
        hollow("Washer %d" % i, 0.95, 0.4, 0.22, at=(0, 0, i * 0.34),
               mat="accent" if i == 2 else "grey")
    arrow((1.3, 0, 0.1), (1.3, 0, 1.2), radius=0.05, head=0.14)


@model("keepout")
def _keepout():
    box_object("Board", 2.2, 1.5, 0.16, mat="grey")
    box_object("Plug", 0.5, 0.4, 0.3, (0.5, 0.0, 0.16), mat="dark")
    # the room kept clear, see-through, round the plug's way out
    box_object("Keep", 1.0, 0.7, 0.9, (1.25, 0.0, 0.1), mat="plane",
               bevel=0)
    edges_of_box(1.0, 0.7, 0.9, at=(1.25, 0.0, 0.1), r=0.03, mat="accent")


@model("cutout_for")
def _cutout_for():
    # a part's shape cut out of a block, the part lifted out of it
    ob = box_object("Block", 2.0, 2.0, 0.9, bevel=0)
    tool = cutter("Shape", bm_box(0.9, 0.9, 0.9, (0, 0, 0.35)), "accent")
    boolean(ob, tool)
    bevel_mod(ob, 0.025)
    box_object("Part", 0.8, 0.8, 0.8, (0, 0, 1.4), mat="accent")
    arrow((1.05, -0.2, 2.1), (1.05, -0.2, 1.1), radius=0.05, head=0.14)


@model("holes_from")
def _holes_from():
    # a board's holes carried down into the plate under it
    spots = [(-0.75, -0.5), (0.75, -0.5), (-0.75, 0.5), (0.75, 0.5)]
    plate_with_holes("Plate", 2.3, 1.8, 0.35, spots, 0.15)
    plate_with_holes("Board", 1.9, 1.4, 0.12, spots, 0.15, at=(0, 0, 1.0),
                     mat="grey", hole_mat="grey")
    for x, y in spots:
        cyl("Line %g %g" % (x, y), 0.05, 0.62, at=(x, y, 0.36),
            mat="dark", segments=12)

@model("representations")
def _representations():
    # a lid shut (ghost) and the same lid swung open: two positions
    box_object("Box", 1.8, 1.4, 0.8)
    box_object("Shut", 1.8, 1.4, 0.16, (0, 0, 0.8), mat="ghost", bevel=0)
    lid = box_object("Open", 1.8, 1.4, 0.16, mat="accent")
    lid.data.transform(Matrix.Translation((0, -0.7, 0)))
    place(lid, (0, 0.7, 0.8), (-65, 0, 0))

@model("drive")
def _drive():
    box_object("Base", 1.9, 1.4, 0.5)
    lid = box_object("Arm", 1.9, 0.3, 0.2, mat="accent")
    lid.data.transform(Matrix.Translation((0, 0.15, 0)))
    place(lid, (0, -0.7, 0.5), (-35, 0, 0))
    cyl("Hinge", 0.12, 2.1, at=(-1.05, -0.7, 0.5), mat="dark", axis="X",
        segments=16)
    curved_arrow((0.0, -0.7, 0.5), 1.25, 20, 80, plane="XZ", thick=0.05)


@model("teardrop")
def _teardrop():
    # a hole on its side with a point on top, to print without support
    ob = box_object("Block", 2.0, 1.2, 1.9, bevel=0)
    pts = []
    for k in range(40):
        a = math.radians(45 - k * 270 / 39)
        pts.append((math.cos(a) * 0.55, math.sin(a) * 0.55))
    pts.append((0.0, 0.55 * math.sqrt(2)))
    bm = bmesh.new()
    verts = [bm.verts.new((x, -1.0, z + 0.95)) for x, z in pts]
    face = bm.faces.new(verts)
    ext = bmesh.ops.extrude_face_region(bm, geom=[face])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 2.0, 0), verts=moved)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    boolean(ob, cutter("Drop", bm, "accent"))
    bevel_mod(ob, 0.025)


# ------------------------------------------- batch 6: looking closely

@model("contents")
def _contents():
    # a spool: its flanges grey, the filament wound on it in the accent
    hollow("Flange A", 1.05, 0.3, 0.12, at=(0, 0, 0))
    cyl("Filament", 0.85, 0.9, at=(0, 0, 0.12), mat="accent")
    hollow("Flange B", 1.05, 0.3, 0.12, at=(0, 0, 1.02))


@model("draft")
def _draft():
    # a block whose walls lean in, the pull straight up
    bm = bmesh.new()
    lo, hi = 0.95, 0.6
    vs = [bm.verts.new(p) for p in (
        (-lo, -lo, 0), (lo, -lo, 0), (lo, lo, 0), (-lo, lo, 0),
        (-hi, -hi, 1.2), (hi, -hi, 1.2), (hi, hi, 1.2), (-hi, hi, 1.2))]
    for f in ((0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5),
              (2, 3, 7, 6), (3, 0, 4, 7)):
        bm.faces.new([vs[i] for i in f])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    for f in bm.faces:
        f.material_index = 1 if abs(f.normal.z) < 0.99 else 0
    ob = mesh_object("Tapered", bm, ["grey", "accent"])
    bevel_mod(ob, 0.02)
    arrow((0, 0, 1.3), (0, 0, 2.5), radius=0.06, head=0.17)


@model("wall_thickness")
def _wall_thickness():
    # a cup cut in half: its wall, measured across, in the accent
    ob = hollow("Cup", 1.0, 0.7, 1.4, mat="grey")
    floor = cyl("Floor", 1.0, 0.25, mat="grey")
    cut = cutter("Half", bm_box(2.4, 1.2, 3.0, (0, -0.6, -0.5)), "accent")
    boolean(ob, cut)
    boolean(floor, cut)
    box_object("Wall", 0.3, 0.06, 1.4, (0.85, 0.0, 0.0), mat="accent",
               bevel=0)


@model("section_props")
def _section_props():
    # an I beam standing up, its cut top in the accent, the centroid on it
    I = [(-0.8, -0.65), (0.8, -0.65), (0.8, -0.42), (0.17, -0.42),
         (0.17, 0.42), (0.8, 0.42), (0.8, 0.65), (-0.8, 0.65), (-0.8, 0.42),
         (-0.17, 0.42), (-0.17, -0.42), (-0.8, -0.42)]
    ob = prism("Beam", I, 1.5, mats_=("grey", "accent"), top_mat=1)
    ob.rotation_euler = (0, 0, math.radians(90))
    ball("Centroid", 0.16, (0.0, 0.0, 1.52), mat="dark")

@model("interference")
def _interference():
    # two parts running into each other, what they share in the accent
    a = box_object("A", 1.3, 1.3, 1.0, (-0.35, 0.35, 0), bevel=0.02)
    b = box_object("B", 1.3, 1.3, 1.0, (0.35, -0.35, 0.3), mat="ghost",
                   bevel=0)
    box_object("Shared", 0.6, 0.6, 0.7, (0.0, 0.0, 0.3), mat="accent",
               bevel=0)


@model("clearance")
def _clearance():
    box_object("A", 0.9, 1.4, 1.1, (-0.75, 0, 0))
    box_object("B", 0.9, 1.4, 1.1, (0.75, 0, 0), mat="accent")
    arrow((0.0, -0.75, 0.55), (-0.3, -0.75, 0.55), radius=0.04, head=0.13)
    arrow((0.0, -0.75, 0.55), (0.3, -0.75, 0.55), radius=0.04, head=0.13)


@model("motion_sweep")
def _motion_sweep():
    # an arm swung through its range, the stop it would hit in the accent
    box_object("Base", 2.2, 1.2, 0.3)
    for i, ang in enumerate((0, 35)):
        arm = box_object("Arm %d" % i, 1.5, 0.3, 0.2,
                         mat="grey" if i else "ghost", bevel=0)
        arm.data.transform(Matrix.Translation((0.75, 0, 0)))
        place(arm, (-0.9, 0, 0.35), (0, -ang, 0))
    box_object("Stop", 0.4, 0.8, 0.8, (0.85, 0, 0.3), mat="accent")
    curved_arrow((-0.9, 0, 0.35), 1.7, 10, 55, plane="XZ", thick=0.05)

@model("play")
def _play():
    # a pin loose in a big hole: the slack round it shows
    plate_with_holes("Block", 1.9, 1.9, 0.8, [(0, 0)], 0.68, hole_mat="grey")
    cyl("Pin", 0.34, 1.7, at=(-0.26, 0.26, -0.2), mat="accent")

@model("tool_access")
def _tool_access():
    # a screw head, and a hex key coming straight down into it
    box_object("Block", 1.9, 1.9, 0.8, bevel=0.025)
    screw("Screw", (0, 0, 0.8), d=0.4, length=0.6, head=0.75, k=0.42,
          mat="grey")
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.17,
                          radius2=0.17, depth=1.5)
    bmesh.ops.translate(bm, vec=(0, 0, 1.25 + 0.75), verts=bm.verts)
    key = mesh_object("Key", bm, ["accent"])
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.17,
                          radius2=0.17, depth=0.9)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                     matrix=Matrix.Rotation(math.radians(90), 3, "Y"))
    bmesh.ops.translate(bm, vec=(0.45, 0, 2.75), verts=bm.verts)
    mesh_object("Handle", bm, ["accent"])


@model("fasteners_check")
def _fasteners_check():
    # a screw through a plate into a block, both cut in half: its thread
    # in the block, in the accent
    half = cutter("Half", bm_box(3.0, 1.6, 4.0, (0, 0.8, -1.0)), "grey")
    a = box_object("Block", 1.9, 1.9, 0.9, bevel=0)
    b = box_object("Plate", 1.9, 1.9, 0.35, (0, 0, 0.9), mat="grey",
                   bevel=0)
    boolean(a, half)
    boolean(b, half)
    cyl("Thread", 0.24, 0.8, at=(0, 0, 0.05), mat="accent", segments=32)
    cyl("Shank", 0.24, 0.4, at=(0, 0, 0.85), mat="grey", segments=32)
    screw("Head", (0, 0, 1.25), d=0.01, length=0.01, head=0.75, k=0.4,
          mat="grey")

@model("tip_over")
def _tip_over():
    # a tall part tipped onto one edge, its centre of gravity over it
    body = box_object("Tower", 0.8, 0.8, 2.0, mat="grey")
    body.rotation_euler = (0, math.radians(-18), 0)
    ball("CG", 0.16, (0.32, 0, 0.95), mat="accent")
    box_object("Floor", 2.4, 1.6, 0.06, (0.2, 0, -0.06), mat="plane",
               bevel=0)
    curved_arrow((0.4, 0, 0.0), 1.6, 75, 45, plane="XZ", thick=0.05)


# -------------------------------------------------- batch 6: generators

@model("bolted")
def _bolted():
    # two plates held by a bolt: washer, head, and the nut underneath,
    # the plates narrow so the bolt shows right through
    plate_with_holes("Top", 1.3, 1.3, 0.3, [(0, 0)], 0.24, at=(0, 0, 0.95),
                     hole_mat="grey")
    plate_with_holes("Bottom", 1.3, 1.3, 0.3, [(0, 0)], 0.24, at=(0, 0, 0.6),
                     hole_mat="grey")
    hollow("Washer", 0.5, 0.24, 0.08, at=(0, 0, 1.25), mat="accent")
    screw("Bolt", (0, 0, 1.33), d=0.4, length=1.75, head=0.72, k=0.38)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.42,
                          radius2=0.42, depth=0.3)
    bmesh.ops.translate(bm, vec=(0, 0, 0.3), verts=bm.verts)
    mesh_object("Nut", bm, ["accent"])

@model("insert_fasteners")
def _insert_fasteners():
    plate_with_holes("Plate", 2.4, 1.2, 0.4, [(-0.75, 0), (0, 0), (0.75, 0)],
                     0.18, hole_mat="grey")
    for i, x in enumerate((-0.75, 0, 0.75)):
        screw("S%d" % i, (x, 0, 0.4), d=0.32, length=0.6, head=0.52,
              k=0.3)


@model("bearing")
def _bearing():
    # rings and the balls between them, the balls in the accent
    hollow("Outer", 1.05, 0.8, 0.5)
    hollow("Inner", 0.52, 0.3, 0.5)
    for k in range(9):
        a = 2 * math.pi * k / 9
        ball("Ball %d" % k, 0.15, (0.66 * math.cos(a), 0.66 * math.sin(a),
                                   0.25), mat="accent")


@model("shaft_gen")
def _shaft_gen():
    # a stepped shaft lying down, a bearing seat in the accent
    for name, r, x0, length, mat in (("End A", 0.3, -1.3, 0.5, "grey"),
                                     ("Seat", 0.38, -0.8, 0.45, "accent"),
                                     ("Body", 0.5, -0.35, 1.2, "grey"),
                                     ("End B", 0.3, 0.85, 0.6, "grey")):
        cyl(name, r, length, at=(x0, 0, 0.5), mat=mat, axis="X")


@model("spur_gears")
def _spur_gears():
    gear_obj("Big", 16, 0.95, 0.35, at=(-0.45, 0.35, 0), mat="grey",
             bore=0.2)
    gear_obj("Small", 10, 0.6, 0.35, at=(0.55, -0.75, 0), mat="accent",
             turn=math.pi / 10, bore=0.14)


@model("pulley")
def _pulley():
    hollow("Flange A", 0.95, 0.2, 0.08)
    gear_obj("Teeth", 18, 0.75, 0.6, at=(0, 0, 0.08), mat="accent",
             bore=0.2)
    hollow("Flange B", 0.95, 0.2, 0.08, at=(0, 0, 0.68))
    cyl("Hub", 0.5, 0.45, at=(0, 0, 0.76), mat="grey")


@model("spring_gen")
def _spring_gen():
    cu = bpy.data.curves.new("Coil", "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = 0.11
    cu.bevel_resolution = 4
    sp = cu.splines.new("POLY")
    n = 260
    sp.points.add(n)
    turns, h = 6.0, 2.0
    for i in range(n + 1):
        t = i / n
        a = 2 * math.pi * turns * t
        sp.points[i].co = (0.75 * math.cos(a), 0.75 * math.sin(a),
                           0.12 + h * t, 1.0)
    ob = bpy.data.objects.new("Coil", cu)
    bpy.context.scene.collection.objects.link(ob)
    ob.data.materials.append(MATS["accent"])


# ----------------------------------------- batch 4's printed-part joints

@model("tab_slot")
def _tab_slot():
    # a plate with two tabs going into the slots of another
    ob = box_object("Base", 2.2, 1.6, 0.35, bevel=0)
    for i, x in enumerate((-0.55, 0.55)):
        tool = cutter("Slot %d" % i, bm_box(0.5, 0.36, 1.0, (x, 0, -0.3)),
                      "accent")
        boolean(ob, tool)
    bevel_mod(ob, 0.02)
    box_object("Plate", 2.2, 0.3, 1.2, (0, 0, 0.75), mat="grey")
    for i, x in enumerate((-0.55, 0.55)):
        box_object("Tab %d" % i, 0.44, 0.3, 0.45, (x, 0, 0.35), mat="accent",
                   bevel=0)


@model("tbolt_pocket")
def _tbolt_pocket():
    # a block cut open: the bolt's hole and the head's pocket, open sideways
    ob = box_object("Block", 2.0, 1.8, 1.4, bevel=0)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=40, radius1=0.25,
                          radius2=0.25, depth=1.4)
    bmesh.ops.translate(bm, vec=(0, 0, 1.2), verts=bm.verts)
    boolean(ob, cutter("Bolt", bm, "accent"))
    boolean(ob, cutter("Pocket", bm_box(1.6, 0.8, 0.4, (0.5, 0, 0.45)),
                       "accent"))
    bevel_mod(ob, 0.02)


@model("dovetail")
def _dovetail():
    # a block with a dovetail groove along it, the tongue sliding in
    base = box_object("Base", 2.0, 2.0, 0.9, bevel=0)
    # the groove's section in XZ, wide at the bottom, pulled along Y
    sec = [(-0.32, 0.92), (0.32, 0.92), (0.5, 0.42), (-0.5, 0.42)]
    bm = bmesh.new()
    vs = [bm.verts.new((x, -1.2, z)) for x, z in sec]
    f = bm.faces.new(vs)
    ext = bmesh.ops.extrude_face_region(bm, geom=[f])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 2.4, 0), verts=moved)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    boolean(base, cutter("Groove", bm, "accent"))
    bevel_mod(base, 0.02)
    # the tongue, the same section, half out of the groove in front
    bm = bmesh.new()
    sec2 = [(-0.29, 1.35), (0.29, 1.35), (0.29, 0.9), (0.47, 0.44),
            (-0.47, 0.44), (-0.29, 0.9)]
    vs = [bm.verts.new((x, -1.9, z)) for x, z in sec2]
    f = bm.faces.new(vs)
    ext = bmesh.ops.extrude_face_region(bm, geom=[f])
    moved = [v for v in ext["geom"] if isinstance(v, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=(0, 1.5, 0), verts=moved)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh_object("Tongue", bm, ["accent"])


@model("finger_joint")
def _finger_joint():
    # two plates meeting at a corner, their fingers between each other
    h, t, n = 1.5, 0.35, 5
    box_object("A", 1.8, t, h, (-0.9 - t / 2, 0, 0), mat="grey", bevel=0)
    box_object("B", t, 1.8, h, (0, -0.9 - t / 2, 0), mat="accent", bevel=0)
    for i in range(n):
        box_object("Finger %d" % i, t, t, h / n, (0, 0, i * h / n),
                   mat="grey" if i % 2 == 0 else "accent", bevel=0)


@model("rib")
def _rib():
    # a tray cut away, a rib across it in the accent
    ob = box_object("Tray", 2.2, 1.8, 1.0, bevel=0)
    boolean(ob, cutter("Pocket", bm_box(1.9, 1.5, 1.0, (0, 0, 0.15)),
                       "grey"))
    bevel_mod(ob, 0.02)
    box_object("Rib", 1.9, 0.14, 0.75, (0, 0.0, 0.15), mat="accent", bevel=0)


@model("rest")
def _rest():
    # a plate with a raised flat landing on it
    box_object("Plate", 2.2, 1.8, 0.4)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.7,
                          radius2=0.55, depth=0.45)
    bmesh.ops.translate(bm, vec=(0.1, 0.1, 0.625), verts=bm.verts)
    ob = mesh_object("Landing", bm, ["accent"])
    for p in ob.data.polygons:
        p.use_smooth = abs(p.normal.z) < 0.9


@model("twist_lock")
def _twist_lock():
    # a spigot with big lugs, and the turn that locks it
    cyl("Post", 0.6, 1.4, mat="grey")
    for k in range(3):
        a = 2 * math.pi * k / 3 + math.radians(45)
        lug = box_object("Lug %d" % k, 0.55, 0.45, 0.4, mat="accent",
                         bevel=0)
        lug.data.transform(Matrix.Translation((0.75, 0, 0)))
        place(lug, (0, 0, 0.55), (0, 0, math.degrees(a)))
    curved_arrow((0, 0, 1.55), 0.9, -10, 100, thick=0.05)
