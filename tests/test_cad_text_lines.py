"""The lines of an MTEXT: empty ones, and ones of another height."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventcraft.core import cadfile                          # noqa: E402


def feet(raw, height=4.0, **more):
    made = cadfile.mtext_entity("0", (0.0, 0.0), height, raw, **more)
    return [(t.text, round(t.height, 3), round(-t.y, 2))
            for t in made.data["texts"]] if made else None


# all of one height: five thirds of it from foot to foot, as ever
assert feet("one\\Ptwo\\P\\Pfour", 3.0) == [
    ("one", 3.0, 3.0), ("two", 3.0, 8.0), ("four", 3.0, 18.0)]
# a tall empty line first, then small ones: nothing moves up to the top
assert feet("{\\H2.5x; \\P\\pq*;\\H0.3x;1:100\\P\\P2025}") == [
    ("1:100", 3.0, 17.33), ("2025", 3.0, 27.33)], \
    feet("{\\H2.5x; \\P\\pq*;\\H0.3x;1:100\\P\\P2025}")
# a height ends with its braces, and one given outright is that
assert [h for _t, h, _y in feet("{\\H8;big}\\Psmall")] == [8.0, 4.0]
# wrapped lines keep the height of the line they are of
assert {h for _t, h, _y in feet("\\H2;" + "word " * 20, wide=40.0)} == {2.0}
assert feet("  \\P \\P") is None
assert cadfile.rich_text("\\\\ \\{a\\}")[0] == "\\ {a}"
print("PASS: the lines of a text from a DWG stand where they stood")
