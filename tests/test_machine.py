"""Talking to a machine (core/machine.py): GRBL streaming against a
simulated controller, the buffer never overfilled, hold, resume, stop,
jog, zero, overrides; Marlin's one line at a time; handing a file over."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))

from inventcraft.core import machine  # noqa: E402

PROGRAM = """(a square, 20 mm)
G21 G90
G0 Z5
G0 X0 Y0
G1 Z-1 F300
G1 X20 F1200
G1 Y20
G1 X0
G1 Y0
G0 Z5
M30
"""


class Wire:
    """A protocol and a simulated controller joined back to back."""

    # as a real link is, both ways are queued and delivered as time
    # passes, never one call inside the other

    def __init__(self):
        self.to_machine = []
        self.to_app = []
        self.controller = machine.SimulatedGrbl(self.to_app.append)
        self.protocol = machine.Grbl(self.to_machine.append)
        self.most_in_buffer = 0
        self._deliver()             # its greeting, as on connecting

    def _deliver(self):
        while self.to_machine or self.to_app:
            while self.to_machine:
                self.controller.write(self.to_machine.pop(0))
                held = sum(len(x) + 1 for x in self.controller.rx)
                self.most_in_buffer = max(self.most_in_buffer, held)
            while self.to_app:
                self.protocol.feed(self.to_app.pop(0))

    def run(self, seconds, step=0.05):
        t = 0.0
        while t < seconds:
            self._deliver()
            self.controller.tick(step)
            self.protocol.poll()
            self._deliver()
            t += step


class GrblTest(unittest.TestCase):

    def test_streams_a_program(self):
        w = Wire()
        job = w.protocol.start(PROGRAM)
        w.run(20)
        self.assertTrue(job.finished, (job.done, len(job.lines)))
        self.assertEqual(w.protocol.status.state, machine.IDLE)
        x, y, z = w.protocol.status.work
        self.assertAlmostEqual(x, 0.0, 3)
        self.assertAlmostEqual(z, 5.0, 3)
        self.assertLessEqual(w.most_in_buffer, machine.Grbl.RX)
        self.assertNotIn("(A SQUARE, 20 MM)", w.controller.ran)

    def test_hold_resume_stop(self):
        w = Wire()
        job = w.protocol.start(PROGRAM)
        w.run(0.6)
        w.protocol.pause()
        w.run(0.2)
        self.assertEqual(w.protocol.status.state, machine.HOLD)
        here = w.protocol.status.work
        w.run(1.0)
        self.assertEqual(w.protocol.status.work, here)   # held: no motion
        w.protocol.resume()
        w.run(1.0)
        self.assertNotEqual(w.protocol.status.work, here)
        w.protocol.stop()
        w.run(0.3)
        self.assertTrue(job.stopped)
        self.assertEqual(w.protocol.status.state, machine.IDLE)

    def test_jog_zero_override(self):
        w = Wire()
        w.protocol.jog(10, -5, 2, 600)
        w.run(3)
        self.assertEqual(tuple(round(c, 3) for c in
                               w.protocol.status.machine), (10, -5, 2))
        w.protocol.zero("XY")
        w.run(0.2)
        work = w.protocol.status.work
        self.assertAlmostEqual(work[0], 0.0, 3)
        self.assertAlmostEqual(work[1], 0.0, 3)
        self.assertAlmostEqual(work[2], 2.0, 3)
        w.protocol.override_feed(10)
        w.protocol.override_feed(10)
        w.run(0.2)
        self.assertEqual(w.protocol.status.overrides[0], 120)


class MarlinTest(unittest.TestCase):

    def test_one_line_at_a_time(self):
        sent = []
        p = machine.Marlin(sent.append)
        job = p.start(PROGRAM)
        self.assertEqual(len(sent), 1)          # waits for its ok
        for _ in range(len(job.lines)):
            p.feed(b"ok\n")
        self.assertTrue(job.finished)
        self.assertEqual(len(sent), len(job.lines))
        p.poll()
        p.feed(b"X:10.00 Y:20.00 Z:5.00 E:0.00 Count X:800\nok\n")
        self.assertEqual(p.status.work, (10.0, 20.0, 5.0))


class HandoffTest(unittest.TestCase):

    def test_folder(self):
        folder = tempfile.mkdtemp()
        path = machine.Handoff("folder", folder).send("part.nc", PROGRAM)
        self.assertTrue(os.path.exists(path))
        with self.assertRaises(OSError):
            machine.Handoff("folder", os.path.join(folder, "nope")).send(
                "part.nc", PROGRAM)

    def test_connections_kept(self):
        path = os.path.join(tempfile.mkdtemp(), "machines.json")
        machine.save_connections([machine.Connection(
            "Router", "grbl", "tcp", host="10.0.0.5", tcp_port=23)], path)
        back = machine.load_connections(path)
        self.assertEqual(back[0].host, "10.0.0.5")
        self.assertIn("GRBL", back[0].label())


if __name__ == "__main__":
    unittest.main()
