# 0.6.6's 3D icons: simulation, airflow, motion, joints and surfaces, run
# inside render3d.py after the others, so their helpers are to hand.
#
# Same house style: a grey part, the accent on what the command puts there,
# dark for what holds, and red, blue and green only where the colour is the
# meaning: hot, cold, air, water, go.
#
# The view looks from +X +Y and above: +X comes down to the left, +Y goes
# down to the right.


def tints():
    for name, colour in (("red", "#d0392b"), ("blue", "#2f7fd0"),
                         ("green", "#2f9e48"), ("orange", "#e0672a"),
                         ("lemon", "#c9d42c"), ("teal", "#22a3b4")):
        MATS[name] = material(name, colour, metallic=0.1, roughness=0.4,
                              coat=0.2)
    glow = MATS["green"].node_tree.nodes.get("Principled BSDF")
    glow.inputs["Emission Color"].default_value = lin("#35c055")
    glow.inputs["Emission Strength"].default_value = 0.45
    for name, colour, alpha in (("water", "#2f7fd0", 0.62),
                                ("glass", "#9fb4c8", 0.22)):
        m = material(name, colour, roughness=0.1)
        m.node_tree.nodes.get("Principled BSDF").inputs[
            "Alpha"].default_value = alpha
        MATS[name] = m


