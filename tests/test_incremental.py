"""Rebuilding only what changed must build exactly what a full rebuild does.

A rebuild now puts back the result of every feature whose inputs did not
change instead of building it again. That is only a speedup if it can
never be told apart from building everything, so every sample part is put
through every kind of edit, and after each one the incremental result is
compared with a from-scratch rebuild of the same definition: the same
volume, the same faces, the same bodies, the same errors.

Split over processes by tests/run.py: every part is independent of the
others, and done in one process this was half the whole suite's wait.
"""
# shards: 3
import glob
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Run on its own, it deals the sample parts out to shards side by side, one
# process each, as many as there are cores up to six: every part through
# every kind of edit is some 3000 rebuilds, an hour on one core.
if "INVENTCRAFT_SHARD" not in os.environ:
    import subprocess
    n = max(1, min(6, os.cpu_count() or 1))
    runs = []
    # each shard writes to a file of its own: through pipes read one after
    # another, a shard with more to say than a pipe holds stood still until
    # the shards before it were done, and the run went one at a time
    logs = tempfile.mkdtemp(prefix="ic_incremental_logs_")
    for i in range(n):
        env = dict(os.environ, INVENTCRAFT_SHARD="%d/%d" % (i, n))
        log = open(os.path.join(logs, "shard%d.txt" % i), "w+",
                   encoding="utf-8", errors="replace")
        runs.append((subprocess.Popen(
            [sys.executable, "-u", os.path.abspath(__file__)], env=env,
            stdout=log, stderr=subprocess.STDOUT), log))
    failed = 0
    for i, (run, log) in enumerate(runs):
        run.wait()
        log.seek(0)
        print("--- shard %d of %d" % (i + 1, n))
        print(log.read())
        log.close()
        failed += run.returncode != 0
    print("FAILED: %d shard(s)" % failed if failed else "all passed")
    sys.stdout.flush()
    os._exit(1 if failed else 0)

