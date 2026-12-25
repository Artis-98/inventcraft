"""A part's finished shape, kept in its file beside the recipe.

The feature tree is the part. But a file with nothing else in it has to
be built from its first sketch on every computer that has not seen it: a
trailer of 185 parts took minutes to open the first time, and its shapes,
packed, are six megabytes. So a save puts what the tree built to in the
file as well, and opening takes it when it is still what this tree, with
these sizes, builds to in this version. The fingerprint that decides is
the one rebuilds go by, so a file changed by hand, a new kernel or a link
that moved builds as it always did. It is a copy, never what is edited.
"""

from __future__ import annotations

import io
import json
import zlib
from typing import Any, Dict, Optional, Tuple

NAME = "finished.shape"
# below this a part builds about as soon as this is read back
WORTH = 0.05
# more than this and the file is kept small instead
MOST = 48 * 1024 * 1024
_HEAD = b"ICSHAPE1"


def pack(info: Dict[str, Any], shape, key: str) -> Optional[bytes]:
    """What a build left, as bytes: without triangles, which are most of
    the size and made again in a moment."""
    from OCP.BinTools import BinTools, BinTools_FormatVersion
    from OCP.Message import Message_ProgressRange

    from . import bodycache
    out = io.BytesIO()
    BinTools.Write_s(shape, out, False, False,
                     BinTools_FormatVersion.BinTools_FormatVersion_CURRENT,
                     Message_ProgressRange())
    head = json.dumps({
        "key": key, "version": bodycache.CACHE_VERSION, "info": info},
        separators=(",", ":"), sort_keys=True).encode("utf-8")
    data = _HEAD + len(head).to_bytes(8, "little") + zlib.compress(
        head + out.getvalue(), 6)
    return data if len(data) <= MOST else None


def unpack(data: Optional[bytes], key: str
           ) -> Optional[Tuple[Dict[str, Any], Any]]:
    """(info, shape) when it is what ``key`` builds to, or None."""
    if not data or not data.startswith(_HEAD):
        return None
    from OCP.BinTools import BinTools
    from OCP.TopoDS import TopoDS_Shape

    from . import bodycache
    try:
        size = int.from_bytes(data[8:16], "little")
        whole = zlib.decompress(data[16:])
        head = json.loads(whole[:size].decode("utf-8"))
        if head["key"] != key or head["version"] != bodycache.CACHE_VERSION:
            return None
        shape = TopoDS_Shape()
        BinTools.Read_s(shape, io.BytesIO(whole[size:]))
        if shape.IsNull():
            return None
        return head["info"], shape
    except Exception:                                   # noqa: BLE001
        return None                     # damaged: it is built instead
