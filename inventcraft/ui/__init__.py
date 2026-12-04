"""Qt user interface."""

from PySide6 import QtWidgets


class _TrimmedDoubleSpinBox(QtWidgets.QDoubleSpinBox):
    """A number field that reads 10 rather than 10.000 and 2.5 rather than
    2.500, still taking as many decimals as it was given (FreeCAD #20490).
    """

    def textFromValue(self, value: float) -> str:
        text = super().textFromValue(value)
        point = self.locale().decimalPoint()
        if point in text:
            text = text.rstrip("0").rstrip(point)
        return text or "0"


# every number field the interface makes is one of these: the class is
# swapped in once, here, rather than at each of the many places that build
# a field, so a new dialog gets it without anybody remembering to
if QtWidgets.QDoubleSpinBox is not _TrimmedDoubleSpinBox:
    QtWidgets.QDoubleSpinBox = _TrimmedDoubleSpinBox
