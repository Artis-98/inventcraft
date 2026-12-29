"""An agent's picture or export of a drawing is of the model as it is.

A drawing of an assembly went out with its old lines when only a part in it
had changed.  They are drawn again now; and where that cannot be done, a
file gone or changes not saved, the answer carries a warning.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost                        # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                   # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_mcp_behind_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def block(name, long):
    part = Document()
    part.add_feature(PrimitiveFeature(kind="box", a=str(long), b="30", c="10"))
    part.rebuild()
    return part.save(os.path.join(WORK, name))


BLOCK, PLATE = block("Block", 40), block("Plate", 20)
two = AssemblyDocument()
two.path = os.path.join(WORK, "Two.icasm")
two.add_component(BLOCK)
two.add_component(PLATE)
TWO = two.save(two.path)

host = InProcessHost()
SHEET = os.path.join(WORK, "Two.icdraw")
doc = host.call("drawing_create", {"source": TWO, "path": SHEET})["doc"]
if not host.call("model_tree", {"doc": doc})["sheets"][0]["views"]:
    host.call("drawing_base_view", {"doc": doc, "source": TWO})
# The header saved by the old ANSI (in) template.
legacy = host.workspace.get(doc).document
legacy.standard, legacy.units = "ANSI", "in"
host.call("save_document", {"doc": doc})


def wide(where, handle):
    views = where.call("model_tree", {"doc": handle})["sheets"][0]["views"]
    return max(v["extent_mm"][0] for v in views)


def export(where, handle, name="out.svg"):
    return where.call("drawing_export", {
        "doc": handle, "path": os.path.join(WORK, name), "overwrite": True})


out = export(host, doc)
check("nothing changed: nothing drawn again, no warning",
      "refreshed_views" not in out and "warnings" not in out, out)
before = wide(host, doc)

block("Block", 90)
fresh = InProcessHost()
sheet = fresh.call("open_document", {"path": SHEET})["doc"]
opened = fresh.workspace.get(sheet).document
check("opening alone preserves the old units", opened.units == "in")
out = export(fresh, sheet)
check("refreshing ANSI (in) labels the sizes in mm",
      opened.units == "mm" and opened.standard == "ANSI", opened.units)
check("a part changed on disk is drawn again before the export",
      out.get("refreshed_views", 0) >= 1 and "warnings" not in out
      and wide(fresh, sheet) > before, (out, wide(fresh, sheet)))
fresh.call("save_document", {"doc": sheet})
reader = InProcessHost()
saved = reader.call("open_document", {"path": SHEET})["doc"]
check("updated units survive reopening",
      reader.workspace.get(saved).document.units == "mm")

part = fresh.call("open_document", {"path": BLOCK})["doc"]
fresh.workspace.entries[part].document.modified = True
for what in ("drawing_export", "drawing_render"):
    out = fresh.call(what, {"doc": sheet, **(
        {"path": os.path.join(WORK, "out.pdf"), "overwrite": True}
        if what == "drawing_export" else {})})
    check("%s warns of a part that is not saved" % what,
          any("Block.icpart" in w and "not saved" in w
              for w in out.get("warnings", [])), out.get("warnings"))

from inventcraft.core.drawing import DrawingDocument                     # noqa: E402

OLD = os.path.join(WORK, "Old.icdraw")
drawing = DrawingDocument.load(SHEET)
drawing.hashes = {k: v for k, v in drawing.hashes.items()
                  if not k.startswith("files|")}
drawing.path = ""
drawing.save(OLD)
os.utime(OLD, (1.6e9, 1.6e9))
earlier = InProcessHost()
sheet = earlier.call("open_document", {"path": OLD})["doc"]
out = export(earlier, sheet)
check("one from before 0.6.9 with files written after it is drawn again",
      out.get("refreshed_views", 0) >= 1, out)
out = export(earlier, sheet)
check("once", "refreshed_views" not in out, out)

os.rename(PLATE, PLATE + "_")
gone = InProcessHost()
sheet = gone.call("open_document", {"path": SHEET})["doc"]
was = wide(gone, sheet)
out = export(gone, sheet)
check("a part that is gone is named, and the lines are kept",
      any("Plate.icpart" in w for w in out.get("warnings", []))
      and wide(gone, sheet) == was and "refreshed_views" not in out, out)

print("\n" + ("ALL PASS" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
