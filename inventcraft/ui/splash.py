"""The splash screen shown while InventCraft starts.

A panel with the name, the version and what is loading, and a machine
made in InventCraft standing in front of it, breaking out over its edge.
The picture is one of MACHINES, whichever comes up: a Blender render of
the walking excavator in examples/walking-excavator, made by
examples/walking_excavator/blender_render.py, or of the forestry mulcher,
built over MCP.  Nothing here needs the modeller: it shows before the
heavy modules load, so it has something to say while they do.

The rule along the top, the beaver and the version are in the colour
scheme's own colour, as the rest of the window will be, and the panel is
that colour too, dark and quiet, so the model in front of it stands out
whatever it is painted.  The model is fitted into a box right of the
words, so a community model of any shape never covers them, and the panel
fades out under it, so no hard corner shows beside an odd shape.
"""
import os
import random
import sys

from PySide6 import QtCore, QtGui, QtWidgets

BRAND = os.path.join(os.path.dirname(os.path.abspath(__file__)), "brand")
# what may stand on it when nothing was sent in, and what is said of it
MACHINES = (
    ("splash-excavator.png", "Walking excavator designed in InventCraft"),
    ("splash-mulcher.png", "Forestry mulcher designed in InventCraft"))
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


def trimmed(picture: QtGui.QImage):
    """The picture cut down round the model, and where the model is in it.

    A render's shadow is faint and wide: counted as model it made the
    model small, and cut off square it left a hard edge.  So the model is
    found by what is solid, sized by that, and its shadow is kept a little
    way round it, fading out, rather than cut."""
    if picture.isNull():
        return picture, QtCore.QRectF()
    image = picture.convertToFormat(QtGui.QImage.Format_ARGB32)
    small = image.scaled(200, 200, QtCore.Qt.KeepAspectRatio,
                         QtCore.Qt.FastTransformation)
    xs, ys = [], []
    for y in range(small.height()):
        for x in range(small.width()):
            if small.pixelColor(x, y).alpha() > 150:
                xs.append(x)
                ys.append(y)
    if not xs:
        return image, QtCore.QRectF(image.rect())
    fx = image.width() / small.width()
    fy = image.height() / small.height()
    solid = QtCore.QRectF(min(xs) * fx, min(ys) * fy,
                          (max(xs) - min(xs) + 1) * fx,
                          (max(ys) - min(ys) + 1) * fy)
    feather = 0.25 * max(solid.width(), solid.height())
    keep = solid.adjusted(-feather, -feather, feather, feather) \
        .intersected(QtCore.QRectF(image.rect())).toAlignedRect()
    out = image.copy(keep).convertToFormat(
        QtGui.QImage.Format_ARGB32_Premultiplied)
    inner = solid.translated(-keep.left(), -keep.top())
    p = QtGui.QPainter(out)
    p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
    w, h = out.width(), out.height()
    # each side: full beyond the model, to nothing at the edge kept
    for start, stop in (((inner.left(), 0), (0, 0)),
                        ((inner.right(), 0), (w, 0)),
                        ((0, inner.top()), (0, 0)),
                        ((0, inner.bottom()), (0, h))):
        grad = QtGui.QLinearGradient(QtCore.QPointF(*start),
                                     QtCore.QPointF(*stop))
        grad.setColorAt(0.0, QtGui.QColor(0, 0, 0, 255))
        grad.setColorAt(0.35, QtGui.QColor(0, 0, 0, 150))
        grad.setColorAt(1.0, QtGui.QColor(0, 0, 0, 0))
        p.fillRect(out.rect(), grad)
    p.end()
    return out, inner


def panel_colours(colour: QtGui.QColor):
    """The panel's two tones: the scheme's own colour, dark and quiet, so
    the model in front is what stands out, whatever it is painted."""
    h, _l, s = colour.hslHueF(), colour.lightnessF(), colour.hslSaturationF()
    if h < 0:
        h, s = 0.6, 0.0
    sat = min(s, 0.45) * 0.75
    top = QtGui.QColor.fromHslF(h, sat, 0.17)
    deep = QtGui.QColor.fromHslF(h, sat, 0.11)
    return top, deep


