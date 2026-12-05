"""A title block's text stays in its box: a long part number or title is
drawn smaller rather than running over the lines (no window)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from inventcraft.ui.sheetpaint import text_width  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


block = dwg.standard_title_block()
part = next(f for f in block.fields if f.name == "part")
title = next(f for f in block.fields if f.name == "title")
check("the part number's box ends at the date's line",
      abs(block.room(part) - (45.0 - 2.0 - 1.5)) < 1e-6, block.room(part))
check("the title runs to the drawn-by box",
      abs(block.room(title) - (110.0 - 4.0 - 1.5)) < 1e-6, block.room(title))

short = "BR-104"
check("a short one keeps its height",
      block.fitted_height(part, short, text_width) == part.height)
long_number = "L-101-SPOOL-03-SS316-DN50"
laid = block.fit(part, "BR-104-BRKT", text_width)
check("a longish one is one line, smaller", len(laid) == 1
      and laid[0][1] < part.height, laid)
check("and fits its box", text_width(laid[0][0], laid[0][1], True)
      <= block.room(part) + 1e-6)
laid = block.fit(part, long_number, text_width)
check("a long one goes on two lines, broken at a dash",
      len(laid) == 2 and laid[0][0].endswith("-")
      and laid[0][0] + laid[1][0] == long_number, laid)
check("each fits the box", all(text_width(t, h, True)
                               <= block.room(part) + 1e-6
                               for t, h, _u in laid))
check("and they stay under the label above",
      part.y + laid[0][2] + laid[0][1] < 9.0
      and part.y + laid[1][2] > 0.5, laid)
very = "X" * 80
check("never smaller than the least height",
      abs(block.fitted_height(part, very, text_width)
          - dwg.MIN_FIELD_HEIGHT) < 1e-9)
check("without a font it is estimated",
      block.fitted_height(part, long_number) < part.height)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
