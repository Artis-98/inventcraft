"""What a plugin may use: the one part of InventCraft promised not to
change between releases (plugin API 1).

A plugin is a folder with a ``plugin.json`` and a Python file whose
``setup(api)`` is called once at start, or again when Reload Plugins is
pressed:

    {"id": "cabinet", "name": "Cabinet Builder", "version": "1.0",
     "api": 1, "entry": "plugin.py", "description": "..."}

    def setup(api):
        api.add_builder(Builder(...))
        api.add_command(Command(...))

It can add three kinds of thing:

**Builders**: a few questions (fields) and ``make(values)``.  ``make``
answers either with a list of build steps (the same steps an AI agent
sends to ``build``), which make one part, or with an assembly:

    {"name": "Cabinet",
     "parts": [{"name": "Left side", "steps": [...],
                "position": [x, y, z]}, ...],
     "joints": [{"kind": "tabs", "a": "Left side", "b": "Bottom",
                 "count": 2, "tab": 40}]}

where every part is written to a file of its own and placed, so the
parts list counts them and an exploded view pulls them apart.  Either
way the result is ordinary features, which open and edit anywhere,
plugin or not.

**Commands**: a button that runs ``run(ctx)``; ``ctx`` (a ``Context``)
can build into the open part, make a new one, run a builder, ask
questions in a dialog and say something in the status bar.

**Feature types**: ``register_feature`` for a feature class of the
plugin's own (see core/features.py).  Prefer builders: a part with a
plugin's feature opened without the plugin keeps it but cannot build it.

Every builder and command can name its ``icon`` (a .png or .svg in the
plugin's folder, or the name of one of InventCraft's own), its ``tab``
(the Plugins tab, or a tab of the plugin's own, "Woodwork" say) and its
``panel`` (the plugin's name when not given).  Search commands finds
them; agents run them with the ``plugins`` tool.

Nothing else in InventCraft is for plugins: what is not here may change
in any release.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

API_VERSION = 1

# field kinds a builder's question can be
NUMBER, INTEGER, CHOICE, BOOL, TEXT = "number", "int", "choice", "bool", "text"
PLUGINS_TAB = "Plugins"


@dataclass
class Field:
    """One question a builder (or ``ctx.ask``) asks."""

    key: str
    label: str
    kind: str = NUMBER
    default: Any = 0
    tip: str = ""
    unit: str = "mm"                    # for numbers: mm, deg or ""
    choices: Sequence[Any] = ()         # for CHOICE: values, or (value, label)
    low: Optional[float] = None
    high: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        out = {"key": self.key, "label": self.label, "kind": self.kind,
               "default": self.default}
        if self.tip:
            out["tip"] = self.tip
        if self.kind == NUMBER and self.unit:
            out["unit"] = self.unit
        if self.choices:
            out["choices"] = [c[0] if isinstance(c, (list, tuple)) else c
                              for c in self.choices]
        if self.low is not None:
            out["min"] = self.low
        if self.high is not None:
            out["max"] = self.high
        return out

    def read(self, value: Any) -> Any:
        """A value given for this field, checked and in its own type."""
        if value is None:
            value = self.default
        if self.kind == NUMBER:
            value = float(value)
        elif self.kind == INTEGER:
            value = int(value)
        elif self.kind == BOOL:
            value = bool(value)
        elif self.kind == CHOICE:
            allowed = [c[0] if isinstance(c, (list, tuple)) else c
                       for c in self.choices]
            if value not in allowed:
                raise ValueError("%s is one of %s" % (
                    self.label, ", ".join(str(a) for a in allowed)))
        else:
            value = str(value)
        if self.kind in (NUMBER, INTEGER):
            if self.low is not None and value < self.low:
                raise ValueError("%s is at least %g" % (self.label, self.low))
            if self.high is not None and value > self.high:
                raise ValueError("%s is at most %g" % (self.label,
                                                       self.high))
        return value


def read_values(fields: Sequence[Field], given: Optional[Dict[str, Any]],
                title: str = "") -> Dict[str, Any]:
    """Every field's value: the given ones checked, the rest their
    defaults.  An unknown name is refused, not ignored."""
    given = dict(given or {})
    known = {f.key for f in fields}
    extra = [k for k in given if k not in known]
    if extra:
        raise ValueError("%s has no %s; it asks for %s" % (
            title or "it", ", ".join(extra), ", ".join(sorted(known))))
    return {f.key: f.read(given.get(f.key)) for f in fields}


@dataclass
class Builder:
    """Questions, and the build steps (or the assembly) their answers
    make."""

    id: str
    title: str
    make: Callable[[Dict[str, Any]], Any]
    fields: List[Field] = field(default_factory=list)
    description: str = ""
    icon: str = "box"
    tab: str = PLUGINS_TAB
    panel: str = ""
    plugin: str = ""                    # filled in when it is added

    def values(self, given: Optional[Dict[str, Any]] = None
               ) -> Dict[str, Any]:
        return read_values(self.fields, given, self.title)

    def result(self, given: Optional[Dict[str, Any]] = None) -> Any:
        """What ``make`` answers: steps (a part) or a dict (an assembly),
        checked for shape so a mistake is said plainly."""
        made = self.make(self.values(given))
        if isinstance(made, dict):
            parts = made.get("parts")
            if not isinstance(parts, list) or not parts:
                raise ValueError("%s: an assembly needs parts: [{name, "
                                 "steps, position}]" % self.title)
            for n, part in enumerate(parts):
                if not part.get("name") or not isinstance(
                        part.get("steps"), list):
                    raise ValueError("%s: parts[%d] needs a name and "
                                     "steps" % (self.title, n))
            return made
        if not isinstance(made, list):
            raise ValueError("%s: make() answers with a list of build "
                             "steps, or {parts: [...]} for an assembly"
                             % self.title)
        return list(made)

    def steps(self, given: Optional[Dict[str, Any]] = None
              ) -> List[Dict[str, Any]]:
        made = self.result(given)
        return made if isinstance(made, list) else made["parts"][0]["steps"]

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "description": self.description, "plugin": self.plugin,
                "tab": self.tab, "fields": [f.to_dict() for f in self.fields]}


@dataclass
class Command:
    """A button that runs ``run(ctx)``."""

    id: str
    title: str
    run: Callable[["Context"], Any]
    description: str = ""
    icon: str = "settings"
    tab: str = PLUGINS_TAB
    panel: str = ""
    plugin: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "description": self.description, "plugin": self.plugin,
                "tab": self.tab}


class Context:
    """What a command can do; handed to ``Command.run``.  The same in the
    window and for an agent, so a command works for both."""

    def __init__(self, runner) -> None:
        self._runner = runner

    @property
    def kind(self) -> str:
        """What is open: "part", "assembly", "drawing" or ""."""
        return self._runner.kind()

    @property
    def path(self) -> str:
        """The open document's file, "" if it was never saved."""
        return self._runner.path()

    def parameters(self) -> Dict[str, float]:
        """The open document's parameters by name, as numbers."""
        return self._runner.parameters()

    def build(self, steps: List[Dict[str, Any]]) -> str:
        """Build steps into the open part, as one undoable change; the
        build's summary."""
        return self._runner.build(steps, new=False)

    def new_part(self, steps: List[Dict[str, Any]]) -> str:
        return self._runner.build(steps, new=True)

    def run_builder(self, builder: str,
                    values: Optional[Dict[str, Any]] = None) -> Any:
        return self._runner.run_builder(builder, values or {})

    def ask(self, title: str, fields: Sequence[Field],
            given: Optional[Dict[str, Any]] = None
            ) -> Optional[Dict[str, Any]]:
        """Questions in a dialog (in the window), or the values an agent
        gave; None when the person cancels."""
        return self._runner.ask(title, list(fields), dict(given or {}))

    def say(self, text: str) -> None:
        """A line in the status bar, or in the agent's answer."""
        self._runner.say(str(text))


