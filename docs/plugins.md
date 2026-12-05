# Making a plugin for InventCraft

A plugin adds tools for one kind of work (cabinets, railings, a gate, a
trade's own brackets) without changing InventCraft. What it makes are
ordinary parts and assemblies, so anyone can open and edit them, with
the plugin or without it.

## The quickest way

1. Plugins tab > **Manage Plugins** > **New Plugin...**, give it a name.
2. InventCraft writes a working plugin and opens its folder:
   `plugin.json`, `plugin.py`, `icon.svg`, `README.md`. It already shows
   on the Plugins tab with a builder and a command.
3. Open `plugin.py` in any text editor, change it, save.
4. Manage Plugins > **Reload**. Your change is there at once. If it has
   a mistake, Manage Plugins says what and on which line.

Or ask an AI agent: "make me an InventCraft plugin that builds a
garden gate from width, height and slat count". The agent reads this
guide (`ic://guide/plugins`), writes the plugin with the `plugins` tool
(`action="create"`), and you trust it in Manage Plugins before it runs.

## What a plugin is

A folder in your plugins folder (Manage Plugins > Open Plugins Folder):

* `plugin.json`: `{"id": "gate", "name": "Gate Builder", "version":
  "1.0", "api": 1, "entry": "plugin.py", "description": "..."}`
* `plugin.py`: a `setup(api)` function that adds things.
* any icons it uses (`.svg` or `.png`, 32 x 32 is plenty).

A plugin of your own runs Python on your computer with your rights, so
it waits until you press **Trust and Load**. One you make with New
Plugin is trusted as it is made; one from anyone else (an agent too)
waits for you.

## Builders: questions in, a part or an assembly out

```python
from inventcraft.plugin_api import Builder, Field, NUMBER, INTEGER, BOOL

def make(v):
    return [
        {"op": "parameter", "name": "W", "value": v["width"]},
        {"op": "parameter", "name": "T", "value": 18},
        {"op": "primitive", "kind": "box", "body_name": "Panel",
         "a": "W", "b": "T", "c": 600},
    ]

def setup(api):
    api.add_builder(Builder(
        id="panel", title="Panel", make=make, icon="icon.svg",
        description="A panel from its width",
        fields=[Field("width", "Width", NUMBER, 400, low=50)]))
```

* `fields` are the questions. Kinds: `NUMBER` (mm unless `unit` says),
  `INTEGER`, `BOOL`, `CHOICE` (with `choices`), `TEXT`. `low` and `high`
  are checked for you. The dialog is made from them.
* `make(values)` answers with **build steps**: the same steps an AI
  agent sends to `build`. Every feature InventCraft has is one: sketch,
  extrude, revolve, hole, fillet, primitive, frame_member, sheet metal,
  joints, the Fabricate features. Use `parameter` steps for the sizes
  and expressions in the rest (`"W - 2*T"`), so the result resizes when
  someone changes a parameter later.
* Give solids a `body_name` ("Left side"): the parts list reads them.

### An assembly instead of a part

When what you make is several pieces (a cabinet's panels, a gate's
slats), answer with an assembly. Each part is written to a file of its
own and placed, so the parts list counts them and an exploded view pulls
them apart:

```python
def make(v):
    return {
        "name": "Gate",
        "parts": [
            {"name": "Rail", "steps": [...], "position": [0, 0, 0]},
            {"name": "Slat 1", "steps": [...], "position": [0, 0, 0]},
        ],
        "joints": [{"kind": "tabs", "a": "Rail", "b": "Slat 1",
                    "count": 2, "tab": 20}],
    }
```

* Draw each part where it goes (its steps in the assembly's
  coordinates) and leave `position` at 0, or draw it at its own origin
  and give `position`. Parts with the same steps share one file, so the
  parts list counts them: draw repeated pieces at their own origin, and
  give them a `part` name for the shared file ("Side 18x560x720").
* `joints` (optional): fingers, tabs and slots, dovetails or a twist
  lock where two parts meet, kinds `finger`, `tabs`, `dovetail`,
  `twist`.
* Every part is grounded where it is drawn (`"grounded": false` leaves
  one free to move).

## Commands: a button that does anything

```python
from inventcraft.plugin_api import Command, Field, NUMBER

def drill_grid(ctx):
    a = ctx.ask("Hole grid", [Field("pitch", "Pitch", NUMBER, 32)])
    if a is None:
        return                      # cancelled
    ctx.build([...])                # into the part that is open
    ctx.say("Done")

def setup(api):
    api.add_command(Command(id="grid", title="Hole Grid", run=drill_grid,
                            icon="grid.svg"))
```

`ctx` can:

* `ctx.kind`: what is open, `"part"`, `"assembly"`, `"drawing"` or `""`
* `ctx.path`, `ctx.parameters()`: the open document's file and numbers
* `ctx.build(steps)`: into the open part, one undoable change
* `ctx.new_part(steps)`: a new part
* `ctx.run_builder("Cabinet", {...})`: any builder, yours or another's
* `ctx.ask(title, fields)`: a dialog; the answers, or None
* `ctx.say(text)`: a line in the status bar

The same command works for an agent: it runs it with the `plugins` tool
(`action="command"`), `values` answering what `ask` asks.

## Icons, tabs and panels

Every builder and command takes:

* `icon`: a file in your plugin's folder (`"icon.svg"`) or one of
  InventCraft's own (`"box"`, `"hole"`, `"extrude"`...).
* `tab`: `"Plugins"` (the default) or a tab of your own, `"Woodwork"`:
  it is made for you, in parts and assemblies.
* `panel`: the group on the tab; your plugin's name when not given.

## When something goes wrong

* Manage Plugins shows each plugin's state: loaded, waiting for you to
  trust it, or the error and the line it was on.
* A builder that makes a mistake in its steps is refused with the step
  and why, the same as an agent's build is.
* Nothing is half made: a build lands whole or not at all.

## The rules for a plugin

* Use only `inventcraft.plugin_api`. It stays the same between releases;
  everything else in InventCraft may change.
* Prefer builders and steps to feature types of your own
  (`api.register_feature`): a part with a plugin's own feature cannot be
  built where the plugin is not installed (it opens, and says which
  plugin to install).
* Keep a plugin to one job. Two small plugins beat one that does
  everything.
