"""Draws the letters agents' pictures are labelled with into
inventcraft/bridge/labelfont.py: the host that renders them has no Qt, so
the glyphs are kept as pictures. Font: Fredoka (OFL, ui/assets/fonts)."""
import base64
import os
import sys
import zlib

import numpy as np
from PySide6 import QtGui

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHARS = "".join(chr(c) for c in range(32, 127))
HIGH = 18


def main():
    app = QtGui.QGuiApplication(sys.argv)                       # noqa: F841
    fid = QtGui.QFontDatabase.addApplicationFont(os.path.join(
        HERE, "inventcraft", "ui", "assets", "fonts", "Fredoka.ttf"))
    font = QtGui.QFont(QtGui.QFontDatabase.applicationFontFamilies(fid)[0])
    font.setPixelSize(14)
    font.setWeight(QtGui.QFont.Medium)
    font.setHintingPreference(QtGui.QFont.PreferNoHinting)
    metrics = QtGui.QFontMetricsF(font)
    widths = [max(1, int(round(metrics.horizontalAdvance(c)))) for c in CHARS]
    image = QtGui.QImage(sum(widths), HIGH, QtGui.QImage.Format_Grayscale8)
    image.fill(0)
    paint = QtGui.QPainter(image)
    paint.setRenderHint(QtGui.QPainter.TextAntialiasing)
    paint.setFont(font)
    paint.setPen(QtGui.QColor("white"))
    x = 0
    for c, w in zip(CHARS, widths):
        paint.drawText(x, 13, c)
        x += w
    paint.end()
    data = np.frombuffer(image.constBits(), np.uint8).reshape(
        HIGH, image.bytesPerLine())[:, :sum(widths)]
    text = base64.b64encode(zlib.compress(data.tobytes(), 9)).decode()
    with open(os.path.join(HERE, "inventcraft", "bridge", "labelfont.py"),
              "w", encoding="utf-8", newline="\n") as f:
        f.write('"""Made by tools/make_label_font.py: Fredoka at 14 px '
                '(OFL), printable ASCII."""\nHIGH = %d\nWIDTHS = (\n' % HIGH)
        for i in range(0, len(widths), 16):
            f.write("    %s,\n" % ", ".join(map(str, widths[i:i + 16])))
        f.write(")\nPIXELS = (\n")
        for i in range(0, len(text), 70):
            f.write('    "%s"\n' % text[i:i + 70])
        f.write(")\n")


if __name__ == "__main__":
    main()
