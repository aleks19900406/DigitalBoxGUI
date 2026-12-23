from PyQt6.QtCore import QPointF, QSettings, Qt
from PyQt6.QtGui import QColor, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import QApplication, QLCDNumber
import sys
import tempfile
from pathlib import Path

ACCENT = "#2563eb"
ACCENT_DARK = "#1d4ed8"
ACCENT_LIGHT = "#60a5fa"
ON_COLOR = "#22c55e"
ON_BORDER = "#16a34a"
# a selected / switched on control: soft green tint over the surface (readable on both themes)
ON_TINT = "rgba(34, 197, 94, 52)"

THEMES = {
    "light": {
        "window": "#eceff4", "surface": "#ffffff", "hover": "#edf3fd", "pressed": "#d9e5f8",
        "text": "#1e293b", "title": "#1d4ed8", "muted": "#94a3b8", "card": "#ffffff", "field": "#64748b",
        "disabled": "#eef1f5", "disabled_border": "#e1e6ed",
        "border": "#d3dae4", "off": "#eaeef4", "off_border": "#d3dae4", "off_text": "#334155",
        "track": "#dde3ec", "handle": "#ffffff", "tooltip": "#111827", "tooltip_text": "#ffffff",
        "lcd": "#ffffff", "lcd_top": "#ffffff", "lcd_border": "#d3dae4", "lcd_text": "#1d4ed8", "line_light": None, "line_dark": None,
    },
    "dark": {
        "window": "#0e1116", "surface": "#171b22", "hover": "#212733", "pressed": "#1e3a8a",
        "text": "#e2e8f0", "title": "#7cb2ff", "muted": "#64748b", "card": "#151921", "field": "#94a3b8",
        "disabled": "#12151a", "disabled_border": "#232831",
        "border": "#2c3340", "off": "#1f242d", "off_border": "#2c3340", "off_text": "#cbd5e1",
        "track": "#2c3340", "handle": "#e2e8f0", "tooltip": "#212733", "tooltip_text": "#e2e8f0",
        "lcd": "#171b22", "lcd_top": "#171b22", "lcd_border": "#2c3340", "lcd_text": "#38bdf8", "line_light": "#0e1116", "line_dark": "#2c3340",
    },
}


def _image_path(name):
    folder = Path(tempfile.gettempdir()) / "digital_box_arrows"
    folder.mkdir(exist_ok=True)
    return folder / name


def arrow_image(direction, color, size=10):
    """Small triangle png for the spin box buttons (style sheets can only use image files)."""
    path = _image_path(f"{direction}_{color.lstrip('#')}_{size}.png")
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 10, size / 10)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    if direction == "up":
        points = [QPointF(1, 7), QPointF(9, 7), QPointF(5, 2)]
    else:
        points = [QPointF(1, 3), QPointF(9, 3), QPointF(5, 8)]
    painter.drawPolygon(QPolygonF(points))
    painter.end()
    pixmap.save(str(path))
    return path.as_posix()


def check_image(color="#ffffff", size=18):
    """Tick for the check boxes."""
    path = _image_path(f"check_{color.lstrip('#')}_{size}.png")
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 18, size / 18)
    pen = QPen(QColor(color), 2.4)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.drawPolyline(QPolygonF([QPointF(4.5, 9.5), QPointF(7.7, 12.6), QPointF(13.5, 5.8)]))
    painter.end()
    pixmap.save(str(path))
    return path.as_posix()


# ---------------------------------------------------------------- sliders
def heat_color(red, green, blue):
    """Colour of a temperature slider: blue (cold) - amber - red (hot). The arguments are the colour that
    helpers.sliderColor calculates (R=255 and a falling G/B while the value rises); only 'how hot' is used."""
    ratio = min(1.0, max(0.0, 1 - green / 255)) if red == 255 and blue < 255 else 0.0
    stops = ((0.0, (59, 130, 246)), (0.3, (34, 211, 238)), (0.62, (245, 158, 11)), (1.0, (239, 68, 68)))
    for (a, ca), (b, cb) in zip(stops, stops[1:]):
        if ratio <= b:
            t = (ratio - a) / (b - a)
            return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(ca, cb))
    return "#ef4444"


