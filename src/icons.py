"""Vector icons of the application, drawn with QPainter (sharp at every size and screen scale).

The colours work on the light and on the dark theme, so the icons never have to be redrawn when the theme changes.
"""
import math
from functools import lru_cache

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

RENDER_SIZE = 128  # icons are drawn large and scaled down by Qt (smooth)

BLUE = "#3b82f6"
GREEN = "#22c55e"
DARK_GREEN = "#16a34a"
RED = "#ef4444"
ORANGE = "#f97316"
CYAN = "#06b6d4"
SLATE = "#64748b"
GRAY = "#94a3b8"
WHITE = "#ffffff"


def _pixmap(width=RENDER_SIZE, height=RENDER_SIZE):
    pixmap = QPixmap(width, height)
    pixmap.fill(Qt.GlobalColor.transparent)
    return pixmap


def _painter(pixmap, view_width=100.0):
    """Painter with a 100-unit wide coordinate system."""
    painter = QPainter(pixmap)
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
    scale = pixmap.width() / view_width
    painter.scale(scale, scale)
    return painter


def _pen(color, width, round_caps=True):
    pen = QPen(QColor(color), width)
    if round_caps:
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return pen


def _icon(pixmap):
    icon = QIcon()
    icon.addPixmap(pixmap)
    return icon


def _arrow_head(painter, tip, direction, size, color):
    """Filled triangle whose point is `tip` and which looks along `direction` (dx, dy)."""
    length = math.hypot(*direction) or 1.0
    dx, dy = direction[0] / length, direction[1] / length
    px, py = -dy, dx
    base = QPointF(tip.x() - dx * size, tip.y() - dy * size)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPolygon(QPolygonF([tip, QPointF(base.x() + px * size * 0.7, base.y() + py * size * 0.7),
                                   QPointF(base.x() - px * size * 0.7, base.y() - py * size * 0.7)]))


def _arc_with_arrow(painter, center, radius, start, span, color, width):
    """Arc (angles in degrees, counter-clockwise) that ends with an arrow head."""
    rect = QRectF(center.x() - radius, center.y() - radius, 2 * radius, 2 * radius)
    path = QPainterPath()
    path.arcMoveTo(rect, start)
    path.arcTo(rect, start, span)
    painter.setPen(_pen(color, width))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(path)
    end = math.radians(start + span)
    tip = QPointF(center.x() + radius * math.cos(end), center.y() - radius * math.sin(end))
    tangent = (-math.sin(end), -math.cos(end))  # counter-clockwise on screen (y points down)
    head = QPointF(tip.x() + tangent[0] * 5, tip.y() + tangent[1] * 5)
    _arrow_head(painter, head, tangent, 17, color)


