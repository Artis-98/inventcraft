# The logos of the plugins that ship with InventCraft, one each, in the
# icon set's look; run inside render3d.py like the models files.
# render3d.py -- OUT plugin_cabinet ... then copied to
# inventcraft/plugins/<id>/logo.png and logo.dark.png.


@model("plugin_cabinet")
def _plugin_cabinet():
    # an open carcass with a shelf and one door standing ajar
    w, d, h, t = 1.7, 1.1, 2.3, 0.14
    for x in (-1, 1):
        box_object("Side%d" % x, t, d, h, (x * (w - t) / 2, 0, 0))
    for z in (-1, 0, 1):
        box_object("Shelf%d" % z, w - 2 * t, d - 0.04, t,
                   (0, -0.02, (z + 1) * (h - t) / 2))
    box_object("Back", w - 2 * t, 0.08, h - 2 * t, (0, 0.05 - d / 2, t))
    # hinged on the far side, swung out past square
    door = box_object("Door", 0.12, 1.25, h, (0, 0, 0), mat="accent")
    a = math.radians(28)
    place(door, (-w / 2 - math.sin(a) * 0.62 - 0.02,
                 d / 2 + math.cos(a) * 0.62 + 0.04, 0), (0, 0, a))


@model("plugin_brick_builder")
def _plugin_brick_builder():
    # a grey block with a copper one half on top of it
    def brick(name, nx, ny, at, mat):
        p, h = 0.62, 0.66
        box_object(name, nx * p, ny * p, h, at, mat=mat, bevel=0.03)
        for i in range(nx):
            for j in range(ny):
                cyl("%s stud %d %d" % (name, i, j), 0.2, 0.19,
                    (at[0] + (i - (nx - 1) / 2) * p,
                     at[1] + (j - (ny - 1) / 2) * p, at[2] + h - 0.01),
                    mat=mat)
    brick("Low", 4, 2, (0, 0, 0), "grey")
    brick("High", 2, 2, (0.62, 0, 0.67), "accent")


@model("plugin_inventor_fusion_import")
def _plugin_import():
    # a part going down into an open box
    ob = box_object("Tray", 2.2, 2.2, 1.0, (0, 0, 0))
    boolean(ob, cutter("Inside", bm_box(1.86, 1.86, 1.0, (0, 0, 0.17)),
                       "dark"))
    box_object("Part", 0.95, 0.95, 0.95, (0, 0, 0.2), mat="accent")
    arrow((0, 0, 3.1), (0, 0, 1.3), radius=0.24, head=0.38, point=1.35)


@model("plugin_send_to_slicer")
def _plugin_send_to_slicer():
    # a nozzle laying the last, half done layer of a print
    for k in range(5):
        box_object("Layer%d" % k, 2.2, 1.5, 0.2, (0, 0, k * 0.225),
                   bevel=0.09)
    box_object("Top", 1.15, 1.5, 0.2, (-0.525, 0, 5 * 0.225), mat="accent",
               bevel=0.09)
    x, z = 0.05, 5 * 0.225 + 0.12
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.12,
                          radius2=0.46, depth=0.5)
    bmesh.ops.translate(bm, vec=(x, 0, z + 0.25), verts=bm.verts)
    mesh_object("Tip", bm, ["dark"])
    cyl("Body", 0.46, 0.75, (x, 0, z + 0.87), mat="dark", segments=6)


@model("plugin_steel_connections")
def _plugin_steel_connections():
    # an I beam bolted by its end plate to a column's flange
    box_object("Flange", 0.24, 1.9, 2.8, (-0.95, 0, 0))
    box_object("Web", 0.6, 0.24, 2.8, (-1.35, 0, 0))
    box_object("End plate", 0.2, 1.4, 2.1, (-0.73, 0, 0.35), mat="accent")
    for z in (0.75, 1.75):
        box_object("Beam flange %g" % z, 2.0, 0.8, 0.2, (0.37, 0, z))
    box_object("Beam web", 2.0, 0.18, 1.0, (0.37, 0, 0.85))
    for y in (-0.55, 0.55):
        for z in (0.62, 1.4, 2.18):
            cyl("Bolt %g %g" % (y, z), 0.14, 0.2, (-0.64, y, z),
                mat="dark", segments=6, axis="X")


@model("plugin_gridfinity")
def _plugin_gridfinity():
    # two by two pockets, a copper bin standing in the back one
    p, t = 1.3, 0.2
    plate = box_object("Plate", 2 * p + t, 2 * p + t, 0.55, (0, 0, 0))
    for i in (-0.5, 0.5):
        for j in (-0.5, 0.5):
            boolean(plate, cutter("Pocket %g %g" % (i, j),
                                  bm_box(p - t, p - t, 0.6,
                                         (i * p, j * p, 0.15)), "dark"))
    at = (-p / 2, -p / 2)
    ob = box_object("Bin", p - 0.02, p - 0.02, 1.2, (at[0], at[1], 0.56),
                    mat="accent")
    boolean(ob, cutter("Inside", bm_box(p - 0.32, p - 0.32, 1.2,
                                        (at[0], at[1], 0.76)), "dark"))


@model("plugin_fans")
def _plugin_fans():
    # five broad twisted blades round a copper hub
    n, inner, outer = 5, 0.42, 1.5
    for k in range(n):
        a0 = 2 * math.pi * k / n + 0.2
        bm = bmesh.new()
        rings = []
        steps, across = 10, 8
        for i in range(steps + 1):
            f = i / steps
            r = inner - 0.1 + (outer - inner + 0.1) * f
            beta = math.atan(0.62 / r)
            half = (0.33 + 0.30 * math.sin(math.pi * min(1.0, f * 1.02)
                                           * 0.62)) \
                * (1.0 if f < 0.75 else
                   math.sqrt(max(0.08, 1 - ((f - 0.75) / 0.27) ** 2)))
            row = []
            for side in (1, -1):
                for j in (range(across + 1) if side > 0
                          else range(across - 1, 0, -1)):
                    t = j / across * 2 - 1
                    up = 0.05 * side * (1 - t * t) + 0.09 * (1 - t * t) \
                        + 0.02 * side
                    turn = a0 + (t * half * math.cos(beta)) / max(r, 0.5) \
                        + 0.35 * f
                    z = 0.62 + t * half * math.sin(beta) + up
                    row.append(bm.verts.new((r * math.cos(turn),
                                             r * math.sin(turn), z)))
            rings.append(row)
        m = len(rings[0])
        for a, b in zip(rings, rings[1:]):
            for j in range(m):
                bm.faces.new((a[j], b[j], b[(j + 1) % m], a[(j + 1) % m]))
        bm.faces.new(rings[0])
        bm.faces.new(rings[-1][::-1])
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        blade = mesh_object("Blade%d" % k, bm, ["grey"])
        for p in blade.data.polygons:
            p.use_smooth = True
    cyl("Hub", 0.45, 0.95, at=(0, 0, 0.18), mat="accent", segments=64)
    cyl("Shaft", 0.13, 0.05, at=(0, 0, 1.13), mat="dark", segments=32)
    # tipped towards the camera, to be seen as a fan and not from its side
    from mathutils import Matrix, Vector
    bpy.context.view_layer.update()
    tip = Matrix.Translation((0, 0, 1.2)) @ Matrix.Rotation(
        math.radians(38), 4, Vector((-1, 1, 0))) @ Matrix.Translation(
            (0, 0, -0.6))
    for ob in bpy.data.objects:
        if ob.type == "MESH" and (ob.name.startswith("Blade")
                                  or ob.name in ("Hub", "Shaft")):
            ob.matrix_world = tip @ ob.matrix_world