class Splash(QtWidgets.QWidget):
    W, H = 860, 400                      # the window
    PANEL = QtCore.QRectF(0, 104, 860, 196)
    # where a model may stand: right of the words, out over the panel's
    # top, bottom and end; whatever its shape, it is fitted inside this,
    # standing at its left, close to the words, and short of the window's
    # foot so its shadow has room to fade
    MODEL = QtCore.QRectF(322, 0, 538, 372)

    def __init__(self, version: str = "", machine: str = "",
                 credit: str = "") -> None:
        super().__init__(None, QtCore.Qt.SplashScreen
                         | QtCore.Qt.FramelessWindowHint
                         | QtCore.Qt.WindowStaysOnTopHint)
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground)
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.setFixedSize(self.W, self.H)
        self.version = version
        self.status = "Starting"
        if not machine:
            name, words = random.choice(MACHINES)
            machine, credit = os.path.join(BRAND, name), credit or words
        self.credit = credit
        picture = QtGui.QImage(machine)
        self.machine, self.solid = trimmed(picture)
        self.logo = QtGui.QPixmap(beaver_file())
        self.maker = QtGui.QPixmap(os.path.join(BRAND, "iiteg-logo-white.png"))
        self.colour = scheme_colour()
        self.top, self.deep = panel_colours(self.colour)
        screen = QtGui.QGuiApplication.primaryScreen()
        if screen is not None:
            box = screen.availableGeometry()
            self.move(box.center() - QtCore.QPoint(self.W // 2, self.H // 2))
        # the glow running along the top rule, by the clock
        self._clock = QtCore.QElapsedTimer()
        self._clock.start()
        self._drawn_at = -1000
        self._painting = False
        self._layer = None
        self._model = None
        self._ticker = None
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(self.FRAME_MS)
        self._timer.timeout.connect(self.update)
        self._timer.start()

    # the glow: once along the rule in this long, and so wide
    GLOW_MS = 1500
    GLOW_WIDTH = 150
    FRAME_MS = 33

    def keep_moving(self) -> None:
        """Keep the glow going while the modeller loads.  Loading holds
        the event loop for seconds at a time, so no timer fires; what it
        does do all the while is import modules, and each import now
        nudges a frame onto the screen when one is due."""
        if self._ticker is None:
            self._ticker = _Ticker(self)
            sys.meta_path.insert(0, self._ticker)

    def stop_moving(self) -> None:
        if self._ticker is not None:
            try:
                sys.meta_path.remove(self._ticker)
            except ValueError:
                pass
            self._ticker = None
        self._timer.stop()

    def tick(self) -> None:
        """A frame now, if one is due and none is being drawn."""
        if self._painting or not self.isVisible():
            return
        if self._clock.elapsed() - self._drawn_at < self.FRAME_MS:
            return
        self.repaint()

    def closeEvent(self, event) -> None:
        self.stop_moving()
        super().closeEvent(event)

    def message(self, text: str) -> None:
        """Say what is loading, and get it on screen now."""
        self.status = text
        self.repaint()
        QtWidgets.QApplication.processEvents(
            QtCore.QEventLoop.ExcludeUserInputEvents)

    def finish(self, window: QtWidgets.QWidget) -> None:
        """Go once the main window is up."""
        if self._ticker is not None:
            try:
                sys.meta_path.remove(self._ticker)
            except ValueError:
                pass
            self._ticker = None
        QtCore.QTimer.singleShot(250, self.close)

    def model_rect(self) -> QtCore.QRectF:
        """Where the model itself is drawn: as big as fits the model's
        box, its foot on the box's floor, at its left by the words."""
        box = self.MODEL
        if self.machine.isNull() or self.solid.isEmpty():
            return QtCore.QRectF()
        ratio = self.solid.width() / max(1.0, self.solid.height())
        w = min(box.width(), box.height() * ratio)
        h = w / ratio
        return QtCore.QRectF(box.left(), box.bottom() - h, w, h)

    def picture_rect(self) -> QtCore.QRectF:
        """Where the whole picture goes, its shadow round the model."""
        model = self.model_rect()
        if model.isEmpty():
            return model
        k = model.width() / self.solid.width()
        return QtCore.QRectF(model.left() - self.solid.left() * k,
                             model.top() - self.solid.top() * k,
                             self.machine.width() * k,
                             self.machine.height() * k)

    def _layout(self):
        """Where the beaver, the name and "by IITEG" go: the name's left,
        the two baselines, the beaver's top and size, and the fonts."""
        panel = self.PANEL
        x = panel.left() + 28
        name = QtGui.QFont("Segoe UI", 26)
        name.setWeight(QtGui.QFont.DemiBold)
        name_metrics = QtGui.QFontMetricsF(name)
        by_font = QtGui.QFont("Segoe UI", 8)
        by_metrics = QtGui.QFontMetricsF(by_font)
        name_base = panel.top() + 26 + name_metrics.capHeight()
        by_base = name_base + 20
        lines_top = name_base - name_metrics.capHeight()
        lines = by_base + by_metrics.descent() - lines_top
        # the beaver a little bigger than the two lines, standing out
        size = lines * 1.3
        top = lines_top - (size - lines) / 2
        tx = x + size + 12
        end = tx + name_metrics.horizontalAdvance("InventCraft")
        return x, name, by_font, name_base, by_base, top, size, tx, end

    def _fade_span(self):
        start = self._layout()[-1] + 6
        model = self.model_rect()
        stop = model.center().x() if not model.isEmpty() \
            else self.PANEL.right()
        return start, max(stop, start + 60)

    def _fade_at(self, x: float) -> float:
        """How much of the panel is left at x, as the fade has it."""
        start, stop = self._fade_span()
        if x <= start:
            return 1.0
        if x >= stop:
            return 0.0
        t = (x - start) / (stop - start)
        mid = 110 / 255.0
        return 1.0 + (mid - 1.0) * t * 2 if t < 0.5 else mid * (1 - t) * 2

    def _glow(self, p: QtGui.QPainter) -> None:
        """A light running along the top rule, left to right, again and
        again, as a thing loading does."""
        panel = self.PANEL
        _start, stop = self._fade_span()
        width = self.GLOW_WIDTH
        t = (self._clock.elapsed() % self.GLOW_MS) / float(self.GLOW_MS)
        # eased, so it gathers pace and settles rather than slides
        t = t * t * (3 - 2 * t)
        centre = panel.left() - width + t * (stop - panel.left() + width)
        strength = max(0.0, min(1.0, self._fade_at(centre)))
        if strength <= 0.01:
            return
        light = QtGui.QColor(self.colour).lighter(170)
        grad = QtGui.QLinearGradient(QtCore.QPointF(centre - width / 2, 0),
                                     QtCore.QPointF(centre + width / 2, 0))
        for at, alpha in ((0.0, 0), (0.5, 230), (1.0, 0)):
            c = QtGui.QColor(light)
            c.setAlpha(int(alpha * strength))
            grad.setColorAt(at, c)
        p.save()
        rule = QtGui.QPainterPath()
        rule.addRoundedRect(panel.adjusted(0, 0, 0, -(panel.height() - 10)), 10, 10)
        clip = QtGui.QPainterPath()
        clip.addRect(panel.adjusted(0, 0, 0, -(panel.height() - 5)))
        p.setClipPath(rule.intersected(clip))
        p.fillRect(QtCore.QRectF(centre - width / 2, panel.top(), width, 5), grad)
        p.restore()
        # and a soft halo just under it, onto the panel
        halo = QtGui.QLinearGradient(QtCore.QPointF(centre - width / 2, 0),
                                     QtCore.QPointF(centre + width / 2, 0))
        for at, alpha in ((0.0, 0), (0.5, 60), (1.0, 0)):
            c = QtGui.QColor(light)
            c.setAlpha(int(alpha * strength))
            halo.setColorAt(at, c)
        p.fillRect(QtCore.QRectF(centre - width / 2, panel.top() + 5, width, 3),
                   halo)

    def _model_pixmap(self) -> QtGui.QPixmap:
        """The model, scaled once to where it stands."""
        if self._model is None:
            where = self.picture_rect()
            ratio = self.devicePixelRatioF() or 1.0
            self._model = QtGui.QPixmap.fromImage(self.machine.scaled(
                int(where.width() * ratio), int(where.height() * ratio),
                QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation))
            self._model.setDevicePixelRatio(ratio)
        return self._model

    def _panel_layer(self) -> QtGui.QImage:
        """The panel, its shadow and its rule, going to nothing along the
        last part of its length, under the model."""
        ratio = self.devicePixelRatioF() or 1.0
        layer = QtGui.QImage(int(self.W * ratio), int(self.H * ratio),
                             QtGui.QImage.Format_ARGB32_Premultiplied)
        layer.setDevicePixelRatio(ratio)
        layer.fill(QtCore.Qt.transparent)
        p = QtGui.QPainter(layer)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        panel = self.PANEL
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
        # and the end of it all faded out
        p.setCompositionMode(QtGui.QPainter.CompositionMode_DestinationIn)
        # from the name's last letter to almost nothing by the middle of
        # the model, so wherever the panel ends, it cannot be seen to
        start, stop = self._fade_span()
        fade = QtGui.QLinearGradient(QtCore.QPointF(start, 0),
                                     QtCore.QPointF(stop, 0))
        fade.setColorAt(0.0, QtGui.QColor(0, 0, 0, 255))
        fade.setColorAt(0.5, QtGui.QColor(0, 0, 0, 110))
        fade.setColorAt(1.0, QtGui.QColor(0, 0, 0, 0))
        p.fillRect(QtCore.QRectF(0, 0, self.W, self.H), fade)
        p.end()
        return layer

    def paintEvent(self, event) -> None:
        self._painting = True
        try:
            self._paint()
        finally:
            self._drawn_at = self._clock.elapsed()
            self._painting = False

    def _paint(self) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
        panel = self.PANEL
        if self._layer is None:
            self._layer = self._panel_layer()
        p.drawImage(QtCore.QPointF(0, 0), self._layer)
        self._glow(p)
        # the name, and under it, quietly, who made it
        x, name, by_font, name_base, by_base, top, size, tx, _end = \
            self._layout()
        if not self.logo.isNull():
            p.drawPixmap(QtCore.QRectF(x, top, size, size), self.logo,
                         QtCore.QRectF(self.logo.rect()))
        p.setFont(name)
        p.setPen(QtGui.QColor("white"))
        p.drawText(QtCore.QPointF(tx, name_base), "InventCraft")
        p.setFont(by_font)
        p.setPen(QtGui.QColor(255, 255, 255, 110))
        p.drawText(QtCore.QPointF(tx + 2, by_base), "by")
        if not self.maker.isNull():
            # the IITEG wordmark itself, not the name set in a font
            lh = 9.0
            lw = lh * self.maker.width() / self.maker.height()
            p.setOpacity(0.5)
            p.drawPixmap(QtCore.QRectF(tx + 17, by_base - 8, lw, lh),
                         self.maker, QtCore.QRectF(self.maker.rect()))
            p.setOpacity(1.0)
        ver = QtGui.QFont("Segoe UI", 13)
        ver.setWeight(QtGui.QFont.DemiBold)
        p.setFont(ver)
        p.setPen(self.colour)
        p.drawText(QtCore.QPointF(x, top + size + 34), self.version)
        # what is loading, and whose machine this is
        p.setFont(QtGui.QFont("Segoe UI", 10))
        p.setPen(QtGui.QColor(255, 255, 255, 200))
        p.drawText(QtCore.QPointF(x, panel.bottom() - 42), self.status + "\u2026")
        p.setPen(QtGui.QColor(255, 255, 255, 110))
        p.setFont(QtGui.QFont("Segoe UI", 8))
        p.drawText(QtCore.QPointF(x, panel.bottom() - 18), self.credit)
        # the model, in front of the panel and out over its edges
        if not self.machine.isNull():
            p.drawPixmap(self.picture_rect().topLeft(), self._model_pixmap())
        p.end()


class _Ticker:
    """Asked about every module imported, it finds none of them; it only
    lets the splash draw its next frame, when one is due."""

    def __init__(self, splash: Splash) -> None:
        self.splash = splash

    def find_spec(self, name, path=None, target=None):
        try:
            self.splash.tick()
        except Exception:                                # noqa: BLE001
            pass
        return None
