"""A part whose solids have colours of their own keeps them in an assembly:
in the picture's pieces, the GLB, the STEP, a sub-assembly and as one part
(John's PL-1)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import asm_to_part, glb  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_colours_")
O, ws = ops.OPS, Workspace()
HANDLES = {}
RED, BLUE, GREEN = "#ff0000", "#0000ff", "#00aa00"


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def at(name):
    return os.path.join(WORK, name)


def part(name, colours, count=2, **more):
    h = O["new_document"](ws, type="part")["doc"]
    O["build"](ws, doc=h, ops=[
        {"op": "primitive", "kind": "box", "name": "B%d" % i,
         "body_name": "B%d" % i, "operation": "new", "a": 10, "b": 10,
         "c": 10, "origin": [20 * i, 0, 0]} for i in range(count)])
    O["properties"](ws, doc=h, body_colours=colours, **more)
    O["save_document"](ws, doc=h, path=at(name))
    return h


def assembly(name, *files):
    h = O["new_document"](ws, type="assembly")["doc"]
    for i, f in enumerate(files):
        O["place_component"](ws, doc=h, file=at(f),
                             transform={"position": [0, 50 * i, 0]})
    O["save_document"](ws, doc=h, path=at(name))
    HANDLES[name] = h
    return ws.get(h).document


def colours(document):
    return [i["look"].colour for i in glb.drawn_items(document)]


part("two.icpart", {"B0": RED, "B1": BLUE})
part("same.icpart", {"B0": RED, "B1": RED})
part("one.icpart", {"B0": RED}, count=1)
part("some.icpart", {"B1": BLUE})

two = assembly("two.icasm", "two.icpart")
check("two solids, two colours", colours(two) == [RED, BLUE], colours(two))
check("each piece says which solid it is",
      [i["part"].rsplit("/", 1)[-1] for i in glb.drawn_items(two)]
      == ["B0", "B1"], [i["part"] for i in glb.drawn_items(two)])
same = assembly("same.icasm", "same.icpart")
check("all solids in one colour are one piece", colours(same) == [RED],
      colours(same))
check("a part of one solid", colours(assembly("one.icasm", "one.icpart"))
      == [RED])
some = colours(assembly("some.icasm", "some.icpart"))
check("a solid with none keeps the part's",
      some[1] == BLUE and some[0] not in (RED, BLUE), some)

top = assembly("top.icasm", "two.icasm", "one.icpart")
check("down in a sub-assembly", colours(top) == [RED, BLUE, RED],
      colours(top))
doc = asm_to_part.as_part(top)
check("saved as one part", [doc.colour_of(b.name) for b in doc.bodies]
      == [RED, BLUE, RED], [doc.colour_of(b.name) for b in doc.bodies])

glb.write(at("two.glb"), glb.items(two))
with open(at("two.glb"), "rb") as fp:
    held = fp.read()
check("the GLB has two materials", held.count(b"baseColorFactor") == 2,
      held.count(b"baseColorFactor"))
O["export"](ws, doc=HANDLES["two.icasm"],
            path=at("two.step"))
with open(at("two.step"), encoding="utf-8", errors="replace") as fp:
    text = fp.read()
check("the STEP has both", "DRAUGHTING_PRE_DEFINED_COLOUR('red')" in text
      and "DRAUGHTING_PRE_DEFINED_COLOUR('blue')" in text
      or text.count("COLOUR_RGB") >= 2, text.count("COLOUR"))

# a shaded view of a drawing
from inventcraft.core import views  # noqa: E402
from inventcraft.core.drawing import View  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
gen = views.Generator()
want = [views._shade_tones(RED), views._shade_tones(BLUE)]
got = [t for _s, t in gen._fill_colours(None, two, at("two.icasm"), View())]
check("a drawing of the assembly has both", got == want, got)
alone = Document.load(at("two.icpart"))
got = [t for _s, t in gen._fill_colours(alone.shape, alone,
                                        at("two.icpart"), View())]
check("and one of the part", got == want, got)

# recoloured and saved again: the assembly follows
h = part("two.icpart2.icpart", {"B0": RED, "B1": BLUE})
mixed = assembly("mixed.icasm", "two.icpart2.icpart")
O["properties"](ws, doc=h, body_colours={"B0": GREEN})
O["save_document"](ws, doc=h)
check("a change of colour comes through", colours(mixed) == [GREEN, BLUE],
      colours(mixed))

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
