"""What a plugin may use: the one part of InventCraft promised not to
change between releases.  A plugin is a folder with a ``plugin.json``
and a Python file whose ``setup(api)`` is called once at start:

    {"id": "cabinet", "name": "Cabinet Builder", "version": "1.0",
     "api": 1, "entry": "plugin.py",
     "description": "Simple cabinets from a few sizes"}

    def setup(api):
        api.add_builder(Builder(...))

A **builder** is the usual thing a plugin adds: a few questions (its
fields) and a ``make(values)`` that answers with build steps, the same
steps an AI agent sends to ``build``.  What it makes are ordinary
features (boxes, extrusions, joints, holes), so the part opens and edits
anywhere, plugin or not.  Every builder shows on the Plugins tab with a
dialog made from its fields, and agents can run it by its id.

A plugin may also ``register_feature`` a feature class of its own (see
core/features.py); a part that uses one keeps it when the plugin is
missing and says which plugin to install.

Nothing else in InventCraft is for plugins: what is not here may change
in any release.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence

API_VERSION = 1

# field kinds a builder's question can be
NUMBER, INTEGER, CHOICE, BOOL, TEXT = "number", "int", "choice", "bool", "text"


@dataclass
class Field:
    """One question a builder asks."""

    key: str
    label: str
    kind: str = NUMBER
    default: Any = 0
    tip: str = ""
    unit: str = "mm"                    # for numbers: mm, deg or ""
    choices: Sequence[Any] = ()         # for CHOICE: (value, label) pairs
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


@dataclass
class Builder:
    """Questions, and the build steps their answers make."""

    id: str
    title: str
    make: Callable[[Dict[str, Any]], List[Dict[str, Any]]]
    fields: List[Field] = field(default_factory=list)
    description: str = ""
    icon: str = "box"
    # what it builds in: "part" (a new part, or the open one)
    makes: str = "part"
    plugin: str = ""                    # filled in when it is added

    def values(self, given: Optional[Dict[str, Any]] = None
               ) -> Dict[str, Any]:
        """Every field's value: the given ones checked, the rest their
        defaults.  An unknown name is refused, not ignored."""
        given = dict(given or {})
        known = {f.key for f in self.fields}
        extra = [k for k in given if k not in known]
        if extra:
            raise ValueError("%s has no %s; it asks for %s" % (
                self.title, ", ".join(extra), ", ".join(sorted(known))))
        return {f.key: f.read(given.get(f.key)) for f in self.fields}

    def steps(self, given: Optional[Dict[str, Any]] = None
              ) -> List[Dict[str, Any]]:
        return list(self.make(self.values(given)))

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "description": self.description, "plugin": self.plugin,
                "makes": self.makes,
                "fields": [f.to_dict() for f in self.fields]}


class PluginAPI:
    """Handed to a plugin's ``setup``: what it may add."""

    version = API_VERSION

    def __init__(self, plugin_id: str, registry) -> None:
        self._id = plugin_id
        self._registry = registry

    def add_builder(self, builder: Builder) -> Builder:
        builder.plugin = self._id
        if not builder.id.startswith(self._id + "."):
            builder.id = "%s.%s" % (self._id, builder.id)
        self._registry.builders[builder.id] = builder
        return builder

    def register_feature(self, cls) -> None:
        """A feature type of the plugin's own, saved in parts by its
        ``type_name`` (which should start with the plugin's id)."""
        from .core.features import FEATURE_TYPES
        FEATURE_TYPES[cls.type_name] = cls
        self._registry.features[cls.type_name] = self._id
