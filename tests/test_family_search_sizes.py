"""A library search gives a part family's sizes that fit what was asked."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from inventcraft.core import libsearch                          # noqa: E402

FAILS = []


def check(name, ok, detail=""):
    print("  %s  %s%s" % ("PASS" if ok else "FAIL", name,
                          "" if ok else "  %s" % (detail,)))
    if not ok:
        FAILS.append(name)


def found(text):
    return [(h.family, h.spec.get("size", "")) for h in
            libsearch.search(text)]


got = found("a bearing for a 25 mm shaft under 50 OD")
check("a plain bearing is a ball bearing first",
      got and "deep-groove" in got[0][0], got[:5])
check("a linear one that fits is there too",
      ("linear-ball-bearing", "25 mm") in got, got)
check("and none of another size", not [
    g for g in got if g[0] == "iso-8139-rod-eye"
    or g[0] == "linear-ball-bearing" and g[1] != "25 mm"], got)
got = found("linear bearing 25 mm shaft")
check("a linear bearing by its shaft",
      got[:1] == [("linear-ball-bearing", "25 mm")], got[:4])
got = found("shaft collar for a 20 mm shaft")
check("a collar by its shaft", [g for g in got if "collar" in g[0]]
      == [("din-705-collar", "20")], got[:4])
got = found("motor 24 mm shaft")
check("a motor by its shaft", got and all(
    s.startswith("90") for f, s in got if f == "motor-iec-60072"), got[:4])
got = found("ISO 15552 cylinder bore 63 stroke 100")
check("the standard that was named comes first",
      got[:1] == [("iso-15552-cylinder", "63")], got[:4])
got = found("cylinder bore 32 with a 12 mm rod")
check("a rod is not taken for the bore",
      ("iso-15552-cylinder", "32") in got, got[:6])
got = found("parallel key 8 wide")
check("a key by its width", {s for f, s in got if "key" in f}
      == {"A 8x7", "B 8x7"}, got[:4])

print("\n%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "\nall passed")
sys.exit(1 if FAILS else 0)
