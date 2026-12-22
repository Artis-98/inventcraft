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
