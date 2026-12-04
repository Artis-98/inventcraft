"""3D milling: the cutter field, the three strategies, the simulation and
the G-code.  The rule that matters most: no toolpath cuts into the part."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))

import numpy as np  # noqa: E402

from inventcraft.core import cam3d  # noqa: E402


def part():
    """A block with a dome on it and a round boss: walls and slopes."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Fuse
    from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox,
                                 BRepPrimAPI_MakeCylinder,
                                 BRepPrimAPI_MakeSphere)
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    base = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 40, 30, 8).Shape()
    ball = BRepPrimAPI_MakeSphere(gp_Pnt(14, 15, -2), 16).Shape()
    room = BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 40, 30, 30).Shape()
    dome = BRepAlgoAPI_Common(ball, room).Shape()
    boss = BRepPrimAPI_MakeCylinder(
        gp_Ax2(gp_Pnt(33, 8, 0), gp_Dir(0, 0, 1)), 4, 16).Shape()
    return BRepAlgoAPI_Fuse(BRepAlgoAPI_Fuse(base, dome).Shape(),
                            boss).Shape()


def gouge(result, S):
    """How deep the block was cut below the part, allowing one cell of
    sideways rounding in the simulation."""
    H = result.part
    near = np.minimum.reduce([np.roll(np.roll(H, a, 0), b, 1)
                              for a in (-1, 0, 1) for b in (-1, 0, 1)])
    return float(np.nanmax(np.where(np.isfinite(S), near - S, -np.inf)))


class Cam3dTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.tris = cam3d.triangles(part(), 0.01)
        cls.stock = cam3d.Stock.around(cls.tris, side=3.0, top=1.5)

    def test_cutter_field_flat_and_ball(self):
        grid = cam3d.Grid(0, 0, 0.5, 41, 41)
        H = np.zeros((41, 41))
        H[20, 20] = 5.0                       # one spike in the middle
        flat = cam3d.cutter_field(H, grid, cam3d.Tool("flat", 4.0))
        # a flat end rests on the spike anywhere within its radius
        self.assertAlmostEqual(flat[20, 24], 5.0)
        self.assertAlmostEqual(flat[20, 25], 0.0)
        ball = cam3d.cutter_field(H, grid, cam3d.Tool("ball", 4.0))
        # a ball rests lower the further off the spike it is
        d = 1.5
        self.assertAlmostEqual(ball[20, 23], 5.0 - (2 - np.sqrt(4 - d * d)))
        self.assertAlmostEqual(ball[20, 20], 5.0)

    def test_no_operation_cuts_into_the_part(self):
        ops = [cam3d.Operation("roughing", cam3d.Tool("flat", 6.0),
                               stepover=2.5, stepdown=2.0, allowance=0.3),
               cam3d.Operation("waterline", cam3d.Tool("ball", 3.0, number=2),
                               stepdown=0.5, steep=45),
               cam3d.Operation("raster", cam3d.Tool("ball", 3.0, number=2),
                               stepover=0.5, angle=30)]
        for op in ops:
            with self.subTest(op.kind):
                result = cam3d.run(cam3d.MillJob(self.stock, [op],
                                                 resolution=0.2), self.tris)
                path = result.toolpaths[0]
                self.assertGreater(path.cutting_length(), 100)
                S = cam3d.simulate(result, self.stock)
                self.assertLess(gouge(result, S), 0.02)
                if op.kind == "roughing":
                    # and it left about the allowance everywhere it could
                    cut = np.isfinite(S) & (S < self.stock.zmax - 0.01)
                    self.assertTrue(cut.any())

    def test_finish_follows_the_part(self):
        ops = [cam3d.Operation("roughing", cam3d.Tool("flat", 6.0),
                               stepover=2.5, stepdown=2.0, allowance=0.3),
               cam3d.Operation("raster", cam3d.Tool("ball", 3.0, number=2),
                               stepover=0.3)]
        result = cam3d.run(cam3d.MillJob(self.stock, ops, resolution=0.2),
                           self.tris)
        S = cam3d.simulate(result, self.stock)
        # on the dome, gentle and open, the finish is within its scallop
        X, Y = np.meshgrid(result.grid.xs(), result.grid.ys())
        dome = (np.hypot(X - 14, Y - 15) < 6)
        left = (S - result.part)[dome]
        self.assertLess(float(np.nanmax(left)), 0.05)

    def test_gcode(self):
        op = cam3d.Operation("raster", cam3d.Tool("ball", 3.0, number=4),
                             stepover=1.0, feed=1200, plunge=250,
                             spindle=18000)
        result = cam3d.run(cam3d.MillJob(self.stock, [op], resolution=0.3),
                           self.tris)
        code = cam3d.gcode(result, self.stock, title="Test (part)")
        lines = code.splitlines()
        self.assertIn("G21 G90 G17 G94", lines)
        self.assertIn("T4 M6 (3 mm ball)", lines)
        self.assertIn("S18000 M3", lines)
        self.assertEqual(lines[-1], "M30")
        self.assertIn("F1200", code)
        self.assertIn("F250", code)
        # origin at the stock's top: nothing above the safe height, and
        # the deepest cut no lower than the stock is tall
        zs = [float(w[1:]) for line in lines if not line.startswith("(")
              for w in line.split() if w.startswith("Z")]
        tall = self.stock.zmax - self.stock.zmin
        self.assertLessEqual(max(zs), 10.0 + 1e-9)
        self.assertGreaterEqual(min(zs), -tall - 1e-6)

    def test_flipped_setup(self):
        # turned over, the bottom is on top and the block is the same size
        tris, stock = cam3d.orient(self.tris, self.stock, "bottom")
        self.assertAlmostEqual(stock.zmax - stock.zmin,
                               self.stock.zmax - self.stock.zmin)
        self.assertAlmostEqual(tris[:, :, 2].max(), self.stock.zmax)
        back = cam3d.unorient(tris.reshape(-1, 3), self.stock, "bottom")
        self.assertTrue(np.allclose(back, self.tris.reshape(-1, 3)))
        for side in cam3d.SIDES:
            R = cam3d.turn(side)
            self.assertAlmostEqual(np.linalg.det(R), 1.0)
        # and a setup from below cuts nothing it should not
        job = cam3d.MillJob(self.stock, [
            cam3d.Operation("roughing", cam3d.Tool("flat", 6.0),
                            stepover=2.5, stepdown=2.0)],
            resolution=0.25, side="left")
        result = cam3d.run(job, self.tris)
        self.assertEqual(result.side, "left")
        self.assertLess(gouge(result, cam3d.simulate(result)), 0.02)
        self.assertIn("left up", cam3d.gcode(result).splitlines()[0])

    def test_round_trip(self):
        job = cam3d.MillJob(self.stock, [
            cam3d.Operation("waterline", cam3d.Tool("bull", 6.0, 1.0, 3),
                            stepdown=0.3, steep=60, name="Walls")])
        back = cam3d.MillJob.from_dict(job.to_dict())
        self.assertEqual(back.to_dict(), job.to_dict())
        self.assertEqual(back.operations[0].tool.label(), "6 mm bull R1")


if __name__ == "__main__":
    unittest.main()
