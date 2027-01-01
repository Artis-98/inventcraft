# Making a plugin for InventCraft

A plugin adds tools for one kind of work (cabinets, railings, a gate, a
trade's own brackets) without changing InventCraft. What it makes are
ordinary parts and assemblies, so anyone can open and edit them, with
the plugin or without it.

## Plugins included with InventCraft

Bundled plugins start switched off. Open **Plugins → Manage Plugins** and
enable the ones you want. Supported file types are listed in **File → Open**
and **Import**; opening one while its plugin is off offers to enable it.

| Plugin | What it does |
|---|---|
| Cabinet Builder | Builds a parametric assembly of panels from cabinet sizes, shelf count and joint settings |
| [Structural Steel](../inventcraft/plugins/steel_connections/README.md) | Platforms, stairs, path railings, flooring, saved layout review and 31 connection examples with optional frame fitting |
| Gridfinity | Storage bins (compartments, scoop, label shelf, stacking lip, magnets) and baseplates by squares or to fill a drawer |
| BrickBuilder | Generates editable stud-grid parts, adjustable part sets, and positioned models |
| Send to Slicer | The open part or assembly in Bambu Studio, OrcaSlicer, PrusaSlicer, Cura and others, turned the best way up and in its colours; with OPF also sliced into a printer's queue |
| Inventor & Fusion Import | Opens Inventor `.ipt` parts and `.iam` assemblies, and Fusion `.f3d`/`.f3z` designs and archives |

For Inventor parts, the importer translates parameters, sketches and
supported features, checking the result against the stored solid when
available. If that check fails or a feature is unsupported, it imports the
stored solid and explains the fallback. Assemblies retain component
placements; keep their referenced files together. Multiple bodies,
sheet-metal settings and mapped looks/materials are retained where supported.
Fusion files import as solids; their timeline is not transferred. Imported
documents are saved in InventCraft's formats without changing the source.

The importer uses Patrick Demichiel's **autodesk2sc** reader, bundled in
supported packaged builds. Source runs can download the pinned release
with confirmation. See the [credits and licence notice](../inventcraft/plugins/inventor_fusion_import/NOTICE.md).
InventCraft is not affiliated with or endorsed by Autodesk.

[Import guide and compatibility](https://ic.iiteg.com/import-inventor-fusion.html).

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
  Optional: `"author"`, `"homepage"`, and `"credits"`, the work of
  others the plugin is built on, each `{"name", "what", "url",
  "licence"}`. Manage Plugins shows them with their links: give credit
  where it is due. A plugin that opens files also lists them,
  `"opens": [".myp"]`, so InventCraft can offer to switch it on when one
  is opened while it is off.
* `plugin.py`: a `setup(api)` function that adds things. It may be
  split into more files beside it (`from . import helper`).
* any icons it uses (`.svg` or `.png`, 32 x 32 is plenty).

Every plugin has a switch in Manage Plugins. The ones that come with
InventCraft start off; yours start on.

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
* Use `transform` in place of `position` for rotated components. For
  example, `{"position": [16, 0, 0], "euler": [0, 0, 90]}` uses mm and
  degrees, with the same format as `place_component`.
* `joints` (optional): fingers, tabs and slots, dovetails or a twist
  lock where two parts meet, kinds `finger`, `tabs`, `dovetail`,
  `twist`.
* Every part is grounded where it is drawn (`"grounded": false` leaves
  one free to move).
* `presentations` (optional) creates native exploded views alongside the
  assembly. Each view has a `name` and an ordered list of `steps`. A step
  has a `title` and `moves`, each with the occurrence names in `parts`
  and a vertical displacement in millimeters in `lift`. Set `trail`
  to true to draw an arrow for a move. Open the view
  and choose **Make Manual** to turn its steps into drawing sheets.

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
* `ctx.export(path, up="best")`: the open part or assembly written as 3MF,
  STL, STEP or another format; `up` turns it for printing
* `ctx.run_builder("Cabinet", {...})`: any builder, yours or another's
* `ctx.ask(title, fields)`: a dialog; the answers, or None
* `ctx.say(text)`: a line in the status bar

The same command works for an agent: it runs it with the `plugins` tool
(`action="command"`), `values` answering what `ask` asks.

## File formats: opening another system's files

A plugin can teach File > Open and Import a new kind of file. The
plugin reads it and writes it out as ordinary InventCraft parts and
assemblies; the window opens the one it answers with.

```python
from inventcraft.plugin_api import FileFormat

def open_myp(path, ctx):
    steps = read_my_format(path)        # build steps, as a builder makes
    return ctx.part("Bracket", steps=steps)

def setup(api):
    api.add_format(FileFormat(id="myformat", title="My CAD",
                              extensions=[".myp", ".mya"], open=open_myp))
```

Once the plugin is installed its files are listed in Open and Import
every time InventCraft starts, next to InventCraft's own; nobody has to
open the plugin first. `ctx` (an `ImportContext`) can:

* `ctx.folder`: where the documents go (a new folder for each file)
* `ctx.part(name, steps=[...])`: a part built from steps; or
  `ctx.part(name, step_file="body.step")` when a STEP body is all
  there is. A step that fails raises `ValueError` saying why.
* `ctx.assembly(name, [{"file", "name", "rotation", "position"}])`:
  parts (or assemblies) placed, grounded where they are put, and with
  `constraints=[...]` tied to each other as they stand (the docstring has
  the form)
* `ctx.measure(path)`: a part's or STEP file's volume, area, solids and
  box, to check what you built against what the file says it holds
* `ctx.discard(path)`: a document you made and do not want after all
* `ctx.note(text)`: a line for the import report shown afterwards
* `ctx.progress(text, done, total)`, `ctx.confirm(question)`,
  `ctx.ask(title, fields)`

`api.data_folder` is a folder the plugin may write in, for a tool it
downloads or a cache: the program's own folder may not be writable. An
extension InventCraft reads itself (STEP, STL...) stays InventCraft's.

Inventor & Fusion Import, shipped with InventCraft, is a whole example: it opens
Inventor and Fusion files this way.

## A logo for your plugin

Put a `logo.png` (square, 256 pixels, see-through background) or
`logo.svg` in the plugin's folder, and a `logo.dark.png` if it needs
another one on dark themes. Manage Plugins shows it, and a command or
builder with `icon="logo"` uses it. A plugin without one gets its initials
on a colour of its own.

## Icons, tabs and panels

Every builder and command takes:

* `icon`: a file in your plugin's folder (`"icon.svg"`) or one of
  InventCraft's own (`"box"`, `"hole"`, `"extrude"`...).
* `tab`: `"Plugins"` (the default) or a tab of your own, `"Woodwork"`:
  it is made for you, in parts and assemblies.
* `panel`: the group on the tab; your plugin's name when not given.
* `place`: a spot on InventCraft's own ribbon instead of the Plugins tab.
  `"sheet-metal/create"` puts your button on that panel, and
  `"sheet-metal/create/flange"` puts it in the list under the Flange
  button's arrow. The names are the tab, the panel and the button in
  English, in small letters with a hyphen for each space; they stay the
  same between releases. When the place is not on show (another workspace,
  or the Simple level), your button waits on the Plugins tab. A place that
  does not exist is an error when the plugin loads. `ribbon_places()` in
  `inventcraft.plugin_api` lists them all.

  ```python
  api.add_command(Command(
      id="hem", title="Safety Hem", run=safety_hem,
      place="sheet-metal/create/hem"))
  ```

## Testing it, and the gallery

**Manage Plugins, Test** runs every builder with its default answers and
checks what it makes, then notes in the plugin's `tested.json` which
version of InventCraft it works with. Manage Plugins shows that note to
whoever installs it. Commands are not run by the test: one may write files
or start a machine, so try those yourself.

The plugins page on ic.iiteg.com shows each plugin with a picture of what
it makes and the version it was tested with. To have yours looked at for
it, open an issue on GitHub with a link to the plugin.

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
