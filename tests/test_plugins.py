"""Plugins: the shipped Cabinet Builder run by an agent, resized by its
parameters; a plugin of your own waiting until it is trusted; a part
using a plugin's feature opened where the plugin is not, kept as it was
and saying what to install (no window)."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_plugins_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import features as F, plugins  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


h = InProcessHost()


def call(name, args):
    try:
        return h.call(name, args)
    except BridgeError as exc:
        return {"error": str(exc)}


# ==========================================================================
print("the Cabinet Builder, shipped")
listed = call("plugins", {"action": "list"})
ids = [b["id"] for b in listed.get("builders", [])]
check("it is installed and loaded", "cabinet.carcass" in ids, listed)
cab = next(b for b in listed["builders"] if b["id"] == "cabinet.carcass")
check("its questions are listed with their defaults",
      {f["key"] for f in cab["fields"]} >= {"width", "height", "depth",
                                            "thickness", "shelves"})
got = call("plugins", {"action": "run", "builder": "Cabinet", "values": {
    "width": 800, "shelves": 2, "joints": True}})
d = got.get("doc")
check("an agent runs it by its title", d and "error" not in got, got)
tree = h.call("model_tree", {"doc": d})
check("seven panels, each a solid of its own",
      tree["bodies"] == ["Left side", "Right side", "Bottom", "Top", "Back",
                         "Shelf 1", "Shelf 2"], tree["bodies"])
check("every feature built", not [f for f in tree["features"]
                                  if f.get("error") or f.get("errors")])
box = h.call("inspect", {"doc": d})["bbox"]
check("800 wide", abs(box["size"][0] - 800) < 0.01
      if isinstance(box, dict) else abs(box[0] - 800) < 0.01, box)
call("properties", {"doc": d, "parameters": {"W": 1000}})
box = h.call("inspect", {"doc": d})["bbox"]
check("and 1000 once W is changed: it is parametric",
      abs((box["size"][0] if isinstance(box, dict) else box[0]) - 1000)
      < 0.01, box)
got = call("plugins", {"action": "run", "builder": "cabinet.carcass",
                       "values": {"widht": 500}})
check("a misspelt question is refused, naming the real ones",
      "width" in got.get("error", ""), got)
got = call("plugins", {"action": "run", "builder": "Cabinet",
                       "values": {"thickness": 2}})
check("and one out of range", "at least" in got.get("error", ""), got)
got = call("plugins", {"action": "steps", "builder": "Cabinet"})
check("its steps can be read, as build takes them",
      got.get("steps") and got["steps"][0]["op"] == "parameter")

# ==========================================================================
print("a plugin of your own")
folder = os.path.join(plugins.user_folder(), "demo")
os.makedirs(folder)
with open(os.path.join(folder, "plugin.json"), "w") as fh:
    fh.write('{"id": "demo", "name": "Demo", "version": "0.1", "api": 1}')
with open(os.path.join(folder, "plugin.py"), "w") as fh:
    fh.write('''
from dataclasses import dataclass
from inventcraft.plugin_api import Builder, Field, NUMBER
from inventcraft.core.features import Feature
from inventcraft.core import kernel


@dataclass
class Block(Feature):
    type_name: str = "demo_block"
    name: str = "Demo Block"
    size: str = "10"

    def build(self, ctx):
        s = ctx.evaluate(self.size, self.name)
        ctx.apply(kernel.box(s, s, s), "join", self.id)

    def field_dict(self):
        return {"size": self.size}

    def load_fields(self, data):
        self.size = str(data.get("size", "10"))


def setup(api):
    api.register_feature(Block)
    api.add_builder(Builder(id="block", title="Block", fields=[
        Field("size", "Size", NUMBER, 10)],
        make=lambda v: [{"op": "demo_block", "size": v["size"]}]))
''')
reg = plugins.reload()
demo = reg.plugins.get("demo")
check("found, but not run until trusted", demo is not None
      and not demo.loaded and not demo.trusted, demo and demo.to_dict())
check("and its builder is not there yet", "demo.block" not in reg.builders)
plugins.trust("demo")
check("trusted: loaded, its builder there", demo.loaded
      and "demo.block" in plugins.registry().builders, demo.to_dict())
got = call("plugins", {"action": "run", "builder": "demo.block",
                       "values": {"size": 25}})
check("its own feature built by an agent", "error" not in got, got)
path = os.path.join(WORK, "block.icpart")
h.call("save_document", {"doc": got["doc"], "path": path})

print("opened where the plugin is not")
F.FEATURE_TYPES.pop("demo_block")
shutil.rmtree(folder)
plugins.reload()
doc = Document.load(path)
f = doc.features[0]
check("it opens, the feature kept", isinstance(f, F.MissingFeature),
      type(f))
check("saying which plugin to install", "demo" in f.summary(), f.summary())
doc.rebuild()
check("and why it builds nothing", f.error and "install demo" in f.error,
      f.error)
again = os.path.join(WORK, "block2.icpart")
doc.save(again)
back = Document.load(again).features[0]
check("saved again, its data is as it was",
      back.data.get("type") == "demo_block"
      and back.data.get("size") == "25", back.data)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
