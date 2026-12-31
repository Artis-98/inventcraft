"""CAM lead regression tests on emitted programs, without writing machine files."""
import hashlib
import math
import os
import re
import sys
import tempfile
import unittest
from unittest.mock import patch, mock_open
from dataclasses import replace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: F401
from inventcraft.core import gcode
from inventcraft.core.cam import CamDocument, FileFormatError
from inventcraft.core.document import Document
from inventcraft.core.features import ExtrudeFeature, SketchFeature
from inventcraft.core.sketch import STANDARD_PLANES, Sketch


def plate(cam, window=None, size=(80, 50), concave=False):
    doc = Document()
    s = SketchFeature()
    sketch = s.sketch = Sketch(STANDARD_PLANES["XY"], "Plate")
    if concave:
        corners = [(0, 0), (80, 0), (80, 20), (35, 20), (35, 50), (0, 50)]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            sketch.add_line(a, b)
    else:
        sketch.add_rectangle((0, 0), size)
    if window == "slot":
        sketch.add_slot((25, 25), (55, 25), 8)
    elif isinstance(window, tuple):
        x, y = ((v - w) / 2 for v, w in zip(size, window))
        sketch.add_rectangle((x, y), (x + window[0], y + window[1]))
    elif window:
        sketch.add_circle((40, 25), window / 2)
    doc.add_feature(s)
    doc.add_feature(ExtrudeFeature(distance="3", sketch_id=s.id))
    doc.rebuild()
    part = cam.add_part(doc.save(os.path.join(tempfile.mkdtemp(), "Plate.icpart")))
    cam.move_part(part.id, (150, 150))
    return part


def fixture(window=None, nested=False):
    cam = CamDocument()
    assert cam.apply_process(cam.cutting_process().name)
    plate(cam, window)
    if nested:
        plate(cam, (83, 53), (110, 80))
    cam.rebuild()
    return cam


def paths(code):
    """XY motion from each rapid to retraction, including repeat spindle passes."""
    groups = []
    for line in code.splitlines():
        m = re.match(r"G([0123]) X([-0-9.]+) Y([-0-9.]+)", line)
        if m:
            if m[1] == "0":
                groups.append([])
            groups[-1].append((float(m[2]), float(m[3])))
    return [p for p in groups if len(p) > 1]


