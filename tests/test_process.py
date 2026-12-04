"""How a part gets made: the guess from what it is built of, and the
Process column in the Bill of Materials."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))

from inventcraft.core import process  # noqa: E402


def box(x, y, z):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    return BRepPrimAPI_MakeBox(x, y, z).Shape()


def cylinder(r, h):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    return BRepPrimAPI_MakeCylinder(r, h).Shape()


def features(*types):
    return {"features": [{"type": t} for t in types]}


class ProcessTest(unittest.TestCase):

    def test_guesses(self):
        g = process.from_geometry
        self.assertEqual(g(features("sketch", "sheet_face", "flange"))[0],
                         process.PLASMA_BEND)
        self.assertEqual(g(features("sketch", "sheet_face"))[0],
                         process.PLASMA)
        self.assertEqual(g(features("sketch", "frame_member"))[0],
                         process.SAW)
        self.assertEqual(g({"standard_part": {"kind": "bolt"},
                            "features": []})[0], process.BOUGHT)
        self.assertEqual(g(features("import"))[0], process.BOUGHT)
        self.assertEqual(g(features("sketch", "workplane"))[0], "")
        self.assertEqual(g(features("sketch", "revolve", "fillet"))[0],
                         process.MILLING)
        # a suppressed flange is no bend
        geometry = features("sketch", "sheet_face", "flange")
        geometry["features"][2]["suppressed"] = True
        self.assertEqual(g(geometry)[0], process.PLASMA)

    def test_plate_or_block(self):
        plate = features("sketch", "extrude", "hole")
        self.assertEqual(process.from_geometry(
            plate, lambda: box(200, 120, 6))[0], process.PLASMA)
        # a bushing is extruded too, but no plate
        self.assertEqual(process.from_geometry(
            plate, lambda: cylinder(15, 20))[0], process.MILLING)
        # nor is a thick block, nor a plate with a pocket in it
        self.assertEqual(process.from_geometry(
            plate, lambda: box(100, 100, 60))[0], process.MILLING)
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
        from OCP.gp import gp_Pnt
        pocket = BRepPrimAPI_MakeBox(gp_Pnt(20, 20, 3), 60, 60, 10).Shape()
        pocketed = BRepAlgoAPI_Cut(box(100, 100, 8), pocket).Shape()
        self.assertFalse(process.is_plate(pocketed))
        self.assertTrue(process.is_plate(box(300, 50, 10)))

    def test_chosen_wins(self):
        self.assertEqual(process.chosen({"Process": " 3D print "}),
                         "3D print")
        self.assertEqual(process.chosen({}), "")
        self.assertEqual(process.chosen(None), "")

    def test_bom_column(self):
        from PySide6 import QtWidgets
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        from inventcraft.core import bom
        from inventcraft.ui import bom_ui
        self.assertIn(bom_ui.PROCESS, bom_ui.DEFAULT)

        class Assembly:
            path = ""
            base_dir = ""
            bom_columns = []
            occurrences = []
            units = "mm"

        dialog = bom_ui.BomDialog(None, Assembly())
        row = bom.Row(path="", extra={})
        self.assertEqual(dialog.value(row, bom_ui.PROCESS), "")
        row.extra = {"Process": "Tube laser"}
        self.assertEqual(dialog.process_of(row), ("Tube laser", ""))
        # picking Auto takes the choice away again
        dialog.changes[""] = {"Process": ""}
        self.assertEqual(dialog.process_of(row)[0], "")
        # a material is picked from the library, for parts only
        self.assertIn("Steel, Mild", bom_ui.material_names())
        dialog.set_material("x/Plate.icpart", "Aluminium 6061")
        self.assertEqual(dialog.materials, {"x/Plate.icpart":
                                            "Aluminium 6061"})
        dialog.set_material("x/Cart.icasm", "Aluminium 6061")
        self.assertNotIn("x/Cart.icasm", dialog.materials)
        dialog.materials = {}
        dialog.close()
        del app

    def test_write_material(self):
        import shutil
        import tempfile
        from inventcraft.core import bom, fileformat, materials
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        work = tempfile.mkdtemp()
        path = os.path.join(work, "Gusset.icpart")
        shutil.copy(os.path.join(root, "examples", "weld-cart",
                                 "Handle Gusset.icpart"), path)
        before = fileformat.read(path)
        name = next(n for n in materials.library().materials
                    if n.startswith("Alumin"))
        bom.write_material(path, name)
        after = fileformat.read(path)
        self.assertEqual(after.geometry["material"], name)
        self.assertAlmostEqual(after.geometry["density"],
                               materials.library().material(name).density)
        # nothing else touched
        self.assertEqual(after.geometry["features"],
                         before.geometry["features"])
        self.assertEqual(after.thumbnail, before.thumbnail)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
