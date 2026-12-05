"""Finding and loading plugins (see plugin_api for what one is).

Two places hold them: the plugins shipped with InventCraft (the
``plugins`` folder inside the program, trusted as the program is) and
your own, in the ``plugins`` folder of your settings.  A plugin of your
own runs Python on this computer, so it loads only once you have trusted
its folder (Manage Plugins in the window, which uses the same trusted
folders as icLogic); until then it is listed, not run.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..plugin_api import API_VERSION, Builder, PluginAPI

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

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "version": self.version,
                "description": self.description, "shipped": self.shipped,
                "loaded": self.loaded, "trusted": self.trusted,
                "error": self.error, "builders": list(self.builders),
                "folder": self.folder}


class Registry:
    """Every plugin found, and what the loaded ones added."""

    def __init__(self) -> None:
        self.plugins: Dict[str, Plugin] = {}
        self.builders: Dict[str, Builder] = {}
        self.features: Dict[str, str] = {}       # type name -> plugin id

    def builder(self, wanted: str) -> Builder:
        if wanted in self.builders:
            return self.builders[wanted]
        found = [b for b in self.builders.values()
                 if b.id.split(".", 1)[-1] == wanted
                 or b.title.lower() == wanted.lower()]
        if len(found) == 1:
            return found[0]
        raise KeyError("no builder %r; there are %s" % (
            wanted, ", ".join(sorted(self.builders)) or "none"))


_REGISTRY: Optional[Registry] = None


def registry() -> Registry:
    """The plugins, found and loaded the first time it is asked for."""
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = Registry()
        load_all(_REGISTRY)
    return _REGISTRY


def reload() -> Registry:
    global _REGISTRY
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
                        str(meta.get("description", "")), shipped)
        plugin.trusted = _trusted(folder, shipped)
        reg.plugins[pid] = plugin
        if int(meta.get("api", 1)) > API_VERSION:
            plugin.error = ("needs a newer InventCraft (plugin API %s)"
                            % meta.get("api"))
            continue
        plugin._entry = str(meta.get("entry", "plugin.py"))
        if plugin.trusted:
            _load(reg, plugin)


def _load(reg: Registry, plugin: Plugin) -> None:
    path = os.path.join(plugin.folder, getattr(plugin, "_entry",
                                               "plugin.py"))
    try:
        spec = importlib.util.spec_from_file_location(
            "inventcraft_plugin_%s" % plugin.id, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        before = set(reg.builders)
        module.setup(PluginAPI(plugin.id, reg))
        plugin.builders = sorted(set(reg.builders) - before)
        plugin.loaded = True
        plugin.error = ""
    except Exception as exc:                            # noqa: BLE001
        plugin.error = "%s: %s" % (type(exc).__name__, exc)
        plugin.loaded = False


def needs(type_name: str) -> str:
    """The plugin a feature type comes from, to say what to install."""
    return registry().features.get(type_name, "")
