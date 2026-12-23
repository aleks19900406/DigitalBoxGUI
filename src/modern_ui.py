"""Modern look of the main window: the controls are grouped into cards, headings and values get a clean typography,
and the numeric displays are drawn as value fields instead of seven-segment digits.

Only the full layout is arranged (the compact layout of small screens has its own). The positions are changed
before the layout editor remembers the default positions, so EDIT LAYOUT / RESET LAYOUT work as before; the cards
follow the controls (also the moved or deleted ones) because they are recalculated from the visible controls.
"""
import re

from PyQt6.QtCore import QEvent, QObject, QRect, QRectF, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PyQt6.QtWidgets import QFormLayout, QFrame, QLabel, QLCDNumber, QWidget

from . import styles

CARD_PAD = 9
CARD_REFRESH_MS = 500
POT_STRETCH = 60  # the potentiometer sliders are this much longer (the columns of the form get equal height)


def _numbered(prefix, count, start=0):
    return [f"{prefix}{index}" for index in range(start, start + count)]


POTS = (["ButtonSetPot", "label_marks_4", "rampButton", "regButton"]
        + _numbered("PotMax", 6) + _numbered("digital_pot", 6) + _numbered("PotMin", 6)
        + _numbered("lcdNumber_digital_pot", 6) + _numbered("labelDigitalPot", 6))
POT_BELOW_SLIDER = _numbered("PotMin", 6) + _numbered("lcdNumber_digital_pot", 6) + _numbered("labelDigitalPot", 6)
CONNECTION = ["label_connect", "BoxConnect", "label_marks", "BoxMarks", "label_saveFile", "ExcelFile",
              "RefreshingConnection", "startStopSaving", "label_connect_3", "excelRefresh", "label_connect_2",
              "ip_scanning", "editLayoutButton", "resetLayoutButton", "servicesButton", "update_gui", "themeButton"]
INPUTS = ["label_marks_2"] + _numbered("INPUT_", 32)
ADC = ["label_15"] + _numbered("labelADC", 4) + _numbered("readADC", 4)
VOLTAGE = ["label_marks_7"] + _numbered("labelSetVoltage", 4) + _numbered("SetVoltage", 4)
BOX = ["label_marks_11", "on_off", "label_marks_10", "labelSetPwm3_0", "labelSetPwm3_1", "SetFrequencyOld",
       "SetDutyOld", "ButtonDacSet", "ButtonSetDac"]
PWM1 = ["label_marks_5", "labelPwm1_0", "labelPwm1_1", "ReadPwm1", "ReadDuty1", "label_marks_8", "SetPwmBar1",
        "PotMin4_4", "PotMax4_5", "setPwmBegin1", "setPwmEnd1", "labelSetPwm1_0", "labelSetPwm1_1", "SetFrequency1",
        "SetDuty1"]
PWM2 = ["label_marks_6", "labelPwm2_0", "labelPwm2_1", "ReadPwm2", "ReadDuty2", "label_marks_9", "SetPwmBar2",
        "PotMin4_3", "PotMax4_4", "setPwmBegin2", "setPwmEnd2", "labelSetPwm2_0", "labelSetPwm2_1", "SetFrequency2",
        "SetDuty2"]
OUTPUTS = ["label_marks_3", "toggleButton"] + _numbered("OUT", 16)
AUTO = ["label_marks_12"] + _numbered("AUTO", 4, 1)
FUNCTIONS = ["warningMessageAddFunction", "ButtonHusaModel", "ButtonStatusAutoTests", "ButtonAutomation",
             "ButtonG800", "ButtonBIO24", "ButtonCreateAutoTest", "ConnectToDevice", "setEnvironmentText",
             "barOpenAutoTest", "label"]

# (members, dx, dy, card): the group is moved as a whole, a card is drawn around the visible members
BLOCKS = (
    (CONNECTION, 0, 0, True),
    (POTS, 0, -20, True),
    (INPUTS, 0, 58, True),
    (ADC, 0, 28, True),
    (VOLTAGE, 0, 28, True),
    (BOX, 0, 28, True),
    (PWM1, 0, 45, True),
    (PWM2, 0, 50, True),
    (OUTPUTS, 0, 68, True),
    (AUTO, 0, 68, True),
    (FUNCTIONS, 18, 68, True),
)
INPUT_SHIFT = 58
# the second rows of the groups are closer to the first ones (the form gets lower less)
TIGHTER = {"labelADC2": -6, "labelADC3": -6, "readADC2": -14, "readADC3": -14,
           "labelSetVoltage2": -8, "labelSetVoltage3": -8, "SetVoltage2": -16, "SetVoltage3": -16,
           "labelPwm1_0": -4, "ReadPwm1": -10, "labelPwm1_1": -16, "ReadDuty1": -22,
           "labelPwm2_0": -4, "ReadPwm2": -10, "labelPwm2_1": -16, "ReadDuty2": -22}
