"""3D milling on a test part, with pictures: the toolpaths and the
simulated block after each operation.

    python tools/cam3d_demo.py [out_folder]

A development tool: it draws with matplotlib, which InventCraft itself does
not ship.
"""

from __future__ import annotations

import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import numpy as np  # noqa: E402

from inventcraft.core import cam3d  # noqa: E402


def demo_part():
    """A small mould core: a sculpted top with a hump and ripples, a
    filleted boss standing out of it and a rounded slot sunk into it."""
    import math
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                    BRepBuilderAPI_MakeWire)
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet
    from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox,
                                 BRepPrimAPI_MakeCylinder,
                                 )
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.GeomAPI import GeomAPI_PointsToBSpline
    from OCP.TColgp import TColgp_Array1OfPnt
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def top(x, y):
        hump = 9.0 * math.exp(-((x - 38) ** 2 / 500.0
                                + (y - 36) ** 2 / 260.0))
        ripple = 1.6 * math.sin(x / 6.5) * math.cos(y / 8.0)
        return 12.0 + hump + ripple

    # lofted through cross sections, each a curve over the top and
    # straight lines round the bottom
    loft = BRepOffsetAPI_ThruSections(True, False, 1e-6)
    for i in range(21):
        x = 100.0 * i / 20
        row = TColgp_Array1OfPnt(1, 29)
        for j in range(29):
            y = 70.0 * j / 28
            row.SetValue(j + 1, gp_Pnt(x, y, top(x, y)))
        curve = GeomAPI_PointsToBSpline(row).Curve()
        wire = BRepBuilderAPI_MakeWire()
        wire.Add(BRepBuilderAPI_MakeEdge(curve).Edge())
        corners = [gp_Pnt(x, 70, top(x, 70)), gp_Pnt(x, 70, 0),
                   gp_Pnt(x, 0, 0), gp_Pnt(x, 0, top(x, 0))]
        for p0, p1 in zip(corners, corners[1:]):
            wire.Add(BRepBuilderAPI_MakeEdge(p0, p1).Edge())
        loft.AddWire(wire.Wire())
    loft.Build()
    body = loft.Shape()
    boss = BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(82, 18, 0), gp_Dir(0, 0, 1)), 8, 27).Shape()
    body = BRepAlgoAPI_Fuse(body, boss).Shape()
    fillet = BRepFilletAPI_MakeFillet(body)
    explorer = TopExp_Explorer(body, TopAbs_EDGE)
    while explorer.More():
        edge = TopoDS.Edge_s(explorer.Current())
        explorer.Next()
        box = Bnd_Box()
        BRepBndLib.Add_s(edge, box)
        if box.Get()[2] > 26.9:                 # the boss's top rim
            fillet.Add(3.5, edge)
    body = fillet.Shape()
    for cx in (70.0, 86.0):
        hole = BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(cx, 54, 5), gp_Dir(0, 0, 1)), 6.5, 30).Shape()
        body = BRepAlgoAPI_Cut(body, hole).Shape()
    slot = BRepPrimAPI_MakeBox(gp_Pnt(70, 47.5, 5), 16, 13, 30).Shape()
    body = BRepAlgoAPI_Cut(body, slot).Shape()
    # underneath, for the second setup: a round recess and a channel
    recess = BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(36, 35, -1), gp_Dir(0, 0, 1)), 16, 7).Shape()
    body = BRepAlgoAPI_Cut(body, recess).Shape()
    channel = BRepPrimAPI_MakeBox(gp_Pnt(50, 29, -1), 44, 12, 5).Shape()
    body = BRepAlgoAPI_Cut(body, channel).Shape()
    return body


def shaded(Z: np.ndarray, colour=(0.72, 0.75, 0.80)) -> np.ndarray:
    from matplotlib.colors import LightSource
    light = LightSource(azdeg=300, altdeg=40)
    rgb = np.ones(Z.shape + (3,)) * np.array(colour)
    filled = np.where(np.isfinite(Z), Z, np.nanmin(Z))
    return light.shade_rgb(rgb, filled, vert_exag=6.0, blend_mode="overlay",
                           fraction=1.0)


def iso(ax, grid: cam3d.Grid, Z: np.ndarray, colour, stride: int = 1,
        alpha: float = 1.0) -> None:
    X, Y = np.meshgrid(grid.xs(), grid.ys())
    face = shaded(Z, colour)
    Zm = np.ma.masked_invalid(Z)
    ax.plot_surface(X, Y, Zm, facecolors=face, rstride=stride,
                    cstride=stride, linewidth=0, antialiased=False,
                    shade=False, alpha=alpha)


