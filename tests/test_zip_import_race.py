"""An import owns only a folder it reserved itself."""
import os
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import patch

import harness  # noqa: F401
from inventcraft.core import dropped

root = Path(tempfile.mkdtemp())
archive = root / "Kit.zip"
with zipfile.ZipFile(archive, "w") as out:
    out.writestr("Bolt.step", b"new")

mkdir = os.mkdir
other = root / "Kit"


def competing_import(path, *args, **kwargs):
    if Path(path) == other and not other.exists():
        mkdir(other)
        (other / "Bolt.step").write_bytes(b"other")
    return mkdir(path, *args, **kwargs)


with patch.object(os, "mkdir", competing_import), \
        patch.object(dropped.shutil, "rmtree") as cleanup:
    try:
        paths = dropped.unpack(str(archive), str(root))
    finally:
        cleanup.assert_not_called()
assert (other / "Bolt.step").read_bytes() == b"other"
assert paths == [str(root / "Kit (2)" / "Bolt.step")]
assert Path(paths[0]).read_bytes() == b"new"