class PluginAPI:
    """Handed to a plugin's ``setup``: what it may add."""

    version = API_VERSION

    def __init__(self, plugin_id: str, registry, folder: str = "",
                 name: str = "") -> None:
        self._id = plugin_id
        self._registry = registry
        self.folder = folder
        self.name = name or plugin_id

    def _own(self, item) -> None:
        item.plugin = self._id
        if not item.id.startswith(self._id + "."):
            item.id = "%s.%s" % (self._id, item.id)
        if item.icon and os.path.splitext(item.icon)[1].lower() in (
                ".png", ".svg") and not os.path.isabs(item.icon):
            item.icon = os.path.join(self.folder, item.icon)
        if not item.panel:
            item.panel = self.name

    def add_builder(self, builder: Builder) -> Builder:
        self._own(builder)
        self._registry.builders[builder.id] = builder
        return builder

    def add_command(self, command: Command) -> Command:
        self._own(command)
        self._registry.commands[command.id] = command
        return command

    def register_feature(self, cls) -> None:
        """A feature type of the plugin's own, saved in parts by its
        ``type_name`` (which should start with the plugin's id)."""
        from .core.features import FEATURE_TYPES
        FEATURE_TYPES[cls.type_name] = cls
        self._registry.features[cls.type_name] = self._id
