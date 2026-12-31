"""Part families: a backbone and a table make parts (core/families.py)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import families, kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_families_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def refused(what):
    try:
        what()
    except (KeyError, ValueError):
        return True
    return False


doc = Document()
for name, value in (("w", "10"), ("stroke", "50")):
    doc.params.add(name, value)
doc.add_feature(PrimitiveFeature(kind="box", a="w", b="w", c="stroke",
                                 body_name="Body"))
foot = PrimitiveFeature(kind="box", a="2*w", b="2*w", c="5", body_name="Foot")
foot.name = "Foot"
doc.add_feature(foot)
doc.rebuild()
doc.save(os.path.join(WORK, "block.icpart"))
table = os.path.join(WORK, "block.csv")
with open(table, "w", encoding="utf-8") as fp:
    fp.write("# name: Block\n# choose: w, mounting\n# free: stroke 10 most 5\n"
             "size,w,mounting,most,on:Foot,prop:Stock Number\n"
             "10 plain,10,plain,100,0,0010\n20 foot,20,foot,200,1,0020\n")

fam = families.read(table)
check("the table is read", fam.sizes() == ["10 plain", "20 foot"]
      and fam.choose == ["w", "mounting"], fam)
check("nothing is wrong with it", not families.problems(
    fam, doc.params.names(), [f.name for f in doc.features]))
check("only combinations that exist", len(fam.matching({"w": 10.0})) == 1
      and not fam.matching({"w": 10.0, "mounting": "foot"}))
plain = families.make(fam, "10 plain", {"stroke": 100})
check("a size without the foot", abs(kernel.volume(plain.shape) - 1e4) < 1e-3,
      kernel.volume(plain.shape))
check("its order number keeps its noughts",
      plain.properties["Stock Number"] == "0010")
check("the foot is there where the table says so",
      not [f for f in families.make(fam, "20 foot").features
           if f.name == "Foot"][0].suppressed)
check("too long is refused",
      refused(lambda: families.make(fam, "10 plain", {"stroke": 105})))
check("between two steps is refused",
      refused(lambda: families.make(fam, "10 plain", {"stroke": 12})))

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
