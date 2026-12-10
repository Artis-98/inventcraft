"""A field a feature leaves empty when it is not used, a fillet's End
radius or a chamfer's second distance, says so in grey and counts as
valid; a field that needs a value still says it is missing."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.ui.widgets import ExpressionEdit                        # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

end = ExpressionEdit("", optional="same as Radius")
check("an empty optional field is valid", end.valid)
check("it says it is not used, not an error",
      end.readout.text() == "not used", end.readout.text())
check("and what empty means is in the box",
      end.edit.placeholderText() == "same as Radius")
end.set_text("4")
check("a value typed in is read as usual", end.valid
      and "4" in end.readout.text(), end.readout.text())

auto = ExpressionEdit("")
check("a field that opens empty is optional on its own", auto.valid
      and auto.readout.text() == "not used")

needed = ExpressionEdit("10")
needed.set_text("")
check("a field that opened with a value still wants one",
      not needed.valid and "empty" in needed.readout.text(),
      needed.readout.text())

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
