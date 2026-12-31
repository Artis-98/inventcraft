"""A joint's gap is set by the name it is read by.

model_tree says "gap" of a hinge; edit_feature answered "constraint has no
field gap". It is what constrain calls the offset.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


host = InProcessHost()


def refused(method, **p):
    try:
        host.call(method, p)
    except BridgeError as exc:
        return "%s %s" % (exc, " ".join(exc.hints))
    return ""


folder = tempfile.mkdtemp()
part = host.call("new_document", {})["doc"]
host.call("build", {"doc": part, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 40]}},
        {"circle": {"center": [0, 0], "d": 8}}]},
    {"op": "extrude", "sketch": "$s", "distance": 10}]})
file = os.path.join(folder, "Plate.icpart")
host.call("save_document", {"doc": part, "path": file})
asm = host.call("new_document", {"type": "assembly"})["doc"]
host.call("place_component", {"doc": asm, "file": file, "grounded": True})
host.call("place_component", {"doc": asm, "file": file,
                              "transform": {"position": [90, 0, 0]}})
bores = [i["ref"] for i in host.call("find_geometry", {
    "doc": asm, "what": "face", "where": {"type": "cylinder"}})["items"]]


def joint():
    return host.call("model_tree", {"doc": asm})["constraints"][0]


def height():
    return host.call("model_tree", {"doc": asm})["occurrences"][1][
        "position"][2]


def edit(**params):
    return refused("edit_feature", doc=asm, feature="Hinge:1", params=params)


host.call("constrain", {"doc": asm, "kind": "hinge", "a": bores[0],
                        "b": bores[1]})
check("read as gap", joint().get("gap") == "0", joint())
at = height()
said = edit(gap=30)
check("set as gap", not said and joint()["gap"] == "30", said or joint())
check("and the part has moved by it", abs(abs(height() - at) - 30) < 1e-6,
      (at, height()))
said = edit(offset=12)
check("offset still says the same", not said and joint()["gap"] == "12",
      said or joint())
check("both, and different, are refused", "give one" in edit(gap=1, offset=2))
check("a ball joint has none", "no gap" in edit(kind="ball", gap=3),
      edit(kind="ball", gap=3))
check("nothing changed by those", joint()["gap"] == "12"
      and joint()["kind"] == "hinge", joint())

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
