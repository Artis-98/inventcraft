"""Finding, loading and running plugins (see plugin_api for what one is).

Every plugin can be switched on and off in Manage Plugins.  The ones
shipped with InventCraft start off: they come with it, ready, and run
only once somebody wants them.  One of your own starts on, once trusted.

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
import math
import os
import re
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..plugin_api import (API_VERSION, Builder, Command, Context, FileFormat,
                          ImportContext, PluginAPI)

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
    formats: List[str] = field(default_factory=list)
    entry: str = "plugin.py"
    # who made it, its home page, and the work of others it stands on:
    # [{"name", "what", "url", "licence"}], shown in Manage Plugins
    author: str = ""
    homepage: str = ""
    credits: List[Dict[str, str]] = field(default_factory=list)
    # switched on (Manage Plugins); and the files it opens, from its
    # plugin.json, known while it is off so opening one can offer it
    on: bool = True
    opens: List[str] = field(default_factory=list)

    def logo(self, dark: bool = False) -> str:
        """Its logo's file: logo.png or logo.svg in its folder, and
        logo.dark.png for the dark schemes; "" when it has none (one is
        then drawn from its name, never the same as another's)."""
        for name in (("logo.dark.png", "logo.dark.svg") if dark else ()) \
                + ("logo.png", "logo.svg"):
            path = os.path.join(self.folder, name)
            if os.path.isfile(path):
                return path
        return ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "version": self.version,
                "description": self.description, "shipped": self.shipped,
                "loaded": self.loaded, "trusted": self.trusted,
                "error": self.error, "builders": list(self.builders),
                "commands": list(self.commands),
                "formats": list(self.formats), "folder": self.folder,
                "on": self.on, "opens": list(self.opens),
                "author": self.author, "homepage": self.homepage,
                "credits": [dict(c) for c in self.credits]}


class Registry:
    """Every plugin found, and what the loaded ones added."""

    def __init__(self) -> None:
        self.plugins: Dict[str, Plugin] = {}
        self.builders: Dict[str, Builder] = {}
        self.commands: Dict[str, Command] = {}
        self.features: Dict[str, str] = {}       # type name -> plugin id
        self.formats: Dict[str, FileFormat] = {}

    def format_for(self, path: str) -> Optional[FileFormat]:
        """The plugin format that reads ``path``, by its extension."""
        ext = os.path.splitext(str(path))[1].lower()
        for fmt in self.formats.values():
            if ext in fmt.extensions:
                return fmt
        return None

    def _find(self, table, wanted: str, what: str):
        if wanted in table:
            return table[wanted]
        found = [b for b in table.values()
                 if b.id.split(".", 1)[-1] == wanted
                 or b.title.lower() == str(wanted).lower()]
        if len(found) == 1:
            return found[0]
        off = [p.name for p in self.plugins.values() if not p.on]
        raise KeyError("no %s %r; there are %s%s" % (
            what, wanted, ", ".join(sorted(table)) or "none",
            "; switched off (the user switches one on in Manage Plugins): "
            "%s" % ", ".join(off) if off else ""))

    def switched_off_for(self, path: str) -> Optional["Plugin"]:
        """A plugin that is off and opens this kind of file."""
        ext = os.path.splitext(str(path))[1].lower()
        for p in self.plugins.values():
            if not p.on and ext in p.opens:
                return p
        return None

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
            name = "inventcraft_plugin_%s" % pid
            for key in [k for k in sys.modules
                        if k == name or k.startswith(name + ".")]:
                sys.modules.pop(key, None)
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


SWITCHES = "plugins.json"


