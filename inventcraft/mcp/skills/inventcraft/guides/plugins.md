# Plugins

`plugins(action="plan",builder="steel_connections.node",
values={"style":"four_braces"})` previews quantities without writing.
Structural Steel also exposes steel_connections.platform, .stairs,
.path_rail and .flooring. Example: plan platform with values={"height":1800,
"floor":"grating","stair":true}. Path rail uses path="0,0,0;2400,0,0;2400,1800,900".
Use action="run" with a new folder. Read properties().properties.InventCraftRecipe
for saved inputs. Revise by running in another folder. Check the saved result
with plugins(action="command",command="steel_connections.review",doc=...).
Use assembly_check for detailed inspection. For fitting
members see ic://guide/frames. Details are geometric examples only.

A plugin adds tools for one kind of work (cabinets, gates, a trade's
brackets) without changing InventCraft; what it makes are ordinary parts
and assemblies. The whole guide, with more examples:
`plugins(action="guide")`.

## Using one
`plugins(action="list")` shows builders with their fields. A builder
answers questions with a part or an assembly:
`plugins(action="run", builder="Cabinet", values={"width": 800},
folder="<absolute folder>")`. An assembly's parts and the assembly are
saved in `folder`; a part goes into `doc` or a new part.
`plugins(action="steps", ...)` shows what it would make without making
it. A command: `plugins(action="command", command="...", values={...})`.

## Writing one, when asked to
`plugins(action="create", name="Gate Builder", description="...",
source=<plugin.py>)` writes it to the user's plugins folder. It does NOT
run until the user trusts it (Plugins tab > Manage Plugins > Trust and
Load); say so, then `plugins(action="reload")` after they have.

plugin.py has `setup(api)`, using only `inventcraft.plugin_api`:

```python
from inventcraft.plugin_api import Builder, Command, Field, NUMBER, INTEGER

def make(v):                       # questions in, build steps out
    return [{"op": "parameter", "name": "W", "value": v["width"]},
            {"op": "primitive", "kind": "box", "body_name": "Panel",
             "a": "W", "b": 18, "c": 600}]

def setup(api):
    api.add_builder(Builder(id="panel", title="Panel", make=make,
        icon="icon.svg", tab="Woodwork",
        fields=[Field("width", "Width", NUMBER, 400, low=50)]))
```

* Steps are exactly what `build` takes (`ic://schema/ops`). Use
  `parameter` steps and expressions so the result resizes later; give
  solids a `body_name`.
* For several pieces answer with an assembly instead: `{"name": "Gate",
  "parts": [{"name": "Rail", "steps": [...], "position": [0, 0, 0]}],
  "joints": [{"kind": "tabs", "a": "Rail", "b": "Slat 1"}]}`; draw each
  part where it goes. Joint kinds: finger, tabs, dovetail, twist.
* Field kinds: NUMBER, INTEGER, BOOL, CHOICE (choices), TEXT; low and
  high are checked.
* `Command(id, title, run)`: `run(ctx)` with ctx.kind, ctx.path,
  ctx.build(steps), ctx.new_part(steps), ctx.run_builder(title, values),
  ctx.ask(title, fields), ctx.say(text).
* `icon` is an .svg or .png in the plugin's folder (written with
  icon_svg) or one of InventCraft's; `tab` is "Plugins" or a tab of its
  own; `panel` defaults to the plugin's name.
* Test before handing over: after the user trusts it, run each builder
  with `action="steps"` and `action="run"` and look at the result
  (render_view, inspect). A plugin that fails to load says the error and
  its line in `plugins(action="list")`.