def tube(name, points, r=0.08, mat="accent"):
    """A round bar along ``points``."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    cu.bevel_depth = r
    cu.bevel_resolution = 4
    cu.use_fill_caps = True
    sp = cu.splines.new("POLY")
    sp.points.add(len(points) - 1)
    for spt, p in zip(sp.points, points):
        spt.co = tuple(p) + (1.0,)
    ob = bpy.data.objects.new(name, cu)
    bpy.context.scene.collection.objects.link(ob)
    cu.materials.append(MATS[mat])
    return ob


def stream(points, r=0.08, head=0.2, mat="blue"):
    """A bent arrow: a bar along ``points`` with a head at its end."""
    tube("Stream", points[:-1], r * 0.75, mat)
    arrow(points[-2], points[-1], radius=r, head=head, mat=mat)


def surface(name, at, nu=32, nv=32, mat="accent", t=0.05, us=(0, 1),
            vs=(0, 1)):
    """A sheet from ``at(u, v)``, a little thick so that it is seen from
    both sides."""
    bm = bmesh.new()
    rows = [[bm.verts.new(at(us[0] + (us[1] - us[0]) * i / nu,
                             vs[0] + (vs[1] - vs[0]) * j / nv))
             for j in range(nv + 1)] for i in range(nu + 1)]
    for i in range(nu):
        for j in range(nv):
            bm.faces.new((rows[i][j], rows[i + 1][j], rows[i + 1][j + 1],
                          rows[i][j + 1]))
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-4)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = mesh_object(name, bm, [mat])
    for p in ob.data.polygons:
        p.use_smooth = True
    s = ob.modifiers.new("Thick", "SOLIDIFY")
    s.thickness = t
    s.offset = 0.0
    return ob


def play(at=(0, 0, 0), size=0.6):
    """The green go sign, turned to face the viewer."""
    az, el = math.radians(45.0), math.radians(32.0)
    look = -Vector((math.cos(el) * math.cos(az), math.cos(el) * math.sin(az),
                    math.sin(el)))
    turn = look.to_track_quat("-Z", "Y").to_matrix().to_4x4()
    a = [math.radians(d) for d in (0, 120, 240)]
    # a dark rim behind it, or it is lost in a coloured beam
    for grow, mat, near in ((1.36, "dark", 2.0), (1.0, "green", 2.4)):
        ob = prism("Go", [(math.cos(t) * size * grow,
                           math.sin(t) * size * grow) for t in a],
                   0.2, mats_=(mat,))
        bevel_mod(ob, 0.05)
        ob.matrix_world = Matrix.Translation(Vector(at) - look * near) @ turn
    return ob


def floor(sx=2.2, sy=2.2, z=0.0, t=0.16):
    """What holds: a dark slab with its top at ``z``."""
    return box_object("Floor", sx, sy, t, (0, 0, z - t), mat="dark")


BANDS = ("red", "orange", "accent", "lemon", "green", "teal", "blue")


def bent(length=2.6, w=0.95, h=0.62, sag=0.75, at=(0, -1.3, 0.9)):
    """A beam along Y, held at its left end and bent, in the colours of
    its stress."""
    n = 42
    bm = bmesh.new()
    rings = []
    for i in range(n + 1):
        s = i / n
        z = -sag * (3 * s * s - s ** 3) / 2.0
        lean = sag * (6 * s - 3 * s * s) / 2.0 / length
        c = Vector((0, s * length, z))
        up = Vector((0, lean, 1)).normalized()
        rings.append([bm.verts.new(Vector(at) + c + Vector((x, 0, 0)) + up * k)
                      for x, k in ((-w / 2, -h / 2), (w / 2, -h / 2),
                                   (w / 2, h / 2), (-w / 2, h / 2))])
    for i in range(n):
        for k in range(4):
            f = bm.faces.new((rings[i][k], rings[i][(k + 1) % 4],
                              rings[i + 1][(k + 1) % 4], rings[i + 1][k]))
            f.material_index = min(len(BANDS) - 1, i * len(BANDS) // n)
    f = bm.faces.new(rings[0])
    f = bm.faces.new(rings[-1])
    f.material_index = len(BANDS) - 1
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = mesh_object("Beam", bm, list(BANDS))
    return ob


def wall(y=-1.42):
    box_object("Wall", 1.7, 0.26, 2.0, (0, y, -0.1), mat="dark")


# --------------------------------------------------------- the simulation

@model("simulation")
def _simulation():
    tints()
    wall()
    bent()
    arrow((0, 1.15, 2.1), (0, 1.15, 0.62), radius=0.11, head=0.24)


@model("sim_result")
def _sim_result():
    tints()
    bent(w=1.3, h=0.7)


@model("sim_run")
def _sim_run():
    tints()
    wall()
    bent()
    play((0.2, 0.75, 0.75), 0.78)


@model("sim_fixed")
def _sim_fixed():
    # a post let into the ground, the ground hatched as on a drawing
    box_object("Post", 1.05, 1.05, 1.5)
    floor(2.1, 2.1)
    for k in range(4):
        y = -0.75 + 0.5 * k
        rod("Tie", (1.05, y + 0.22, -0.16), (1.05, y - 0.18, -0.62),
            r=0.07, mat="accent")
        rod("Tie", (y - 0.18, 1.05, -0.16), (y + 0.22, 1.05, -0.62),
            r=0.07, mat="accent")


@model("sim_pin")
def _sim_pin():
    # a lug on its pin: it may turn, and go nowhere
    pts = [(-0.85, 0.0), (0.85, 0.0)] + [
        (0.85 * math.cos(math.radians(a)), 1.0 + 0.85 * math.sin(
            math.radians(a))) for a in range(0, 181, 10)]
    ob = prism("Lug", pts, 0.8)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.42,
                          radius2=0.42, depth=4)
    bmesh.ops.translate(bm, vec=(0, 1.0, 0), verts=bm.verts)
    tool = cutter("Bore", bm, "dark")
    boolean(ob, tool)
    for o in (ob, tool):
        o.rotation_euler = (math.radians(90), 0, math.radians(90))
        o.location = (-0.4, 0, 0)
    cyl("Pin", 0.38, 2.3, at=(-1.0, 0, 1.0), mat="accent", axis="X")


@model("sim_frictionless")
def _sim_frictionless():
    box_object("Part", 1.5, 1.9, 0.95, (0, 0, 0.62))
    for y in (-0.62, 0.0, 0.62):
        cyl("Roller", 0.29, 1.6, at=(-0.8, y, 0.3), mat="accent", axis="X")
    floor(2.0, 2.3)


@model("sim_force")
def _sim_force():
    box_object("Part", 1.9, 1.9, 0.75)
    arrow((0, 0, 2.6), (0, 0, 0.78), radius=0.2, head=0.4, mat="accent")


@model("sim_pressure")
def _sim_pressure():
    box_object("Part", 2.0, 2.0, 0.6)
    for x in (-0.68, 0.0, 0.68):
        for y in (-0.68, 0.0, 0.68):
            arrow((x, y, 1.65), (x, y, 0.62), radius=0.08, head=0.17,
                  mat="accent")


@model("sim_moment")
def _sim_moment():
    cyl("Shaft", 0.42, 2.3)
    cyl("Foot", 0.8, 0.3)
    curved_arrow((0, 0, 1.45), 1.0, -80, 190, thick=0.13, head=0.3,
                 mat="accent")


@model("sim_bearing")
def _sim_bearing():
    # a shaft lying in half a hole, pressing down on it
    ob = box_object("Half", 1.3, 2.1, 0.85, bevel=0)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=64, radius1=0.62,
                          radius2=0.62, depth=4)
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0),
                     matrix=Matrix.Rotation(math.radians(90), 3, "Y"))
    bmesh.ops.translate(bm, vec=(0, 0, 0.85), verts=bm.verts)
    boolean(ob, cutter("Bore", bm, "dark"))
    bevel_mod(ob, 0.025)
    cyl("Shaft", 0.54, 1.9, at=(-0.75, 0, 0.8), axis="X")
    arrow((0, 0, 2.7), (0, 0, 1.36), radius=0.16, head=0.32, mat="accent")


@model("sim_gravity")
def _sim_gravity():
    ball("Ball", 0.72, (0, 0, 2.1))
    arrow((0, 0, 1.5), (0, 0, 0.02), radius=0.17, head=0.34, mat="accent")
    floor(1.9, 1.9)


@model("sim_mesh")
def _sim_mesh():
    n, s = 3, 1.8
    box_object("Part", s, s, s, bevel=0)
    d, h = s / n, s / 2

    def lay(at):
        for i in range(n + 1):
            rod("L", at(i * d, 0), at(i * d, s), r=0.032)
            rod("L", at(0, i * d), at(s, i * d), r=0.032)
        for i in range(n):
            for j in range(n):
                a, b = ((i, j), (i + 1, j + 1)) if (i + j) % 2 \
                    else ((i + 1, j), (i, j + 1))
                rod("L", at(a[0] * d, a[1] * d), at(b[0] * d, b[1] * d),
                    r=0.026)
    lay(lambda u, v: (u - h, v - h, s))
    lay(lambda u, v: (h, u - h, v))
    lay(lambda u, v: (u - h, h, v))
    # one element drawn out in the accent
    bm = bmesh.new()
    k = [bm.verts.new(p) for p in ((h + 0.03, h - 2 * d, d),
                                   (h + 0.03, h - d, d),
                                   (h + 0.03, h - d, 2 * d))]
    bm.faces.new(k)
    mesh_object("One", bm, ["accent"])


@model("sim_glued")
def _sim_glued():
    box_object("Lower", 1.8, 1.8, 0.75)
    box_object("Upper", 1.8, 1.8, 0.75, (0, 0, 0.98))
    box_object("Glue", 1.92, 1.92, 0.24, (0, 0, 0.75), mat="accent",
               bevel=0.1)
    for p, r in (((0.94, -0.45, 0.72), 0.2), ((0.94, 0.3, 0.7), 0.16),
                 ((-0.3, 0.94, 0.7), 0.21), ((0.45, 0.94, 0.74), 0.15)):
        b = ball("Drip", r, p, mat="accent")
        b.scale = (1, 1, 1.0)


@model("sim_bolt")
def _sim_bolt():
    # two plates and the bolt that squeezes them
    box_object("Lower", 2.0, 2.0, 0.42)
    box_object("Upper", 2.0, 2.0, 0.42, (0, 0, 0.5))
    cyl("Washer", 0.72, 0.12, at=(0, 0, 0.92), mat="dark")
    head = cyl("Head", 0.62, 0.48, at=(0, 0, 1.04), mat="accent", segments=6,
               smooth=False)
    bevel_mod(head, 0.05)
    cyl("Shank", 0.3, 1.0, at=(0, 0, -1.35), mat="accent")
    nut = cyl("Nut", 0.55, 0.4, at=(0, 0, -0.95), mat="accent", segments=6,
              smooth=False)
    bevel_mod(nut, 0.05)


@model("sim_lands")
def _sim_lands():
    # a box coming down on its corner
    ob = box_object("Part", 1.15, 1.15, 1.15, (0, 0, -0.575))
    ob.rotation_euler = (math.radians(38), math.radians(-28),
                         math.radians(12))
    ob.location = (0, 0, 1.0)
    floor(2.3, 2.3)
    hollow("Ring", 0.62, 0.45, 0.06, at=(0.05, 0.05, 0.0), mat="accent")
    hollow("Ring 2", 0.98, 0.84, 0.05, at=(0.05, 0.05, 0.0), mat="accent")
    arrow((-0.75, 0.75, 2.4), (-0.75, 0.75, 1.2), radius=0.09, head=0.2)


@model("sim_wind")
def _sim_wind():
    # a sign in the wind
    box_object("Sign", 1.9, 0.2, 1.35, (0, 0.85, 0.75))
    rod("Post", (0, 0.85, 0.0), (0, 0.85, 0.75), r=0.12, mat="dark")
    floor(1.1, 0.9, 0.02).location = (0, 0.85, 0)
    for x, z, y0 in ((0.72, 1.0, -1.25), (0.1, 1.45, -1.6),
                     (0.72, 1.9, -1.1)):
        pts = [(x, y0 + 0.12 * k, z + 0.1 * math.sin(k * 0.95))
               for k in range(int((0.45 - y0) / 0.12))]
        stream(pts + [(x, 0.72, z)], r=0.11, head=0.2, mat="accent")


@model("sim_water")
def _sim_water():
    tints()
    # water behind a wall, the push growing with the depth
    box_object("Wall", 1.8, 0.34, 1.75, (0, 0.6, 0))
    floor(1.8, 2.6)
    box_object("Water", 1.76, 1.6, 1.4, (0, -0.38, 0.0), mat="water",
               bevel=0)
    for z, long in ((0.22, 1.1), (0.62, 0.75), (1.02, 0.42)):
        arrow((0.95, 0.4 - long, z), (0.95, 0.42, z), radius=0.09,
              head=0.15, mat="accent")


@model("sim_heat")
def _sim_heat():
    tints()
    box_object("Part", 1.9, 1.9, 0.55)
    for y in (-0.62, 0.0, 0.62):
        pts = [(-y * 0.0 + 0.0, y + 0.17 * math.sin(k * 0.42),
                0.62 + k * 0.085) for k in range(17)]
        stream(pts + [(0, y + 0.02, 2.4)], r=0.13, head=0.2, mat="red")


@model("sim_temperature")
def _sim_temperature():
    tints()
    cyl("Glass", 0.42, 2.0, at=(0, 0, 0.3), mat="glass")
    ball("Top", 0.42, (0, 0, 2.3), mat="glass")
    ball("Bulb", 0.72, (0, 0, 0), mat="red")
    cyl("Column", 0.22, 1.6, at=(0, 0, 0.3), mat="red")
    for z in (1.0, 1.45, 1.9):
        rod("Mark", (0.42, -0.36, z), (0.3, -0.85, z), r=0.06)


@model("sim_cooling")
def _sim_cooling():
    tints()
    box_object("Base", 1.9, 1.9, 0.3)
    for y in (-0.8, -0.4, 0.0, 0.4, 0.8):
        box_object("Fin", 1.9, 0.14, 0.85, (0, y, 0.28), bevel=0.02)
    for y in (-0.6, 0.2):
        pts = [(1.0 - 0.14 * k, y, 1.55 + 0.13 * math.sin(k * 0.75))
               for k in range(14)]
        stream([(1.75, y, 1.5)] + pts + [(-1.25, y, 1.6)], r=0.12, head=0.2,
               mat="blue")


# ------------------------------------------------------------------ air

def enclosure():
    # a box seen through, the air in at one side and out at the other
    edges_of_box(1.7, 2.0, 1.5, r=0.06)
    slab("Bottom", (0, 0, 0), (0, 0, 1), 1.7, 2.0, 0.05, mat="grey")
    box_object("Part", 0.8, 0.7, 0.42, (-0.15, 0, 0.03), mat="accent")
    way = [(0, -1.75 + 0.17 * k, 1.05 + 0.24 * math.sin(k * 0.62))
           for k in range(20)]
    stream(way + [(0, 2.1, 1.0)], r=0.2, head=0.3)


@model("airflow")
def _airflow():
    tints()
    enclosure()


@model("air_run")
def _air_run():
    tints()
    enclosure()
    play((0.3, 0.75, 0.45), 0.72)


@model("air_fan")
def _air_fan():
    tints()
    frame = box_object("Frame", 2.0, 2.0, 0.5, (0, 0, -0.25), bevel=0)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=64, radius1=0.9,
                          radius2=0.9, depth=3)
    tool = cutter("Bore", bm, "dark")
    boolean(frame, tool)
    bevel_mod(frame, 0.03)
    parts = [frame, tool]
    parts.append(cyl("Hub", 0.3, 0.42, at=(0, 0, -0.2), mat="accent"))
    for k in range(5):
        a0 = 2 * math.pi * k / 5

        def blade(u, v, a0=a0):
            r = 0.24 + 0.6 * u
            a = a0 + (v - 0.5) * 0.95 + 0.45 * u
            return (r * math.cos(a), r * math.sin(a), 0.3 * (v - 0.5))
        parts.append(surface("Blade", blade, 10, 10, mat="blue", t=0.06))
    turn = Matrix.Rotation(math.radians(38), 4, Vector((-1, 1, 0)))
    for p in parts:
        p.matrix_world = turn @ p.matrix_world


@model("air_vent")
def _air_vent():
    tints()
    plate = box_object("Plate", 0.24, 2.1, 1.9, bevel=0)
    for z in (0.32, 0.74, 1.16, 1.58):
        boolean(plate, cutter("Slot", bm_box(1.0, 1.5, 0.2, (0, 0, z - 0.1)),
                              "dark"))
    bevel_mod(plate, 0.025)
    for y in (-0.4, 0.4):
        arrow((0.1, y, 0.74 if y < 0 else 1.16),
              (1.5, y, 0.74 if y < 0 else 1.16), radius=0.13, head=0.22,
              mat="blue")


# --------------------------------------------------------------- motion

def swing(angle, mat_arm="grey", mat_bob="accent", long=1.9, r=0.42):
    a = math.radians(angle)
    end = (0, long * math.sin(a), 2.2 - long * math.cos(a))
    rod("Arm", (0, 0, 2.2), end, r=0.12, mat=mat_arm)
    ball("Bob", r, end, mat=mat_bob)
    return end


@model("motion")
def _motion():
    # a pendulum, where it was and where it is going
    box_object("Beam", 1.0, 1.4, 0.26, (0, 0, 2.3), mat="dark")
    cyl("Pin", 0.24, 0.7, at=(-0.2, 0, 2.2), mat="dark", axis="X")
    swing(-42, "ghost", "ghost", r=0.4)
    swing(-6, "ghost", "ghost", r=0.4)
    swing(38, r=0.5)


@model("free_mode")
def _free_mode():
    # a chain of links let go, on its way down
    box_object("Beam", 0.9, 0.9, 0.26, (0, -0.7, 2.5), mat="dark")
    p = [(0, -0.7, 2.4), (0, 0.2, 1.5), (0, 0.0, 0.2)]
    for a, b, m in zip(p, p[1:], ("grey", "accent")):
        rod("Link", a, b, r=0.24, mat=m)
        ball("End", 0.24, a, mat=m)
        ball("End", 0.24, b, mat=m)
    for a in p:
        cyl("Pin", 0.15, 0.6, at=(-0.2, a[1], a[2]), mat="dark", axis="X")
    arrow((0, 1.05, 2.3), (0, 1.05, 0.35), radius=0.15, head=0.32)


@model("mot_motor")
def _mot_motor():
    cyl("Body", 0.72, 1.35, at=(-1.2, 0, 0), axis="X")
    for a in range(0, 360, 45):
        t = math.radians(a)
        rod("Fin", (-1.05, 0.72 * math.cos(t), 0.72 * math.sin(t)),
            (0.0, 0.72 * math.cos(t), 0.72 * math.sin(t)), r=0.07)
    cyl("Face", 0.8, 0.16, at=(0.1, 0, 0), mat="dark", axis="X")
    cyl("Shaft", 0.2, 1.1, at=(0.2, 0, 0), mat="accent", axis="X")
    cyl("Foot", 0.01, 0.01, at=(0, 0, -0.7))
    way = [(0.95, 0.72 * math.cos(math.radians(a)),
            0.72 * math.sin(math.radians(a))) for a in range(-40, 205, 7)]
    stream(way[:-3] + [way[-1]], r=0.13, head=0.23, mat="accent")


@model("mot_pusher")
def _mot_pusher():
    cyl("Body", 0.52, 1.5, at=(0, -1.6, 0), axis="Y")
    cyl("Cap", 0.6, 0.2, at=(0, -0.2, 0), mat="dark", axis="Y")
    cyl("Cap", 0.6, 0.2, at=(0, -1.7, 0), mat="dark", axis="Y")
    cyl("Rod", 0.2, 0.75, at=(0, 0.0, 0), axis="Y")
    arrow((0, 0.6, 0), (0, 1.75, 0), radius=0.24, head=0.42, mat="accent")


@model("mot_spring")
def _mot_spring():
    box_object("Lower", 1.7, 1.7, 0.26, (0, 0, -0.26))
    box_object("Upper", 1.7, 1.7, 0.26, (0, 0, 1.95))
    pts = []
    for i in range(241):
        t = i / 240.0
        a = 2 * math.pi * 4 * t
        pts.append((0.6 * math.cos(a), 0.6 * math.sin(a), 0.1 + 1.75 * t))
    tube("Coil", pts, r=0.14, mat="accent")


@model("mot_let_go")
def _mot_let_go():
    # a padlock, open
    body = box_object("Body", 0.7, 1.7, 1.3, mat="accent", bevel=0.12)
    cyl("Key", 0.2, 0.06, at=(0.33, 0, 0.72), mat="dark", axis="X")
    box_object("Slot", 0.06, 0.15, 0.42, (0.36, 0, 0.3), mat="dark", bevel=0)
    pts = [(0, -0.55, 1.2), (0, -0.55, 1.95)]
    pts += [(0, -0.55 * math.cos(math.radians(a)),
             1.95 + 0.55 * math.sin(math.radians(a)))
            for a in range(10, 181, 10)]
    tube("Shackle", pts + [(0, 0.55, 1.75)], r=0.15, mat="grey")


@model("mot_world")
def _mot_world():
    # what is all round: the ground, and which way is down
    floor(2.5, 2.5)
    box_object("Part", 0.95, 0.95, 0.95, (0.35, -0.35, 0))
    arrow((-0.45, 0.65, 2.2), (-0.45, 0.65, 0.05), radius=0.16, head=0.34,
          mat="accent")


@model("mot_run")
def _mot_run():
    tints()
    _motion()
    play((0, 0.35, 0.75), 0.72)


# --------------------------------------------------------------- joints

@model("joint_rigid")
def _joint_rigid():
    box_object("Foot", 1.9, 1.9, 0.42)
    box_object("Post", 1.9, 0.5, 1.6, (0, -0.7, 0.42), mat="accent")
    box_object("Flange", 1.9, 0.5, 0.26, (0, -0.2, 0.42), mat="accent")
    for x in (-0.55, 0.55):
        head = cyl("Bolt", 0.2, 0.2, at=(x, -0.13, 0.68), mat="dark",
                   segments=6, smooth=False)


@model("joint_hinge")
def _joint_hinge():
    box_object("Leaf", 2.0, 1.4, 0.2, (0, 0.85, -0.1))
    flap = box_object("Flap", 2.0, 1.4, 0.2, (0, 0.85, -0.1), mat="accent")
    flap.rotation_euler = (math.radians(112), 0, 0)
    for k in range(5):
        cyl("Knuckle", 0.24, 0.38, at=(-1.0 + 0.405 * k, 0, 0),
            mat="grey" if k % 2 == 0 else "accent", axis="X")
    way = [(1.05, 1.15 * math.cos(math.radians(a)),
            1.15 * math.sin(math.radians(a))) for a in range(14, 98, 6)]
    stream(way[:-3] + [way[-1]], r=0.1, head=0.21, mat="dark")


@model("joint_slider")
def _joint_slider():
    box_object("Rail", 0.7, 3.0, 0.42)
    box_object("Foot", 1.3, 3.0, 0.16, (0, 0, -0.16))
    box_object("Carriage", 1.3, 1.1, 0.7, (0, 0, 0.18), mat="accent")
    for w in (1, -1):
        arrow((0, 0.1 * w, 1.55), (0, 1.35 * w, 1.55), radius=0.13,
              head=0.25)


@model("joint_cylinder")
def _joint_cylinder():
    cyl("Shaft", 0.34, 3.0, at=(0, -1.5, 0), axis="Y")
    sl = cyl("Sleeve", 0.68, 1.15, at=(0, -0.75, 0), mat="accent", axis="Y")
    arrow((0, 0.55, 0.62), (0, 1.55, 0.62), radius=0.1, head=0.2)
    way = [(1.02 * math.cos(math.radians(a)), -0.2,
            1.02 * math.sin(math.radians(a))) for a in range(-25, 150, 7)]
    stream(way[:-3] + [way[-1]], r=0.1, head=0.21, mat="dark")


@model("joint_planar")
def _joint_planar():
    box_object("Plate", 3.0, 3.0, 0.3, (0, 0, -0.3))
    box_object("Part", 1.0, 1.0, 0.8, mat="accent")
    for x, y in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        arrow((0.5 * x, 0.5 * y, 0.22), (1.42 * x, 1.42 * y, 0.22),
              radius=0.12, head=0.2)


@model("joint_ball")
def _joint_ball():
    cup = cyl("Cup", 0.95, 0.85)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=48, v_segments=24, radius=0.78)
    bmesh.ops.translate(bm, vec=(0, 0, 0.95), verts=bm.verts)
    boolean(cup, cutter("Seat", bm, "dark"))
    ball("Ball", 0.72, (0, 0, 0.95), mat="accent")
    rod("Stem", (0, 0, 0.95), (0, 0.85, 2.45), r=0.2, mat="accent")
    curved_arrow((0, 0, 2.05), 0.75, 120, 330, thick=0.08, head=0.19)


@model("copy_components")
def _copy_components():
    def pair(y, x):
        box_object("Base", 1.0, 1.0, 0.45, (x, y, 0))
        cyl("Pin", 0.27, 0.75, at=(x, y, 0.45), mat="accent")
    pair(-0.9, 0.0)
    pair(0.9, 0.0)
    way = [(0, 0.8 * math.cos(math.radians(a)),
            1.3 + 0.62 * math.sin(math.radians(a)))
           for a in range(165, 5, -8)]
    stream(way[:-2] + [(0, 0.9, 1.22)], r=0.1, head=0.22, mat="dark")


# ------------------------------------------------------------- surfaces

def wave(x, y):
    """The one shape every surface icon is cut from."""
    # leaning towards the viewer, or it is only a line at 20 pixels
    return (0.8 * x, y, 0.3 * math.sin(y * 1.9) - 0.85 * x)


def sheet_on(u0, u1, v0, v1, mat="accent", name="Sheet", t=0.06):
    return surface(name, lambda u, v: wave(u, v), mat=mat, us=(u0, u1),
                   vs=(v0, v1), t=t)


@model("surface_extend")
def _surface_extend():
    sheet_on(-1, 1, -1.5, 0.3)
    sheet_on(-1, 1, 0.33, 1.4, mat="ghost")
    z = wave(0, 0.5)[2] + 0.35
    arrow((0.25, 0.1, z), (0.25, 1.65, z), radius=0.14, head=0.28)


@model("surface_trim")
def _surface_trim():
    sheet_on(-1, 1, -1.5, 0.15)
    sheet_on(-1, 1, 0.24, 1.4, mat="ghost")
    knife = box_object("Knife", 2.0, 0.09, 2.5, (0, 0.19, -1.15),
                       mat="dark", bevel=0)


@model("surface_patch")
def _surface_patch():
    # an open pipe end closed over by a domed sheet
    hollow("Pipe", 1.0, 0.88, 0.95)

    def dome(u, v):
        r, a = 0.96 * u, 2 * math.pi * v
        return (r * math.cos(a), r * math.sin(a), 0.97 + 0.42 * (1 - u * u))
    surface("Patch", dome, 16, 64, us=(0.001, 1))


@model("surface_ruled")
def _surface_ruled():
    # a sheet drawn straight from one curve to the other
    n = 40

    def one(v):
        return (0.75, -1.4 + 2.8 * v, -0.75 + 0.35 * math.sin(v * 6.3))

    def two(v):
        return (-0.75, -1.4 + 2.8 * v, 0.85 - 0.35 * math.sin(v * 6.3))

    def between(u, v):
        return tuple(Vector(one(v)).lerp(Vector(two(v)), u))
    surface("Ruled", between)
    tube("One", [one(k / n) for k in range(n + 1)], r=0.1, mat="dark")
    tube("Two", [two(k / n) for k in range(n + 1)], r=0.1, mat="dark")


@model("surface_stitch")
def _surface_stitch():
    sheet_on(-1, 1, -1.4, -0.03)
    sheet_on(-1, 1, 0.03, 1.4, mat="grey")
    for u in (-0.72, -0.24, 0.24, 0.72):
        a, m, b = wave(u, -0.36), wave(u, 0.0), wave(u, 0.36)
        out = Vector((0.73, 0, 0.69)) * 0.1
        tube("Stitch", [Vector(a) - out, Vector(a) + out, Vector(m) + out,
                        Vector(b) + out, Vector(b) - out], r=0.085,
             mat="dark")


@model("surface_thicken")
def _surface_thicken():
    sheet_on(-1, 1, -1.3, 1.3, mat="grey", t=0.5)
    out = Vector((0.73, 0, 0.69))

    def skin(u, v):
        return tuple(Vector(wave(u, v)) + out * 0.29)
    surface("Skin", skin, us=(-1, 1), vs=(-1.3, 1.3), t=0.09)
    at = Vector(wave(0, 0.0)) + out * 0.3
    arrow(at, at + Vector((0, 0, 1.45)), radius=0.14, head=0.28)


@model("surface_open")
def _surface_open():
    # a face taken off a solid: what is left is open
    m_shell()
    lid = box_object("Face", 1.8, 1.8, 0.07, (0, 0, 0), mat="accent",
                     bevel=0)
    lid.rotation_euler = (math.radians(-14), math.radians(-10), 0)
    lid.location = (0, 0, 2.0)
    arrow((0.98, 0.98, 1.0), (0.98, 0.98, 1.95), radius=0.08, head=0.19)


@model("surface_sculpt")
def _surface_sculpt():
    # sheets that close round a space, and the solid they make
    box_object("Solid", 1.5, 1.5, 1.05, (0, 0, 0.2))

    def top(u, v):
        return (u, v, 1.42 + 0.22 * math.sin(v * 2.0))
    surface("Top", top, us=(-1.1, 1.1), vs=(-1.1, 1.1))
    box_object("Side", 0.07, 2.2, 1.5, (1.12, 0, 0), mat="plane", bevel=0)
    box_object("Side 2", 2.2, 0.07, 1.5, (0, 1.12, 0), mat="plane", bevel=0)


@model("replace_face")
def _replace_face():
    # a flat top giving way to a waved one
    pts = [(-1.0, 0.0), (1.0, 0.0)] + [
        (1.0 - 2.0 * k / 60, 0.95 + 0.2 * math.sin(math.pi * 3 * k / 60))
        for k in range(61)]
    ob = prism("Block", pts, 1.8, mats_=("grey", "accent"))
    for p in ob.data.polygons:
        if p.normal.y > 0.2 and p.center.y > 0.4:
            p.material_index = 1
            p.use_smooth = True
    ob.rotation_euler = (math.radians(90), 0, math.radians(90))
    ob.location = (-0.9, 0, 0)
    slab("Was", (0, 0, 2.05), (0, 0, 1), 1.8, 2.0, 0.06, mat="plane")


@model("repair_body")
def _repair_body():
    box_object("Part", 1.8, 1.8, 1.3)
    for turn in (45, -45):
        strip = box_object("Plaster", 0.5, 2.1, 0.09, (0, 0, 0),
                           mat="accent", bevel=0.03)
        strip.rotation_euler = (0, 0, math.radians(turn))
        strip.location = (0, 0, 1.3 + (0.03 if turn > 0 else 0.0))
    box_object("Pad", 0.5, 0.5, 0.05, (0, 0, 1.41), mat="grey").rotation_euler\
        = (0, 0, math.radians(45))
