"""Plugins, without the window: the shipped Cabinet Builder run by an
agent as an assembly of panels and as one part; a plugin written by an
agent, waiting until trusted, then its builder and command run; an edit
picked up by Reload; a mistake said with its line; a part using a
plugin's feature opened where the plugin is not."""
import math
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
# the built-in plugins start switched off; these tests use Cabinet
plugins.switch("cabinet", True)
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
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
                                            "thickness", "shelves",
                                            "assembly"})
got = call("plugins", {"action": "run", "builder": "Cabinet",
                       "values": {"width": 800}})
check("as an assembly it asks where its files go",
      "folder" in got.get("error", ""), got)
folder = os.path.join(WORK, "Cabinet")
got = call("plugins", {"action": "run", "builder": "Cabinet", "folder":
                       folder, "values": {"width": 800, "shelves": 2,
                                          "joints": True}})
check("an assembly of panels made", "error" not in got
      and os.path.isfile(got.get("path", "")), got)
check("a part file per panel", sorted(f for f in os.listdir(folder)
                                      if f.endswith(".icpart")) == sorted(
    ["Back.icpart", "Bottom.icpart", "Left side.icpart",
     "Right side.icpart", "Shelf 1.icpart", "Shelf 2.icpart",
     "Top.icpart"]), os.listdir(folder))
asm = AssemblyDocument.load(got["path"])
asm.rebuild()
check("seven panels placed", len(asm.occurrences) == 7,
      [o.label for o in asm.occurrences])
check("the sides hold the top and bottom by tabs and slots",
      len([c for c in asm.cuts if c.kind == "joint"]) == 4)
box = got and h.call("inspect", {"doc": got["doc"]})["bbox"]
size = box["size"] if isinstance(box, dict) else box
check("800 wide, where it was drawn", abs(size[0] - 800) < 0.5, size)
got = call("plugins", {"action": "run", "builder": "Cabinet", "values": {
    "width": 800, "shelves": 2, "assembly": False, "joints": True}})
d = got.get("doc")
check("or one part", d and "error" not in got, got)
tree = h.call("model_tree", {"doc": d})
check("seven panels, each a solid of its own",
      tree["bodies"] == ["Left side", "Right side", "Bottom", "Top", "Back",
                         "Shelf 1", "Shelf 2"], tree["bodies"])
check("every feature built", not [f for f in tree["features"]
                                  if f.get("error") or f.get("errors")])
