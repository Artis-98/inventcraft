"""A finished body is kept by all the files it was built from.  Could one
of them not be asked just then what it is built from, the body was kept
without it, and came back when that one had changed: an old weight."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.core import (bodycache, fileformat, kernel,  # noqa: E402
                              paramlink)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.core.parts import PartLibrary  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %r" % (extra,)), flush=True)
    if not cond:
        FAILS.append(name)


WORK = tempfile.mkdtemp(prefix="ic_key_")
bodycache.ENABLED = True
bodycache.folder = lambda: os.path.join(WORK, "bodies")


def skeleton(width):
    m = Document()
    m.params.add("W", str(width), "mm", "")
    return m.save(os.path.join(WORK, "M"))


first = skeleton(100)
part = Document()
part.path = os.path.join(WORK, "C.icpart")
part.params.add("W", "100", "mm", "")
linked = next(p for p in part.params if p.name == "W")
linked.link_file, linked.link_name = "M.icpart", "W"
part.add_feature(PrimitiveFeature(kind="box", a="W", b="50", c="10"))
part.rebuild()
child = part.save(part.path)
check("the part reads the other's width", paramlink.chain(child) != [],
      paramlink.chain(child))

real = fileformat.peek


def held(path):
    """The file is in somebody else's hands, a virus scanner's."""
    if os.path.basename(path) == "C.icpart" and held.on:
        raise PermissionError(path)
    return real(path)


def key_while_held():
    """Asked as a new run of the program asks, while C is held."""
    paramlink._LINKS.clear()
    held.on = True
    try:
        key = bodycache.key_for_part(child)
    except Exception:
        key = ""
    held.on = False
    paramlink._LINKS.clear()
    return key


fileformat.peek = held
held.on = False
sure = bodycache.key_for_part(child)
check("a file that can be asked has its key", bool(sure))
unsure = key_while_held()
check("one that cannot has none", unsure == "", unsure)
if unsure:
    bodycache.store(unsure, PartLibrary().shape(child))
skeleton(200)
check("changed, the key is another", bodycache.key_for_part(child) != sure)
again = key_while_held()
kept = bodycache.load(again) if again else None
check("the old body does not come back", kept is None,
      kept is not None and kernel.volume(kept))
size = kernel.volume(PartLibrary().shape(child))
check("it is built as it is now", abs(size - 100000) < 1, size)

print("%d failure(s)" % len(FAILS), flush=True)
os._exit(1 if FAILS else 0)
