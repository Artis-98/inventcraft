"""Static simulation for agents (#275): set up, solved and read over the
bridge; what is wrong said in words; the study there for the window."""
import base64
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

harness.needs_mesher()

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.mcp import guides, server  # noqa: E402
from inventcraft.simulation import study as core  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asim_")
SHOTS = os.environ.get("IC_SHOT")
O = ops.OPS
ws = Workspace()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)[:900]))
    if not cond:
        FAILS.append(name)


def refused(**args):
    try:
        O["simulate"](ws, **args)
    except BridgeError as exc:
        return "%s: %s" % (exc.kind, exc)
    return ""


def part(name, size, holes=()):
    h = O["new_document"](ws, type="part")["doc"]
    O["build"](ws, doc=h, ops=[
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [size[0] / 2, size[1] / 2],
                      "size": list(size[:2])}}]
            + [{"circle": {"center": list(c), "d": 9}} for c in holes]},
        {"op": "extrude", "id": "e", "sketch": "$s", "distance": size[2]}])
    ws.get(h).document.material = "Steel, Mild"
    path = os.path.join(WORK, name + ".icpart")
    O["save_document"](ws, doc=h, path=path)
    return h, path


print("a beam")
beam, _p = part("Beam", (100, 10, 10))


def end(x):
    return O["find_geometry"](ws, doc=beam, what="face", where={
        "normal": [x, 0, 0]})["items"][0]["ref"]


check("no study yet, and it says what to give",
      "supports and loads" in ascii(refused(doc=beam)) or "no study" in
      refused(doc=beam), refused(doc=beam))
got = O["simulate"](ws, doc=beam, supports=[{"kind": "fixed", "refs": [
    end(-1)]}], loads=[{"kind": "force", "refs": [end(1)], "value": "50*2",
                        "direction": "-Z"}])
r = got["result"]
check("bends as by hand", abs(r["max_displacement_mm"] - 0.1905) < 0.006, r)
check("the wall takes it", abs(r["reactions_n"][0]["force"][2] - 100) < 0.1,
      r["reactions_n"])
check("a verdict", r["safety_factor"] > 3 and "does not yield"
      in r["verdict"], r["verdict"])
check("a picture", base64.b64decode(got["png_base64"])[:4] == b"\x89PNG"
      and got["showing"] == "mises")
check("kept with the part", [s.name for s in core.studies_of(
    ws.get(beam).document)] == ["Study 1"])
got = O["simulate"](ws, doc=beam, loads=[{
    "kind": "force", "refs": [end(1)], "value": 1000, "direction": [0, 0, -1]}],
    show="safety", picture_too=False)
check("ten times the load, the same support: it yields",
      got["result"]["safety_factor"] < 1 and "yields" in
      got["result"]["verdict"] and "png_base64" not in got, got["result"])
got = O["simulate"](ws, action="list", doc=beam)["studies"][0]
check("listed", got["supports"][0]["kind"] == "fixed"
      and got["loads"][0]["value"] == "1000", got)

print("refused")
check("too little held", "CANNOT_SOLVE" in (said := refused(
    doc=beam, supports=[{"kind": "frictionless", "refs": [end(-1)]}]))
      and "slide along" in said, said)
check("a pin on a flat face", "round face" in (said := refused(
    doc=beam, supports=[{"kind": "pin", "refs": [end(-1)]}])), said)
check("a load without a size", "value" in (said := refused(
    doc=beam, loads=[{"kind": "force", "refs": [end(1)]}])), said)
check("a key that is not one", "strength" in (said := refused(
    doc=beam, loads=[{"kind": "force", "refs": [end(1)], "value": 1,
                      "strength": 2}])), said)
check("a show that is not one", "mises" in ascii(refused(
    doc=beam, show="heat")) or "show" in refused(doc=beam, show="heat"))

print("a welded assembly")
holes = ((15, 15), (15, 45), (105, 15), (105, 45))
base, base_path = part("Base", (120, 60, 8), holes)
rib, rib_path = part("Rib", (8, 60, 70))
asm = O["new_document"](ws, type="assembly")["doc"]
O["place_component"](ws, doc=asm, file=base_path, name="Base", grounded=True)
O["place_component"](ws, doc=asm, file=rib_path, name="Rib")
d = ws.get(asm).document
names = [o.name for o in d.occurrences]
d.occurrences[1].placement.position = [56, 0, 8]
bores = O["find_geometry"](ws, doc=base, what="face", where={
    "hole": True})["items"]
check("four holes", len(bores) == 4, bores)
top = O["find_geometry"](ws, doc=rib, what="face", where={
    "normal": [0, 0, 1]})["items"][0]["ref"]
supports = [{"kind": "fixed", "name": "Bolts", "refs": [
    "%s/%s" % (names[0], b["ref"]) for b in bores]}]
loads = [{"kind": "force", "refs": ["%s/%s" % (names[1], top)],
          "value": 800, "direction": "+X"}]
got = O["simulate"](ws, doc=asm, supports=supports, loads=loads, width=900)
r = got["result"]
check("which parts are connected", len(r["connected"]) == 1
      and len(r["connected"][0]) == 2, r["connected"])
check("both parts judged", len(r["bodies"]) == 2 and all(
    b["safety_factor"] for b in r["bodies"]), r["bodies"])
check("the bolts take it", abs(r["reactions_n"][0]["force"][0] + 800) < 1,
      r["reactions_n"])
if SHOTS:
    os.makedirs(SHOTS, exist_ok=True)
    with open(os.path.join(SHOTS, "agent.png"), "wb") as fh:
        fh.write(base64.b64decode(got["png_base64"]))
d.occurrences[1].placement.position = [56, 0, 8.5]
said = refused(doc=asm)
check("a gap is found and the loose part named", "CANNOT_SOLVE" in said
      and "Rib" in said, said)

print("the MCP side")
text = guides.guide("simulation") if hasattr(guides, "guide") else \
    guides._simulation({})
check("a guide", "safety_factor" in text and len(text.splitlines()) < 90,
      len(text.splitlines()))
check("removed", O["simulate"](ws, action="remove", doc=beam)["studies"]
      == [])

print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
