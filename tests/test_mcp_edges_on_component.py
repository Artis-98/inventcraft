"""Edges and corners of a component's face, asked for in the assembly.

find_geometry answers faces there as Plate:1/@F:ae1c27, but took none back
in "on": BAD_REF "no feature or op is 'Plate:1/@F:ae1c27'".
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


host = InProcessHost()
folder = tempfile.mkdtemp()


def ask(**p):
    try:
        return host.call("find_geometry", p)
    except Exception as exc:                                # noqa: BLE001
        return {"items": [], "error": str(exc)}


def save(doc, name):
    path = os.path.join(folder, name)
    host.call("save_document", {"doc": doc, "path": path})
    return path


part = host.call("new_document", {})["doc"]
host.call("build", {"doc": part, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 20]}}]},
    {"op": "extrude", "id": "e", "name": "Slab", "sketch": "$s",
     "distance": 6}]})
plate = save(part, "Plate.icpart")
sub = host.call("new_document", {"type": "assembly"})["doc"]
host.call("place_component", {"doc": sub, "file": plate, "grounded": True})
subfile = save(sub, "Pair.icasm")
top = host.call("new_document", {"type": "assembly"})["doc"]
host.call("place_component", {"doc": top, "file": plate, "grounded": True})
host.call("place_component", {"doc": top, "file": plate,
                              "transform": {"position": [0, 0, 50]}})
host.call("place_component", {"doc": top, "file": subfile,
                              "transform": {"position": [100, 0, 0]}})

for name, z, x in (("Plate:1", 6, 0), ("Plate:2", 56, 0),
                   ("Pair:1/Plate:1", 6, 100)):
    print(name)
    face = ask(doc=top, what="face", where={
        "component": name, "normal": "+Z"})["items"][0]["ref"]
    check("the face is named with its component",
          face.startswith(name + "/@F:"), face)
    got = ask(doc=top, what="edge", where={"on": face})
    check("its four edges", len(got["items"]) == 4, got)
    check("of that component, where it sits", got["items"] and all(
        i["component"] == name and i["ref"].startswith(name + "/")
        for i in got["items"]), got)
    corners = ask(doc=top, what="vertex", where={"on": face})
    check("its corners, in the assembly", sorted(
        round(c, 3) for i in corners["items"] for c in i["point"][2:]
        ) == [z] * 4 and {round(i["point"][0] - x, 3)
                          for i in corners["items"]} == {-20, 20}, corners)
    check("with the component said as well", len(ask(
        doc=top, what="edge", where={"on": face, "component": name}
        )["items"]) == 4)

print("other ways to say it")
check("a feature's face in a component", len(ask(
    doc=top, what="edge", where={"on": "Plate:2/Slab.end"})["items"]) == 4,
      ask(doc=top, what="edge", where={"on": "Plate:2/Slab.end"}))
check("a face as the part names it, with component", len(ask(
    doc=top, what="edge", where={"on": "Slab.end", "component": "Plate:2"}
    )["items"]) == 4)
got = ask(doc=top, what="edge", where={"on": "Plate:2/Slab.end",
                                       "component": "Plate:1"})
check("two components that differ are refused",
      "Plate:2" in got.get("error", ""), got)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
