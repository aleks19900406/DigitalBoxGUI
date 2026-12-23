"""Modern look of the digital outputs (toggle switch above the name) and the digital inputs (status LED + name).

The controls are ordinary push buttons; these event filters paint them. The state is read from what the program
already sets: the icon of an output (icons.switch_icon(True) = on) and the style sheet of an input
(styles.InputStyleOn = active).
"""
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPen, QRadialGradient

from . import icons
from .styles import ACCENT, InputStyleOn, ON_COLOR

TRACK_OFF = QColor("#94a3b8")
TRACK_ON = QColor("#16a34a")


class CardPainter(QObject):
    """Paints a button as a rounded card (green tint and border when on); the content comes from draw_content."""

    reference_height = 44  # height of the button the sizes below are designed for

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:  # installed on the painted buttons only
            self.paint(obj)
            return True
        return False

    def is_on(self, button):
        raise NotImplementedError

    def draw_content(self, painter, button, scale, on):
        raise NotImplementedError

    def paint(self, button):
        painter = QPainter(button)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        width, height = button.width(), button.height()
        scale = height / self.reference_height
        palette = button.palette()
        on = self.is_on(button)
        enabled = button.isEnabled()
        if not enabled:
            painter.setOpacity(0.45)

        card = QRectF(0.5, 0.5, width - 1, height - 1)
        radius = 8 * scale
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(palette.base())
        painter.drawRoundedRect(card, radius, radius)
        if on:
            painter.setBrush(QColor(34, 197, 94, 48))
            painter.drawRoundedRect(card, radius, radius)
        if button.isDown():
            painter.setBrush(QColor(0, 0, 0, 28))
            painter.drawRoundedRect(card, radius, radius)
        hover = enabled and button.underMouse()
        border = QColor(ON_COLOR) if on else QColor(ACCENT) if hover else palette.mid().color()
        painter.setPen(QPen(border, 2 if on and hover else 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card, radius, radius)

        self.draw_content(painter, button, scale, on)
        painter.end()

    @staticmethod
    def draw_name(painter, button, rect, scale, on, size, min_size=7):
        """The name in the largest font (down to min_size) in which it fits in the rectangle, on one line or
        broken into more lines after '_' or a space; only a longer name is elided."""
        font = QFont(button.font())
        font.setBold(on)
        text = button.text().replace("_", "_\u200b")
        flags = int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap)
        pixel = max(min_size, round(size * scale))
        while pixel > min_size:
            font.setPixelSize(pixel)
            if QFontMetricsF(font).boundingRect(QRectF(0, 0, rect.width(), 10000), flags, text).height() <= rect.height():
                break
            pixel -= 1
        font.setPixelSize(pixel)
        painter.setFont(font)
        painter.setPen(button.palette().text().color() if on else button.palette().buttonText().color())
        painter.drawText(rect, flags, text)


class SwitchPainter(CardPainter):
    """Digital output: toggle switch centred above the name."""

    def is_on(self, button):
        return button.icon().cacheKey() == icons.switch_icon(True).cacheKey()

    def draw_content(self, painter, button, scale, on):
        width, height = button.width(), button.height()
        track_height = 16 * scale
        track_width = track_height * 2
        track = QRectF((width - track_width) / 2, 5 * scale, track_width, track_height)
        painter.setPen(Qt.PenStyle.NoPen)
        if on:
            painter.setBrush(QColor(34, 197, 94, 70))
            painter.drawRoundedRect(track.adjusted(-2 * scale, -2 * scale, 2 * scale, 2 * scale),
                                    track_height / 2 + 2 * scale, track_height / 2 + 2 * scale)
        gradient = QLinearGradient(track.topLeft(), track.bottomLeft())
        gradient.setColorAt(0, QColor(ON_COLOR) if on else TRACK_OFF.lighter(108))
        gradient.setColorAt(1, TRACK_ON if on else TRACK_OFF)
        painter.setBrush(gradient)
        painter.drawRoundedRect(track, track_height / 2, track_height / 2)
        knob = track_height - 4 * scale
        knob_x = track.right() - knob - 2 * scale if on else track.left() + 2 * scale
        painter.setBrush(QColor(0, 0, 0, 40))
        painter.drawEllipse(QRectF(knob_x, track.top() + 2.6 * scale, knob, knob))
        painter.setBrush(QColor("#ffffff"))
        painter.drawEllipse(QRectF(knob_x, track.top() + 2 * scale, knob, knob))
        self.draw_name(painter, button, QRectF(6 * scale, 24 * scale, width - 12 * scale, height - 27 * scale),
                       scale, on, 11)


class IndicatorPainter(CardPainter):
    """Digital input / relay state: a status LED (green and glowing when active) in front of the name."""

    reference_height = 36

    def is_on(self, button):
        return button.styleSheet() == InputStyleOn

    def draw_content(self, painter, button, scale, on):
        width, height = button.width(), button.height()
        led_radius = 6 * scale
        centre = QPointF(6 * scale + led_radius, height / 2)
        painter.setPen(Qt.PenStyle.NoPen)
        if on:
            glow = QRadialGradient(centre, led_radius * 2.4)
            glow.setColorAt(0, QColor(34, 197, 94, 150))
            glow.setColorAt(1, QColor(34, 197, 94, 0))
            painter.setBrush(glow)
            painter.drawEllipse(centre, led_radius * 2.4, led_radius * 2.4)
            light = QRadialGradient(centre - QPointF(led_radius * 0.3, led_radius * 0.3), led_radius * 1.3)
            light.setColorAt(0, QColor("#86efac"))
            light.setColorAt(1, QColor(ON_COLOR))
            painter.setBrush(light)
        else:
            painter.setBrush(QColor(148, 163, 184, 90))
        painter.drawEllipse(centre, led_radius, led_radius)
        if not on:
            painter.setPen(QPen(QColor(148, 163, 184, 170), max(1.0, scale)))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(centre, led_radius, led_radius)
        left = centre.x() + led_radius + 2 * scale
        self.draw_name(painter, button, QRectF(left, 1 * scale, width - left - 2 * scale, height - 2 * scale),
                       scale, on, 10, min_size=6)
