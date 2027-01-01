"""Case collisions must be explained before extracting any CAD file."""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.core import dropped  # noqa: E402

root = Path(tempfile.mkdtemp())
archive = root / "Parts.zip"
with zipfile.ZipFile(archive, "w") as out:
    out.writestr("other.step", b"unrelated")
    out.writestr("cad/Bolt.step", b"small")
    out.writestr("cad/bolt.step", b"large")
try:
    dropped.unpack(str(archive), str(root))
except dropped.DropError as exc:
    assert "cad/Bolt.step" in str(exc) and "cad/bolt.step" in str(exc)
else:
    raise AssertionError("silently skipped one of two distinct parts")
assert not (root / "Parts").exists()