TITLES = ("label_marks_4", "label_15", "label_marks_7", "label_marks_11", "label_marks_10", "label_marks_5",
          "label_marks_6", "label_marks_8", "label_marks_9", "label_marks_2", "label_marks_3", "label_marks_12",
          "warningMessageAddFunction")
FIELD_LABELS = re.compile(r"^(labelADC\d|labelSetVoltage\d|labelPwm\d_\d|labelSetPwm\d_\d|labelSetPwm3_\d|"
                          r"PotMin4_\d|PotMax4_\d|label_connect|label_marks|label_saveFile|label_connect_[23])$")


def _widgets(window, names):
    return [getattr(window, name) for name in names if isinstance(getattr(window, name, None), QWidget)]


def arrange_full_layout(window):
    """Move the groups of controls apart, so that a card fits around each of them (before the default positions
    of the layout editor are remembered)."""
    for members, dx, dy, _card in BLOCKS:
        for widget in _widgets(window, members):
            widget.move(widget.x() + dx, widget.y() + dy + TIGHTER.get(widget.objectName(), 0))
    for slider in _widgets(window, _numbered("digital_pot", 6)):
        slider.resize(slider.width(), slider.height() + POT_STRETCH)
    for widget in _widgets(window, POT_BELOW_SLIDER):
        widget.move(widget.x(), widget.y() + POT_STRETCH)
    # the heading DIGITAL INPUT is also shown in other geometry when heater systems are detected
    window.digital_input_label_geometry = window.label_marks_2.geometry()
    window.digital_input_systems_geometry = window.digital_input_systems_geometry.translated(0, INPUT_SHIFT)


def style_text(window):
    """Headings and field names of the cards."""
    for name in TITLES:
        label = getattr(window, name, None)
        if isinstance(label, QLabel):
            font = QFont(label.font())
            font.setBold(True)
            font.setPixelSize(13)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
            label.setFont(font)
            label.setProperty("sectionTitle", False)
            label.setProperty("cardTitle", True)
    for label in window.content_widget.findChildren(QLabel):
        if FIELD_LABELS.match(label.objectName()):
            font = QFont(label.font())
            font.setPixelSize(12)
            label.setFont(font)
            label.setProperty("fieldLabel", True)
    window.digital_input_label_font = window.label_marks_2.font()


def style_headings(window):
    """Large labels of a window (the headings of its sections) get the heading look."""
    root = getattr(window, "content_widget", window)
    for label in root.findChildren(QLabel):
        if label.text() and label.font().pointSize() >= 12 and not label.property("cardTitle"):
            font = QFont(label.font())
            font.setBold(True)
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.6)
            label.setFont(font)
            label.setProperty("cardTitle", True)


def add_card(window, names, pad=10):
    """A card (rounded surface) behind the named controls of a window."""
    root = getattr(window, "content_widget", window)
    rect = QRect()
    labels = QRect()
    for name in names:
        widget = getattr(window, name, None)
        if isinstance(widget, QLabel):
            labels = labels.united(widget.geometry())  # a heading is often wider than the card
        elif isinstance(widget, QWidget):
            rect = rect.united(widget.geometry())
    if rect.isNull():
        return None
    if not labels.isNull():
        rect = rect.united(QRect(rect.x(), labels.y(), rect.width(), labels.height()))
    frame = QFrame(root)
    frame.setProperty("card", True)
    frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    frame.setGeometry(rect.adjusted(-pad, -pad, pad, pad))
    for name in names:  # the headings are centred over the card
        widget = getattr(window, name, None)
        if isinstance(widget, QLabel):
            widget.setGeometry(frame.x(), widget.y(), frame.width(), widget.height())
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)
    frame.lower()
    frame.show()
    return frame


