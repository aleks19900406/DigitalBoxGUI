"""STATUS AUTO TESTS inside the main window: the camera watcher as a panel above the digital box.

The cameras are found and followed by the same code as the stand-alone watcher
(watcher_rpi_camera.py); only the pictures are drawn into Qt widgets instead of a separate window.
OpenCV is loaded when the panel is first started, so the application starts as fast as before.
"""
import importlib.util
import json
import os
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QMessageBox, QProgressBar, QScrollArea, QSizePolicy,
                             QVBoxLayout, QWidget)

PANEL_WIDTH = 380  # the panel stands right of the digital box (in the free space of a wide screen)
IMAGE_MIN_HEIGHT = 1  # the pictures shrink with the number of cameras, so all of them are always visible
COMPACT_TILE_HEIGHT = 135  # a tile lower than this is drawn in the compact way (see CameraTile.set_compact)
TILE_MIN_WIDTH = 170
FRAME_SIZE = (640, 240)  # size (w, h) the pictures are prepared in; they are scaled to the tile
POLL_MS = 100
COLOR_OK = "#84d89a"
COLOR_WARNING = "#ffbd6a"

PANEL_STYLE = """
#watcherPanel, #watcherPanel QScrollArea, #watcherTiles { background: #171717; }
#watcherPanel QLabel { color: white; }
#watcherTile { background: #282828; }
#watcherTile QLabel { background: transparent; }
#watcherImage { background: black; }
#watcherPanel QProgressBar { background: #5a5a5a; border: none; }
#watcherPanel QProgressBar::chunk { background: #00c800; }
"""


class ImageLabel(QLabel):
    """Shows a picture fitted to the label (aspect ratio kept); height: fixed height, None = as large as possible."""

    def __init__(self, text, height=None):
        super().__init__(text)
        self._source = None
        self.setObjectName("watcherImage")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if height:
            self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed if height else QSizePolicy.Policy.Ignored)

    def set_image(self, image):
        self._source = QPixmap.fromImage(image)
        self._scale()

    def _scale(self):
        if self._source is not None:
            self.setPixmap(self._source.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scale()


def to_image(picture):
    """QImage (a copy) of a BGR picture (numpy array)."""
    if not picture.flags.c_contiguous:
        picture = picture.copy()
    height, width = picture.shape[:2]
    return QImage(picture.data, width, height, 3 * width, QImage.Format.Format_BGR888).copy()


def style_status(label, text, ok):
    label.setText(text or "Unknown")
    label.setStyleSheet(f"color: {COLOR_OK if ok else COLOR_WARNING};")


class CameraTile(QFrame):
    clicked = pyqtSignal()

    def __init__(self, title):
        super().__init__()
        self.setObjectName("watcherTile")
        self.setMinimumWidth(TILE_MIN_WIDTH)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to open this camera in its own window")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 3, 4, 3)
        layout.setSpacing(2)
        self.title = QLabel(title)
        self.image = ImageLabel("Connecting...")
        self.image.setMinimumHeight(IMAGE_MIN_HEIGHT)
        self.status = QLabel("Connecting")
        self.status.setStyleSheet(f"color: {COLOR_WARNING};")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(8)
        self.detail = QLabel()
        self.detail.setWordWrap(True)
        self.detail.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.detail.setFixedHeight(32)
        for widget in (self.title, self.status, self.bar, self.detail):
            widget.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.title)
        layout.addWidget(self.image, 1)  # the picture takes the height that is left, so all cameras fit
        for widget in (self.status, self.bar, self.detail):
            layout.addWidget(widget)
        # the tile keeps its size while the slider is hidden
        for widget in (self.bar, self.detail):
            policy = widget.sizePolicy()
            policy.setRetainSizeWhenHidden(True)
            widget.setSizePolicy(policy)
        self.bar.hide()
        self.detail.hide()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def set_compact(self, compact):
        """With many cameras every tile is lower: the progress text is one line and the margins are smaller."""
        self.detail.setFixedHeight(16 if compact else 32)
        self.detail.setWordWrap(not compact)
        self.layout().setContentsMargins(4, 2 if compact else 3, 4, 2 if compact else 3)
        self.layout().setSpacing(1 if compact else 2)

    def show_frame(self, picture, label, ok, progress_text, pct, view=None):
        self.image.set_image(to_image(picture))
        self.image.setText("")
        style_status(self.status, label, ok)
        if progress_text is None:
            self.bar.hide()
            self.detail.hide()
        else:
            self.bar.setValue(pct)
            self.detail.setText(progress_text)
            self.bar.show()
            self.detail.show()

    def show_error(self):
        style_status(self.status, "Camera error", False)


