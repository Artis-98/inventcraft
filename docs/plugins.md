# Writing an InventCraft plugin

A plugin adds tools for one kind of work (cabinets, railings, a trade's
own parts) without adding to InventCraft itself. InventCraft stays the
backbone: what a plugin makes is ordinary features, so the part opens
and edits anywhere, with the plugin or without it.

## Where plugins live

* Shipped with InventCraft: `inventcraft/plugins/<id>/`, trusted as the
  program is. The Cabinet Builder is one.
* Your own: the `plugins` folder in your settings (Plugins tab > Manage
  Plugins > Open Plugins Folder). A plugin runs Python with your rights,
  so one of your own is listed but not run until you trust it there.

## The two files

`plugin.json`:

```json
{"id": "railing", "name": "Railing Builder", "version": "1.0", "api": 1,
 "entry": "plugin.py", "description": "Railings along a sketch line"}
```

`plugin.py` with a `setup(api)`:

```python
from inventcraft.plugin_api import Builder, Field, NUMBER, INTEGER, BOOL

def make(v):
    # build steps, exactly what an AI agent sends to build
    return [
        {"op": "parameter", "name": "L", "value": v["length"]},
        {"op": "primitive", "kind": "box", "body_name": "Rail",
         "a": "L", "b": 40, "c": 40, "origin": [0, 0, v["height"]]},
    ]

def setup(api):
    api.add_builder(Builder(
        id="straight", title="Railing", make=make,
        description="A straight railing",
        fields=[Field("length", "Length", NUMBER, 2000, low=100),
                Field("height", "Height", NUMBER, 1000)]))
```

## What a plugin may use

Only `inventcraft.plugin_api`, which is kept the same between releases:

* `Builder(id, title, make, fields, description, icon)`: `make(values)`
  returns build steps. Every op `build` takes is available (see
  `ic://schema/ops`): sketches, extrudes, holes, frames, joints, the
  Fabricate features. Use parameters for the sizes so the result resizes
  later.
* `Field(key, label, kind, default, tip, unit, choices, low, high)`,
  kinds `NUMBER`, `INTEGER`, `CHOICE`, `BOOL`, `TEXT`.
* `api.add_builder(builder)`: a button on the Plugins tab, a dialog made
  from the fields, found by Search commands, and run by agents through
  the `plugins` MCP tool (`plugins(action="run", builder="Railing",
  values={...})`).
* `api.register_feature(cls)`: a feature type of the plugin's own, named
  with the plugin's id first (`railing_post`). Prefer builders: a part
  with a plugin's feature opened without the plugin keeps the feature's
  data but cannot build it, and says which plugin to install.

Anything else in InventCraft may change in any release.
