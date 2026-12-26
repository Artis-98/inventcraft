"""2,5 is 2.5 in every field, whatever the machine's own decimal mark.

An expression refused the comma, and a number field on a machine that
writes the comma took a point for a mark between thousands: 2.5 went in as
25, with nothing said.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                          # noqa: E402
from PySide6.QtTest import QTest                               # noqa: E402

from inventcraft.core import params, units                     # noqa: E402
from inventcraft.core.params import (                          # noqa: E402
    ExpressionError, ParameterTable, decimal_points, evaluate,
)
import inventcraft.ui  # noqa: E402,F401
from inventcraft.ui.widgets import ExpressionEdit              # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("expressions")
for text, value in (("2,5", 2.5), ("2,5 mm", 2.5), ("10,5/2", 5.25),
                    (",5", 0.5), ("-0,125", -0.125), ("(1,5+1)*2", 5.0),
                    ("1,5+max(2,5)", 6.5), ("max(2,5)", 5.0), ("2.5", 2.5)):
    got = evaluate(text)
    check("%s is %g" % (text, value), abs(got - value) < 1e-9, got)
for text in ("1,2,3", "1,500.25"):
    try:
        said = evaluate(text)
    except ExpressionError:
        said = None
    check("%s is still refused" % text, said is None, said)
was = params.THOUSANDS_COMMA
for comma, value in ((True, None), (False, 1.5)):
    params.THOUSANDS_COMMA = comma
    params._compiled.cache_clear()
    try:
        said = evaluate("1,500")
    except ExpressionError:
        said = None
    check("1,500 where %s" % ("it is a thousand is refused" if comma
                              else "the comma is the decimal mark is 1.5"),
          said == value, said)
    check("  0,125 and 2,5 are plain either way",
          evaluate("0,125") == 0.125 and evaluate("2,5") == 2.5)
params.THOUSANDS_COMMA = was
params._compiled.cache_clear()
check("one without a comma is not touched", decimal_points("d1 * 2.5")
      == "d1 * 2.5")
check("a dimension takes it as its plain value",
      units.plain_value("2,5", "mm") == 2.5)
check("in inches too", abs(units.plain_value("0,5", "in") - 12.7) < 1e-9)
check("it is kept with a point", units.for_storage("2,5", "mm") == "2.5"
      and units.for_storage("0,5", "in") == "0.5 in")

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

print("a feature's field")
for unit in ("mm", "deg", ""):
    field = ExpressionEdit("1", ParameterTable(), unit)
    field.edit.setText("2,5")
    check("%r: taken, and kept with a point" % unit, field.valid
          and field.text() == "2.5" and field.value() == 2.5, field.text())

print("a number field")
German, English = QtCore.QLocale.German, QtCore.QLocale.English


def typed(language, keys, suffix="", prefix=""):
    box = QtWidgets.QDoubleSpinBox()
    box.setLocale(QtCore.QLocale(language))
    box.setDecimals(3)
    box.setRange(-1e6, 1e6)
    box.setSuffix(suffix)
    box.setPrefix(prefix)
    box.show()
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, keys)
    QTest.keyClick(box, QtCore.Qt.Key_Return)
    return box.value()


for language, name in ((German, "comma"), (English, "point")):
    for keys, value in (("2.5", 2.5), ("2,5", 2.5), ("12.75", 12.75),
                        ("12,75", 12.75), ("-0,5", -0.5), ("40", 40.0)):
        got = typed(language, keys)
        check("where a %s is written, %s is %g" % (name, keys, value),
              got == value, got)
check("three places too, where a comma is written",
      typed(German, "1.500") == 1.5, typed(German, "1.500"))
check("a point in the unit after it is left alone",
      typed(German, "2.5", " in.") == 2.5, typed(German, "2.5", " in."))
box = QtWidgets.QDoubleSpinBox()
box.setLocale(QtCore.QLocale(German))
box.setDecimals(3)
box.setValue(2.5)
box.stepUp()
check("the arrows still work", box.value() == 3.5, box.value())

print()
if FAILS:
    print("FAILED: %s" % FAILS)
    sys.stdout.flush()
    os._exit(1)
print("all good")
sys.stdout.flush()
os._exit(0)
