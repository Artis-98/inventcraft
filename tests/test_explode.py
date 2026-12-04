"""Exploded views (core/explode.py): moves, steps as an instruction sheet
counts them, what is carried along, trails, and keeping them in the file."""

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))

import numpy as np  # noqa: E402

from inventcraft.core import explode  # noqa: E402
from inventcraft.core.explode import ExplodedView, Move  # noqa: E402


class ExplodeTest(unittest.TestCase):

    def view(self):
        # 1 is the base; 2 a bracket in step 1, taking its bolt 3 along;
        # the bolt goes in in step 2
        v = ExplodedView("Exploded")
        v.add(Move(step=1, occurrences=[2], carry=[3],
                   direction=[0, 0, 1], distance=100))
        v.add(Move(step=2, occurrences=[3], direction=[1, 0, 0],
                   distance=30))
        return v

    def test_later_steps_have_not_happened_yet(self):
        # a spool built in step 1 beside the stand (1), dropped in in step 2
        v = ExplodedView("Build")
        v.add(Move(step=1, occurrences=[3], direction=[1, 0, 0],
                   distance=50))
        v.add(Move(step=2, occurrences=[2], carry=[3],
                   direction=[0, 0, 1], distance=200))
        at1 = v.transforms(1)
        # in step 1 the spool is still lifted by step 2's move, and its
        # bearing (3) is pulled out of it as well as lifted
        self.assertAlmostEqual(at1[2][2, 3], 200)
        self.assertAlmostEqual(at1[3][2, 3], 200)
        self.assertAlmostEqual(at1[3][0, 3], 50)
        centres = {2: (0, 0, 0), 3: (0, 0, 0)}
        trails = v.trails_of(centres, 1)
        # only step 1's own trail, lifted with the spool
        self.assertEqual([(t[0], t[1]) for t in trails], [(3, 1)])
        self.assertAlmostEqual(trails[0][2][0][2], 200)
        # in step 2 only the drop
        self.assertEqual(set(v.transforms(2)), {2, 3})
        self.assertAlmostEqual(v.transforms(2)[3][0, 3], 0)

    def test_steps(self):
        v = self.view()
        self.assertEqual(v.steps(), [1, 2])
        self.assertEqual(v.step_of(1), 0)
        self.assertEqual(v.step_of(2), 1)
        # carried along in step 1 is not going on in step 1
        self.assertEqual(v.step_of(3), 2)
        self.assertEqual(v.in_step(2), [3])
        # a step shows nothing of the steps after it
        self.assertEqual(v.shown([1, 2, 3], 1), [1, 2])
        self.assertEqual(v.shown([1, 2, 3], 2), [1, 2, 3])
        self.assertEqual(v.shown([1, 2, 3]), [1, 2, 3])

    def test_transforms(self):
        v = self.view()
        whole = v.transforms()
        self.assertTrue(np.allclose(whole[2][:3, 3], [0, 0, 100]))
        # the bolt goes up with the bracket, then out of it
        self.assertTrue(np.allclose(whole[3][:3, 3], [30, 0, 100]))
        # at step 2 the bracket is on, and only the bolt is pulled out
        two = v.transforms(2)
        self.assertNotIn(2, two)
        self.assertTrue(np.allclose(two[3][:3, 3], [30, 0, 0]))

    def test_turn(self):
        m = Move(kind=explode.TURN, direction=[0, 0, 1], distance=90,
                 origin=[10, 0, 0])
        M = m.matrix()
        p = M[:3, :3] @ np.array([20.0, 0, 0]) + M[:3, 3]
        self.assertTrue(np.allclose(p, [10, 10, 0]))

    def test_trails(self):
        v = self.view()
        centres = {1: (0, 0, 0), 2: (0, 0, 10), 3: (0, 0, 12)}
        trails = {oid: path for oid, _s, path in v.trails_of(centres)}
        self.assertEqual(trails[2][0], (0.0, 0.0, 10.0))
        self.assertEqual(trails[2][-1], (0.0, 0.0, 110.0))
        # the bolt's trail starts where the bracket took it, not where it
        # sat in the machine
        self.assertEqual(trails[3][0], (0.0, 0.0, 112.0))
        self.assertEqual(trails[3][-1], (30.0, 0.0, 112.0))
        # a step's trails: only what that step pulls out
        step2 = v.trails_of(centres, 2)
        self.assertEqual([t[0] for t in step2], [3])
        v.trails = False
        self.assertEqual(v.trails_of(centres), [])

    def test_editing(self):
        v = self.view()
        v.forget(2)
        self.assertEqual(len(v.moves), 1)          # the bracket's move goes
        v = self.view()
        v.moves[1].step = 5
        v.titles = {5: "Bolts"}
        v.renumber()
        self.assertEqual(v.steps(), [1, 2])
        self.assertEqual(v.titles, {2: "Bolts"})

    def test_round_trip(self):
        v = self.view()
        v.titles = {1: "Bracket"}
        v.add(Move(step=3, occurrences=[1], kind=explode.TURN,
                   direction=[0, 1, 0], distance=45, origin=[1, 2, 3],
                   trail=False))
        back = ExplodedView.from_dict(v.to_dict())
        self.assertEqual(back.to_dict(), v.to_dict())

    def test_snap(self):
        self.assertEqual(explode._snap([0.1, 0.05, 1]), [0.0, 0.0, 1.0])
        loose = explode._snap([1, 1, 0])
        self.assertAlmostEqual(loose[0], math.sqrt(0.5))

    def test_on_an_assembly(self):
        from inventcraft.core import assembly
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        doc = assembly.AssemblyDocument.load(os.path.join(
            root, "examples", "weld-cart", "Welding Cart.icasm"))
        doc.rebuild()
        v = explode.auto_explode(doc, "Auto")
        self.assertGreaterEqual(len(v.steps()), 2)
        doc.exploded.append(v)
        again = assembly.AssemblyDocument()
        again.load_dict(doc.to_dict())
        self.assertEqual(again.exploded[0].to_dict(), v.to_dict())
        shape = explode.exploded_shape(doc, v, 1)
        self.assertFalse(shape.IsNull())
        # deleting a component takes it out of the moves
        gone = v.moves[0].occurrences[0]
        doc.remove_occurrence(gone)
        self.assertTrue(all(gone not in m.moved() for m in v.moves))


if __name__ == "__main__":
    unittest.main()
