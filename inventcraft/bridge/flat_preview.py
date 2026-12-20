"""Flat overview and magnified clearance, rendered without a window or files."""
import base64


def render(flat, finding):
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_WIRE
    from OCP.TopoDS import TopoDS
    from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
    from ..core import kernel
    from ..core.gcode import edge_points

    x0, y0, x1, y1 = flat.box()
    width, height = x1 - x0, y1 - y0
    curves = []
    cut = 0
    for face in flat.faces:
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        for wire in kernel.explore(face, TopAbs_WIRE):
            number = 0
            if not wire.IsSame(outer):
                cut += 1
                number = cut
            for edge in kernel.explore(wire, TopAbs_EDGE):
                points = edge_points(TopoDS.Edge_s(edge), tolerance=0.002)
                curves.append((number, [(x - x0, y - y0) for x, y in points]))
    bends = [[(x - x0, y - y0) for x, y in (a, b)] for a, b, _ in flat.bends]
    a, b = ((finding["at"], finding["nearest"]) if "at" in finding
            else bends[finding["bend"] - 1])
    cx, cy = [(u + v) / 2 for u, v in zip(a, b)]
    span = max(15, 2.5 * max(abs(u - v) for u, v in zip(a, b)))
    image = QImage(1100, 540, QImage.Format_RGB32)
    image.fill(QColor("#e4ebf3"))
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.Antialiasing)
        for left, x, y, scale in [(10, width/2, height/2, 480/max(width, height)),
                                   (560, cx, cy, 480/span)]:
            rect = QRectF(left, 10, 530, 520)
            painter.setClipRect(rect)
            painter.fillRect(rect, QColor("white"))

            def point(p):
                return QPointF(left + 265 + (p[0] - x)*scale, 270 - (p[1] - y)*scale)

            for number, points in curves:
                selected = (number in (finding.get("cut"), finding.get("other_cut"))
                            or (not number and finding["kind"] == "edge"))
                painter.setPen(QPen(QColor("#005bc4" if selected else "#425670"),
                                    3 if selected else 1.4))
                painter.drawPolyline(QPolygonF([point(p) for p in points]))
            for i, line in enumerate(bends, 1):
                painter.setPen(QPen(QColor("#c46b00" if i == finding.get("bend") else "#6c99a3"),
                                    2, Qt.DashLine))
                painter.drawLine(*map(point, line))
            painter.setPen(QPen(QColor("#de3040"), 3))
            if left == 10:
                painter.drawEllipse(point((cx, cy)), 13, 13)
            else:
                painter.drawLine(point(a), point(b))
                for p in (a, b):
                    painter.drawEllipse(point(p), 4, 4)
    finally:
        painter.end()
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    if not image.save(buf, "PNG"):
        raise ValueError("Could not encode clearance preview")
    return base64.b64encode(bytes(buf.data())).decode("ascii")