class Leads(unittest.TestCase):
    def program(self, cam, lead, kind=gcode.PLASMA, kerf=1.2, arcs=True, force=False):
        cam.lead_length = str(lead)
        cam.tool_diameter = str(kerf)
        process = replace(cam.cutting_process(), kind=kind, arcs=arcs, step_down=1.)
        writer = mock_open()
        with patch.object(cam, "cutting_process", return_value=process), patch("builtins.open", writer):
            cam.export_gcode("preview.nc", force=force)
        writer.assert_called_once()
        code = writer().write.call_args.args[0]
        if float(lead):
            for p in paths(code):
                self.assertNotEqual(p[0], p[1])
                self.assertEqual(p[:2], p[-1:-3:-1])
        return code

    def test_rotated_leads(self):
        for shape in ((40, 30), "slot", 12):
            cam = fixture(shape)
            cam.lead_length = "3"
            missing = []
            for angle in range(0, 360, 3):
                cam.parts[0].rotation = angle
                report = cam.sheet_toolpath()
                if len(report.cuts) != 2 or any(c.lead_in is None or c.lead_out is None
                                               for c in report.cuts):
                    missing.append(angle)
            with self.subTest(shape=shape):
                self.assertEqual(missing, [])

    def test_previous_programs(self):
        cam = fixture(12)
        cam.parts[0].manual = False
        cam.auto_arrange()
        data = cam.to_dict()
        data["tool"].pop("lead_length")
        cam = CamDocument()
        cam.load_dict(data)
        cam.rebuild()
        default = cam.lead_length
        for arcs, digest in (
                (False, "d766ccf21be6ddad2ee6a600ccf4c17abbcc9052c6051c7aec5eaa0476e3e95b"),
                (True, "bad93cdc751410fe644f8d4e2175b4173ffe82adafffead2a541f21ff84a7072")):
            code = self.program(cam, default, arcs=arcs)
            self.assertEqual(hashlib.sha256(code.encode()).hexdigest(), digest)
            for length in (3, 25):
                hole, outer = paths(self.program(cam, length, arcs=arcs, force=True))
                self.assertLessEqual(math.dist(hole[0], (55.6, 40.6)), 5.400001)
                for x, y in outer[:2]:
                    self.assertGreaterEqual(min(x, y), 15.6)

    def test_circle_and_nested_island(self):
        for diameter in (3, 6, 12, 30):
            for nested in (False, True):
                cam = fixture(diameter, nested)
                # Laser uses the same pierce post with a narrower kerf.
                for kind, width in ((gcode.PLASMA, 1.2), ("laser", .2), (gcode.WATERJET, 1.)):
                    for lead in (0, 1, 3, 6):
                        with self.subTest(diameter=diameter, nested=nested, kind=kind, lead=lead):
                            code = self.program(cam, lead, kind, width)
                            self.assertRegex(code, r"(?m)^G[23] X")
                            groups = paths(code)
                            self.assertEqual(len(groups), 4 if nested else 2)
                            for xy in groups[0]:
                                self.assertLessEqual(math.dist(xy, (150, 150)),
                                                     (diameter - width) / 2 + 1e-6)
                            if nested and lead:
                                # Both sides of the 1.5 mm gap between frame and island.
                                for p in groups[1:3]:
                                    for x, y in p[:2]:
                                        u, v = abs(x - 150), abs(y - 150)
                                        self.assertLessEqual(u + width / 2, 41.500001)
                                        self.assertLessEqual(v + width / 2, 26.500001)
                                        self.assertGreaterEqual(math.hypot(max(0, u-40),
                                                                           max(0, v-25)),
                                                                width / 2 - 1e-6)

    def test_window_slot_mill_and_concave(self):
        for width in (30, 2):
            cam = fixture((40, width))
            for kind in (gcode.SPINDLE, gcode.PLASMA):
                path = paths(self.program(cam, 3, kind))[0]
                for x, y in path:
                    self.assertLessEqual(abs(x - 150), 19.400001)
                    self.assertLessEqual(abs(y - 150), width / 2 - .599999)
                if kind == gcode.SPINDLE:
                    self.assertGreater(path.count(path[0]), 2)
        cam = CamDocument()
        plate(cam, concave=True)
        cam.rebuild()
        self.assertEqual(len(paths(self.program(cam, 3))), 1)

    def test_lead_fallback(self):
        cam = fixture(12)
        other = plate(cam, 3)
        cam.move_part(other.id, (300, 150))
        cam.lead_length = "3"
        cam.rebuild()
        small = cam.sheet_toolpath()
        self.assertTrue(any("shortened" in w and other.label in w and "Hole" in w
                            for w in small.warnings), small.warnings)
        other.sides = {loop.key: "outside" for loop in other.profile.loops}
        report = cam.sheet_toolpath()
        self.assertEqual(len(report.cuts), 4, report.errors)
        self.assertEqual(sum(c.lead_in is None for c in report.cuts), 1)
        self.assertTrue(any("omitted" in w and other.label in w and "Hole" in w
                            for w in report.warnings), report.warnings)
        with patch("builtins.open", mock_open()) as writer:
            for force in (False, True):
                cam.export_gcode("preview.nc", force=force)
                self.assertEqual(len(paths(writer().write.call_args.args[0])), 4)
                cam.export_dxf("preview.dxf", force=force)
        other.sides.clear()
        cam.tool_diameter = "4"
        with patch("builtins.open", mock_open()) as writer:
            cam.export_gcode("preview.nc", force=True)
            self.assertEqual(len(paths(writer().write.call_args.args[0])), 3)
            cam.export_dxf("preview.dxf", force=True)
        cam.tool_diameter = "0"
        report = cam.sheet_toolpath()
        self.assertEqual(len(report.cuts), 4)
        self.assertEqual(sum("omitted" in w for w in report.warnings), 4)
        for legacy in ("", "-2"):
            cam.lead_length = legacy
            report = cam.sheet_toolpath()
            self.assertEqual(len(report.cuts), 4)
            self.assertFalse(any(c.lead_in for c in report.cuts))

    def exports(self, cam, lead, force=False):
        cam.lead_length = str(lead)
        result = []
        for kind in ("gcode", "dxf"):
            target = os.path.join(tempfile.mkdtemp(), "preview." + kind)
            with patch("builtins.open", mock_open()) as writer:
                self.assertEqual(len(cam.export_all(kind, target, force=force)), 1)
                result.append(writer().write.call_args.args[0])
        return result

    def test_touching_knife(self):
        for nested in (False, True):
            with self.subTest(nested=nested):
                cam = fixture()
                self.assertTrue(cam.apply_process("Drag knife"))
                if nested:
                    cam.set_quantity(cam.parts[0], 6)
                    cam.nest.gap = "0"
                    cam.rebuild()
                    cam.run_nest(2.)
                else:
                    other = plate(cam)
                    cam.move_part(other.id, (230, 150))
                cam.rebuild()
                self.assertEqual(self.exports(cam, 0), self.exports(cam, 3))
                report = cam.sheet_toolpath()
                self.assertEqual(len(report.cuts), 6 if nested else 2)
                for cut in report.cuts:
                    self.assertTrue(any(cut.part_name in w and cut.label in w
                                        and "zero kerf" in w for w in report.warnings))

    def test_contour_fallback(self):
        cam = fixture()
        cam.apply_process("Waterjet, generic example")
        part = cam.parts[0]
        part.sides = {loop.key: "inside" for loop in part.profile.loops}
        for angle in (0, 33, 90, 177):
            part.rotation = angle
            self.assertEqual(self.exports(cam, 0), self.exports(cam, 3))
            self.assertIn("Inside", cam.sheet_toolpath().warnings[0])

        # The contour fits; the added sweep would enter the clamp margin.
        cam = fixture()
        cam.sheets[0].size = (111.21, 81.21)
        cam.move_part(cam.parts[0].id, (55.6, 40.6))
        self.assertEqual(self.exports(cam, 0), self.exports(cam, 3))
        self.assertIn("clearance", cam.sheet_toolpath().warnings[0])
        cam.move_part(cam.parts[0].id, (50, 40))
        for lead in (0, 3):
            cam.lead_length = str(lead)
            for export in (cam.export_gcode, cam.export_dxf):
                with patch("builtins.open", mock_open()), self.assertRaises(FileFormatError):
                    export("blocked", force=True)

    def test_forced_missing_profile(self):
        cam = fixture(12)
        second = plate(cam)
        cam.move_part(second.id, (300, 150))
        missing = plate(cam)
        cam.move_part(missing.id, (450, 150))
        cam.rebuild()
        missing.profile = None
        missing.error = "no flat face"
        for lead in (0, 3):
            cam.lead_length = str(lead)
            for kind in ("gcode", "dxf"):
                with patch("builtins.open", mock_open()) as writer:
                    with self.assertRaisesRegex(FileFormatError, "no flat face"):
                        cam.export_all(kind, "preview." + kind)
                    writer.assert_not_called()
        original = self.exports(cam, 0, force=True)
        self.assertEqual(len(paths(original[0])), 3)
        self.assertEqual(original, self.exports(cam, 3, force=True))
        self.assertEqual(sum("lead omitted" in w for w in cam.sheet_toolpath().warnings), 3)

    def test_invalid_lead_before_any_write(self):
        cam = fixture(12)
        second = plate(cam)
        cam.send_to_sheet(second.id, 1)
        cam.lead_length = "abc"
        cam.rebuild()
        cam.show_sheet(1)
        self.assertTrue(cam.sheet_toolpath().lead_error)
        for force in (False, True):
            for kind, export in (("dxf", cam.export_dxf), ("nc", cam.export_gcode)):
                with patch("builtins.open", mock_open()) as writer:
                    with self.assertRaisesRegex(FileFormatError, "lead"):
                        export("preview." + kind, force=force)
                    with self.assertRaisesRegex(FileFormatError, "Sheet 1: .*lead"):
                        cam.export_all(kind, "preview." + kind, force=force)
                    writer.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
