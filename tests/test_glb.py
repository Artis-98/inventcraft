"""The .glb export: read back by its own numbers, no library needed."""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="ic_glb_")

import numpy as np                                               # noqa: E402

from inventcraft.bridge.host import InProcessHost                # noqa: E402

FAILS = []
OUT = tempfile.mkdtemp(prefix="ic_glb_out_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def read(path):
    data = open(path, "rb").read()
    magic, version, total = struct.unpack("<4sII", data[:12])
    n = struct.unpack("<I", data[12:16])[0]
    head = json.loads(data[20:20 + n])
    blob = data[28 + n:]
    ok = (magic, version, total) == (b"glTF", 2, len(data)) and \
        head["buffers"][0]["byteLength"] == len(blob) and not total % 4

    def get(i):
        a = head["accessors"][i]
        v = head["bufferViews"][a["bufferView"]]
        kind, wide = {5126: ("<f4", 4), 5125: ("<u4", 4)}[a["componentType"]]
        cols = 3 if a["type"] == "VEC3" else 1
        got = np.frombuffer(blob, kind, a["count"] * cols, v["byteOffset"])
        return got.reshape(-1, cols) if cols > 1 else got
    return ok, head, get


def volume(head, get):
    """The whole scene's volume in mm3, from triangles wound outwards."""
    total = 0.0
    for node in head["nodes"][:-1]:
        prim = head["meshes"][node["mesh"]]["primitives"][0]
        p = get(prim["attributes"]["POSITION"]).astype(float)
        a, b, c = (p[get(prim["indices"])[i::3]] for i in range(3))
        total += np.einsum("ij,ij->", a, np.cross(b, c)) / 6
    return total


host = InProcessHost()
doc = host.call("new_document", {})["doc"]
host.call("build", {"doc": doc, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 20]}},
        {"circle": {"center": [0, 0], "d": 10}}]},
    {"op": "extrude", "sketch": "$s", "distance": 5}]})
got = host.call("export", {"doc": doc, "path": os.path.join(OUT, "a.glb")})
ok, head, get = read(got["path"])
want = (40 * 20 - np.pi * 25) * 5
check("a sound file", ok)
check("the right volume, faces outwards", abs(volume(head, get) - want)
      < want * 0.01, (volume(head, get), want))
prim = head["meshes"][0]["primitives"][0]
n = get(prim["attributes"]["NORMAL"])
check("normals of length one", np.allclose(np.linalg.norm(n, axis=1), 1,
                                           atol=1e-4))
p = get(prim["attributes"]["POSITION"])
i = get(prim["indices"]).reshape(-1, 3)
flat = np.cross(p[i[:, 1]] - p[i[:, 0]], p[i[:, 2]] - p[i[:, 0]])
check("and out of the solid, the bore's too", (np.einsum(
    "ij,ij->i", flat, n[i[:, 0]]) > 0).all())
m = np.array(head["nodes"][-1]["matrix"]).reshape(4, 4).T
check("metres, Z turned to Y", np.allclose(
    m @ (1000, 2000, 3000, 1), (1, 3, -2, 1)), m)

part = os.path.join(OUT, "a.icpart")
host.call("save_document", {"doc": doc, "path": part})
asm = host.call("new_document", {"type": "assembly"})["doc"]
for k in range(4):
    host.call("place_component", {"doc": asm, "file": part, "transform": {
        "position": [0, 0, 10 * k], "euler": [0, 0, 30 * k]}})
host.call("save_document", {"doc": asm, "path": os.path.join(OUT, "b.icasm")})
got = host.call("export", {"doc": asm, "path": os.path.join(OUT, "b.glb")})
ok, head, get = read(got["path"])
check("four of a part, stored once", ok and len(head["meshes"]) == 1
      and got["nodes"] == 4, got)
z = sorted(node.get("matrix", [0] * 16)[14] for node in head["nodes"][:-1])
check("each where it stands", z == [0, 10, 20, 30], z)
check("named", len({node["name"] for node in head["nodes"]}) == 5)
check("the picture still draws them all", host.call(
    "render_view", {"doc": asm, "style": "shaded"})["png_base64"])

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