@lru_cache(maxsize=None)
def refresh_icon(color=BLUE):
    pixmap = _pixmap()
    painter = _painter(pixmap)
    center = QPointF(50, 50)
    _arc_with_arrow(painter, center, 28, 62, 140, color, 9)
    _arc_with_arrow(painter, center, 28, 242, 140, color, 9)
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def save_icon(state="off"):
    """Floppy disk: 'off' grey, 'on' green (saving), 'alt' green with a red dot (blinks while saving)."""
    color = GRAY if state == "off" else GREEN
    pixmap = _pixmap()
    painter = _painter(pixmap)
    body = QPainterPath()
    body.moveTo(18, 10)
    body.lineTo(70, 10)
    body.lineTo(90, 30)
    body.lineTo(90, 82)
    body.quadTo(90, 90, 82, 90)
    body.lineTo(18, 90)
    body.quadTo(10, 90, 10, 82)
    body.lineTo(10, 18)
    body.quadTo(10, 10, 18, 10)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    painter.drawPath(body)
    painter.setBrush(QColor(255, 255, 255, 235))
    painter.drawRoundedRect(QRectF(26, 10, 38, 26), 3, 3)       # shutter area
    painter.setBrush(QColor(color))
    painter.drawRoundedRect(QRectF(51, 14, 8, 17), 2, 2)       # shutter
    painter.setBrush(QColor(255, 255, 255, 235))
    painter.drawRoundedRect(QRectF(22, 52, 56, 38), 4, 4)       # label
    painter.setPen(_pen(color, 3.5))
    for y in (63, 74):
        painter.drawLine(QPointF(31, y), QPointF(69, y))
    if state == "alt":
        painter.setPen(QPen(QColor(WHITE), 3))
        painter.setBrush(QColor(RED))
        painter.drawEllipse(QPointF(82, 82), 12, 12)
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def power_icon(on=False):
    """Power button: a green (on) or red (off) disc with the white power symbol."""
    pixmap = _pixmap()
    painter = _painter(pixmap)
    top = QColor(GREEN if on else RED)
    bottom = QColor(DARK_GREEN if on else "#dc2626")
    gradient = QLinearGradient(QPointF(50, 4), QPointF(50, 96))
    gradient.setColorAt(0, top.lighter(110))
    gradient.setColorAt(1, bottom)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawEllipse(QPointF(50, 50), 45, 45)
    painter.setPen(_pen(WHITE, 8))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawArc(QRectF(26, 28, 48, 48), 125 * 16, 290 * 16)
    painter.drawLine(QPointF(50, 20), QPointF(50, 48))
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def update_icon(color=BLUE):
    pixmap = _pixmap()
    painter = _painter(pixmap)
    painter.setPen(_pen(color, 9))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawLine(QPointF(50, 12), QPointF(50, 56))
    painter.drawPolyline(QPolygonF([QPointF(30, 38), QPointF(50, 58), QPointF(70, 38)]))
    tray = QPainterPath()
    tray.moveTo(15, 66)
    tray.lineTo(15, 82)
    tray.quadTo(15, 88, 21, 88)
    tray.lineTo(79, 88)
    tray.quadTo(85, 88, 85, 82)
    tray.lineTo(85, 66)
    painter.drawPath(tray)
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def switch_icon(on=False):
    """Toggle switch (2:1) for the digital outputs."""
    pixmap = _pixmap(RENDER_SIZE, RENDER_SIZE // 2)
    painter = _painter(pixmap, 200)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(DARK_GREEN if on else GRAY))
    painter.drawRoundedRect(QRectF(6, 6, 188, 88), 44, 44)
    painter.setBrush(QColor(0, 0, 0, 40))
    knob_x = 150 if on else 50
    painter.drawEllipse(QPointF(knob_x, 54), 36, 36)  # soft shadow
    painter.setBrush(QColor(WHITE))
    painter.drawEllipse(QPointF(knob_x, 50), 36, 36)
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def theme_icon(dark_theme):
    """Moon (to switch to the dark theme) or sun (to switch to the light theme)."""
    pixmap = _pixmap()
    painter = _painter(pixmap)
    if dark_theme:  # currently dark: show a sun
        painter.setPen(_pen(ORANGE, 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(50, 50), 16, 16)
        for index in range(8):
            angle = math.radians(index * 45)
            painter.drawLine(QPointF(50 + 28 * math.cos(angle), 50 + 28 * math.sin(angle)),
                             QPointF(50 + 40 * math.cos(angle), 50 + 40 * math.sin(angle)))
    else:  # currently light: show a moon
        moon = QPainterPath()
        moon.addEllipse(QPointF(48, 50), 34, 34)
        cut = QPainterPath()
        cut.addEllipse(QPointF(66, 38), 30, 30)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#6366f1"))
        painter.drawPath(moon.subtracted(cut))
    painter.end()
    return _icon(pixmap)


# ---------------------------------------------------------------- oven programs
def _fan(painter, cx, cy, radius, color):
    painter.save()
    painter.translate(cx, cy)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    for index in range(3):
        painter.save()
        painter.rotate(index * 120)
        painter.drawEllipse(QRectF(-radius * 0.28, -radius, radius * 0.56, radius * 0.85))
        painter.restore()
    painter.setBrush(QColor(WHITE))
    painter.drawEllipse(QPointF(0, 0), radius * 0.2, radius * 0.2)
    painter.restore()


def _heater(painter, y, color=ORANGE):
    painter.setPen(_pen(color, 6))
    painter.drawLine(QPointF(27, y), QPointF(73, y))


def _grill(painter, y, color=ORANGE):
    painter.setPen(_pen(color, 5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    path = QPainterPath()
    path.moveTo(25, y)
    for index in range(4):
        x = 25 + index * 12.5
        path.cubicTo(x + 3, y - 10, x + 9.5, y - 10, x + 12.5, y)
    painter.drawPath(path)


def _cavity(painter):
    painter.setPen(_pen(SLATE, 5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(QRectF(13, 13, 74, 74), 12, 12)


def _snowflake(painter, cx, cy, radius, color):
    painter.setPen(_pen(color, 5))
    for index in range(3):
        angle = math.radians(index * 60 + 90)
        painter.drawLine(QPointF(cx + radius * math.cos(angle), cy - radius * math.sin(angle)),
                         QPointF(cx - radius * math.cos(angle), cy + radius * math.sin(angle)))


def _oven_icon(kind):
    pixmap = _pixmap()
    painter = _painter(pixmap)
    if kind == "standby":
        painter.setPen(_pen(SLATE, 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawArc(QRectF(22, 24, 56, 56), 125 * 16, 290 * 16)
        painter.drawLine(QPointF(50, 14), QPointF(50, 50))
    elif kind == "preheat":
        painter.setPen(_pen(ORANGE, 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(33, 12, 18, 52), 9, 9)
        painter.setBrush(QColor(ORANGE))
        painter.drawEllipse(QPointF(42, 72), 15, 15)
        _arrow_head(painter, QPointF(74, 14), (0, -1), 18, RED)
        painter.setPen(_pen(RED, 7))
        painter.drawLine(QPointF(74, 28), QPointF(74, 52))
    elif kind == "defrost":
        _cavity(painter)
        _snowflake(painter, 50, 44, 22, CYAN)
        drop = QPainterPath()
        drop.moveTo(50, 62)
        drop.cubicTo(40, 74, 42, 80, 50, 80)
        drop.cubicTo(58, 80, 60, 74, 50, 62)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(BLUE))
        painter.drawPath(drop)
    elif kind == "pyro":
        _cavity(painter)
        letter = QPainterPath()
        letter.moveTo(34, 72)
        letter.lineTo(34, 30)
        letter.lineTo(48, 30)
        letter.cubicTo(65, 30, 65, 54, 48, 54)
        letter.lineTo(34, 54)
        painter.setPen(_pen(ORANGE, 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(letter)
        painter.setPen(_pen(ORANGE, 4))
        for x, y in ((72, 66), (64, 76)):
            painter.drawLine(QPointF(x - 5, y), QPointF(x + 5, y))
            painter.drawLine(QPointF(x, y - 5), QPointF(x, y + 5))
    else:
        _cavity(painter)
        top, bottom, fan, grill = {
            "top_bottom": (True, True, False, False),
            "top_bottom_fan": (True, True, True, False),
            "hot_air": (False, False, True, False),
            "hot_air_top": (True, False, True, False),
            "hot_air_bottom": (False, True, True, False),
            "grill": (False, False, False, True),
            "grill_fan": (False, False, True, True),
        }[kind]
        if grill:
            _grill(painter, 31)
        elif top:
            _heater(painter, 27)
        if bottom:
            _heater(painter, 73)
        if fan:
            _fan(painter, 50, 54 if grill else 50, 19, BLUE)
    painter.end()
    return _icon(pixmap)


@lru_cache(maxsize=None)
def oven_icon(kind):
    """Oven program pictogram: standby, preheat, top_bottom, top_bottom_fan, hot_air, hot_air_top,
    hot_air_bottom, grill, grill_fan, defrost or pyro."""
    return _oven_icon(kind)


def set_save_icon(button, state):
    """Icon of a SAVE button: 'off' (not saving), 'on' / 'alt' (saving; the two blink)."""
    button.setIcon(save_icon(state))