class CameraWindow(QWidget):
    """One camera in a window of its own, as large as the user wants (double-click: full screen on/off)."""
    closed = pyqtSignal()

    def __init__(self, title):
        super().__init__()
        self.setObjectName("watcherPanel")
        self.setStyleSheet(PANEL_STYLE)
        self.setWindowTitle(title)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(4)
        self.image = ImageLabel("Connecting...")
        self.image.setToolTip("Double-click: full screen on/off, Esc: leave full screen")
        self.status = QLabel("Connecting")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(10)
        self.detail = QLabel()
        layout.addWidget(self.image, 1)
        layout.addWidget(self.status)
        layout.addWidget(self.bar)
        layout.addWidget(self.detail)
        self.bar.hide()
        self.detail.hide()

    def show_frame(self, picture, label, ok, progress_text, pct, view=None):
        self.image.set_image(to_image(picture if view is None else view))
        self.image.setText("")
        style_status(self.status, label, ok)
        self.bar.setVisible(progress_text is not None)
        self.detail.setVisible(progress_text is not None)
        if progress_text is not None:
            self.bar.setValue(pct)
            self.detail.setText(progress_text.replace("\n", " | "))

    def show_error(self):
        style_status(self.status, "Camera error", False)

    def mouseDoubleClickEvent(self, event):
        self.setWindowState(self.windowState() ^ Qt.WindowState.WindowFullScreen)
        super().mouseDoubleClickEvent(event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self.showNormal()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.closed.emit()
        super().closeEvent(event)


class _Session:
    """One search for the cameras; stopping it ends all its threads."""

    def __init__(self):
        self.stop = threading.Event()
        self.events = queue.Queue()
        self.frames = {}
        self.lock = threading.Lock()


class WatcherPanel(QFrame):
    stopped = pyqtSignal()  # the panel ended on its own (no cameras found)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("watcherPanel")
        self.setStyleSheet(PANEL_STYLE)
        self.setFixedWidth(PANEL_WIDTH)
        self._session = None
        self._tiles = {}
        self._windows = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(4)
        self.status = QLabel("STATUS AUTO TESTS")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self._row = QVBoxLayout()
        self._row.setContentsMargins(0, 0, 4, 0)
        self._row.setSpacing(8)
        container = QWidget()
        container.setObjectName("watcherTiles")
        container.setLayout(self._row)
        self._row.addStretch(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(container)
        outer.addWidget(scroll, 1)
        self._scroll = scroll
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._poll)
        self.hide()

    def is_running(self):
        return self._session is not None

    def arrange_tiles(self):
        """All cameras are visible: the more cameras, the lower each tile (compact when it gets small)."""
        if not self._tiles:
            return
        per_tile = self._scroll.viewport().height() / len(self._tiles) - self._row.spacing()
        for tile in self._tiles.values():
            tile.set_compact(per_tile < COMPACT_TILE_HEIGHT)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange_tiles()

    def start(self):
        """Search for the cameras and show them; ImportError when the watcher modules are not available."""
        if self._session is not None:
            return
        from . import watcher_gui as launcher
        from . import watcher_rpi_camera as watcher
        self._clear_tiles()
        session = self._session = _Session()
        self.status.setText("Searching for cameras ...")
        self._timer.start()
        threading.Thread(target=self._scan, args=(session, watcher, launcher), daemon=True).start()

    def stop(self):
        session, self._session = self._session, None
        self._timer.stop()
        if session is not None:
            session.stop.set()
        self._close_windows()

    def _close_windows(self):
        for window in list(self._windows.values()):
            window.close()

    def open_camera(self, ip):
        """The camera in a window of its own (a second click brings the open window to the front)."""
        window = self._windows.get(ip)
        if window is None:
            window = CameraWindow(self._tiles[ip].title.text())
            self._windows[ip] = window
            window.closed.connect(lambda ip=ip, window=window: self._windows.pop(ip, None)
                                  if self._windows.get(ip) is window else None)
            window.show()
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.raise_()
        window.activateWindow()

    def _clear_tiles(self):
        self._close_windows()
        for tile in self._tiles.values():
            self._row.removeWidget(tile)
            tile.deleteLater()
        self._tiles = {}

    # ---------------------------------------------------------------- background threads
    def _scan(self, session, watcher, launcher):
        base_ip = launcher.get_local_ip().rsplit(".", 1)[0]
        if base_ip == "10.0.1":
            base_ip = "10.0.10"
        session.events.put(("searching", base_ip))
        models, remembered = {}, {}
        config_path = watcher.find_config()
        if config_path:
            try:
                models = watcher.device_models(watcher.load_config(config_path))
                remembered = json.loads(launcher.DEVICES_FILE.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        can_lookup = importlib.util.find_spec("paramiko") is not None
        password = os.environ.get("RPI_SSH_PASSWORD", launcher.DEFAULT_SSH_PASSWORD)
        seen_hosts, hosts_lock = set(), threading.Lock()

        def found_camera(ip):
            if session.stop.is_set():
                return
            hostname = launcher.get_rpi_hostname_retry(ip, password, stop_event=session.stop) if can_lookup else None
            hostname_key = hostname.strip().lower() if hostname else None
            model = remembered.get(hostname) or launcher.detect_model(hostname, models)
            if model not in models:
                model = None
            title = " - ".join(part for part in (model or "Watcher", hostname or ip) if part)
            with hosts_lock:
                if session.stop.is_set() or (hostname_key and hostname_key in seen_hosts):
                    return
                if hostname_key:
                    seen_hosts.add(hostname_key)
            session.events.put(("found", ip, title))
            threading.Thread(target=self._run_camera, args=(session, watcher, ip, models.get(model)),
                             daemon=True).start()

        def report_progress(checked, total):
            if checked == 1 or checked % 10 == 0 or checked == total:
                session.events.put(("progress", checked, total))

        try:
            with ThreadPoolExecutor(max_workers=8) as lookup_pool:
                watcher.discover_cameras(
                    base_ip, watcher.PORT,
                    on_found=lambda ip: lookup_pool.submit(found_camera, ip),
                    on_progress=report_progress, stop_event=session.stop)
            if not session.stop.is_set():
                session.events.put(("done", base_ip))
        except Exception as error:
            session.events.put(("scan_error", str(error)))

    def _run_camera(self, session, watcher, ip, display):
        def render(view, label, ok, progress=None):
            picture = watcher.letterbox(view, FRAME_SIZE)
            text = None
            if progress:
                text = watcher.progress_text(progress) + (f"\n{progress.name}" if progress.name else "")
            with session.lock:
                session.frames[ip] = (picture, label, ok, text, progress.pct if progress else 0, view)

        try:
            watcher.main(ip, watcher.PORT, watcher.POLL_INTERVAL, display=display, render=render,
                         stop_event=session.stop)
        except Exception as error:
            session.events.put(("camera_error", ip, str(error)))

    # ---------------------------------------------------------------- GUI thread
    def _poll(self):
        session = self._session
        if session is None:
            return
        try:
            while True:
                self._handle(session.events.get_nowait())
                if self._session is not session:
                    return
        except queue.Empty:
            pass
        with session.lock:
            pending = session.frames.copy()
            session.frames.clear()
        for ip, frame in pending.items():
            if ip in self._tiles:
                self._tiles[ip].show_frame(*frame)
            if ip in self._windows:
                self._windows[ip].show_frame(*frame)

    def _handle(self, event):
        kind = event[0]
        if kind == "searching":
            self.status.setText(f"Searching {event[1]}.1-255 ...")
        elif kind == "found":
            tile = CameraTile(event[2])
            tile.clicked.connect(lambda ip=event[1]: self.open_camera(ip))
            self._tiles[event[1]] = tile
            self._row.insertWidget(self._row.count() - 1, tile, 1)  # equal height: all cameras are visible
            self.arrange_tiles()
        elif kind == "progress":
            self.status.setText(f"Scanned {event[1]}/{event[2]} addresses | {len(self._tiles)} cameras")
        elif kind == "done":
            if self._tiles:
                self.status.setText(f"STATUS AUTO TESTS | {len(self._tiles)} cameras")
            else:
                self.status.setText("No cameras found - wrong Wi-Fi network selected?")
                self.stop()
                QMessageBox.warning(
                    self.window(), "STATUS AUTO TESTS",
                    "No cameras were found.\n\n"
                    "The correct Wi-Fi network is probably not selected.\n"
                    f"Connect this computer to the network of the digital boxes "
                    f"(currently searched: {event[1]}.1-255) and try again.")
                self.stopped.emit()
        elif kind == "camera_error":
            if event[1] in self._tiles:
                self._tiles[event[1]].show_error()
            if event[1] in self._windows:
                self._windows[event[1]].show_error()
            print(f"Camera {event[1]} error: {event[2]}", flush=True)
        elif kind == "scan_error":
            self.status.setText(f"Search failed: {event[1]}")
            print(f"Search failed: {event[1]}", flush=True)
