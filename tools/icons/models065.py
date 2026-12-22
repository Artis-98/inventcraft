# 0.6.5's 3D icons, run inside render3d.py after models060.py, so its
# helpers (screw, hollow, prism, place) are to hand.


@model("bolt_to_slot")
def _bolt_to_slot():
    # a rail with one bold T slot, a plate across it, the screw into the
    # slot: all four slots of a real profile only blur at 20 pixels
    rail = box_object("Rail", 1.9, 2.5, 1.35, bevel=0)
    boolean(rail, cutter("Neck", bm_box(0.5, 3.0, 0.6, (0, 0, 1.0)),
                         "dark"))
    boolean(rail, cutter("Slot", bm_box(1.2, 3.0, 0.42, (0, 0, 0.62)),
                         "dark"))
    bevel_mod(rail, 0.025)
    box_object("Plate", 1.9, 1.2, 0.3, (0, 0.55, 1.36))
    screw("Screw", (0, 0.55, 1.66), d=0.4, length=0.8, head=0.95, k=0.5)


@model("heat_set_insert")
def _heat_set_insert():
    # a knurled brass insert going down into its hole in a printed boss
    ob = cyl("Boss", 1.05, 1.0, segments=96)
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, segments=64, radius1=0.5,
                          radius2=0.5, depth=1.6)
    bmesh.ops.translate(bm, vec=(0, 0, 1.0), verts=bm.verts)
    boolean(ob, cutter("Bore", bm, "dark"))
    for z in (1.35, 1.92):
        # two bands of teeth with a waist between them
        n, pts = 18, []
        for k in range(n):
            for da, r in ((0.0, 0.6), (0.5, 0.6), (0.5, 0.5), (1.0, 0.5)):
                a = 2 * math.pi * (k + da) / n
                pts.append((math.cos(a) * r, math.sin(a) * r))
        band = prism("Band %g" % z, pts, 0.42, mats_=("accent",))
        band.location = (0, 0, z)
        bm = bmesh.new()
        bmesh.ops.create_cone(bm, cap_ends=True, segments=48, radius1=0.29,
                              radius2=0.29, depth=6)
        boolean(band, cutter("Thread %g" % z, bm, "dark"))
    hollow("Waist", 0.46, 0.29, 0.2, at=(0, 0, 1.75), mat="accent")


@model("adjust_look")
def _adjust_look():
    # a ball, half smooth and half pebbled: its texture and bump set
    ball("Ball", 1.0, mat="grey")
    golden = math.pi * (3 - math.sqrt(5))
    for k in range(96):
        z = 1 - 2 * (k + 0.5) / 96
        r = math.sqrt(1 - z * z)
        x, y = r * math.cos(k * golden), r * math.sin(k * golden)
        if x - y * 0.25 > 0.08:
            ball("Pebble %d" % k, 0.17, at=(x, y, z), mat="accent")


def lathe(name, profile, mat, segments=96):
    """A (radius, height) profile turned about Z, smooth, its sharp
    corners kept."""
    bm = bmesh.new()
    rings = [[bm.verts.new((r * math.cos(2 * math.pi * k / segments),
                            r * math.sin(2 * math.pi * k / segments), z))
              for k in range(segments)] for r, z in profile]
    for low, high in zip(rings, rings[1:]):
        for k in range(segments):
            n = (k + 1) % segments
            bm.faces.new((low[k], low[n], high[n], high[k]))
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    ob = mesh_object(name, bm, [mat])
    for p in ob.data.polygons:
        p.use_smooth = len(p.vertices) == 4
    return ob


def rounded(points, r=0.05, steps=6):
    """A profile with its corners rounded off, the ends left alone."""
    out = [points[0]]
    for a, b, c in zip(points, points[1:], points[2:]):
        va, vc = Vector(a) - Vector(b), Vector(c) - Vector(b)
        cut = min(r, va.length * 0.45, vc.length * 0.45)
        p0 = Vector(b) + va.normalized() * cut
        p2 = Vector(b) + vc.normalized() * cut
        for i in range(steps + 1):
            t = i / steps
            q = p0.lerp(Vector(b), t).lerp(Vector(b).lerp(p2, t), t)
            out.append((q.x, q.y))
    return out + [points[-1]]


@model("spacemouse")
def _spacemouse():
    # the real thing: a heavy steel base with a button on each flank, a
    # lit ring, and the black rubber cap, waisted where the fingers go.  The
    # ring is lit in the copper, so the app turns it to its accent
    MATS["steel"] = material("Steel", "#b4bbc4", metallic=0.85,
                             roughness=0.3)
    MATS["rubber"] = material("Rubber", "#262a30", roughness=0.5, coat=0.2)
    MATS["button"] = material("Button", "#3a4048", roughness=0.4, coat=0.3)
    glow = material("Glow", ACCENT, roughness=0.4)
    bsdf = glow.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Emission Color"].default_value = lin("#e0a01a")
    bsdf.inputs["Emission Strength"].default_value = 1.3
    MATS["glow"] = glow
    lathe("Base", rounded([(1.1, 0.0), (1.16, 0.05), (1.14, 0.4),
                           (0.96, 0.72), (0.74, 0.76)], 0.08), "steel")
    lathe("Light", [(0.76, 0.74), (0.76, 0.84), (0.7, 0.85)], "glow")
    lathe("Cap", rounded([(0.66, 0.84), (0.62, 0.96), (0.6, 1.1),
                          (0.78, 1.32), (0.8, 1.56), (0.66, 1.7),
                          (0.5, 1.68), (0.3, 1.66)], 0.1), "rubber")
    for side in (1, -1):
        b = ball("Button %d" % side, 1.0, mat="button")
        b.scale = (0.32, 0.1, 0.19)
        a = math.radians(45 + side * 62)
        place(b, at=(1.1 * math.cos(a), 1.1 * math.sin(a), 0.42),
              rot=(0, 0, math.degrees(a) + 90))
