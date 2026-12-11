"""The splash screen shown while InventCraft starts.

A panel with the name, the version and what is loading, and a machine
made in InventCraft standing in front of it, breaking out over its edge.
The picture is a Blender render of the walking excavator in
examples/walking-excavator, made by examples/walking_excavator/
blender_render.py.  Nothing here needs the modeller: it shows before the
heavy modules load, so it has something to say while they do.

The rule along the top, the beaver and the version are in the colour
scheme's own colour, as the rest of the window will be.  The panel behind
is the machine's opposite: the hue across the colour wheel from the
picture's main colour, kept dark and quiet, so whatever model stands in
front of it, the excavator's yellow or a community model's red, is the
thing that stands out.
"""
import colorsys
import os

from PySide6 import QtCore, QtGui, QtWidgets

BRAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brand")
# the panel when the picture has no colour to set it against
NAVY = QtGui.QColor("#1e2d4a")
YELLOW = QtGui.QColor("#f5b301")


def scheme_colour() -> QtGui.QColor:
    """The colour scheme's own colour, the bright one made for dark
    ground: navy blue, copper, charcoal grey or olive."""
    try:
        from . import theme
        family = theme.current_theme().replace("_light", "")
        scheme = theme.THEMES.get(family) or {}
        return QtGui.QColor(scheme.get("accent") or YELLOW)
    except Exception:                                    # noqa: BLE001
        return QtGui.QColor(YELLOW)


def beaver_file() -> str:
    """The beaver tile in the scheme's colour, as the taskbar shows it."""
    try:
        from .theme import brand_folder_name
        sub = brand_folder_name()
        if sub:
            path = os.path.join(BRAND, sub, "inventcraft-128.png")
            if os.path.exists(path):
                return path
    except Exception:                                    # noqa: BLE001
        pass
    return os.path.join(BRAND, "inventcraft-128.png")


def main_hue(picture: QtGui.QImage):
    """The hue most of the picture's coloured pixels have, 0 to 1, or
    None for a picture of greys.  Weighed by how coloured each is, so a
    yellow body counts and its black tyres and grey steel do not."""
    if picture.isNull():
        return None
    small = picture.scaled(96, 96, QtCore.Qt.KeepAspectRatio,
                           QtCore.Qt.FastTransformation)
    bins = [0.0] * 36
    for y in range(small.height()):
        for x in range(small.width()):
            c = small.pixelColor(x, y)
            if c.alpha() < 128:
                continue
            h, s, v = c.hsvHueF(), c.hsvSaturationF(), c.valueF()
            if h < 0 or s < 0.35 or v < 0.25:
                continue
            bins[int(h * 36) % 36] += s * v
    best = max(range(36), key=lambda i: bins[i])
    if bins[best] <= 0:
        return None
    return (best + 0.5) / 36.0


def panel_colours(hue):
    """The panel's two tones: across the wheel from ``hue``, dark and
    low in colour, never a shouting magenta or green."""
    if hue is None:
        return NAVY, NAVY.darker(140)
    # straight across the wheel a warm yellow lands on violet; a few
    # degrees back towards blue reads as the navy it is meant to be
    opposite = (hue + 0.5 - 0.035) % 1.0
    top = QtGui.QColor.fromRgbF(*colorsys.hls_to_rgb(opposite, 0.20, 0.36))
    deep = QtGui.QColor.fromRgbF(*colorsys.hls_to_rgb(opposite, 0.13, 0.34))
    return top, deep