call("properties", {"doc": d, "parameters": {"W": 1000}})
box = h.call("inspect", {"doc": d})["bbox"]
check("1000 wide once W is changed: it is parametric",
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
check("what it would make can be read",
      got.get("made", {}).get("parts"), got)

# ==========================================================================
print("the Kitchen builder, shipped")
kfolder = os.path.join(WORK, "Kitchen")
got = call("plugins", {"action": "run", "builder": "Kitchen", "folder":
                       kfolder, "values": {"units": "600d, 600s, 600"}})
check("a kitchen made", "error" not in got
      and os.path.isfile(got.get("path", "")), got)
kit = AssemblyDocument.load(got["path"])
kit.rebuild()
files = [f for f in os.listdir(kfolder) if f.endswith(".icpart")]
check("identical panels share one part file",
      len(files) < len(kit.occurrences), (len(files), len(kit.occurrences)))
check("every part grounded", all(o.grounded for o in kit.occurrences))
from inventcraft.core import kernel as _k  # noqa: E402
far = {o.label.split(":")[0]: _k.bounding_box(o.placed())[4]
       for o in kit.occurrences
       if o.label.split(":")[0] in ("Base 2 back", "Wall 2 back")}
check("wall units hang on the wall, backs flush with the base units'",
      len(far) == 2 and abs(far["Base 2 back"] - far["Wall 2 back"]) < 0.01,
      far)
report = h.call("assembly_check", {"doc": got["doc"]})
check("nothing clashes", not (report.get("interference") or {}).get(
    "count"), report.get("interference"))

# ==========================================================================
print("a plugin an agent writes")
guide = call("plugins", {"action": "guide"}).get("guide", "")
check("the guide is there for it to read", "make(values)" in guide
      and "ctx.ask" in guide)
SOURCE = '''
from inventcraft.plugin_api import Builder, Command, Field, NUMBER, INTEGER


def gate(v):
    slats = []
    n = v["slats"]
    for i in range(n):
        x = i * v["width"] / n
        slats.append({"name": "Slat %d" % (i + 1), "steps": [
            {"op": "primitive", "kind": "box", "a": v["width"] / n - 5,
             "b": 20, "c": v["height"], "origin": [x, 0, 0]}]})
    return {"name": "Gate", "parts": slats}


def stamp(ctx):
    a = ctx.ask("Stamp", [Field("size", "Size", NUMBER, 12)])
    ctx.new_part([{"op": "primitive", "kind": "box", "a": a["size"],
                   "b": a["size"], "c": 2}])
    ctx.say("stamped %g" % a["size"])


def setup(api):
    api.add_builder(Builder(id="gate", title="Gate", make=gate,
                            icon="icon.svg", tab="Garden", fields=[
        Field("width", "Width", NUMBER, 900),
        Field("height", "Height", NUMBER, 1000),
        Field("slats", "Slats", INTEGER, 5, low=1)]))
    api.add_command(Command(id="stamp", title="Stamp", run=stamp,
                            tab="Garden"))
'''
got = call("plugins", {"action": "create", "name": "Garden Gate",
                       "description": "A gate of slats", "source": SOURCE})
check("written, and waiting to be trusted", got.get("plugin", {}).get(
    "trusted") is False and "trust" in got.get("note", ""), got)
got = call("plugins", {"action": "run", "builder": "Gate", "folder":
                       os.path.join(WORK, "Gate")})
check("so it cannot run yet", "no builder" in got.get("error", ""), got)
plugins.trust("garden_gate")         # the user, in Manage Plugins
call("plugins", {"action": "reload"})
reg = plugins.registry()
check("trusted: loaded, on a tab of its own", reg.plugins[
    "garden_gate"].loaded and reg.builder("Gate").tab == "Garden"
      and "Garden" in reg.tabs())
check("its icon found in its folder", os.path.isfile(
    reg.builder("Gate").icon), reg.builder("Gate").icon)
got = call("plugins", {"action": "run", "builder": "Gate", "folder":
                       os.path.join(WORK, "Gate"), "values": {"slats": 3}})
check("its builder makes an assembly of 3 slats",
      got.get("parts") == ["Slat 1", "Slat 2", "Slat 3"], got)
got = call("plugins", {"action": "command", "command": "Stamp",
                       "values": {"size": 30}})
check("its command runs, the agent answering what it asks",
      got.get("said") == ["stamped 30"] and got.get("made"), got)

print("an edit, and Reload")
path = os.path.join(reg.plugins["garden_gate"].folder, "plugin.py")
with open(path, encoding="utf-8") as fh:
    text = fh.read()
with open(path, "w", encoding="utf-8") as fh:
    fh.write(text.replace('title="Gate"', 'title="Garden Gate"'))
call("plugins", {"action": "reload"})
check("Reload picks up the change at once",
      plugins.registry().builder("Garden Gate").id == "garden_gate.gate")
with open(path, "w", encoding="utf-8") as fh:
    fh.write(text.replace("def setup(api):", "def setup(api):\n"
                          "    undefined_name()"))
call("plugins", {"action": "reload"})
p = plugins.registry().plugins["garden_gate"]
check("a mistake is said, with its line", not p.loaded
      and "undefined_name" in p.error and "plugin.py line" in p.error,
      p.error)
check("and what it added before is gone",
      not any(b.startswith("garden_gate.")
              for b in plugins.registry().builders))

# ==========================================================================
print("New Plugin's starting point works as it is")
made = plugins.create("Shelf Maker", trusted=True)
check("trusted, loaded, a builder and a command", made.loaded
      and made.builders and made.commands, made.to_dict())
got = call("plugins", {"action": "run", "builder": made.builders[0]})
check("its example builder builds", "error" not in got, got)

# ==========================================================================
print("a plugin's own feature, opened where the plugin is not")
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
plugins.reload()
plugins.trust("demo")
got = call("plugins", {"action": "run", "builder": "demo.block",
                       "values": {"size": 25}})
check("its own feature built by an agent", "error" not in got, got)
path = os.path.join(WORK, "block.icpart")
h.call("save_document", {"doc": got["doc"], "path": path})
shutil.rmtree(folder)
plugins.reload()
check("the feature type goes with the plugin",
      "demo_block" not in F.FEATURE_TYPES)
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


print("an assembly builder with a placed layout and instructions")
shape_steps = [{"op": "primitive", "kind": "box", "a": 8, "b": 12, "c": 2}]
recipe = {
    "name": "Panel pair",
    "parts": [
        {"name": "Base panel", "part": "Panel", "steps": shape_steps,
         "position": [1, 2, 0]},
        {"name": "Upper panel", "part": "Panel", "steps": shape_steps,
         "transform": {"position": [19, 3, 5], "euler": [0, 0, 90]}},
    ],
    "presentations": [{"name": "Fit the upper panel", "steps": [
        {"title": "Turn and place the upper panel",
         "moves": [{"parts": ["Upper panel"], "lift": 22, "trail": True}]},
    ]}],
}
folder = os.path.join(WORK, "Panel pair")
built = plugins.make_assembly(h.workspace, recipe, folder)
pair = AssemblyDocument.load(built["path"])
base, upper = pair.occurrences
check("builder placements preserve both the old position and the new rotation",
      list(base.placement.position) == [1, 2, 0]
      and list(upper.placement.position) == [19, 3, 5]
      and math.isclose(upper.placement.rotation[2], math.pi / 2))
check("rotating a repeated part still reuses one part file", built["files"] == 1)
view = pair.exploded[0]
move = view.moves[0]
check("named occurrences persist as native exploded instructions",
      view.name == "Fit the upper panel" and view.titles[1] == "Turn and place the upper panel"
      and move.occurrences == [upper.id] and move.distance == 22 and move.trail)

recipe["presentations"][0]["steps"][0]["moves"][0]["parts"] = ["Missing panel"]
invalid_folder = os.path.join(WORK, "Invalid panel pair")
try:
    plugins.make_assembly(h.workspace, recipe, invalid_folder)
except ValueError as exc:
    check("a bad presentation reports the missing occurrence before writing files",
          "Missing panel" in str(exc) and not os.path.exists(invalid_folder))
else:
    check("a bad presentation is refused", False)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