def slider_style(fill=ACCENT, vertical=True, groove=8, handle=16, ring=3):
    """Style sheet of a slider: a thin rounded groove, filled with `fill` up to a round handle with a ring."""
    radius = groove // 2
    total = handle + 2 * ring
    margin = -((total - groove) // 2)
    if vertical:
        size = f"width: {groove}px;"
        handle_size = f"height: {handle}px; margin: 0 {margin}px;"
        filled, empty, orient = "add-page", "sub-page", "vertical"
    else:
        size = f"height: {groove}px;"
        handle_size = f"width: {handle}px; margin: {margin}px 0;"
        filled, empty, orient = "sub-page", "add-page", "horizontal"
    return (
        "QSlider { background: transparent; }"
        f"QSlider::groove:{orient} {{ background: transparent; {size} border-radius: {radius}px; }}"
        f"QSlider::{empty}:{orient} {{ background: palette(mid); {size} border-radius: {radius}px; }}"
        f"QSlider::{filled}:{orient} {{ background: {fill}; {size} border-radius: {radius}px; }}"
        f"QSlider::handle:{orient} {{ background: palette(base); border: {ring}px solid {fill}; {handle_size}"
        f" border-radius: {total // 2}px; }}"
        f"QSlider::handle:{orient}:hover {{ background: palette(alternate-base); }}"
        f"QSlider::handle:{orient}:disabled {{ border-color: palette(mid); }}"
        f"QSlider::{filled}:{orient}:disabled {{ background: palette(mid); }}")


def temperature_slider_style(red, green, blue, vertical=True, **sizes):
    """Slider whose filled part and handle ring show how hot the set value is (see heat_color)."""
    return slider_style(heat_color(red, green, blue), vertical, **sizes)


def build_app_theme(c):
    up_arrow = arrow_image("up", c['text'])
    down_arrow = arrow_image("down", c['text'])
    tick = check_image("#ffffff")
    return f"""
QMainWindow, QDialog, QWidget#centralwidget {{ background-color: {c['window']}; }}
QLabel {{ background: transparent; color: {c['text']}; }}
QLabel[sectionTitle="true"] {{ background: transparent; color: {c['title']}; }}
QLabel[cardTitle="true"] {{ background: transparent; color: {c['title']}; }}
QLabel[fieldLabel="true"] {{ background: transparent; color: {c['field']}; }}
QFrame[card="true"] {{ background-color: {c['card']}; border: 1px solid {c['border']}; border-radius: 12px; }}
QLabel#BOX_VERSION {{
    background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 10px; padding: 2px 12px;
}}
QLabel#date_and_time {{
    background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 12px; padding: 0 16px;
}}
QToolTip {{ background-color: {c['tooltip']}; color: {c['tooltip_text']}; border: 1px solid {c['border']}; padding: 4px 8px; border-radius: 6px; }}

QPushButton {{
    background-color: {c['surface']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 2px 8px;
}}
QPushButton:hover {{ background-color: {c['hover']}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background-color: {c['pressed']}; }}
QPushButton:disabled {{ color: {c['muted']}; background-color: {c['disabled']}; border-color: {c['disabled_border']}; }}
QPushButton#RefreshingConnection, QPushButton#startStopSaving, QPushButton#on_off {{
    background-color: {c['surface']}; border: 1px solid {c['border']}; border-radius: 14px; padding: 0;
}}
QPushButton#RefreshingConnection:hover, QPushButton#startStopSaving:hover, QPushButton#on_off:hover {{
    background-color: {c['hover']}; border: 2px solid {ACCENT};
}}
QPushButton#RefreshingConnection:disabled, QPushButton#startStopSaving:disabled {{
    background-color: {c['disabled']}; border: 1px solid {c['disabled_border']};
}}

QComboBox, QAbstractSpinBox, QLineEdit {{
    background-color: {c['surface']}; color: {c['text']};
    border: 1px solid {c['border']}; border-radius: 8px; padding: 1px 8px;
    selection-background-color: {ACCENT};
}}
QComboBox:hover, QAbstractSpinBox:hover, QLineEdit:hover,
QComboBox:focus, QAbstractSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QDialog QComboBox, QDialog QAbstractSpinBox, QDialog QLineEdit {{ min-height: 30px; }}
QComboBox QLineEdit {{ border: none; background: transparent; padding: 0 0 0 2px; }}
QComboBox::drop-down {{
    subcontrol-origin: padding; subcontrol-position: center right; width: 26px;
    border: none; border-left: 1px solid {c['border']}; border-top-right-radius: 8px; border-bottom-right-radius: 8px;
    background: {c['off']};
}}
QComboBox::drop-down:hover {{ background: {c['hover']}; }}
QComboBox::down-arrow {{ image: url({down_arrow}); width: 10px; height: 10px; }}
QComboBox QAbstractItemView {{
    background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; outline: none;
    selection-background-color: {ACCENT}; selection-color: white;
}}
QAbstractSpinBox::up-button {{
    subcontrol-origin: border; subcontrol-position: top right; width: 22px; border: none;
    border-left: 1px solid {c['border']}; border-top-right-radius: 8px; background: {c['off']};
}}
QAbstractSpinBox::down-button {{
    subcontrol-origin: border; subcontrol-position: bottom right; width: 22px; border: none;
    border-left: 1px solid {c['border']}; border-bottom-right-radius: 8px; background: {c['off']};
}}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{ background: {c['hover']}; }}
QAbstractSpinBox::up-button:pressed, QAbstractSpinBox::down-button:pressed {{ background: {c['pressed']}; }}
QAbstractSpinBox::up-arrow {{ image: url({up_arrow}); width: 10px; height: 10px; }}
QAbstractSpinBox::down-arrow {{ image: url({down_arrow}); width: 10px; height: 10px; }}

QTextEdit, QPlainTextEdit, QListWidget, QTreeWidget, QTableWidget {{
    background-color: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 10px;
    padding: 4px; selection-background-color: {ACCENT}; selection-color: white; outline: none;
}}
QTextEdit:focus, QPlainTextEdit:focus, QListWidget:focus, QTreeWidget:focus {{ border-color: {ACCENT}; }}
QTreeWidget::item, QListWidget::item {{ padding: 3px 2px; border-radius: 6px; }}
QTreeWidget::item:hover, QListWidget::item:hover {{ background: {c['hover']}; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background: {ACCENT}; color: white; }}
QHeaderView::section {{
    background: {c['off']}; color: {c['text']}; border: none; border-bottom: 1px solid {c['border']}; padding: 4px 8px;
}}
QGroupBox {{ border: 1px solid {c['border']}; border-radius: 10px; margin-top: 14px; padding-top: 8px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; padding: 0 6px; color: {c['title']}; font-weight: 600; }}
QMenu {{ background: {c['surface']}; color: {c['text']}; border: 1px solid {c['border']}; border-radius: 8px; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}
QDialog QLabel[dialogTitle="true"] {{ color: {c['title']}; font-size: 16px; font-weight: 600; }}
QDialog QLabel[dialogHint="true"] {{ color: {c['field']}; font-size: 11px; }}
QPushButton[role="primary"] {{
    background-color: {ACCENT}; color: white; border: 1px solid {ACCENT_DARK}; border-radius: 8px; font-weight: 600;
    padding: 4px 18px; min-height: 30px;
}}
QPushButton[role="primary"]:hover {{ background-color: {ACCENT_DARK}; border-color: {ACCENT_DARK}; }}
QPushButton[role="primary"]:disabled {{ background-color: {c['disabled']}; color: {c['muted']}; border-color: {c['disabled_border']}; }}
QPushButton[role="running"] {{
    background-color: {ON_COLOR}; color: white; border: 1px solid {ON_BORDER}; border-radius: 8px; font-weight: 600;
    padding: 4px 18px; min-height: 30px;
}}
QPushButton[role="danger"] {{
    background-color: {c['surface']}; color: #dc2626; border: 1px solid #dc2626; border-radius: 8px; font-weight: 600;
    padding: 4px 18px; min-height: 30px;
}}
QPushButton[role="danger"]:hover {{ background-color: #dc2626; color: white; }}
QPushButton[role="danger"]:disabled {{ background-color: {c['disabled']}; color: {c['muted']}; border-color: {c['disabled_border']}; }}

QCheckBox {{ spacing: 8px; color: {c['text']}; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {c['border']}; border-radius: 5px; background: {c['surface']}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url({tick}); }}
QCheckBox::indicator:disabled {{ background: {c['disabled']}; border-color: {c['disabled_border']}; }}

{slider_style(ACCENT, True)}
{slider_style(ACCENT, False)}

QScrollBar:horizontal {{ background: {c['track']}; height: 14px; border-radius: 7px; margin: 0; }}
QScrollBar::handle:horizontal {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT_LIGHT}, stop:1 {ACCENT}); min-width: 36px; border-radius: 7px;
}}
QScrollBar:vertical {{ background: {c['track']}; width: 14px; border-radius: 7px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {ACCENT_LIGHT}, stop:1 {ACCENT}); min-height: 36px; border-radius: 7px;
}}
QScrollBar::handle:hover {{ background: {ACCENT_DARK}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; background: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

QLCDNumber {{
    background-color: {c['lcd']};
    color: {c['lcd_text']}; border: 1px solid {c['lcd_border']}; border-radius: 8px;
}}

QProgressBar {{
    background-color: {c['track']}; border: none; border-radius: 7px;
    text-align: center; color: {c['text']};
}}
QProgressBar::chunk {{
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {ACCENT_LIGHT}, stop:1 {ACCENT}); border-radius: 7px;
}}
"""


def flatten_displays(window):
    """Number displays are drawn flat (no bevelled segments) and without a frame."""
    for display in getattr(window, "content_widget", window).findChildren(QLCDNumber):
        display.setSegmentStyle(QLCDNumber.SegmentStyle.Flat)
        display.setFrameShape(QLCDNumber.Shape.NoFrame)


def set_role(widget, role):
    """Look of a button by its role (primary / running / danger, see build_app_theme)."""
    widget.setProperty("role", role)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def build_palette(app, c):
    """Palette roles are used by the per-widget styles below (palette(...)), so they follow the theme."""
    palette = app.style().standardPalette()
    roles = {
        QPalette.ColorRole.Window: c["window"], QPalette.ColorRole.WindowText: c["text"],
        QPalette.ColorRole.Base: c["surface"], QPalette.ColorRole.AlternateBase: c["off"],
        QPalette.ColorRole.Text: c["text"], QPalette.ColorRole.Button: c["surface"], QPalette.ColorRole.ButtonText: c["off_text"],
        QPalette.ColorRole.Mid: c["off_border"], QPalette.ColorRole.Highlight: ACCENT, QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.ToolTipBase: c["tooltip"], QPalette.ColorRole.ToolTipText: c["tooltip_text"],
        QPalette.ColorRole.Light: c["line_light"], QPalette.ColorRole.Dark: c["line_dark"],
    }
    for role, color in roles.items():
        if color:
            palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["muted"]))
    return palette


