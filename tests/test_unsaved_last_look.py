"""The one look at closing sees every change: also one that a command made
without saying so, after which another command did nothing.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from inventcraft.core import unsaved  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.cam import CamDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.drawing import DrawingDocument  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_look_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def quietly(doc):
    """Something the file keeps, changed without a word."""
    doc.units = "in" if doc.units == "mm" else "mm"


for kind in (Document, AssemblyDocument, DrawingDocument, CamDocument):
    name = kind.__name__
    for saved_here in (True, False):
        doc = kind()
        path = doc.save(os.path.join(WORK, name))
        if not saved_here:
            doc = kind.load(path)
        how = "%s, %s: " % (name, "saved" if saved_here else "opened")
        doc.push_undo()                 # a command that does nothing
        doc.modified = True
        check(how + "a command that did nothing leaves nothing to save",
              not unsaved.look(doc))
        quietly(doc)
        doc.push_undo()                 # and one more after the quiet one
        doc.modified = True
        check(how + "with a quiet change before it there is", unsaved.look(
            doc) and doc.modified)
        check(how + "asked again it says the same", unsaved.look(doc))
        doc.save(path)
        check(how + "saved, there is not", not unsaved.look(doc))

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
