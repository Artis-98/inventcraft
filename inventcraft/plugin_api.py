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

It can add four kinds of thing:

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
plugin or not. An assembly can also supply ``presentations`` with names
and ordered steps. Each step has a title and moves with occurrence
names (``parts``) and vertical millimeter offsets (``lift``).
Use ``transform`` instead of ``position`` when a part also needs a rotation.
It accepts the same placement object as ``place_component``.

**Commands**: a button that runs ``run(ctx)``; ``ctx`` (a ``Context``)
can build into the open part, make a new one, run a builder, ask
questions in a dialog and say something in the status bar.

**Feature types**: ``register_feature`` for a feature class of the
plugin's own (see core/features.py).  Prefer builders: a part with a
plugin's feature opened without the plugin keeps it but cannot build it.

**File formats**: ``add_format`` for files of another CAD system that
File > Open and Import then list beside InventCraft's own.  Its
``open(path, ctx)`` gets an ``ImportContext`` and writes the file out
as ordinary InventCraft parts and assemblies, answering with the one to
open:

    def open_ipt(path, ctx):
        steps = read_my_format(path)            # build steps, as above
        return ctx.part("Bracket", steps=steps)

    api.add_format(FileFormat(id="myformat", title="My CAD",
                              extensions=[".myp"], open=open_ipt))

``ctx.part`` builds a part from steps, or from a STEP file when that is
all there is; ``ctx.assembly`` places parts; ``ctx.measure`` tells a
part's or a STEP file's volume, so a reader can check what it made
against what the file stores.  ``api.data_folder`` is a folder the
plugin may write in (a tool it downloads, a cache).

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
    # a place on InventCraft's own ribbon instead: "sheet-metal/create" for
    # a button on that panel, "sheet-metal/create/flange" for the list
    # under that button's arrow. See core/ribbon_places.py for them all.
    # The Plugins tab has it when the place is not on show.
    place: str = ""

    frame_plan: Optional[Callable] = None
    frame_apply: Optional[Callable] = None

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
    icon: str = "document_settings"
    tab: str = PLUGINS_TAB
    panel: str = ""
    plugin: str = ""
    # a place on InventCraft's own ribbon instead: "sheet-metal/create" for
    # a button on that panel, "sheet-metal/create/flange" for the list
    # under that button's arrow. See core/ribbon_places.py for them all.
    # The Plugins tab has it when the place is not on show.
    place: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "description": self.description, "plugin": self.plugin,
                "tab": self.tab}


def ribbon_places() -> List[str]:
    """Every ``place`` a builder or command may ask for: the panels, and
    the buttons that can carry a list under their arrow."""
    from .core import ribbon_places as places
    out = []
    for panel, (_tab, _title, buttons) in places.PANELS.items():
        out += [panel] + ["%s/%s" % (panel, b) for b in buttons]
    return out


def frame_profile(family: str, size: str) -> Dict[str, float]:
    """A copy of one Frame Generator profile row in the family units."""
    from .core import frames
    return dict(frames.family(family).row(size))


class Context:
    """What a command can do; handed to ``Command.run``.  The same in the
    window and for an agent, so a command works for both."""

    def __init__(self, runner) -> None:
        self._runner = runner

    @property
    def window(self):
        """Dialog parent for a desktop command. None for agents."""
        return self._runner.host if self.interactive else None

    @property
    def interactive(self) -> bool:
        """True only for a command started in the InventCraft window."""
        return bool(getattr(self._runner, "interactive", False))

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

    def export(self, path: str, up: str = "", keep: bool = False) -> str:
        """The open part or assembly written to ``path``, over what is
        there: .3mf (every solid an object of its own, in its colour),
        .stl, .step or another format of Export; the path back.  ``up``
        turns it for printing, .3mf and .stl: the side of the model that
        is up on the bed, "+Z", "-Z", "+X", "-X", "+Y" or "-Y", or
        "best", the way up that needs the least support.  Without it the
        model stays as it stands.  ``keep`` leaves a .3mf where it is
        modelled, neither turned nor moved to the corner of the plate."""
        if keep:
            return self._runner.export(str(path), "", True)
        return self._runner.export(str(path), str(up or ""))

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


@dataclass
class FileFormat:
    """Files of another system that File > Open and Import list:
    ``open(path, ctx)`` writes them out as InventCraft documents in
    ``ctx.folder`` and answers with the path of the one to open."""

    id: str
    title: str                          # "Inventor"
    extensions: Sequence[str]           # [".ipt", ".iam"]
    open: Callable[[str, "ImportContext"], str]
    description: str = ""
    icon: str = ""
    tab: str = PLUGINS_TAB
    panel: str = ""
    plugin: str = ""

    def patterns(self) -> str:
        return " ".join("*" + e if e.startswith(".") else "*." + e
                        for e in self.extensions)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "title": self.title,
                "extensions": list(self.extensions),
                "description": self.description, "plugin": self.plugin}


