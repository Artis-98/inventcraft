"""Filing a part already in its library must not claim its neighbour's CSV."""
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.core import families  # noqa: E402

root = Path(tempfile.mkdtemp())
stock = root / "Stock"
stock.mkdir()
part = stock / "Block.icpart"
part.write_bytes(b"existing part")
table = part.with_suffix(".csv")
fam = families.parse("# name: Block\n# category: Stock\nsize,prop:code\nSmall,S\n")

fam.id = str()  # A new family from the dialog.
for contents in (b"date,count\n2026-12-31,25\n", b"size,count\nSmall,25\n"):
    table.write_bytes(contents)
    with patch.object(families, "write", side_effect=AssertionError("CSV overwrite")):
        try:
            families.file(fam, str(part), str(root))
        except ValueError as exc:
            assert "Block" in str(exc)
        else:
            raise AssertionError("unrelated CSV accepted")
    assert table.read_bytes() == contents