def polish_dialog(dialog, title, hint=None, min_width=380):
    """Heading, comfortable margins and spacing, and primary / danger buttons for a small dialog that has a form
    (QFormLayout), a START and a STOP button and a status label."""
    layout = dialog.layout()
    layout.setContentsMargins(24, 20, 24, 20)
    layout.setSpacing(14)
    heading = QLabel(title)
    heading.setProperty("dialogTitle", True)
    layout.insertWidget(0, heading)
    if hint:
        note = QLabel(hint)
        note.setWordWrap(True)
        note.setProperty("dialogHint", True)
        layout.insertWidget(1, note)
    for form in dialog.findChildren(QFormLayout):
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(12)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    dialog.setMinimumWidth(min_width)
    styles.set_role(dialog.startButton, "primary")
    styles.set_role(dialog.stopButton, "danger")
    dialog.status.setProperty("dialogHint", True)


class CardManager(QObject):
    """Cards (rounded surfaces) behind the groups of controls; recalculated from the visible controls."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.cards = []
        for members, _dx, _dy, card in BLOCKS:
            if card:
                frame = QFrame(window.content_widget)
                frame.setProperty("card", True)
                frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                self.cards.append((members, frame))
        self.timer = QTimer(self)
        self.timer.setInterval(CARD_REFRESH_MS)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.refresh()

    def rects(self):
        """Rectangle of every card (None: nothing visible in the group). The headings only add their height: a
        heading is often wider than the controls of its card."""
        result = []
        for members, _frame in self.cards:
            rect = QRect()
            headings = QRect()
            for widget in _widgets(self.window, members):
                if widget.isHidden() or widget.width() <= 0 or widget.height() <= 0:
                    continue
                if isinstance(widget, QLabel) and not widget.text() and (widget.pixmap() is None or widget.pixmap().isNull()):
                    continue  # an empty label draws nothing
                if widget.objectName() in TITLES:
                    headings = headings.united(widget.geometry())
                else:
                    rect = rect.united(widget.geometry())
            if rect.isNull():
                result.append(None)
                continue
            if not headings.isNull():
                rect = rect.united(QRect(rect.x(), headings.y(), rect.width(), headings.height()))
            result.append(rect.adjusted(-CARD_PAD, -CARD_PAD, CARD_PAD, CARD_PAD))
        return result

    def refresh(self):
        changed = False
        for (members, frame), rect in zip(self.cards, self.rects()):
            if rect is None:
                if not frame.isHidden():
                    frame.hide()
                    changed = True
                continue
            if frame.geometry() != rect or frame.isHidden():
                frame.setGeometry(rect)
                frame.show()
                frame.lower()
                changed = True
        if changed:
            self.window.change_view_area()  # the shown part of the form includes the cards


class ValueDisplayPainter(QObject):
    """Number displays (QLCDNumber) as clean value fields: the number in a bold font on a field of the theme."""

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Paint:  # installed on the displays only
            self.paint(obj)
            return True
        return False

    @staticmethod
    def text(display):
        value = display.value()
        if abs(value - round(value)) < 1e-9:
            return str(int(round(value)))
        return f"{value:.2f}".rstrip("0").rstrip(".")

    def paint(self, display):
        colors = styles.THEMES[styles.current_theme()]
        painter = QPainter(display)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        width, height = display.width(), display.height()
        rect = QRectF(0.5, 0.5, width - 1, height - 1)
        painter.setPen(QPen(QColor(colors["lcd_border"]), 1))
        painter.setBrush(QColor(colors["lcd"]))
        painter.drawRoundedRect(rect, 8, 8)
        text = self.text(display)
        font = QFont(display.font())
        font.setBold(True)
        font.setPixelSize(max(10, round(height * 0.5)))
        while font.pixelSize() > 8 and QFontMetricsF(font).horizontalAdvance(text) > width - 16:
            font.setPixelSize(font.pixelSize() - 1)
        painter.setFont(font)
        painter.setPen(QColor(colors["lcd_text"]))
        painter.drawText(rect.adjusted(6, 0, -10, 0), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter),
                         text)
        painter.end()


def style_values(window):
    """Install the value look on all number displays of a window."""
    window.value_painter = ValueDisplayPainter(window)
    for display in getattr(window, "content_widget", window).findChildren(QLCDNumber):
        display.installEventFilter(window.value_painter)
