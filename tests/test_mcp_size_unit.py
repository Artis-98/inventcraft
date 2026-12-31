"""MCP distinguishes printed units from numeric geometry on an ANSI drawing."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.host import InProcessHost
from inventcraft.core import drawing as dwg, drawunits
from inventcraft.core.document import Document
from inventcraft.core.features import PrimitiveFeature

part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="101.6", b="30", c="10"))
part.rebuild()
path = part.save(os.path.join(tempfile.mkdtemp(), "Block.icpart"))
host = InProcessHost()
doc = host.call("drawing_create", {"source": path, "template": "ANSI (in)"})["doc"]


def call(method, **kwargs):
    return host.call(method, {"doc": doc, **kwargs})


call("drawing_base_view", source=path, name="Block", scale=0.5)
dim = call("drawing_dimension", view="Block", kind="overall", axis="x")["dimensions"][0]
drawing = host.workspace.get(doc).document
sheet = drawing.active()
label = "\u00d812.7 THRU"
hole = drawing.add_annotation(sheet, dwg.Annotation(
    kind=dwg.LEADER, points=[[20, 20]], text=label, read=label))
manual = drawing.add_annotation(sheet, dwg.Annotation(
    kind=dwg.NOTE, points=[[30, 30]], text=label))
angle = drawing.add_annotation(sheet, dwg.Annotation(
    kind=dwg.ANGULAR, points=[[30, 20], [20, 20], [20, 30]]))
tree = call("model_tree")
assert tree["size_unit"] == "in"
assert dim["text"] == "4.000", dim
assert dim["value_mm"] == dim["value"] == 101.6, dim


def read_dimension():
    tree = call("model_tree")
    notes = {n["id"]: n for n in tree["sheets"][0]["annotations"]}
    note = notes[dim["id"]]
    assert notes[manual.id]["text"] == label
    printed = notes[hole.id]["text"]
    assert printed == drawunits.text_of(hole, drawing.styles["dimension"])
    assert (printed != label) == (tree["size_unit"] == "in")
    assert notes[angle.id]["value_deg"] == 90 and "value_mm" not in notes[angle.id]
    return tree["size_unit"], note["text"], note["value_mm"]


assert read_dimension() == ("in", "4.000", 101.6)
change = dict(action="size_unit", args={"unit": "mm"})
try:
    call("drawing_tool", action="size_unit", args={"unit": "cm"})
except BridgeError as exc:
    assert exc.kind == "BAD_VALUE"
else:
    raise AssertionError("invalid unit accepted")
preview = call("drawing_tool", dry_run=True, **change)
assert preview["size_unit"] == "mm" and preview["unchanged_manual_notes"] == 1
assert read_dimension() == ("in", "4.000", 101.6)
result = call("drawing_tool", **change)
assert call("drawing_tool", **change)["revision"] == result["revision"]
unit, text, value = read_dimension()
assert unit == "mm" and float(text) == value == 101.6
assert host.workspace.get(doc).document.undo()
assert read_dimension() == ("in", "4.000", 101.6)
