"""Only CAM layouts that need nesting support require a newer reader."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import fileformat as fmt
from inventcraft.core.cam import CamDocument, NO_SHEET, UsedSheet


def test_cam_versions():
    with tempfile.TemporaryDirectory() as folder:
        def save(name, doc, expected):
            path = doc.save(os.path.join(folder, name))
            archive = fmt.read(path)
            assert archive.manifest.version == expected, name
            assert archive.migrated_from is None
            reopened = CamDocument.load(path)
            assert reopened.to_dict() == doc.to_dict(), name
            assert not reopened.modified
            return reopened

        doc = CamDocument()
        part = doc.add_part(os.path.join(folder, "plate.icpart"))
        save("ordinary", doc, 1)
        part.sheet = NO_SHEET
        save("excluded", doc, 2)
        part.sheet = 0
        doc.sheets.append(UsedSheet())
        part.sheet = 1
        reopened = save("two", doc, 2)
        save("resaved", reopened, 2)
        part.sheet = 0
        doc.sheets = [UsedSheet(size=(300, 240))]
        save("custom-stock", doc, 2)
        doc.sheets = [UsedSheet()]
        doc.nest.keep_manual = True
        save("settings", doc, 2)
        doc.nest.keep_manual = False
        part.turns = "180"
        save("grain", doc, 2)
        part.turns = ""
        save("ordinary-again", doc, 1)

        for kind, version in ((fmt.CAM, 3), (fmt.DRAWING, 2)):
            try:
                fmt._validate(fmt.Manifest(type=kind, version=version), "test")
            except fmt.UnsupportedVersionError:
                continue
            raise AssertionError((kind, version))


if __name__ == "__main__":
    test_cam_versions()
    print("CAM file versions passed")
