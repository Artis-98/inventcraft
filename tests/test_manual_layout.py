"""MCP manual layouts, native drawing round trips, and part callouts."""
import base64
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import assembly, drawing, explode, hlr, views  # noqa: E402


class ManualTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ic-manual-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        config = patch.dict(os.environ, {"INVENTCRAFT_CONFIG_DIR": str(self.root / "cfg")})
        config.start()
        self.addCleanup(config.stop)
        self.host = InProcessHost()

        def part(name, colour):
            doc = self.host.call("new_document")["doc"]
            made = self.host.call("build", {"doc": doc, "ops": [
                {"op": "primitive", "kind": "box", "a": 8, "b": 8, "c": 3},
                {"op": "properties", "appearance": colour},
            ]})
            self.assertTrue(made["ok"], made)
            path = str(self.root / (name + ".icpart"))
            self.host.call("save_document", {"doc": doc, "path": path})
            self.host.call("close_document", {"doc": doc})
            return path

        base = part("Base", "#408040")
        cap = part("Cap", "#a05040")
        model = assembly.AssemblyDocument()
        base_id = model.place(base).id
        top = model.place(cap)
        top.placement.position = [0, 0, 3]
        side = model.place(cap)
        side.placement.position = [8, 0, 0]
        self.view = explode.ExplodedView("Build")
        self.view.titles = {1: "Set down the base", 2: "Add the two caps"}
        self.view.add(explode.Move(step=1, occurrences=[base_id]))
        self.view.add(explode.Move(step=2, occurrences=[top.id, side.id], distance=8))
        model.exploded = [self.view]
        self.path = str(self.root / "Model.icasm")
        model.save(self.path)
        self.doc = self.host.call("open_document", {"path": self.path})["doc"]

    def manual(self, **args):
        path = str(self.root / "Manual.icdraw")
        result = self.host.call("manual", {"doc": self.doc, "path": path, **args})
        self.assertEqual(result["errors"], [])
        return drawing.DrawingDocument.load(path)

    def test_compact_sheet_keeps_parts_arrows_and_colours(self):
        doc = self.manual(layout="single_page", style="pastel")
        self.assertEqual(len(doc.sheets), 1)
        sheet = doc.sheets[0]
        self.assertGreater(len(sheet.panels), 3)
        self.assertEqual([v.step for v in sheet.views if v.exploded], [1, 2])
        self.assertEqual([n.text for n in sheet.annotations].count("2x"), 2)
        report = views.Generator().rebuild(doc)
        self.assertEqual(report.errors, [])
        step = next(v for v in sheet.views if v.step == 2)
        self.assertTrue(step.projection.of_kind(hlr.ARROW))
        finished = next(v for v in sheet.views if v.name == "Finished")
        for view in (step, finished):
            self.assertEqual(view.shade_palette, "color")
            self.assertEqual(view.fill_opacity, 1.0)
            self.assertTrue(base64.b64decode(view.projection.fill_image).startswith(b"\x89PNG"))
            self.assertEqual(len(view.projection.fill_bounds), 4)
        self.assertIn("#a05040", views._shade_tones("#a05040"))

    def test_fill_opacity_is_optional_and_round_trips(self):
        doc = self.manual(layout="single_page", style="pastel", fill_opacity=0.4)
        self.assertTrue(all(v.fill_opacity == 0.4 for v in doc.sheets[0].views))
        with self.assertRaisesRegex(BridgeError, "fill_opacity must be between"):
            self.manual(fill_opacity=1.1, overwrite=True)

    def test_booklet_remains_default(self):
        doc = self.manual()
        self.assertEqual([s.name for s in doc.sheets], ["Parts", "Step 1", "Step 2"])
        self.assertFalse(any(s.panels for s in doc.sheets))
        self.assertFalse(any(v.shade_palette for s in doc.sheets for v in s.views))

    def test_oversize_layout_explains_the_booklet_fallback(self):
        book = assembly.AssemblyDocument.load(self.path)
        for step in range(3, 13):
            book.exploded[0].add(explode.Move(step=step, occurrences=[book.occurrences[0].id]))
        book.save(self.path)
        self.host.call("close_document", {"doc": self.doc})
        self.doc = self.host.call("open_document", {"path": self.path})["doc"]
        with self.assertRaisesRegex(BridgeError, "at most 11 steps"):
            self.manual(layout="single_page")


    def test_cards_flow_over_pages_at_one_scale(self):
        # one step per move: the two caps go on in steps of their own, and
        # twelve more steps push the manual over several pages
        book = assembly.AssemblyDocument.load(self.path)
        view = book.exploded[0]
        for step in range(3, 15):
            view.add(explode.Move(step=step, occurrences=[book.occurrences[step % 3].id],
                                  distance=8))
        book.save(self.path)
        self.host.call("close_document", {"doc": self.doc})
        self.doc = self.host.call("open_document", {"path": self.path})["doc"]
        doc = self.manual(layout="cards", style="classic")
        self.assertGreater(len(doc.sheets), 1)
        steps = [v for s in doc.sheets for v in s.views if v.exploded]
        self.assertEqual(sorted(v.step for v in steps), list(range(1, 15)))
        # a part is drawn the same size on every step that is not shrunk to
        # fill a page end
        scales = sorted(v.scale for v in steps)
        self.assertAlmostEqual(scales[len(scales)//2], scales[-1], places=6)
        self.assertGreaterEqual(scales[0], 0.79*scales[-1])
        finished = [v for s in doc.sheets for v in s.views if v.name == "Finished"]
        self.assertEqual(len(finished), 1)
        self.assertGreater(finished[0].scale, scales[-1])
        self.assertFalse(any(v.shade_palette for s in doc.sheets for v in s.views))
        self.assertEqual(views.Generator().rebuild(doc).errors, [])

    def test_cards_put_many_part_types_on_pages_of_their_own(self):
        doc = self.manual(layout="cards", style="pastel")
        self.assertIn("Parts", [n.text for s in doc.sheets for n in s.annotations])


    def test_font_letters_every_note_and_ships_fredoka(self):
        doc = self.manual(layout="cards", style="pastel", font="Fredoka")
        notes = [n for s in doc.sheets for n in s.annotations]
        self.assertTrue(notes)
        self.assertTrue(all(n.font == "Fredoka" for n in notes))
        plain = self.manual(layout="cards", overwrite=True)
        self.assertTrue(all(n.font == "" for s in plain.sheets for n in s.annotations))
        from inventcraft.bridge.drawing_ops import qt_application
        qt_application()
        from inventcraft.ui import sheetpaint
        self.assertIn("Fredoka", sheetpaint.bundled_fonts())


if __name__ == "__main__":
    unittest.main()
