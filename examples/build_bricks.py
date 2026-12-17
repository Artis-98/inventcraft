"""Build the BrickBuilder demo models: a tiny house and an orbital survey ship.

Each model is a layout in examples/brick-layouts: one record per piece,
giving its kind, size in studs, position in mm, colour and an optional
turn. BrickBuilder's Brick Part Set turns the layout into editable parts
and an assembly, the same as Plugins > BrickBuilder > Brick Part Set
with the layout pasted into Layout JSON.

    python examples/build_bricks.py               both models
    python examples/build_bricks.py "Tiny Brick House"
"""

import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.workspace import Workspace
from inventcraft.core import plugins

HERE = os.path.dirname(os.path.abspath(__file__))
LAYOUTS = os.path.join(HERE, "brick-layouts")


def build(name: str) -> dict:
    with open(os.path.join(LAYOUTS, name + ".json"), encoding="utf-8") as f:
        layout = json.load(f)
    builder = plugins.registry().builder("brick_builder.catalog_set")
    made = builder.result({"name": name, "parts": "",
                           "layout": json.dumps(layout)})
    folder = os.path.join(HERE, name.lower().replace(" ", "-"))
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    out = plugins.make_assembly(Workspace(), made, folder)
    shutil.rmtree(os.path.join(folder, "OldVersions"), ignore_errors=True)
    print("%s: %d pieces, %d part files -> %s" % (
        name, len(made["parts"]), len(out["parts"]), folder))
    return out


if __name__ == "__main__":
    plugins.switch("brick_builder", True)
    names = sys.argv[1:] or sorted(
        f[:-5] for f in os.listdir(LAYOUTS) if f.endswith(".json"))
    for n in names:
        build(n)
