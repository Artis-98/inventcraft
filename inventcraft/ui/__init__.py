"""Qt user interface."""

from PySide6 import QtCore, QtWidgets

from ..core import params as _params


_params.THOUSANDS_COMMA = QtCore.QLocale().decimalPoint() == "."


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

    def validate(self, text: str, at: int):
        """A point and a comma are the same key to whoever types a decimal.
        Where the comma is the decimal one, Qt took a point for a mark
        between thousands and dropped it: 2.5 went in as 25."""
        return super().validate(self._decimal(text), at)

    def valueFromText(self, text: str) -> float:
        return super().valueFromText(self._decimal(text))

    def _decimal(self, text: str) -> str:
        point = self.locale().decimalPoint()
        other = "." if point == "," else ","
        start = len(self.prefix()) if text.startswith(self.prefix()) else 0
        end = len(text) - len(self.suffix()) if self.suffix() \
            and text.endswith(self.suffix()) else len(text)
        number = text[start:end]
        if number.count(other) != 1 or point in number:
            return text
        if other == "," and len(number.partition(",")[2].strip()) == 3:
            return text                 # 1,500 where that is a thousand
        return text[:start] + number.replace(other, point) + text[end:]


# every number field the interface makes is one of these: the class is
# swapped in once, here, rather than at each of the many places that build
# a field, so a new dialog gets it without anybody remembering to
if QtWidgets.QDoubleSpinBox is not _TrimmedDoubleSpinBox:
    QtWidgets.QDoubleSpinBox = _TrimmedDoubleSpinBox
