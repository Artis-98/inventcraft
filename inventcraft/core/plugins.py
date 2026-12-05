"""Finding, loading and running plugins (see plugin_api for what one is).

Two places hold them: the plugins shipped with InventCraft (the
``plugins`` folder inside the program, trusted as the program is) and
your own, in the ``plugins`` folder of your settings.  A plugin of your
own runs Python on this computer, so it loads only once you have trusted
it (Manage Plugins in the window, which uses the same trusted folders as
icLogic); until then it is listed, not run.  One you make with New
Plugin is yours, and trusted as it is made; one an agent writes waits
for you like any other.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..plugin_api import API_VERSION, Builder, Command, Context, PluginAPI

SHIPPED = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "plugins")


def user_folder() -> str:
    from . import prefs
    return os.path.join(prefs.config_dir(), "plugins")


@dataclass
class Plugin:
    id: str
    name: str
    folder: str
    version: str = ""
    description: str = ""
    shipped: bool = False
    loaded: bool = False
    trusted: bool = False
    error: str = ""
    builders: List[str] = field(default_factory=list)
    commands: List[str] = field(default_factory=list)
    entry: str = "plugin.py"

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "version": self.version,
                "description": self.description, "shipped": self.shipped,
                "loaded": self.loaded, "trusted": self.trusted,
                "error": self.error, "builders": list(self.builders),
                "commands": list(self.commands), "folder": self.folder}


class Registry:
    """Every plugin found, and what the loaded ones added."""

    def __init__(self) -> None:
        self.plugins: Dict[str, Plugin] = {}
        self.builders: Dict[str, Builder] = {}
        self.commands: Dict[str, Command] = {}
        self.features: Dict[str, str] = {}       # type name -> plugin id

    def _find(self, table, wanted: str, what: str):
        if wanted in table:
            return table[wanted]
        found = [b for b in table.values()
                 if b.id.split(".", 1)[-1] == wanted
                 or b.title.lower() == str(wanted).lower()]
        if len(found) == 1:
            return found[0]
        raise KeyError("no %s %r; there are %s" % (
            what, wanted, ", ".join(sorted(table)) or "none"))

    def builder(self, wanted: str) -> Builder:
        return self._find(self.builders, wanted, "builder")

    def command(self, wanted: str) -> Command:
        return self._find(self.commands, wanted, "command")

    def tabs(self) -> List[str]:
        """The tabs plugins put things on, the Plugins tab first."""
        out = ["Plugins"]
        for item in list(self.builders.values()) + list(
                self.commands.values()):
            if item.tab not in out:
                out.append(item.tab)
        return out


_REGISTRY: Optional[Registry] = None


def registry() -> Registry:
    """The plugins, found and loaded the first time it is asked for."""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = Registry()
        load_all(_REGISTRY)
    return _REGISTRY


def reload() -> Registry:
    """Every plugin read again from its folder: what changed in one shows
    at once (Reload Plugins)."""
    global _REGISTRY
    if _REGISTRY is not None:
        from .features import FEATURE_TYPES
        for type_name in _REGISTRY.features:
            FEATURE_TYPES.pop(type_name, None)
        for pid in _REGISTRY.plugins:
            sys.modules.pop("inventcraft_plugin_%s" % pid, None)
    _REGISTRY = None
    return registry()


def _folders() -> List[tuple]:
    out = []
    for root, shipped in ((SHIPPED, True), (user_folder(), False)):
        if not os.path.isdir(root):
            continue
        for name in sorted(os.listdir(root)):
            folder = os.path.join(root, name)
            if os.path.isfile(os.path.join(folder, "plugin.json")):
                out.append((folder, shipped))
    return out


def _trusted(folder: str, shipped: bool) -> bool:
    if shipped:
        return True
    from . import rules
    return rules.is_trusted_path(os.path.join(folder, "plugin.json"))


def trust(plugin_id: str) -> Plugin:
    """A plugin of your own allowed to run, from now on; loaded now."""
    from . import rules
    reg = registry()
    plugin = reg.plugins[plugin_id]
    rules.trust_folder(plugin.folder)
    plugin.trusted = True
    if not plugin.loaded:
        _load(reg, plugin)
    return plugin


def load_all(reg: Registry) -> None:
    for folder, shipped in _folders():
        try:
            with open(os.path.join(folder, "plugin.json"),
                      encoding="utf-8") as fh:
                meta = json.load(fh)
        except Exception as exc:                        # noqa: BLE001
            pid = os.path.basename(folder)
            reg.plugins[pid] = Plugin(pid, pid, folder, shipped=shipped,
                                      error="plugin.json: %s" % exc)
            continue
        pid = str(meta.get("id") or os.path.basename(folder))
        if pid in reg.plugins:
            continue                    # a shipped one is not replaced
        plugin = Plugin(pid, str(meta.get("name", pid)), folder,
                        str(meta.get("version", "")),
                        str(meta.get("description", "")), shipped,
                        entry=str(meta.get("entry", "plugin.py")))
        plugin.trusted = _trusted(folder, shipped)
        reg.plugins[pid] = plugin
        if int(meta.get("api", 1)) > API_VERSION:
            plugin.error = ("needs a newer InventCraft (plugin API %s)"
                            % meta.get("api"))
            continue
        if plugin.trusted:
            _load(reg, plugin)


def _load(reg: Registry, plugin: Plugin) -> None:
    path = os.path.join(plugin.folder, plugin.entry)
    before_b, before_c = set(reg.builders), set(reg.commands)
    try:
        spec = importlib.util.spec_from_file_location(
            "inventcraft_plugin_%s" % plugin.id, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        module.setup(PluginAPI(plugin.id, reg, plugin.folder, plugin.name))
        plugin.builders = sorted(set(reg.builders) - before_b)
        plugin.commands = sorted(set(reg.commands) - before_c)
        plugin.loaded = True
        plugin.error = ""
    except Exception as exc:                            # noqa: BLE001
        # what it added before it failed goes again
        for key in set(reg.builders) - before_b:
            reg.builders.pop(key, None)
        for key in set(reg.commands) - before_c:
            reg.commands.pop(key, None)
        import traceback
        tb = traceback.extract_tb(exc.__traceback__)
        where = next((f for f in reversed(tb)
                      if os.path.normcase(f.filename).startswith(
                          os.path.normcase(plugin.folder))), None)
        plugin.error = "%s: %s%s" % (type(exc).__name__, exc,
                                     " (%s line %d)" % (os.path.basename(
                                         where.filename), where.lineno)
                                     if where else "")
        plugin.loaded = False


def needs(type_name: str) -> str:
    """The plugin a feature type comes from, to say what to install."""
    return registry().features.get(type_name, "")


# ------------------------------------------------------ making a new one

TEMPLATE = '''"""{name}: {description}