WORK = tempfile.mkdtemp(prefix="ic_incremental_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

from inventcraft.core import document as document_module, kernel, rules  # noqa
from inventcraft.core.document import Document                           # noqa
from inventcraft.core.features import PrimitiveFeature                   # noqa

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def summary(doc):
    shape = doc.shape
    if shape is None:
        body = None
    else:
        volume = kernel.volume(shape)
        body = (round(volume, 3), len(kernel.faces(shape)),
                len(kernel.edges(shape)))
    return (body, [b.name for b in doc.bodies],
            [(f.id, f.error) for f in doc.features])


def full(doc):
    """The same definition, built from nothing with reuse switched off."""
    fresh = Document()
    fresh.load_dict(json.loads(json.dumps(doc.to_dict())))
    # in the same folder, so what it finds beside it (a decal's picture)
    # it finds as the document does
    fresh.path = doc.path
    fresh.rules.trusted = True
    fresh.rollback_index = doc.rollback_index
    was = document_module.REUSE_RESULTS
    document_module.REUSE_RESULTS = False
    try:
        fresh.rebuild()
    finally:
        document_module.REUSE_RESULTS = was
    return summary(fresh)


def counted(doc):
    calls = []
    for feature in doc.features:
        original = type(feature).build

        def build(ctx, _f=feature, _o=original):
            calls.append(_f.id)
            return _o(_f, ctx)
        feature.build = build
    return calls


# the brick examples (BrickBuilder output: hundreds of parts, each studded
# with filleted studs that every edit rebuilds) are left out; their
# features are the extrudes, chamfers and fillets the other examples
# already put through every edit, and test_brick_builder checks the bricks
BRICKS = ("orbital-survey-ship", "tiny-brick-house", "brick-lighthouse")
parts = sorted(p for p in glob.glob(os.path.join(ROOT, "examples", "**", "*.icpart"),
                                    recursive=True)
               if not any(b in p.replace("\\", "/") for b in BRICKS))
# INVENTCRAFT_SHARD=i/n takes every n-th part, the biggest files dealt out first
# so the shares come out about even; shard 0 also does the second half
SHARD, SHARDS = (int(v) for v in
                 os.environ.get("INVENTCRAFT_SHARD", "0/1").split("/"))
parts = sorted(parts, key=os.path.getsize, reverse=True)[SHARD::SHARDS]
for path in parts:
    rules.trust_path(path)
edits = 0

print("every sample part, through every kind of edit")
for path in parts:
    name = os.path.basename(path)
    doc = Document.load(path)
    doc.rules.trusted = True
    doc.rebuild()
    ok = summary(doc) == full(doc)

    calls = counted(doc)
    doc.rebuild()
    idle = not calls

    # every parameter, nudged and put back
    for param in list(doc.params.names()):
        before = doc.params[param].expression
        try:
            value = float(doc.params[param].value)
        except (TypeError, ValueError):
            continue
        doc.params.set_expression(param, repr(value * 1.1 + 1.0))
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        doc.params.set_expression(param, before)
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        edits += 2

    # every feature suppressed and brought back
    for feature in doc.features:
        feature.suppressed = not feature.suppressed
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        feature.suppressed = not feature.suppressed
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        edits += 2

    # rolled back half way and forward again
    if len(doc.features) > 2:
        doc.rollback_index = len(doc.features) // 2
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        doc.rollback_index = None
        doc.rebuild()
        ok = ok and summary(doc) == full(doc)
        edits += 2

    # an undo and a redo of a real edit
    doc.push_undo()
    extra = PrimitiveFeature()
    extra.kind = "box"
    extra.a, extra.b, extra.c = "5", "5", "5"
    extra.operation = "cut"
    doc.add_feature(extra)
    doc.rebuild()
    ok = ok and summary(doc) == full(doc)
    doc.undo()
    doc.rebuild()
    ok = ok and summary(doc) == full(doc)
    doc.redo()
    doc.rebuild()
    ok = ok and summary(doc) == full(doc)
    edits += 3

    check("%s: identical to a full rebuild throughout" % name, ok)
    check("  and a rebuild with nothing changed builds nothing", idle,
          len(calls))

print("  (%d edits compared)" % edits)


print()
if SHARD != 0:
    print("FAILED: " + ", ".join(FAILS) if FAILS else "all passed")
    sys.exit(1 if FAILS else 0)
print("only what changed is built")

doc = Document()
doc.params.add("width", "40")
doc.params.add("hole", "5")
base = PrimitiveFeature()
base.kind = "box"
base.a, base.b, base.c = "width", "30", "20"
base.operation = "new"
doc.add_feature(base)
middle = PrimitiveFeature()
middle.kind = "box"
middle.a, middle.b, middle.c = "10", "10", "40"
middle.operation = "join"
doc.add_feature(middle)
last = PrimitiveFeature()
last.kind = "cylinder"
last.a, last.b, last.c = "hole", "50", "0"
last.origin = ("20", "15", "-5")
last.operation = "cut"
doc.add_feature(last)
doc.rebuild()
calls = counted(doc)

doc.params.set_expression("hole", "6")
doc.rebuild()
check("a parameter only the last feature uses rebuilds only that feature",
      calls == [last.id], calls)
del calls[:]
doc.params.set_expression("width", "45")
doc.rebuild()
check("one the first feature uses rebuilds from there on",
      calls == [base.id, middle.id, last.id], calls)
check("  and gives what a full rebuild gives", summary(doc) == full(doc))
del calls[:]
middle.suppressed = True
doc.rebuild()
check("suppressing a feature rebuilds what follows it",
      calls == [last.id], calls)
check("  correctly", summary(doc) == full(doc))
del calls[:]
middle.suppressed = False
doc.rebuild()
check("bringing it back rebuilds it, or puts it back",
      summary(doc) == full(doc))

broken = PrimitiveFeature()
broken.kind = "box"
broken.a, broken.b, broken.c = "nonsense_name", "1", "1"
broken.operation = "join"
doc.add_feature(broken)
doc.rebuild()
first_error = broken.error
calls = counted(doc)
doc.rebuild()
check("a failed feature keeps its error when put back",
      broken.error == first_error and first_error and not calls,
      (broken.error, calls))
check("  and still reports it", any(fid == broken.id
                                    for fid, _e in doc.last_report.errors))


print()
print("FAILED: " + ", ".join(FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