def saved_theme():
    name = QSettings("DigitalBox", "BOX_GUI").value("theme", "light")
    return name if name in THEMES else "light"


_current_theme = "light"


def current_theme():
    """Name of the theme that was applied last (cheap, used while painting)."""
    return _current_theme


def apply_titlebar(window):
    """Windows 10/11: the title bar of the window follows the theme (dark title bar, caption in the window colour)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        hwnd = int(window.winId())
        dark = ctypes.c_int(1 if _current_theme == "dark" else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE (Windows 10 1809 uses 19)
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(dark), ctypes.sizeof(dark)) == 0:
                break
        caption = QColor(THEMES[_current_theme]["window"])  # Windows 11 only, ignored by Windows 10
        colorref = ctypes.c_int(caption.red() | (caption.green() << 8) | (caption.blue() << 16))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(colorref), ctypes.sizeof(colorref))
    except (OSError, AttributeError, ValueError):
        pass


def apply_theme(name):
    global _current_theme
    app = QApplication.instance()
    colors = THEMES.get(name, THEMES["light"])
    _current_theme = name if name in THEMES else "light"
    app.setPalette(build_palette(app, colors))
    app.setStyleSheet(build_app_theme(colors))
    QSettings("DigitalBox", "BOX_GUI").setValue("theme", name)


def _control(background, border, text="palette(text)", weight="normal", size=10, extra=""):
    """Style of a button / label / combo box with a hover border (child widgets of a combo box stay as they are)."""
    kinds = "QPushButton, QLabel, QComboBox"
    return (f"{kinds} {{ background-color: {background}; color: {text};"
            f" border: 1px solid {border}; border-radius: 8px; padding: 0 4px; font: {weight} {size}px; {extra} }}"
            "QPushButton:hover, QComboBox:hover { border-color: " + ACCENT + "; }"
            "QPushButton:disabled, QComboBox:disabled { color: #94a3b8; background-color: rgba(148, 163, 184, 38);"
            " border-color: rgba(148, 163, 184, 80); }")


ButtonStyleOnOff = _control("palette(base)", "palette(mid)")

ButtonStyleOff2 = _control("palette(base)", "palette(mid)", "palette(button-text)")

ButtonStyleOn2 = _control(ON_TINT, ON_COLOR, weight="bold")

ButtonStyleOff = ButtonStyleOff2

ButtonStyleOn = _control(ON_TINT, ON_COLOR, weight="bold", size=12)

ButtonStyleWhite = _control("palette(base)", "palette(mid)", size=12)

MainScreenStyle = "QMainWindow, QDialog, QWidget#centralwidget { background-color: palette(window); }"

PotSlicerLabelStyle = ("background-color: transparent; color: palette(text);"
                       "border: none; font: 10px;")

InputStyleOn = _control(ON_TINT, ON_COLOR, weight="bold")

InputStyleOff = _control("palette(base)", "palette(mid)", "palette(button-text)")