A plugin for InventCraft.  setup(api) runs when InventCraft starts, or
when you press Reload Plugins; edit this file, save, Reload, try it.
What you can use is in inventcraft/plugin_api.py, and the guide is
Plugins tab > Manage Plugins > Guide.
"""
from inventcraft.plugin_api import (BOOL, CHOICE, INTEGER, NUMBER, Builder,
                                    Command, Field)


def make(v):
    """The answers in, build steps out: the same steps an AI agent sends
    to build (sketch, extrude, primitive, hole, fillet, frame_member...).
    Parameters make the result resizable later."""
    return [
        {{"op": "parameter", "name": "L", "value": v["length"]}},
        {{"op": "parameter", "name": "T", "value": v["thickness"]}},
        {{"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {{"rect": {{"center": [0, 0], "size": ["L", "L/2"]}}}}]}},
        {{"op": "extrude", "sketch": "$s", "distance": "T",
         "name": "Plate"}},
    ]


def hello(ctx):
    """A command: anything you like, with ctx.build, ctx.new_part,
    ctx.run_builder, ctx.ask and ctx.say."""
    answers = ctx.ask("Hello", [Field("size", "Size", NUMBER, 20)])
    if answers is None:
        return
    ctx.new_part([{{"op": "primitive", "kind": "box",
                   "a": answers["size"], "b": answers["size"],
                   "c": answers["size"]}}])
    ctx.say("A %g mm cube" % answers["size"])


def setup(api):
    api.add_builder(Builder(
        id="plate", title="{title}", make=make, icon="icon.svg",
        description="{description}",
        fields=[Field("length", "Length", NUMBER, 100, low=10),
                Field("thickness", "Thickness", NUMBER, 5, low=1)]))
    api.add_command(Command(id="hello", title="Cube", run=hello,
                            icon="box", description="A cube of a size "
                            "you give"))
'''

ICON = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<rect x="4" y="9" width="24" height="14" rx="2" fill="#d5a129"/>'
        '<rect x="4" y="9" width="24" height="4" rx="2" fill="#f0c860"/>'
        '</svg>')


def _safe_id(text: str) -> str:
    out = re.sub(r"[^a-z0-9_]+", "_", (text or "").strip().lower()).strip("_")
    return out or "my_plugin"


def create(name: str, description: str = "", plugin_id: str = "",
           source: str = "", icon_svg: str = "", trusted: bool = False,
           overwrite: bool = False) -> Plugin:
    """A new plugin of your own, in the plugins folder: plugin.json, a
    plugin.py (``source``, or a working example to change), an icon and
    a README.  ``trusted`` for one you make yourself; one an agent wrote
    waits for you to trust it."""
    pid = _safe_id(plugin_id or name)
    folder = os.path.join(user_folder(), pid)
    if os.path.exists(folder) and not overwrite:
        raise FileExistsError("there is a plugin %s already" % pid)
    os.makedirs(folder, exist_ok=True)
    description = description or "a plugin of my own"
    with open(os.path.join(folder, "plugin.json"), "w",
              encoding="utf-8") as fh:
        json.dump({"id": pid, "name": name or pid, "version": "0.1",
                   "api": API_VERSION, "entry": "plugin.py",
                   "description": description}, fh, indent=1)
    title = (name or pid).replace("Builder", "").strip() or "Plate"
    with open(os.path.join(folder, "plugin.py"), "w",
              encoding="utf-8") as fh:
        fh.write(source or TEMPLATE.format(name=name or pid,
                                           description=description,
                                           title=title))
    with open(os.path.join(folder, "icon.svg"), "w", encoding="utf-8") as fh:
        fh.write(icon_svg or ICON)
    with open(os.path.join(folder, "README.md"), "w",
              encoding="utf-8") as fh:
        fh.write("# %s\n\n%s\n\nEdit plugin.py, then Plugins tab > Manage "
                 "Plugins > Reload. The guide: Manage Plugins > Guide.\n"
                 % (name or pid, description))
    if trusted:
        from . import rules
        rules.trust_folder(folder)
    reg = reload()
    return reg.plugins[pid]


def guide() -> str:
    """The guide for makers, as markdown: the same for people (Manage
    Plugins > Guide) and for agents (ic://guide/plugins)."""
    path = os.path.join(SHIPPED, "GUIDE.md")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return "The plugin guide is missing from this installation."


# --------------------------------------------------------- running them

def make_assembly(ws, made: Dict[str, Any], folder: str) -> Dict[str, Any]:
    """An assembly builder's answer made real: each part built and
    saved in ``folder``, then placed in a new assembly saved beside them,
    joints between parts added; every part grounded where it was drawn
    unless it says "grounded": false."""
    from ..bridge import ops
    os.makedirs(folder, exist_ok=True)
    name = str(made.get("name") or "Assembly")
    placed = []
    # parts with the same steps are one file, placed as often as they are
    # used: the parts list counts them.  "part" names the shared file
    # ("Side 18x560x720"); "name" each placed one
    built: Dict[str, str] = {}
    taken: set = set()
    for part in made["parts"]:
        key = json.dumps(part["steps"], sort_keys=True)
        if key in built:
            placed.append((part, built[key]))
            continue
        title = str(part.get("part") or part["name"])
        stem, n = _file_name(title), 2
        while stem.lower() in taken:
            stem = "%s %d" % (_file_name(title), n)
            n += 1
        taken.add(stem.lower())
        d = ops.call(ws, "new_document", {})["doc"]
        result = ops.call(ws, "build", {"doc": d, "ops": part["steps"]})
        if result.get("ok") is False:
            raise ValueError("%s: %s" % (part["name"], result))
        path = os.path.join(folder, stem + ".icpart")
        ops.call(ws, "properties", {"doc": d, "props": {
            "PartNumber": stem, "Description": title}})
        ops.call(ws, "save_document", {"doc": d, "path": path,
                                       "overwrite": True})
        ops.call(ws, "close_document", {"doc": d})
        built[key] = path
        placed.append((part, path))
    asm = ops.call(ws, "new_document", {"type": "assembly"})["doc"]
    asm_path = os.path.join(folder, _file_name(name) + ".icasm")
    ops.call(ws, "save_document", {"doc": asm, "path": asm_path,
                                   "overwrite": True})
    for n, (part, path) in enumerate(placed):
        ops.call(ws, "place_component", {
            "doc": asm, "file": path, "name": part["name"],
            "transform": {"position": list(part.get("position")
                                           or [0, 0, 0])},
            # where the builder drew it, and held there
            "grounded": bool(part.get("grounded", True))})
    for joint in made.get("joints") or []:
        ops.call(ws, "assembly_tool", {
            "doc": asm, "action": "part_joint",
            "components": ["%s:1" % joint["a"], "%s:1" % joint["b"]],
            "kind": joint.get("kind", "tabs"),
            "count": joint.get("count", 2), "tab": joint.get("tab", 10),
            "clearance": joint.get("clearance", 0.15)})
    ops.call(ws, "save_document", {"doc": asm, "path": asm_path,
                                   "overwrite": True})
    return {"doc": asm, "path": asm_path, "folder": folder,
            "parts": [p["name"] for p, _path in placed],
            "files": len(built)}


def _file_name(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*]+', "-", str(text)).strip() or "Part"


def unique_folder(base: str, name: str) -> str:
    folder = os.path.join(base, _file_name(name))
    n = 2
    while os.path.exists(folder):
        folder = os.path.join(base, "%s %d" % (_file_name(name), n))
        n += 1
    return folder


class AgentRunner:
    """A command's Context for an agent: a workspace, a document."""

    def __init__(self, ws, doc: str = "", given=None, folder: str = "") -> None:
        self.ws, self.doc = ws, doc
        self.given = dict(given or {})
        self.folder = folder
        self.said: List[str] = []
        self.made: List[str] = []

    def _entry(self):
        return self.ws.get(self.doc) if (self.doc or self.ws.active) \
            else None

    def kind(self) -> str:
        entry = self._entry() if self.ws.entries else None
        return getattr(entry, "doc_type", "") if entry else ""

    def path(self) -> str:
        entry = self._entry() if self.ws.entries else None
        return getattr(getattr(entry, "document", None), "path", "") \
            if entry else ""

    def parameters(self) -> Dict[str, float]:
        entry = self._entry() if self.ws.entries else None
        doc = getattr(entry, "document", None)
        try:
            return dict(doc.parameter_scope())
        except Exception:                               # noqa: BLE001
            return {}

    def build(self, steps, new: bool = False) -> str:
        from ..bridge import ops
        doc = self.doc
        if new or not doc:
            doc = ops.call(self.ws, "new_document", {})["doc"]
            self.made.append(doc)
            if not self.doc:
                self.doc = doc
        return ops.call(self.ws, "build", {"doc": doc, "ops": steps}).get(
            "summary", "")

    def run_builder(self, builder: str, values) -> Any:
        return run(self.ws, builder, values, folder=self.folder)

    def ask(self, title, fields, given) -> Optional[Dict[str, Any]]:
        from ..plugin_api import read_values
        return read_values(fields, {k: v for k, v in self.given.items()
                                    if k in {f.key for f in fields}},
                           title)

    def say(self, text: str) -> None:
        self.said.append(text)


def run(ws, builder: str, values=None, doc: str = "", folder: str = "",
        dry_run: bool = False) -> Dict[str, Any]:
    """A builder run for an agent (or a command): a part's steps built
    into ``doc`` or a new part; an assembly's parts written into
    ``folder`` and placed."""
    from ..bridge import ops
    found = registry().builder(builder)
    made = found.result(values)
    if isinstance(made, dict):
        if not folder:
            raise ValueError("%s makes an assembly: give folder, where its "
                             "parts and the assembly are saved"
                             % found.title)
        if dry_run:
            return {"builder": found.id, "dry_run": True,
                    "parts": [p["name"] for p in made["parts"]]}
        out = make_assembly(ws, made, folder)
        out["builder"] = found.id
        return out
    if not doc:
        doc = ops.call(ws, "new_document", {})["doc"]
    out = ops.call(ws, "build", {"doc": doc, "ops": made,
                                 "dry_run": dry_run})
    out["builder"] = found.id
    out["doc"] = doc
    return out


def run_command(ws, command: str, doc: str = "", values=None,
                folder: str = "") -> Dict[str, Any]:
    """A command run for an agent; ``values`` answer what it asks."""
    found = registry().command(command)
    runner = AgentRunner(ws, doc, values, folder)
    found.run(Context(runner))
    return {"command": found.id, "said": runner.said, "doc": runner.doc,
            "made": runner.made}
