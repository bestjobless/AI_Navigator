"""Vector icons drawn with QPainter (crisp at any DPI, no image assets, no icon-font dependency)."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

_cache: dict = {}


def _pen(color, w):
    p = QPen(QColor(color), w)
    p.setCapStyle(Qt.RoundCap)
    p.setJoinStyle(Qt.RoundJoin)
    return p


def _draw(name: str, p: QPainter, color: str, fill: bool):
    """Draw on a 24x24 canvas."""
    p.setPen(_pen(color, 2))
    p.setBrush(Qt.NoBrush)
    if name == "search":
        p.drawEllipse(QRectF(3.5, 3.5, 12, 12))
        p.drawLine(QPointF(14, 14), QPointF(20, 20))
    elif name == "folder":
        pa = QPainterPath()
        pa.moveTo(3, 7); pa.lineTo(9, 7); pa.lineTo(11, 9.5); pa.lineTo(21, 9.5); pa.lineTo(21, 19); pa.lineTo(3, 19); pa.closeSubpath()
        p.drawPath(pa)
    elif name == "grid":
        for x, y in ((3.5, 3.5), (13.5, 3.5), (3.5, 13.5), (13.5, 13.5)):
            p.drawRoundedRect(QRectF(x, y, 7, 7), 2, 2)
    elif name == "gear":
        p.drawEllipse(QRectF(8, 8, 8, 8))
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(QPointF(12 + 6.5 * math.cos(a), 12 + 6.5 * math.sin(a)), QPointF(12 + 9.5 * math.cos(a), 12 + 9.5 * math.sin(a)))
        p.drawEllipse(QRectF(10.5, 10.5, 3, 3))
    elif name == "spark":
        pa = QPainterPath()
        pa.moveTo(12, 2.5); pa.quadTo(12.8, 10.5, 21.5, 12); pa.quadTo(12.8, 13.5, 12, 21.5)
        pa.quadTo(11.2, 13.5, 2.5, 12); pa.quadTo(11.2, 10.5, 12, 2.5)
        p.setBrush(QBrush(QColor(color))) if fill else None
        p.drawPath(pa)
    elif name == "file":
        pa = QPainterPath()
        pa.moveTo(6, 3); pa.lineTo(14, 3); pa.lineTo(19, 8); pa.lineTo(19, 21); pa.lineTo(6, 21); pa.closeSubpath()
        p.drawPath(pa)
        p.drawLine(QPointF(14, 3), QPointF(14, 8)); p.drawLine(QPointF(14, 8), QPointF(19, 8))
    elif name == "calendar":
        p.drawRoundedRect(QRectF(3.5, 5, 17, 15), 3, 3)
        p.drawLine(QPointF(3.5, 10), QPointF(20.5, 10))
        p.drawLine(QPointF(8, 3), QPointF(8, 7)); p.drawLine(QPointF(16, 3), QPointF(16, 7))
    elif name == "layers":
        for dy in (0, 4):
            pa = QPainterPath()
            pa.moveTo(12, 4 + dy); pa.lineTo(21, 9 + dy); pa.lineTo(12, 14 + dy); pa.lineTo(3, 9 + dy); pa.closeSubpath()
            p.drawPath(pa)
    elif name == "refresh":
        p.drawArc(QRectF(4, 4, 16, 16), 40 * 16, 270 * 16)
        p.drawLine(QPointF(19.5, 3.5), QPointF(19.5, 8.5)); p.drawLine(QPointF(19.5, 8.5), QPointF(14.5, 8.5))
    elif name == "send":
        pa = QPainterPath()
        pa.moveTo(3, 11); pa.lineTo(21, 3); pa.lineTo(14, 21); pa.lineTo(11, 13); pa.closeSubpath()
        p.drawPath(pa)
        p.drawLine(QPointF(11, 13), QPointF(21, 3))
    elif name == "star":
        pa = QPainterPath()
        for i in range(10):
            r = 9.5 if i % 2 == 0 else 4.2
            a = -math.pi / 2 + i * math.pi / 5
            pt = QPointF(12 + r * math.cos(a), 12.5 + r * math.sin(a))
            pa.moveTo(pt) if i == 0 else pa.lineTo(pt)
        pa.closeSubpath()
        p.setBrush(QBrush(QColor(color))) if fill else None
        p.drawPath(pa)
    elif name == "check":
        p.drawEllipse(QRectF(2.5, 2.5, 19, 19))
        p.drawLine(QPointF(7.5, 12.5), QPointF(10.8, 15.8)); p.drawLine(QPointF(10.8, 15.8), QPointF(16.5, 9))
    elif name == "clock":
        p.drawEllipse(QRectF(2.5, 2.5, 19, 19))
        p.drawLine(QPointF(12, 7), QPointF(12, 12)); p.drawLine(QPointF(12, 12), QPointF(16, 14.5))
    elif name == "robot":
        p.drawRoundedRect(QRectF(4, 8, 16, 12), 5, 5)
        p.drawLine(QPointF(12, 8), QPointF(12, 4)); p.drawEllipse(QRectF(10.6, 2, 2.8, 2.8))
        p.setBrush(QBrush(QColor(color)))
        p.drawEllipse(QRectF(8, 12.5, 2.6, 2.6)); p.drawEllipse(QRectF(13.4, 12.5, 2.6, 2.6))
    elif name == "compare":
        p.drawRoundedRect(QRectF(3, 5, 8, 14), 2, 2); p.drawRoundedRect(QRectF(13, 5, 8, 14), 2, 2)
    elif name == "link":
        p.drawRoundedRect(QRectF(3, 8.5, 10, 7), 3.5, 3.5); p.drawRoundedRect(QRectF(11, 8.5, 10, 7), 3.5, 3.5)
    elif name == "eye":
        pa = QPainterPath()
        pa.moveTo(2.5, 12); pa.quadTo(12, 3, 21.5, 12); pa.quadTo(12, 21, 2.5, 12)
        p.drawPath(pa); p.drawEllipse(QRectF(9.5, 9.5, 5, 5))
    else:
        p.drawEllipse(QRectF(4, 4, 16, 16))


def icon(name: str, color: str = "#9fb4cc", size: int = 20, fill: bool = False) -> QIcon:
    key = (name, color, size, fill)
    if key not in _cache:
        _cache[key] = QIcon(pixmap(name, color, size, fill))
    return _cache[key]


def pixmap(name: str, color: str = "#9fb4cc", size: int = 20, fill: bool = False) -> QPixmap:
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size * scale / 24.0, size * scale / 24.0)
    _draw(name, p, color, fill)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def logo(size: int = 40) -> QPixmap:
    """Gradient ring with a magnifier + spark: the app mark."""
    scale = 2
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size * scale
    g = QLinearGradient(0, 0, s, s)
    g.setColorAt(0, QColor("#22d3ee")); g.setColorAt(1, QColor("#3b82f6"))
    p.setPen(QPen(QBrush(g), s * 0.09, Qt.SolidLine, Qt.RoundCap))
    p.drawEllipse(QRectF(s * 0.12, s * 0.12, s * 0.58, s * 0.58))
    p.drawLine(QPointF(s * 0.6, s * 0.6), QPointF(s * 0.88, s * 0.88))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    c = QPointF(s * 0.41, s * 0.41)
    pa = QPainterPath()
    r = s * 0.17
    pa.moveTo(c.x(), c.y() - r); pa.quadTo(c.x() + 0.05 * s, c.y() - 0.05 * s, c.x() + r, c.y())
    pa.quadTo(c.x() + 0.05 * s, c.y() + 0.05 * s, c.x(), c.y() + r)
    pa.quadTo(c.x() - 0.05 * s, c.y() + 0.05 * s, c.x() - r, c.y()); pa.quadTo(c.x() - 0.05 * s, c.y() - 0.05 * s, c.x(), c.y() - r)
    p.drawPath(pa)
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm
