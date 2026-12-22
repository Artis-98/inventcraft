"""InventCraft without a window, over a whole folder: rebuild and check
every part and assembly, or export them, for a build machine or a check
before a design goes out.

    InventCraft --check <folder>                 rebuild and self check all
    InventCraft --check <folder> --step <out>    and write each as STEP
    InventCraft --check <folder> --warn          a sketch left free, several
                                                 bodies: said, not failed

Prints one line per document and a total; the exit code is 1 when any
document failed to open, failed to build or has findings, so a CI job
fails with it.  On GitHub Actions each finding is also marked on its file,
and the whole is a table on the run's page.

In a project kept as text for git (core/gittree.py) the documents are made
from their text first, and each is held against the size and mass its page
gives.
"""

from __future__ import annotations

import os
import re
import sys
import time
from typing import List


def documents(folder: str) -> List[str]:
    from .core import fileformat
    out = []
    for root, dirs, names in os.walk(folder):
        # history and old versions are copies, not the design
        dirs[:] = [d for d in dirs if d not in (".icversions", "OldVersions",
                                                ".git")]
        for name in sorted(names):
            kind = fileformat.type_for_path(name)
            if kind in (fileformat.PART, fileformat.ASSEMBLY):
                out.append(os.path.join(root, name))
    return out


# findings that may well be meant
MILD = ("separate solids", "not fully defined", "can still move",
        "its page says")


def _against_page(path: str, document) -> str:
    """What a rebuild came to, when the page in git says otherwise: the
    text was changed by hand, or an older version built it differently."""
    from .core import gittree
    page = os.path.join(gittree.folder_of(path), gittree.README)
    facts = getattr(document, "page_facts", None)
    if facts is None or not os.path.isfile(page):
        return ""
    with open(page, encoding="utf-8") as handle:
        text = handle.read()
    for name, value in facts().items():
        found = re.search(r"^\| %s \| (.*?) \|$" % re.escape(name), text, re.M)
        if found and found.group(1) != value:
            return "%s is %s, its page says %s" % (name.lower(), value,
                                                   found.group(1))
    return ""


def _to_github(rows, folder: str) -> None:
    """Marks on the files and a table on the run's page."""
    top = os.environ.get("GITHUB_WORKSPACE") or os.getcwd()
    from .core import gittree
    for rel, level, note, _s in rows:
        if level != "ok":
            at = os.path.join(folder, rel)
            text = os.path.join(gittree.folder_of(at), gittree.MODEL)
            at = os.path.relpath(text if os.path.isfile(text) else at, top)
            sys.stdout.write("::%s file=%s::%s\n" % (
                "error" if level == "bad" else "warning",
                at.replace(os.sep, "/"), " ".join(note.split())
                .replace("%", "%25")))
    page = os.environ.get("GITHUB_STEP_SUMMARY")
    if page:
        mark = {"ok": "✅", "mild": "⚠️", "bad": "❌"}
        with open(page, "a", encoding="utf-8") as handle:
            handle.write("### InventCraft\n\n| | Document | | Time |\n"
                         "|---|---|---|---|\n")
            for rel, level, note, seconds in rows:
                handle.write("| %s | %s | %s | %.1f s |\n" % (
                    mark[level], rel.replace(os.sep, "/"),
                    " ".join(note.split()).replace("|", "\\|"), seconds))


def check(folder: str, step_dir: str = "", stream=None,
          warn: bool = False) -> int:
    from .bridge.host import InProcessHost
    out = stream or sys.stdout
    host = InProcessHost()
    # what git holds is the text: the files are made from it first, and one
    # that cannot be is a failure, not a file less to look at
    from .core import gittree
    stuck = gittree.sync(folder).stuck
    files = [p for p in documents(folder) if os.path.relpath(
        p, folder).replace(os.sep, "/") not in dict(stuck)]
    rows = [(rel, "bad", "FAILED: %s" % why, 0.0) for rel, why in stuck]
    for rel, _level, note, _s in rows:
        out.write("%-50s %6.1fs  %s\n" % (rel[:50], 0.0, note))
    bad = len(stuck)
    for path in files:
        began = time.perf_counter()
        rel = os.path.relpath(path, folder)
        try:
            doc = host.call("open_document", {"path": os.path.abspath(path)})
            handle = doc["doc"]
            result = host.call("self_check", {"doc": handle})
            findings = list(result["findings"])
            off = _against_page(path, host.workspace.get(handle).document)
            if off:
                findings.append(off)
            level = ("ok" if not findings else "mild" if all(any(
                m in f for m in MILD) for f in findings) else "bad")
            note = "; ".join(findings) or "ok"
            if step_dir and (level == "ok" or warn and level == "mild"):
                os.makedirs(step_dir, exist_ok=True)
                target = os.path.join(
                    step_dir, os.path.splitext(os.path.basename(path))[0]
                    + ".step")
                host.call("export", {"doc": handle,
                                     "path": os.path.abspath(target),
                                     "overwrite": True})
            host.call("close_document", {"doc": handle})
            if level == "bad" or level == "mild" and not warn:
                bad += 1
        except Exception as exc:              # noqa: BLE001
            note, level = "FAILED: %s" % exc, "bad"
            bad += 1
        out.write("%-50s %6.1fs  %s\n" % (rel[:50],
                                          time.perf_counter() - began, note))
        out.flush()
        rows.append((rel, level, note, time.perf_counter() - began))
    if os.environ.get("GITHUB_ACTIONS"):
        _to_github(rows, folder)
    out.write("%d of %d documents pass\n" % (len(rows) - bad, len(rows)))
    return 1 if bad else 0


def main(argv: List[str]) -> int:
    args = [a for a in argv if a != "--check"]
    if not args:
        sys.stderr.write("usage: InventCraft --check <folder> [--step <out>] "
                         "[--warn]\n")
        return 2
    step_dir = ""
    if "--step" in args:
        i = args.index("--step")
        step_dir = args[i + 1] if i + 1 < len(args) else ""
        del args[i:i + 2]
    warn = "--warn" in args
    args = [a for a in args if a != "--warn"]
    return check(args[0], step_dir, warn=warn)