class Splash(QtWidgets.QWidget):
    W, H = 860, 400                      # the window, panel and machine
    PANEL = QtCore.QRectF(0, 72, 580, 256)

    def __init__(self, version: str = "", machine: str = "",
                 credit: str = "Walking excavator designed in InventCraft"
                 ) -> None:
        super().__init__(None, QtCore.Qt.SplashScreen
                         | QtCore.Qt.FramelessWindowHint
                         | QtCore.Qt.WindowStaysOnTopHint)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setFixedSize(self.W, self.H)
        self.version = version
        self.status = "Starting"
        self.credit = credit
        self.machine = QtGui.QPixmap(
            machine or os.path.join(BRAND, "splash-excavator.png"))
        self.logo = QtGui.QPixmap(beaver_file())
        self.maker = QtGui.QPixmap(os.path.join(BRAND, "iiteg-logo-white.png"))
        self.colour = scheme_colour()
        self.top, self.deep = panel_colours(main_hue(self.machine.toImage()))
        screen = QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            box = screen.availableGeometry()
            self.move(box.center() - QtCore.QPoint(self.W // 2, self.H // 2))

    def message(self, text: str) -> None:
        """Say what is loading, and get it on screen now."""
        self.status = text
        self.repaint()
        QtWidgets.QApplication.processEvents(
            QtCore.QEventLoop.ExcludeUserInputEvents)

    def finish(self, window: QtWidgets.QWidget) -> None:
        """Go once the main window is up."""
        QtCore.QTimer.singleShot(250, self.close)

    def paintEvent(self, event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        panel = self.PANEL
        # a soft shadow under the panel, then the panel
        for k in range(10, 0, -1):
            p.setPen(QtCore.Qt.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 5))
            p.drawRoundedRect(panel.adjusted(-k, -k + 4, k, k + 4), 10 + k, 10 + k)
        grad = QtGui.QLinearGradient(panel.topLeft(), panel.bottomRight())
        grad.setColorAt(0.0, self.top)
        grad.setColorAt(1.0, self.deep)
        p.setBrush(grad)
        p.drawRoundedRect(panel, 10, 10)
        # a rule along the top in the scheme's colour
        p.setBrush(self.colour)
        rule = QtGui.QPainterPath()
        rule.addRoundedRect(panel.adjusted(0, 0, 0, -(panel.height() - 10)), 10, 10)
        clip = QtGui.QPainterPath()
        clip.addRect(panel.adjusted(0, 0, 0, -(panel.height() - 5)))
        p.drawPath(rule.intersected(clip))
        # beaver, name, version
        x, y = panel.left() + 32, panel.top() + 30
        if not self.logo.isNull():
            p.drawPixmap(QtCore.QRectF(x, y, 60, 60), self.logo,
                         QtCore.QRectF(self.logo.rect()))
        p.setPen(QtGui.QColor("white"))
        name = QtGui.QFont("Segoe UI", 26)
        name.setWeight(QtGui.QFont.DemiBold)
        p.setFont(name)
        p.drawText(QtCore.QPointF(x + 76, y + 40), "InventCraft")
        # "by IITEG", quietly: smaller and dimmer than the name
        p.setFont(QtGui.QFont("Segoe UI", 8))
        p.setPen(QtGui.QColor(255, 255, 255, 110))
        p.drawText(QtCore.QPointF(x + 78, y + 62), "by")
        if not self.maker.isNull():
            # the IITEG wordmark itself, not the name set in a font
            lh = 9.0
            lw = lh * self.maker.width() / self.maker.height()
            p.setOpacity(0.5)
            p.drawPixmap(QtCore.QRectF(x + 93, y + 54, lw, lh), self.maker,
                         QtCore.QRectF(self.maker.rect()))
            p.setOpacity(1.0)
        ver = QtGui.QFont("Segoe UI", 13)
        ver.setWeight(QtGui.QFont.DemiBold)
        p.setFont(ver)
        p.setPen(self.colour)
        p.drawText(QtCore.QPointF(x, y + 104), self.version)
        # what is loading, and whose machine this is
        p.setFont(QtGui.QFont("Segoe UI", 10))
        p.setPen(QtGui.QColor(255, 255, 255, 200))
        p.drawText(QtCore.QPointF(x, panel.bottom() - 48), self.status + "…")
        p.setPen(QtGui.QColor(255, 255, 255, 110))
        p.setFont(QtGui.QFont("Segoe UI", 8))
        p.drawText(QtCore.QPointF(x, panel.bottom() - 22), self.credit)
        # the machine, in front of the panel and out over its edge
        if not self.machine.isNull():
            h = self.H - 6
            w = h * self.machine.width() / self.machine.height()
            p.drawPixmap(QtCore.QRectF(self.W - w, 0, w, h), self.machine,
                         QtCore.QRectF(self.machine.rect()))
        p.end()