def frame(ax, grid, stock: cam3d.Stock, title: str) -> None:
    ax.set_box_aspect((stock.xmax - stock.xmin, stock.ymax - stock.ymin,
                       (stock.zmax - stock.zmin) * 1.0))
    ax.set_xlim(stock.xmin, stock.xmax)
    ax.set_ylim(stock.ymin, stock.ymax)
    ax.set_zlim(stock.zmin, stock.zmax)
    ax.view_init(elev=34, azim=-60)
    ax.set_axis_off()
    ax.set_title(title, fontsize=13, pad=0)


def crop(grid: cam3d.Grid, Z: np.ndarray, stock: cam3d.Stock, pad=0.0):
    xs, ys = grid.xs(), grid.ys()
    ci = (xs >= stock.xmin - pad) & (xs <= stock.xmax + pad)
    cj = (ys >= stock.ymin - pad) & (ys <= stock.ymax + pad)
    g = cam3d.Grid(xs[ci][0], ys[cj][0], grid.res, int(ci.sum()),
                   int(cj.sum()))
    return g, Z[np.ix_(cj, ci)]


def main(out: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    os.makedirs(out, exist_ok=True)
    began = time.perf_counter()
    part = demo_part()
    tris = cam3d.triangles(part, 0.01)
    print("mesh: %d triangles in %.2f s" % (len(tris),
                                            time.perf_counter() - began))
    stock = cam3d.Stock.around(tris, side=4.0, top=2.0)
    rough_tool = cam3d.Tool("flat", 8.0, number=1)
    finish_tool = cam3d.Tool("ball", 4.0, number=2)
    job = cam3d.MillJob(stock, [
        cam3d.Operation("roughing", rough_tool, stepover=3.5, stepdown=2.5,
                        allowance=0.4, feed=1500, plunge=400,
                        spindle=16000),
        cam3d.Operation("waterline", finish_tool, stepdown=0.4,
                        feed=1200, plunge=400, spindle=20000, steep=50),
        cam3d.Operation("raster", finish_tool, stepover=0.4, feed=1800,
                        plunge=400, spindle=20000, angle=0),
    ], resolution=0.15)
    result = cam3d.run(job, tris)
    print("grid %d x %d at %.2f mm; toolpaths in %.2f s"
          % (result.grid.nx, result.grid.ny, result.grid.res,
             result.seconds))
    for path in result.toolpaths:
        print("  %-34s %6.0f mm cut, %5.1f min, made in %.2f s"
              % (path.operation.label(), path.cutting_length(),
                 path.machining_minutes(), path.seconds))
    code = cam3d.gcode(result, stock, title="Mould core")
    with open(os.path.join(out, "mould-core.nc"), "w") as f:
        f.write(code)
    print("G-code: %d lines" % code.count("\n"))

    stages = []
    for n in range(1, len(result.toolpaths) + 1):
        t = time.perf_counter()
        stages.append(cam3d.simulate(result, stock, n))
        print("simulated %d in %.2f s" % (n, time.perf_counter() - t))

    # gouge check: nothing cut below the part
    H = result.part
    worst = np.nanmax(np.where(np.isfinite(stages[-1]), H - stages[-1],
                               -np.inf))
    print("deepest cut into the part: %.4f mm" % max(worst, 0.0))

    grid = result.grid
    gpart, Hc = crop(grid, H, stock)

    # 1: the part and the roughing paths
    colours = ("#1f6fd1", "#d1641f", "#1f9d55")
    for n, path in enumerate(result.toolpaths):
        fig = plt.figure(figsize=(11, 8), dpi=110)
        ax = fig.add_subplot(projection="3d")
        iso(ax, gpart, Hc, (0.80, 0.82, 0.86), stride=3, alpha=0.55)
        for kind, pts in path.moves:
            if kind == "rapid":
                ax.plot(pts[:, 0], pts[:, 1], pts[:, 2], color="#d33",
                        lw=0.4, ls=(0, (2, 2)), alpha=0.5)
            else:
                ax.plot(pts[:, 0], pts[:, 1], pts[:, 2], color=colours[n],
                        lw=0.5 if path.operation.kind == "raster" else 0.8)
        frame(ax, gpart, stock, "%d. %s: %.0f m of cut, about %.0f min"
              % (n + 1, path.operation.label(),
                 path.cutting_length() / 1000, path.machining_minutes()))
        fig.savefig(os.path.join(out, "%d-%s-paths.png"
                                 % (n + 1, path.operation.kind)),
                    bbox_inches="tight")
        plt.close(fig)

    # 2: the block after each operation
    names = ["after roughing", "after waterline", "after raster finish"]
    for n, S in enumerate(stages):
        g, Sc = crop(grid, S, stock)
        fig = plt.figure(figsize=(11, 8), dpi=110)
        ax = fig.add_subplot(projection="3d")
        iso(ax, g, Sc, (0.78, 0.66, 0.50), stride=1)
        frame(ax, g, stock, "Simulated block, " + names[n])
        fig.savefig(os.path.join(out, "%d-stock-%s.png"
                                 % (n + 1, names[n].split()[-1])),
                    bbox_inches="tight")
        plt.close(fig)
    # 3: all on one sheet
    fig = plt.figure(figsize=(16, 12), dpi=100)
    panels = [("The part (a mould core)", Hc, gpart, (0.80, 0.82, 0.86)),
              ("Roughing: 8 mm flat end mill", None, gpart, None),
              ("Simulated block after roughing",) + crop(grid, stages[0],
                                                         stock)[::-1]
              + ((0.78, 0.66, 0.50),),
              ("After waterline and raster finish, 4 mm ball",)
              + crop(grid, stages[-1], stock)[::-1]
              + ((0.78, 0.66, 0.50),)]
    for n, (title, Z, g, colour) in enumerate(panels):
        ax = fig.add_subplot(2, 2, n + 1, projection="3d")
        if Z is None:
            iso(ax, gpart, Hc, (0.80, 0.82, 0.86), stride=3, alpha=0.5)
            for kind, pts in result.toolpaths[0].moves:
                if kind != "rapid":
                    ax.plot(pts[:, 0], pts[:, 1], pts[:, 2],
                            color=colours[0], lw=0.6)
        else:
            iso(ax, g, Z, colour, stride=2)
        frame(ax, g, stock, title)
    fig.subplots_adjust(wspace=0, hspace=0.02, left=0, right=1, top=0.96,
                        bottom=0)
    fig.savefig(os.path.join(out, "0-overview.png"), bbox_inches="tight")
    plt.close(fig)
    # 4: flipped over, the second setup works the underside
    under = cam3d.MillJob(stock, [
        cam3d.Operation("roughing", rough_tool, stepover=3.5, stepdown=2.0,
                        allowance=0.3, feed=1500, plunge=400),
        cam3d.Operation("raster", finish_tool, stepover=0.4, feed=1800,
                        plunge=400, angle=90),
    ], resolution=0.15, side="bottom", name="Setup 2, flipped")
    flipped = cam3d.run(under, tris)
    with open(os.path.join(out, "mould-core-setup2.nc"), "w") as f:
        f.write(cam3d.gcode(flipped, title="Mould core"))
    S2 = cam3d.simulate(flipped)
    turned = flipped.stock
    g2, S2c = crop(flipped.grid, S2, turned)
    fig = plt.figure(figsize=(16, 6.5), dpi=100)
    ax = fig.add_subplot(1, 2, 1, projection="3d")
    g2h, H2c = crop(flipped.grid, flipped.part, turned)
    iso(ax, g2h, H2c, (0.80, 0.82, 0.86), stride=3, alpha=0.5)
    for kind, pts in flipped.toolpaths[0].moves:
        if kind != "rapid":
            ax.plot(pts[:, 0], pts[:, 1], pts[:, 2], color=colours[0],
                    lw=0.6)
    frame(ax, g2h, turned, "Setup 2: flipped over, roughing the underside")
    ax = fig.add_subplot(1, 2, 2, projection="3d")
    iso(ax, g2, S2c, (0.78, 0.66, 0.50), stride=2)
    frame(ax, g2, turned, "Setup 2 finished: the recess and the channel")
    fig.subplots_adjust(wspace=0, left=0, right=1, top=0.94, bottom=0)
    fig.savefig(os.path.join(out, "4-setup2-flipped.png"),
                bbox_inches="tight")
    plt.close(fig)
    for path in flipped.toolpaths:
        print("  setup 2: %-24s %6.0f mm cut, %5.1f min"
              % (path.operation.label(), path.cutting_length(),
                 path.machining_minutes()))
    print("pictures in", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        HERE, "..", "build", "cam3d-demo"))
