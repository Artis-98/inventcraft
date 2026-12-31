"""An open line or curve as a surface: the refusal says how.

extrude and revolve of an open spline do work, with operation surface, but
"the sketch has no closed region" never named it.
"""
import os
import sys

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


CURVE = {"op": "sketch", "id": "a", "plane": "XY", "entities": [
    {"spline": [[5, 0], [8, 5], [6, 10], [9, 20]]}]}


def build(*ops):
    doc = host.call("new_document", {})["doc"]
    return doc, host.call("build", {"doc": doc, "ops": list(ops)})


for op in ({"op": "extrude", "distance": 10},
           {"op": "revolve", "axis": "Y", "angle": 360}):
    print(op["op"])
    _doc, r = build(CURVE, dict(op, sketch="$a"))
    check("refused as it is, saying how", not r["ok"] and any(
        '"operation": "surface"' in h for h in r["error"]["hints"]),
        r["error"])
    doc, r = build(CURVE, dict(op, sketch="$a", operation="surface"))
    check("a surface when asked for one", r["ok"], r["summary"])
    kinds = [f["type"] for f in host.call("find_geometry", {
        "doc": doc, "what": "face", "where": {}})["items"]] if r["ok"] else []
    tree = host.call("model_tree", {"doc": doc})
    check("and it is there", "surface" in str(tree).lower() or kinds, tree)

print("a sketch with nothing to make a surface of")
_doc, r = build({"op": "sketch", "id": "a", "plane": "XY", "entities": []},
                {"op": "extrude", "sketch": "$a", "distance": 5})
check("is not told so", not r["ok"] and "surface" not in str(
    r["error"].get("hints")), r["error"])

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
