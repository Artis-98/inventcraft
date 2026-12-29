"""Agents' tools used from start to finish, and the wrong things agents
do: what was answered "ok" and was not."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_use_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": str(exc)}


def build(doc, *ops, **more):
    return call("build", doc=doc, ops=list(ops), **more)


def sketch(sid, plane, *entities):
    return {"op": "sketch", "id": sid, "plane": plane,
            "entities": list(entities)}


def circle(x, y, d):
    return {"circle": {"center": [x, y], "d": d}}


def plate(*more):
    """An 80 x 50 x 10 plate in a new part, and what else is built on it."""
    doc = call("new_document", type="part")["doc"]
    build(doc, sketch("s", "XY", {"rect": {"center": [0, 0],
                                           "size": [80, 50]}, "id": "r"}),
          {"op": "extrude", "name": "Plate", "sketch": "$s", "distance": 10})
    return doc, (build(doc, *more) if more else None)


def refused(out, *words):
    said = str(out.get("error") or out.get("refused") or "")
    return bool(said) and all(w in said for w in words)


print("true and false written as words")
POINT = sketch("p", "Plate.end", {"point": [5, 5]})
HOLE = {"op": "hole", "name": "Hole", "sketch": "$p", "diameter": 4,
        "depth": 3}
for word, volume in ((False, -37.699), ("false", -37.699),
                     ("False", -37.699), ("true", -125.664)):
    _doc, out = plate(POINT, dict(HOLE, through=word))
    check("through %r" % (word,), out.get("ok")
          and abs(out["delta"]["volume"] - volume) < 0.01, out)
_doc, out = plate(POINT, dict(HOLE, through="no"))
check("another word is refused", refused(out, "true or false"), out)
_doc, out = plate(POINT, dict(HOLE, suppressed="false"))
check("suppressed 'false' is not suppressed",
      out.get("ok") and out["delta"]["volume"] < -1, out)

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
