"""A plugin tried with this version of InventCraft, and the mark it gets.

Every builder is run with its own default answers and what it makes is
checked as any design is: it builds, the solids are valid, nothing failed
to go where it was put.  Commands are only looked for, not run: one may
write files, or talk to a printer.

What came of it is kept in ``tested.json`` in the plugin's folder, by
version, so Manage Plugins and the gallery page can say with which
InventCraft a plugin is known to work.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .. import __version__

FILE = "tested.json"


@dataclass
class Tried:
    builder: str
    title: str
    ok: bool
    note: str = ""
    seconds: float = 0.0


@dataclass
class Report:
    plugin: str
    ok: bool = True
    why: str = ""
    builders: List[Tried] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    suite: bool = False             # its own tests passed as well

    @property
    def tried(self) -> bool:
        """Whether anything of it was run, and not only loaded."""
        return bool(self.builders) or self.suite

    def lines(self) -> List[str]:
        out = [self.why] if self.why else []
        for t in self.builders:
            out.append("%s %s: %s (%.1f s)" % (
                "OK" if t.ok else "Problem", t.title,
                t.note or "built", t.seconds))
        if self.commands:
            out.append("Not run, only found: %s" % ", ".join(self.commands))
        return out

    def summary(self) -> str:
        if self.why:
            return self.why
        bad = [t.title for t in self.builders if not t.ok]
        if bad:
            return "Problems with: %s" % ", ".join(bad)
        if not self.tried:
            return ("Loads with InventCraft %s. It has no builder to try; "
                    "its commands are yours to run." % __version__)
        return "Works with InventCraft %s" % __version__


def _faults(host, handle: str) -> List[str]:
    """What is broken in what a builder made; several solids, or a sketch
    left free, are its own business."""
    from ..batch import MILD
    got = host.call("self_check", {"doc": handle})
    return [f for f in got["findings"] if not any(m in f for m in MILD)
            and "clash(es)" not in f and "interference" not in f.lower()]


def check(plugin_id: str, made: Optional[Callable[[str, str, Any], None]]
          = None, progress: Optional[Callable[[str], None]] = None
          ) -> Report:
    """Every builder of a plugin run with its defaults.  ``made(builder,
    handle, workspace)`` is given each result while it is still there, to
    take its picture."""
    from . import plugins
    from ..bridge.host import InProcessHost
    reg = plugins.registry()
    plugin = reg.plugins[plugin_id]
    out = Report(plugin_id)
    if not plugin.loaded:
        out.ok = False
        out.why = plugin.error or (
            "%s is switched off" % plugin.name if not plugin.on
            else "%s waits for you to trust it" % plugin.name)
        return out
    out.commands = [reg.commands[c].title for c in plugin.commands]
    for bid in plugin.builders:
        builder = reg.builders[bid]
        if progress:
            progress(builder.title)
        host = InProcessHost()
        work = tempfile.mkdtemp(prefix="ic_try_")
        began = time.perf_counter()
        try:
            got = host.call("plugins", {
                "action": "run", "builder": bid,
                "folder": os.path.join(work, "made")})
            handle = got.get("doc")
            if not handle:
                raise ValueError(got.get("message") or "it made nothing")
            faults = _faults(host, handle)
            tried = Tried(bid, builder.title, not faults, "; ".join(faults))
            if made:
                made(bid, handle, host.workspace)
        except Exception as exc:                        # noqa: BLE001
            tried = Tried(bid, builder.title, False,
                          str(exc) or type(exc).__name__)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        tried.seconds = time.perf_counter() - began
        out.builders.append(tried)
    out.ok = all(t.ok for t in out.builders)
    return out


def tested(plugin) -> Dict[str, Dict[str, Any]]:
    """The versions a plugin was tried with, as its folder says."""
    try:
        with open(os.path.join(plugin.folder, FILE), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, dict)} \
        if isinstance(data, dict) else {}


def stamp(plugin, report: Report, version: str = "") -> Dict[str, Any]:
    """The outcome written in the plugin's folder.  With the plugin's own
    version, since a mark says nothing about a later one of it."""
    marks = tested(plugin)
    mark = {"ok": report.ok, "plugin": plugin.version,
            "on": time.strftime("%Y-%m-%d"),
            "builders": sum(1 for t in report.builders if t.ok)}
    if report.suite:
        mark["tests"] = True
    if not report.ok:
        mark["why"] = report.summary()
    marks[version or __version__] = mark
    with open(os.path.join(plugin.folder, FILE), "w", encoding="utf-8",
              newline="\n") as f:
        json.dump(marks, f, indent=1, ensure_ascii=False)
        f.write("\n")
    return mark


def _tried(mark: Dict[str, Any]) -> bool:
    return bool(mark.get("builders") or mark.get("tests"))


def _number(version: str) -> tuple:
    return tuple(int(p) if p.isdigit() else 0
                 for p in version.split("+")[0].split("."))


def standing(plugin) -> str:
    """One line for Manage Plugins."""
    marks = {v: m for v, m in tested(plugin).items()
             if m.get("plugin", plugin.version) == plugin.version}
    now = marks.get(__version__)
    if now and now.get("ok") and not _tried(now):
        return "Loads with this version, %s; nothing of it was run." \
            % __version__
    if now:
        return ("Tested with this version, %s: works." % __version__
                if now.get("ok") else "Tested with this version, %s: %s"
                % (__version__, now.get("why", "it has problems")))
    good = sorted((v for v, m in marks.items()
                   if m.get("ok") and _tried(m)), key=_number)
    if good:
        return "Tested with %s, not yet with this version." % good[-1]
    return "Not tested yet."
