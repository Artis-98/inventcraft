"""InventCraft without a window, over a whole folder: rebuild and check
every part and assembly, or export them, for a build machine or a check
before a design goes out.

    InventCraft --check <folder>                 rebuild and self check all
    InventCraft --check <folder> --step <out>    and write each as STEP

Prints one line per document and a total; the exit code is 1 when any
document failed to open, failed to build or has findings, so a CI job
fails with it.
"""

from __future__ import annotations

import os
import sys
import time
from typing import List


def documents(folder: str) -> List[str]:
    from .core import fileformat
    from .core import gittree
    out = []
    # what git holds is the text: the files are made from it first
    gittree.sync(folder)
    for root, dirs, names in os.walk(folder):
        # history and old versions are copies, not the design
        dirs[:] = [d for d in dirs if d not in (".icversions", "OldVersions",
                                                ".git")]
        for name in sorted(names):
            kind = fileformat.type_for_path(name)
            if kind in (fileformat.PART, fileformat.ASSEMBLY):
                out.append(os.path.join(root, name))
    return out


def check(folder: str, step_dir: str = "", stream=None) -> int:
    from .bridge.host import InProcessHost
    out = stream or sys.stdout
    host = InProcessHost()
    bad = 0
    files = documents(folder)
    for path in files:
        began = time.perf_counter()
        rel = os.path.relpath(path, folder)
        try:
            doc = host.call("open_document", {"path": os.path.abspath(path)})
            handle = doc["doc"]
            result = host.call("self_check", {"doc": handle})
            note = "ok" if result["ok"] else "; ".join(result["findings"])
            if step_dir and result["ok"]:
                os.makedirs(step_dir, exist_ok=True)
                target = os.path.join(
                    step_dir, os.path.splitext(os.path.basename(path))[0]
                    + ".step")
                host.call("export", {"doc": handle,
                                     "path": os.path.abspath(target),
                                     "overwrite": True})
            host.call("close_document", {"doc": handle})
            if not result["ok"]:
                bad += 1
        except Exception as exc:              # noqa: BLE001
            note = "FAILED: %s" % exc
            bad += 1
        out.write("%-50s %6.1fs  %s\n" % (rel[:50],
                                          time.perf_counter() - began, note))
        out.flush()
    out.write("%d of %d documents pass\n" % (len(files) - bad, len(files)))
    return 1 if bad else 0


def main(argv: List[str]) -> int:
    args = [a for a in argv if a != "--check"]
    if not args:
        sys.stderr.write("usage: InventCraft --check <folder> [--step <out>]\n")
        return 2
    step_dir = ""
    if "--step" in args:
        i = args.index("--step")
        step_dir = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    return check(args[0], step_dir)
