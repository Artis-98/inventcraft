"""The new way of Extend Surface and Ruled Surface in a file: who is told of
it, and that the step stays what it is through everything done to it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                       # noqa: E402
from inventcraft.core import fileformat, kernel                         # noqa: E402
from inventcraft.core.surfacefeatures import (ExtendFeature,            # noqa: E402
                                              RuledFeature)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


print("only a real true in the file switches the new way on")
for cls in (ExtendFeature, RuledFeature):
    for word, want in ((True, True), (False, False), ("false", False),
                       ("true", False), (1, False), (None, False)):
        step = cls()
        step.load_fields({"whole": word})
        check("%s, whole: %r" % (cls.__name__, word), step.whole is want,
              step.whole)
    step = cls()
    step.load_fields({})
    check("%s from an older file" % cls.__name__, step.whole is False)

print("a file with a new step says so to versions that would build it wrong")
WORK = tempfile.mkdtemp(prefix="ic_whole_")
host = InProcessHost()


def call(op, **args):
    return host.call(op, args)


def version(path):
    return fileformat.peek(path).version


def part(*ops):
    """A wavy sheet beside a block, and steps on it."""
    doc = call("new_document", type="part")["doc"]
    out = call("build", doc=doc, ops=[
        {"op": "sketch", "id": "s", "plane": "XZ", "entities": [
            {"spline": [[-70, 0], [-40, 22], [0, 4], [46, 14]], "id": "c"}]},
        {"op": "extrude", "id": "e", "name": "Wave", "sketch": "$s",
         "distance": 80, "operation": "surface", "profiles": []}] + list(ops))
    if not out["ok"]:
        raise SystemExit(out["summary"])
    return doc


def document(doc):
    return host.workspace.get(doc).document


def area(doc):
    return sum(kernel.surface_area(q.shape) for q in document(doc).quilts)


def step(doc, name="Step"):
    return next(f for f in document(doc).features if f.name == name)


def saved(doc, name):
    path = os.path.join(WORK, name + ".icpart")
    call("save_document", doc=doc, path=path, overwrite=True)
    return path


ALL = {"edges": {"kind": "line"}}
NEW = {"Extend": {"op": "surface_extend", "id": "x", "name": "Step",
                  "edges": ALL, "distance": 10},
       "Ruled": {"op": "surface_ruled", "id": "x", "name": "Step",
                 "edges": ALL, "distance": 10}}
for name, spec in NEW.items():
    doc = part(spec)
    check("%s, new: 0.6.8 is told to update" % name,
          version(saved(doc, name)) == fileformat.NEEDS_NEWER)
    step(doc).whole = False
    document(doc).rebuild()
    path = saved(doc, name + "-old")
    check("%s, old: it opens there as before" % name, version(path) == 1)
    again = call("open_document", path=path)["doc"]
    check("%s, old: and stays old when saved again" % name,
          step(again).whole is False
          and version(saved(again, name + "-old-2")) == 1)
check("a part without such a step says 1", version(saved(part(), "none")) == 1)

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
