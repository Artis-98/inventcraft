"""An agent cuts one body of a part that has several."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_reports_")
host = InProcessHost()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def call(op, **args):
    """The answer, or what it was refused with."""
    try:
        return host.call(op, args)
    except Exception as exc:                            # noqa: BLE001
        return {"refused": str(exc)}


def new(kind="part"):
    return call("new_document", type=kind)["doc"]


def build(doc, *ops):
    return call("build", doc=doc, ops=list(ops))


def rect(a, b, sid="s"):
    return {"op": "sketch", "id": sid, "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [a, b]}}]}


def circles(sid, plane, *rows):
    return {"op": "sketch", "id": sid, "plane": plane, "entities": [
        {"circle": {"center": [x, y], "diameter": d}} for x, y, d in rows]}


def block(a, b, c):
    return [rect(a, b), {"op": "extrude", "id": "e", "name": "Box",
                         "sketch": "$s", "distance": c}]


def saved(name, *ops):
    doc = new()
    build(doc, *ops)
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=doc, path=path)
    return path


print("a cut in one body of a part with several")
TWO = [rect(20, 20, "a"), {"op": "extrude", "sketch": "$a", "distance": 10},
       {"op": "sketch", "id": "b", "plane": "XY", "entities": [
           {"rect": {"center": [30, 0], "size": [20, 20]}}]},
       {"op": "extrude", "sketch": "$b", "distance": 10, "operation": "new"}]
THROUGH = {"op": "extrude", "id": "c", "sketch": "$t", "operation": "cut",
           "extent": "through_all"}
out = build(new(), *TWO, circles("t", "XY", (0, 0, 5)), THROUGH)
check("is made, with nothing to say", out["ok"] and not out.get("warnings"),
      out["summary"])
out = build(new(), *TWO, {"op": "sketch", "id": "t", "plane": "XY",
                          "entities": [{"rect": {"center": [15, 0],
                                                 "size": [40, 5]}}]}, THROUGH)
check("one through both says it cut the first only", out["ok"] and any(
    "passes through Solid2 too" in w for w in out.get("warnings", [])),
    out["summary"])

print("ok" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