def _switches() -> Dict[str, bool]:
    from . import prefs
    try:
        with open(os.path.join(prefs.config_dir(), SWITCHES),
                  encoding="utf-8") as fh:
            data = json.load(fh)
        return {str(k): bool(v) for k, v in (data.get("on") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def is_on(plugin_id: str, shipped: bool) -> bool:
    """Switched on: as the person last set it, else a shipped plugin
    off and one of their own on."""
    return _switches().get(plugin_id, not shipped)


def switch(plugin_id: str, on: bool) -> Registry:
    """A plugin switched on or off, remembered, and the plugins read
    again so it comes or goes at once."""
    from . import prefs
    data = _switches()
    data[plugin_id] = bool(on)
    os.makedirs(prefs.config_dir(), exist_ok=True)
    with open(os.path.join(prefs.config_dir(), SWITCHES), "w",
              encoding="utf-8") as fh:
        json.dump({"on": data}, fh, indent=1)
    return reload()


def trust(plugin_id: str) -> Plugin:
    """A plugin of your own allowed to run, from now on; loaded now."""
    from . import rules
    reg = registry()
    plugin = reg.plugins[plugin_id]
    rules.trust_folder(plugin.folder)
    plugin.trusted = True
    if not plugin.loaded and plugin.on:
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
        plugin.author = str(meta.get("author", "") or "")
        plugin.homepage = str(meta.get("homepage", "") or "")
        plugin.credits = [
            {k: str(c.get(k, "") or "") for k in ("name", "what", "url",
                                                  "licence")}
            for c in meta.get("credits") or [] if isinstance(c, dict)]
        plugin.trusted = _trusted(folder, shipped)
        plugin.on = is_on(pid, shipped)
        plugin.opens = [("." + str(e).lstrip(".")).lower()
                        for e in meta.get("opens") or []]
        reg.plugins[pid] = plugin
        if int(meta.get("api", 1)) > API_VERSION:
            plugin.error = ("needs a newer InventCraft (plugin API %s)"
                            % meta.get("api"))
            continue
        if plugin.trusted and plugin.on:
            _load(reg, plugin)


def _load(reg: Registry, plugin: Plugin) -> None:
    path = os.path.join(plugin.folder, plugin.entry)
    before_b, before_c = set(reg.builders), set(reg.commands)
    before_f = set(reg.formats)
    try:
        # a package of its folder, so a plugin of several files can say
        # ``from . import helper``
        spec = importlib.util.spec_from_file_location(
            "inventcraft_plugin_%s" % plugin.id, path,
            submodule_search_locations=[plugin.folder])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        module.setup(PluginAPI(plugin.id, reg, plugin.folder, plugin.name))
        plugin.builders = sorted(set(reg.builders) - before_b)
        plugin.commands = sorted(set(reg.commands) - before_c)
        plugin.formats = sorted(set(reg.formats) - before_f)
        plugin.loaded = True
        plugin.error = ""
    except Exception as exc:                            # noqa: BLE001
        # what it added before it failed goes again
        for key in set(reg.builders) - before_b:
            reg.builders.pop(key, None)
        for key in set(reg.commands) - before_c:
            reg.commands.pop(key, None)
        for key in set(reg.formats) - before_f:
            reg.formats.pop(key, None)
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


def format_for(path: str) -> Optional[FileFormat]:
    """The plugin format that opens ``path``, None when no plugin does
    (or InventCraft reads that kind of file itself)."""
    from . import fileformat
    ext = os.path.splitext(str(path))[1].lower()
    if ext in fileformat.own_extensions():
        return None
    return registry().format_for(path)


def format_patterns() -> List[tuple]:
    """(title, "*.ipt *.iam") of every plugin format, for file dialogs."""
    try:
        reg = registry()
    except Exception:                                   # noqa: BLE001
        return []
    return [(f.title, f.patterns()) for f in reg.formats.values()]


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

def _builder_presentations(made):
    """Check occurrence references before the builder writes any files."""
    presentations = made.get("presentations", [])
    if not isinstance(presentations, list):
        raise ValueError("presentations must be a list of named views")
    if not presentations:
        return []
    part_names = {part["name"] for part in made["parts"]}
    if len(part_names) != len(made["parts"]):
        raise ValueError("presentations require unique part occurrence names")
    view_names = set()
    for view in presentations:
        if not isinstance(view, dict) or not isinstance(view.get("name"), str) or not view["name"].strip():
            raise ValueError("each presentation needs a name")
        if view["name"] in view_names:
            raise ValueError("duplicate presentation name: %s" % view["name"])
        view_names.add(view["name"])
        steps = view.get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("%s needs at least one step" % view["name"])
        for step in steps:
            if not isinstance(step, dict) or not isinstance(step.get("title"), str):
                raise ValueError("%s: each presentation step needs a title" % view["name"])
            moves = step.get("moves")
            if not isinstance(moves, list) or not moves:
                raise ValueError("%s: each step needs a list of moves" % view["name"])
            for move in moves:
                names = move.get("parts") if isinstance(move, dict) else None
                if not isinstance(names, list) or not names:
                    raise ValueError("%s: each move needs part names" % view["name"])
                for name in names:
                    if not isinstance(name, str) or name not in part_names:
                        raise ValueError("%s: unknown part occurrence %r" % (view["name"], name))
                try:
                    valid_lift = math.isfinite(float(move["lift"]))
                except (KeyError, TypeError, ValueError, OverflowError):
                    valid_lift = False
                if not valid_lift:
                    raise ValueError("%s: each move needs a finite lift in mm" % view["name"])
    return presentations


def make_assembly(ws, made: Dict[str, Any], folder: str) -> Dict[str, Any]:
    """An assembly builder's answer made real: each part built and
    saved in ``folder``, then placed in a new assembly saved beside them,
    joints between parts added; every part grounded where it was drawn
    unless it says "grounded": false."""
    from ..bridge import ops
    from ..bridge import assembly_ops
    from . import explode
    presentations = _builder_presentations(made)
    placements = []
    for part in made["parts"]:
        label = part["name"].strip()
        if not label or not re.fullmatch(r"[^/\\]+", label):
            raise ValueError("invalid part occurrence name %r" % part["name"])
        transform = part.get("transform")
        if transform is None:
            transform = {"position": part.get("position") or [0, 0, 0]}
        elif "position" in part:
            raise ValueError("give position or transform for %s" % label)
        placements.append(assembly_ops.parse_transform(transform))
    if made.get("require_empty_folder") and os.path.exists(folder) and (
            not os.path.isdir(folder) or os.listdir(folder)):
        raise ValueError("Choose a new or empty folder for this assembly.")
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
    entry = ws.get(asm)
    assembly = entry.document
    if "recipe" in made:
        assembly.properties["InventCraftRecipe"] = json.dumps(made["recipe"], sort_keys=True)

    def place_all():
        occurrences = {}
        for (part, path), placement in zip(placed, placements):
            occurrence = assembly.place(path, label=part["name"].strip())
            occurrence.placement = placement
            occurrence.grounded = bool(part.get("grounded", True))
            occurrences[part["name"]] = occurrence.id
        for presentation in presentations:
            view = explode.ExplodedView(presentation["name"])
            for number, step in enumerate(presentation["steps"], 1):
                view.titles[number] = step["title"]
                for move in step["moves"]:
                    view.add(explode.Move(
                        step=number,
                        occurrences=[occurrences[name] for name in move["parts"]],
                        direction=[0, 0, 1], distance=float(move["lift"]),
                        trail=bool(move.get("trail", False))))
            assembly.exploded.append(view)

    # A generated assembly may contain thousands of repeated pieces. Solve
    # once after placing them, keeping the normal assembly rollback on error.
    assembly_ops._apply(entry, place_all, lambda _made, _report: {},
                        what="place builder parts")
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
    # no trailing dots or spaces either: Windows drops them
    return re.sub(r'[<>:"/\\|?*]+', "-", str(text)).strip().rstrip(
        ". ") or "Part"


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

    def export(self, path: str, up: str = "", keep: bool = False) -> str:
        entry = self._entry() if self.ws.entries else None
        if entry is None:
            raise ValueError("no part or assembly is open")
        return export_document(entry.document, path, up, keep)

    def ask(self, title, fields, given) -> Optional[Dict[str, Any]]:
        from ..plugin_api import read_values
        return read_values(fields, {k: v for k, v in self.given.items()
                                    if k in {f.key for f in fields}},
                           title)

    def say(self, text: str) -> None:
        self.said.append(text)


def export_document(document, path: str, up: str = "",
                    keep: bool = False) -> str:
    """``Context.export``: a part or assembly written over ``path``."""
    from . import exportall, kernel, printing, threemf
    ext = os.path.splitext(path)[1].lower()
    occurrences = getattr(document, "occurrences", None)
    if occurrences is not None:
        # an assembly: what is shown of it
        parts = threemf.pieces_of(document)
        shape = kernel.compound([p[1] for p in parts]) if parts else None
    else:
        parts = (threemf.pieces_of(document) if ext == ".3mf"
                 else exportall._parts(document))
        shape = document.shape
    if shape is None or not parts:
        raise ValueError("there is nothing to export")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    if up == "best":
        up = printing.suggest(shape)[0].up
    if up and up not in printing.UPS:
        raise ValueError("up is one of %s, or best" % ", ".join(
            printing.UPS))
    if ext == ".3mf" and occurrences is not None:
        # each by its name and in its colour, as Export writes them
        return threemf.write_assembly(path, document, keep=keep,
                                      up="" if keep else up)
    if ext == ".3mf":
        if up and not keep:
            from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
            turn = printing.turn_to(up)
            parts = [(p[0], BRepBuilderAPI_Transform(p[1], turn, True)
                      .Shape()) + tuple(p[2:]) for p in parts]
        threemf.write(path, threemf.at_origin(parts, keep),
                      source=getattr(document, "path", "") or "")
        return path
    from . import fileio
    if ext == ".stl" and up:
        shape = printing.orient(shape, up)
    fileio.write_shape(shape, path)
    return path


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


# ------------------------------------------------------ foreign files

class ImportRunner:
    """An ImportContext's work: documents written through a workspace,
    as an agent's build writes them."""

    def __init__(self, ws, folder: str, progress=None, confirm=None,
                 ask=None) -> None:
        self.ws = ws
        self.folder = folder
        self.notes: List[str] = []
        self.made: List[str] = []
        self._progress = progress
        self._confirm = confirm
        self._ask = ask
        self._taken: set = set()
        # report lines that belong to a document, gone if it is discarded
        self._said_for: Dict[str, List[str]] = {}
        os.makedirs(folder, exist_ok=True)

    # what the plugin is told / asked
    def progress(self, text: str, done: int, total: int) -> None:
        if self._progress is not None:
            self._progress(text, done, total)

    def note(self, text: str) -> None:
        self.notes.append(text)

    def confirm(self, question: str) -> bool:
        return bool(self._confirm(question)) if self._confirm else False

    def ask(self, title, fields, given):
        if self._ask is not None:
            return self._ask(title, fields, given)
        from ..plugin_api import read_values
        return read_values(fields, given, title)

    # documents
    def _path(self, name: str, ext: str) -> str:
        stem, n = _file_name(name), 2
        while stem.lower() + ext in self._taken or os.path.exists(
                os.path.join(self.folder, stem + ext)):
            stem = "%s %d" % (_file_name(name), n)
            n += 1
        self._taken.add(stem.lower() + ext)
        return os.path.join(self.folder, stem + ext)

    def part(self, name, steps, step_file, properties, colour,
             file_name="", hide_planes=False, separate_bodies=True,
             sheet_metal=None, material="") -> str:
        from ..bridge import ops
        import shutil
        if not steps and not step_file:
            raise ValueError("%s: give steps or a step_file" % name)
        path = self._path(file_name or name, ".icpart")
        ops_list = list(steps or [])
        if step_file:
            # the body's file goes beside the part, named from it, so the
            # folder can be moved or sent whole
            stem = os.path.splitext(os.path.basename(path))[0]
            copy = os.path.join(self.folder, stem + ".step")
            if os.path.abspath(copy) != os.path.abspath(step_file):
                shutil.copyfile(step_file, copy)
            ops_list.append({"op": "import", "path": os.path.basename(copy),
                             "name": name, "operation": "new",
                             "split_bodies": bool(separate_bodies)})
        doc = ops.call(self.ws, "new_document", {})["doc"]
        try:
            entry = self.ws.get(doc)
            # a relative STEP path is found beside the part: say where the
            # part will be before the import is built
            entry.document.path = path
            result = ops.call(self.ws, "build", {"doc": doc, "ops": ops_list})
            if result.get("ok") is False:
                raise ValueError("%s: %s" % (name, result.get("error")
                                             or result))
            if sheet_metal:
                said = make_sheet_metal(entry.document, sheet_metal)
                if said:
                    line = "%s: %s" % (name, said)
                    self.note(line)
                    self._said_for.setdefault(
                        os.path.abspath(path), []).append(line)
            if hide_planes:
                document = entry.document
                for plane in list(getattr(document, "planes", {}) or {}):
                    if plane not in ("XY", "XZ", "YZ"):
                        document.set_plane_visible(plane, False)
            props = {"PartNumber": name}
            props.update({k: v for k, v in properties.items()
                          if v not in (None, "")})
            ops.call(self.ws, "properties", {"doc": doc, "props": props})
            if material:
                try:
                    ops.call(self.ws, "properties",
                             {"doc": doc, "material": material})
                except Exception:                       # noqa: BLE001
                    pass
            if colour:
                try:
                    ops.call(self.ws, "properties",
                             {"doc": doc, "appearance": colour})
                except Exception:                       # noqa: BLE001
                    pass
            ops.call(self.ws, "save_document", {"doc": doc, "path": path,
                                                "overwrite": True})
        except Exception as exc:
            self._taken.discard(os.path.basename(path).lower())
            raise ValueError(str(getattr(exc, "message", "") or exc)) \
                from exc
        finally:
            try:
                ops.call(self.ws, "close_document", {"doc": doc})
            except Exception:                           # noqa: BLE001
                pass
        self.made.append(path)
        return path

    def assembly(self, name, components, properties, file_name="",
                 constraints=()) -> str:
        from ..bridge import ops
        from ..bridge.assembly_ops import parse_transform
        path = self._path(file_name or name, ".icasm")
        asm = ops.call(self.ws, "new_document", {"type": "assembly"})["doc"]
        try:
            # where it will be, so its parts are linked relative to it;
            # saved once, at the end (a second save keeps an old version)
            doc = self.ws.get(asm).document
            doc.path = path
            placed = {}
            for n, comp in enumerate(components):
                transform = {"position": [float(v) for v in
                                          comp.get("position") or (0, 0, 0)]}
                turn = _axis_angle(comp.get("rotation"))
                if turn is not None:
                    transform["rotate"] = {"axis": turn[0],
                                           "angle": turn[1]}
                # put in straight, and built once when all are: by way of
                # place_component each one rebuilt all before it, and 300
                # parts took minutes
                if not os.path.isfile(comp["file"]):
                    raise ValueError("no such file: %s" % comp["file"])
                o = doc.place(os.path.abspath(comp["file"]), label=str(
                    comp.get("name") or os.path.splitext(os.path.basename(
                        comp["file"]))[0]).replace("/", "-").replace(
                            "\\", "-"))
                o.placement = parse_transform(transform)
                o.grounded = bool(comp.get("grounded", True)) \
                    or bool(constraints)
                placed[n] = o.id
            doc.rebuild()
            bad = next((o for o in doc.occurrences if o.error), None)
            if bad is not None:
                raise ValueError("%s: %s" % (bad.name, bad.error))
            if constraints:
                self._constrain(name, doc, components,
                                placed, constraints)
            if properties:
                try:
                    ops.call(self.ws, "properties",
                             {"doc": asm, "props": dict(properties)})
                except Exception:                       # noqa: BLE001
                    pass
            ops.call(self.ws, "save_document", {"doc": asm, "path": path,
                                                "overwrite": True})
        finally:
            try:
                ops.call(self.ws, "close_document", {"doc": asm})
            except Exception:                           # noqa: BLE001
                pass
        self.made.append(path)
        return path

    def _constrain(self, name, doc, components, placed, wanted) -> None:
        from . import carried
        self.progress("Constraining %s" % name, 0, 0)
        done, left, loose = carried.carry(doc, placed, wanted)
        # one that lost something that held it stays where it is
        free = [placed[n] for n, c in enumerate(components)
                if not c.get("grounded", True) and placed[n] not in loose]
        if done:
            self.note("%s: %d constraint(s) carried over" % (name, done))
        why = {}
        for who, reason in left:
            why.setdefault(reason, []).append(who)
        for reason, names in why.items():
            self.note("%s: %s left out, %s" % (
                name, ", ".join(names[:5]) + (
                    " and %d more" % (len(names) - 5)
                    if len(names) > 5 else ""), reason))
        if free and done > carried.MOST:
            self.note("%s: every component stays grounded, as so many "
                      "constraints are slow to solve; unground the ones you "
                      "want to move" % name)
        elif free and not carried.let_go(doc, free):
            self.note("%s: every component stays grounded; let go, its "
                      "constraints would move some" % name)

    def discard(self, path: str) -> None:
        path = os.path.abspath(path)
        if os.path.dirname(path) != os.path.abspath(self.folder):
            raise ValueError("only what this import made can be discarded")
        for p in (path, os.path.splitext(path)[0] + ".step"):
            if p in [os.path.abspath(m) for m in self.made] or p != path:
                try:
                    os.remove(p)
                except OSError:
                    pass
        self.made = [m for m in self.made if os.path.abspath(m) != path]
        for line in self._said_for.pop(path, []):
            if line in self.notes:
                self.notes.remove(line)
        self._taken.discard(os.path.basename(path).lower())

    def measure(self, path: str) -> Dict[str, Any]:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".icpart":
            from .document import Document
            doc = Document.load(path)
            doc.rebuild()
            shape = doc.shape
        else:
            from . import fileio
            shape = fileio.read_shape(path)
        return measure_shape(shape)


def make_sheet_metal(doc, how: Dict[str, Any]) -> str:
    """A part made sheet metal, from its biggest flat face, for its flat
    pattern; what was done, "" for nothing.  ``how`` gives the file's
    thickness, K-factor and bend radius, or ``auto``: only a body that
    is an even sheet no thicker than 20 mm, with bends, whose flat
    pattern holds its volume, is taken for one."""
    from . import kernel, sheetmetal
    from .features import plane_from_face
    doc.rebuild()
    shape = doc.shape
    if shape is None or doc.sheet_metal is not None:
        return ""
    solids = kernel.explore(shape, __import__(
        "OCP.TopAbs", fromlist=["TopAbs_SOLID"]).TopAbs_SOLID)
    if len(solids) != 1:
        return ""
    flat = [f for f in kernel.faces(shape) if plane_from_face(f) is not None]
    if not flat:
        return ""
    base = max(flat, key=kernel.face_area)
    auto = bool(how.get("auto"))

    def num(key):
        value = how.get(key)
        return None if value in (None, "") else "%g" % float(value)

    thickness = num("thickness")
    if thickness is None:
        try:
            measured = sheetmetal.measure(doc, base)
        except Exception:                               # noqa: BLE001
            measured = None
        if measured is None or measured <= 0:
            return ""
        thickness = ("%.4f" % measured).rstrip("0").rstrip(".")
    if auto and float(thickness) > 20.0:
        return ""
    sheetmetal.convert(doc, thickness=thickness, base_face=base,
                       bend_radius=num("bend_radius"),
                       k_factor=num("k_factor"))
    doc.rebuild()
    try:
        pattern = sheetmetal.flat_pattern(doc)
    except Exception as exc:                            # noqa: BLE001
        pattern = None
        why = str(exc)
    if auto:
        keep = False
        if pattern is not None and pattern.bends:
            area = measure_shape(pattern.outline())["area"]
            volume = measure_shape(shape)["volume"]
            keep = volume > 0 and abs(volume - area * float(thickness)) \
                <= 0.03 * volume
        if not keep:
            sheetmetal.convert_to_standard(doc)
            for p in ("Thickness", "BendRadius"):
                try:
                    doc.params.remove(p)
                except Exception:                       # noqa: BLE001
                    pass
            doc.rebuild()
            return ""
    if pattern is None:
        return ("made sheet metal, %s mm thick, but its flat pattern did "
                "not unfold: %s" % (thickness, why))
    length, width = pattern.extents()
    return ("made sheet metal, %s mm thick, %d bend(s); flat pattern "
            "%.1f x %.1f mm" % (thickness, len(pattern.bends), length,
                                width))


def measure_shape(shape) -> Dict[str, Any]:
    if shape is None:
        return {"volume": 0.0, "area": 0.0, "solids": 0, "bbox": None}
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    vol, area = GProp_GProps(), GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, vol)
    BRepGProp.SurfaceProperties_s(shape, area)
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    bbox = None
    if not box.IsVoid():
        x0, y0, z0, x1, y1, z1 = box.Get()
        bbox = [[x0, y0, z0], [x1, y1, z1]]
    solids, ex = 0, TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        solids += 1
        ex.Next()
    return {"volume": abs(vol.Mass()), "area": area.Mass(),
            "solids": solids, "bbox": bbox}


def _axis_angle(rotation) -> Optional[tuple]:
    """A rotation matrix (by rows) as (axis, degrees), None for none."""
    if not rotation:
        return None
    import math
    import numpy as np
    m = np.array(rotation, dtype=float)
    # the nearest true rotation: files carry a little noise
    u, _s, vt = np.linalg.svd(m)
    m = u @ vt
    if np.linalg.det(m) < 0:
        raise ValueError("a placement that mirrors cannot be placed")
    cos = max(-1.0, min(1.0, (np.trace(m) - 1.0) / 2.0))
    angle = math.acos(cos)
    if angle < 1e-9:
        return None
    if math.pi - angle < 1e-6:
        # half a turn: the axis is the column of M + I that is longest
        b = (m + np.eye(3)) / 2.0
        k = int(np.argmax(np.diag(b)))
        axis = b[:, k] / math.sqrt(b[k, k])
    else:
        axis = np.array([m[2, 1] - m[1, 2], m[0, 2] - m[2, 0],
                         m[1, 0] - m[0, 1]]) / (2.0 * math.sin(angle))
    return [float(v) for v in axis], math.degrees(angle)


def open_foreign(path: str, folder: str, ws=None, progress=None,
                 confirm=None, ask=None) -> Dict[str, Any]:
    """A file a plugin reads, written out into ``folder``: the document
    to open (``path``), the report's lines (``notes``) and everything
    made (``made``)."""
    fmt = format_for(path)
    if fmt is None:
        raise ValueError("no plugin opens %s files"
                         % os.path.splitext(path)[1])
    if ws is None:
        from ..bridge.workspace import Workspace
        ws = Workspace()
    runner = ImportRunner(ws, folder, progress, confirm, ask)
    top = fmt.open(path, ImportContext(runner))
    if not top or not os.path.isfile(str(top)):
        raise ValueError("%s wrote nothing to open" % fmt.title)
    return {"path": str(top), "notes": list(runner.notes),
            "made": list(runner.made), "format": fmt.id}