class ImportContext:
    """What a file format's ``open`` can do: write parts and assemblies
    into ``folder``, measure them, ask, and say how far it has got.  The
    same in the window and for an agent."""

    def __init__(self, runner) -> None:
        self._runner = runner

    @property
    def folder(self) -> str:
        """Where the documents it makes go, made already."""
        return self._runner.folder

    def part(self, name: str, steps: Optional[List[Dict[str, Any]]] = None,
             step_file: str = "", properties: Optional[Dict[str, Any]] = None,
             colour: str = "", file_name: str = "",
             hide_planes: bool = False, separate_bodies: bool = True,
             sheet_metal: Optional[Dict[str, Any]] = None,
             material: str = "") -> str:
        """A part built from ``steps``, or holding the body of
        ``step_file`` (copied beside it), saved in ``folder``; its path.
        A step that fails raises ValueError saying which and why.
        ``hide_planes``: the work planes it made start hidden (the
        planes sketches were placed on, say).  ``separate_bodies``: each
        solid of ``step_file`` a body of its own.  ``sheet_metal``: made a
        sheet metal part, ready for its flat pattern: ``{"thickness",
        "k_factor", "bend_radius"}`` as the file has them, or ``{"auto":
        true}`` to convert only a body that really is an even sheet with
        bends (a part modelled without the sheet metal tools).  What
        happened is said with ``note``.  ``colour`` is an appearance of
        InventCraft's by name ("Oak", "Glass, Clear") or "#rrggbb", with
        two more digits for a see-through one ("#ecf1efa8");
        ``material`` one of InventCraft's materials, by name."""
        return self._runner.part(name, steps, step_file, properties or {},
                                 colour, file_name, hide_planes,
                                 separate_bodies, sheet_metal, material)

    def assembly(self, name: str, components: List[Dict[str, Any]],
                 properties: Optional[Dict[str, Any]] = None,
                 file_name: str = "",
                 constraints: Optional[List[Dict[str, Any]]] = None) -> str:
        """An assembly placing ``components``: each ``{"file": a part or
        assembly path, "name", "rotation": 3x3 by rows, "position":
        [x, y, z] mm, "grounded": true}``; its path.

        ``constraints`` tie them as they stand: each ``{"kind": "mate",
        "flush", "angle", "insert" or "tangent", "name", "value": mm or
        degrees, "a": end, "b": end}``, an end being ``{"component": its
        number in the list, or -1 for the assembly's own origin}`` and one
        of ``"plane": {"origin", "normal"}``, ``"line": {"origin",
        "direction"}`` or ``"circle": {"centre", "normal", "radius"}`` in
        the component's own coordinates.  One that does not hold as placed
        is left out and noted, and nothing moves: components not
        ``grounded`` are let go only when the constraints keep them where
        they are."""
        return self._runner.assembly(name, components, properties or {},
                                     file_name, constraints or [])

    def measure(self, path: str) -> Dict[str, Any]:
        """A part's or STEP file's ``volume`` (mm3), ``area``,
        ``solids`` and ``bbox`` ([min xyz, max xyz])."""
        return self._runner.measure(path)

    def progress(self, text: str, done: int = 0, total: int = 0) -> None:
        self._runner.progress(str(text), int(done), int(total))

    def note(self, text: str) -> None:
        """A line for the import report shown when it is done."""
        self._runner.note(str(text))

    def confirm(self, question: str) -> bool:
        """Yes or no, in a dialog; an agent's run answers yes only when
        it was told to (``confirm: true``)."""
        return bool(self._runner.confirm(str(question)))

    def ask(self, title: str, fields: Sequence[Field],
            given: Optional[Dict[str, Any]] = None
            ) -> Optional[Dict[str, Any]]:
        return self._runner.ask(title, list(fields), dict(given or {}))

    def discard(self, path: str) -> None:
        """A document it made and does not want after all (a rebuilt
        part that is not the stored solid), deleted with its name freed."""
        self._runner.discard(path)


class PluginAPI:
    """Handed to a plugin's ``setup``: what it may add."""

    version = API_VERSION

    def __init__(self, plugin_id: str, registry, folder: str = "",
                 name: str = "") -> None:
        self._id = plugin_id
        self._registry = registry
        self.folder = folder
        self.name = name or plugin_id

    @property
    def data_folder(self) -> str:
        """A folder of the plugin's own to write in, made when asked
        for: the program's folder may not be writable."""
        from .core import prefs
        out = os.path.join(prefs.config_dir(), "plugin-data", self._id)
        os.makedirs(out, exist_ok=True)
        return out

    def _own(self, item) -> None:
        item.plugin = self._id
        if not item.id.startswith(self._id + "."):
            item.id = "%s.%s" % (self._id, item.id)
        if item.icon and os.path.splitext(item.icon)[1].lower() in (
                ".png", ".svg") and not os.path.isabs(item.icon):
            item.icon = os.path.join(self.folder, item.icon)
        if not item.panel:
            item.panel = self.name
        if getattr(item, "place", ""):
            from .core import ribbon_places
            if ribbon_places.read(item.place) is None:
                raise ValueError(
                    "%s asks for the place %r, which InventCraft does not "
                    "have; the guide lists them" % (item.title, item.place))

    def add_builder(self, builder: Builder) -> Builder:
        self._own(builder)
        self._registry.builders[builder.id] = builder
        return builder

    def add_command(self, command: Command) -> Command:
        self._own(command)
        self._registry.commands[command.id] = command
        return command

    def add_format(self, fmt: FileFormat) -> FileFormat:
        """Files File > Open and Import read with ``fmt.open``.  An
        extension InventCraft reads itself stays InventCraft's."""
        self._own(fmt)
        fmt.extensions = [("." + e.lstrip(".")).lower()
                          for e in fmt.extensions]
        self._registry.formats[fmt.id] = fmt
        return fmt

    def register_feature(self, cls) -> None:
        """A feature type of the plugin's own, saved in parts by its
        ``type_name`` (which should start with the plugin's id)."""
        from .core.features import FEATURE_TYPES
        FEATURE_TYPES[cls.type_name] = cls
        self._registry.features[cls.type_name] = self._id
