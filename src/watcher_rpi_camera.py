"""Watcher: shows what the camera sees alongside the tests.

It shows live pictures while the camera is running, including during tests. When no test is running,
the server starts the camera if needed and stops it when the last watcher leaves. The watcher never
changes exposure/gain/lens. If the Pi is unreachable or the camera cannot be started it says so in
the window. Press 'q' or close the window to quit.
Needs the matching server (Cabel_RPI_camera.py with WATCHER/STATUS/LAST/LIVE support).

With --model only the oven's display is shown (perspective-corrected and cut out with the
display_config of that device from OvenDeviceConnect/configuration.json).
While a test run on a device reports its progress (the test runner sends it to the camera server of the
tested device), a slider with the time left, the number of the running test and its name is shown under the picture.
It stays while the runner keeps reporting (also while the camera switches between "Busy" and "Available"
between tests) and disappears when the runner says it is idle or stops reporting (the run was interrupted).
Run without an IP to find camera servers and show them together in one window.
If none are found, the watcher_gui.py launcher is shown.

Usage: python watcher_rpi_camera.py [ip] [port] [interval_seconds] [--passive] [--model NAME] [--config FILE]
                                    [--title TEXT] [--pos X,Y]
  --passive  never use the live view: only follow the images the tests take (the camera is never started)
  --model    device whose display is shown (Elements, CraftF, CraftG, Hi7, G800, ...)
  --config   configuration.json (default: the application's own, else found next to this script or in OvenDeviceConnect/)
  --title    window title (default: the model name)
  --pos X,Y  where to put the window on the screen
Several cameras at once: start one watcher per RPi (watcher_gui.py does that and arranges the windows).
"""
import argparse
import importlib.util
import json
import os
import queue
import socket
import struct
import sys
import textwrap
import threading
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from time import time
from urllib.parse import unquote

import cv2
import numpy as np

IP = '192.168.88.55'   # Raspberry Pi IP
PORT = 9010            # Pi server port
POLL_INTERVAL = 0.5    # seconds between two polls
RECONNECT_DELAY = 2.0  # seconds before reconnecting after a lost connection
IO_TIMEOUT = 20.0      # the first LIVE request may have to start the camera
MAX_FRAME = 10_000_000
STALE_AFTER = 60.0     # seconds after which a test image is marked as old
LIVE_STALE_AFTER = 5.0 # seconds without a new live picture before the live view is marked as stalled
CAMERA_REF_WIDTH = 1920  # width of the full camera frame that the display_config points refer to
CONFIG_ENV = "OVEN_DEVICE_CONFIG"  # optional path of configuration.json
WINDOW = "Watcher"
WINDOW_SIZE = (704, 396)  # initial size (w, h) of the picture area; the picture is always fitted to the window
TILE_SIZE = (422, 238)
TILE_GAP = 24  # space between the camera tiles in the auto-watch window
BAR_H = 22                # status bar under the picture, so the label never covers the display
PROGRESS_H = 44           # extra rows above the status bar while a test run reports its progress
_initial_size = WINDOW_SIZE
_position = None  # where to put the window (x, y); None = let the window system decide
_window_created = False
_window_seen = False  # the backend has reported the window as visible at least once

Status = namedtuple("Status", "camera_on age test_busy live_failed live_supported independent_live server_id progress",
                    defaults=(None,))
# progress of the test run on the device (sent by the test runner through the camera server);
# done: finished tests, running: number of the test that runs now (None from an older runner), name: that test,
# remaining: seconds left, None when the runner cannot tell
Progress = namedtuple("Progress", "pct done total remaining running name", defaults=(None, ""))

def recv_exactly(sock, n):
    """Preberi točno n bajtov ali vrni None, če se povezava zapre."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)

def connect(ip, port):
    sock = socket.create_connection((ip, port), timeout=5)
    sock.settimeout(IO_TIMEOUT)
    sock.sendall(b"WATCHER\n")  # read-only role: STATUS / LAST / LIVE only
    return sock

def recv_frame(sock):
    """Read one [4-byte big-endian length][payload] frame; an empty payload means "nothing"."""
    header = recv_exactly(sock, 4)
    if header is None:
        raise ConnectionError("connection closed (header)")
    n = struct.unpack('>I', header)[0]
    if n == 0:
        return b""
    if n > MAX_FRAME:
        raise ConnectionError(f"suspicious frame length: {n}")
    payload = recv_exactly(sock, n)
    if payload is None:
        raise ConnectionError("connection closed (payload)")
    return payload

def parse_progress(fields):
    """Progress from the STATUS fields, or None when no test run reports one (or the values are bad)."""
    if fields.get("run") != "active":
        return None
    try:
        pct = max(0, min(1000, int(fields["pct"])))
        done, total = int(fields["done"]), int(fields["total"])
        remaining = float(fields["remaining"]) if "remaining" in fields else None
        running = int(fields["running"]) if "running" in fields else None
    except (KeyError, ValueError):
        return None
    if remaining is not None and not 0 <= remaining < 10 ** 7:
        remaining = None
    return Progress(pct, done, total, remaining, running, unquote(fields.get("name", "")))

def fetch_status(sock):
    """Camera state, age of the last test image (-1 if never), whether a test is running."""
    sock.sendall(b"STATUS\n")
    text = recv_frame(sock).decode("ascii", "replace")
    fields = dict(p.split("=", 1) for p in text.split() if "=" in p)
    try:
        age = float(fields.get("age", "-1"))
    except ValueError:
        raise ConnectionError(f"bad status reply: {text!r}")
    return Status(
        camera_on=fields.get("camera") == "on",
        age=age,
        test_busy=fields.get("test") == "busy",
        live_failed=fields.get("live") == "failed",
        live_supported="test" in fields,  # an older server has no live view
        independent_live=fields.get("live_mode") == "independent",
        server_id=fields.get("server_id"),
        progress=parse_progress(fields),
    )

def fetch_last(sock):
    """JPEG of the last image a test took, or None when there is nothing new."""
    sock.sendall(b"LAST\n")
    return recv_frame(sock) or None

def fetch_live(sock, width=None):
    """JPEG of a live picture, or None when there is nothing new.
    Older servers return the last test image while a test is running.
    width: ask for a live picture of that width (up to the full camera frame); default is a small one."""
    sock.sendall(b"LIVE\n" if not width else f"LIVE {int(width)}\n".encode())
    return recv_frame(sock) or None

def discover_cameras(base_ip, port=PORT, on_found=None, on_progress=None, stop_event=None):
    """Find camera servers, allowing time and a retry for slow connections."""
    def check(octet):
        ip = f"{base_ip}.{octet}"
        for attempt in range(2):
            if stop_event and stop_event.is_set():
                return None
            try:
                with socket.create_connection((ip, port), timeout=2.0) as sock:
                    sock.settimeout(3.0)
                    sock.sendall(b"WATCHER\n")
                    status = fetch_status(sock)
                    if status.live_supported:
                        return ip, status.server_id
                    return None
            except (OSError, ValueError):
                continue
        return None

    cameras, seen = [], set()
    with ThreadPoolExecutor(max_workers=64) as pool:
        futures = [pool.submit(check, octet) for octet in range(1, 256)]
        for checked, future in enumerate(as_completed(futures), 1):
            if stop_event and stop_event.is_set():
                break
            result = future.result()
            if result:
                ip, server_id = result
                if server_id and server_id in seen:
                    print(f"Skipping duplicate camera at {ip}", flush=True)
                else:
                    if server_id:
                        seen.add(server_id)
                    cameras.append(ip)
                    if on_found:
                        on_found(ip)
            if on_progress:
                on_progress(checked, len(futures))
    return sorted(cameras, key=socket.inet_aton)

# ---------------------------------------------------------------- device display configuration
def find_config(path=None):
    """configuration.json: the given path, $OVEN_DEVICE_CONFIG, the one of this application (next to the
    program or in the project folder), next to this script, or OvenDeviceConnect/configuration.json in
    any parent folder. None when not found."""
    here = Path(__file__).resolve().parent
    candidates = [path, os.environ.get(CONFIG_ENV)]
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "configuration.json")
    candidates += [here.parent / "configuration.json", here / "configuration.json"]
    candidates += [p / "OvenDeviceConnect" / "configuration.json" for p in here.parents]
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    return None

def load_config(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def device_models(cfg):
    """{model: {"points": [[x, y] x4], "size": (w, h)}} for every device with a display calibration
    ('network' and 'ocr' are not devices). points = top-left, top-right, bottom-right, bottom-left
    corner of the display in the full camera frame."""
    models = {}
    for name, item in cfg.items():
        if not isinstance(item, dict) or "display_config" not in item or "display" not in item:
            continue
        points, size = item["display_config"], item["display"]
        if len(points) != 4 or any(len(p) != 2 for p in points) or len(size) != 2 or min(size) <= 0:
            raise ValueError(f"{name}: display_config needs 4 [x, y] points and display needs [width, height]")
        models[name] = {"points": [[float(x), float(y)] for x, y in points],
                        "size": (int(size[0]), int(size[1]))}
    return models

def crop_display(img, points, size):
    """Cut the display out of a camera picture: the quadrilateral `points` (given for the full
    1920-wide camera frame, scaled to the picture's own width) is made straight with the aspect
    ratio of `size` (the display's width/height in configuration.json), at the picture's own
    resolution so nothing is blurred."""
    src = np.float32(points) * (img.shape[1] / CAMERA_REF_WIDTH)
    width = max(16, round(max(np.linalg.norm(src[1] - src[0]), np.linalg.norm(src[2] - src[3]))))
    height = max(16, round(width * size[1] / size[0]))
    dst = np.float32([[0, 0], [width, 0], [width, height], [0, height]])
    return cv2.warpPerspective(img, cv2.getPerspectiveTransform(src, dst), (width, height))

# ---------------------------------------------------------------- window handling
def start_size(display):
    """Initial size (w, h) of the whole window: the picture area has the display's aspect ratio
    (16:9 when the whole frame is shown), plus the status bar."""
    aspect = display["size"][1] / display["size"][0] if display else WINDOW_SIZE[1] / WINDOW_SIZE[0]
    return (WINDOW_SIZE[0], max(100, round(WINDOW_SIZE[0] * aspect)) + BAR_H)

def fmt_age(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min {seconds % 60} s"
    return f"{seconds // 3600} h {seconds % 3600 // 60} min"

def fmt_clock(seconds):
    seconds = max(0, int(round(seconds)))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"

def progress_text(progress):
    """'0:42:10 left (until 14:32) | test 12/190'; without a time estimate the percentage is shown.
    The number is that of the test that runs now (an older runner only knows how many are finished)."""
    count = f"test {progress.running}/{progress.total}" if progress.running else f"{progress.done}/{progress.total} tests"
    if progress.remaining is None:
        return f"{progress.pct / 10:.0f}% | {count}"
    until = datetime.now() + timedelta(seconds=progress.remaining)
    return f"{fmt_clock(progress.remaining)} left (until {until:%H:%M}) | {count}"

def put_text_fitted(canvas, text, x, y, color, scale=0.4):
    """Draw `text` with its left edge at x, shrunk when needed so it ends inside the canvas."""
    text_width = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, 1)[0][0]
    scale = min(scale, scale * max(1, canvas.shape[1] - x - 6) / max(1, text_width))
    cv2.putText(canvas, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, scale, color, 1)

def draw_progress(canvas, y, progress):
    """Slider, the time left and the running test in the PROGRESS_H rows of `canvas` that start at row y."""
    w = canvas.shape[1]
    left, right = 6, max(7, w - 6)
    cv2.rectangle(canvas, (left, y + 4), (right, y + 12), (90, 90, 90), -1)
    fill = left + int((right - left) * progress.pct / 1000)
    if fill > left:
        cv2.rectangle(canvas, (left, y + 4), (fill, y + 12), (0, 200, 0), -1)
    put_text_fitted(canvas, progress_text(progress), 6, y + 26, (255, 255, 255))
    if progress.name:
        put_text_fitted(canvas, progress.name, 6, y + 40, (200, 200, 200), 0.35)

def placeholder(text, size=None):
    """Dark picture (h, w) with a centred status message, shown while there is no image."""
    h, w = size or (_initial_size[1], _initial_size[0])
    img = np.zeros((h, w, 3), np.uint8)
    lines = textwrap.wrap(text, max(10, (w - 40) // 9))
    y0 = h // 2 - (len(lines) - 1) * 15
    for i, line in enumerate(lines):
        cv2.putText(img, line, (20, y0 + i * 30), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
    return img

def window_size():
    """Current size (w, h) of the window's drawing area; the initial size if the backend does not tell."""
    try:
        _, _, w, h = cv2.getWindowImageRect(WINDOW)
    except cv2.error:
        return _initial_size
    return (w, h) if w > 0 and h > 0 else _initial_size

def letterbox(view, size):
    """Scale `view` to fit `size` (w, h) keeping its aspect ratio, black bars around: never stretched,
    whatever shape the window has (the window system would otherwise stretch it to the window)."""
    w, h = size
    vh, vw = view.shape[:2]
    scale = min(w / vw, h / vh)
    nw, nh = max(1, round(vw * scale)), max(1, round(vh * scale))
    resized = cv2.resize(view, (nw, nh), interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_LINEAR)
    canvas = np.zeros((h, w, 3), np.uint8)
    y, x = (h - nh) // 2, (w - nw) // 2
    canvas[y:y + nh, x:x + nw] = resized
    return canvas

def ensure_display():
    """On Linux the window needs a desktop session; say so instead of letting Qt/GTK abort."""
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        sys.exit("No display found (DISPLAY / WAYLAND_DISPLAY not set): run the watcher in a desktop "
                 "session on the PC itself (over SSH use X forwarding).")

def window_closed():
    """True when the user closed the window with the X button. Only trusted once the backend has
    reported the window as visible, so a backend that cannot tell never closes the watcher by mistake."""
    global _window_seen
    try:
        visible = cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE)
    except cv2.error:
        visible = -1
    if visible >= 1:
        _window_seen = True
        return False
    return _window_seen

def show(view, wait_ms, label=None, ok=True, progress=None):
    """Show the picture fitted to the window (resizable, never stretched). The status label goes
    into a bar under the picture, so it never covers the display; while a test run reports its
    progress, a slider with the time left sits above that bar. True when 'q' was pressed or
    the window was closed with X."""
    global _window_created
    if not _window_created:
        try:
            cv2.namedWindow(WINDOW, cv2.WINDOW_NORMAL)
        except cv2.error:
            sys.exit("This OpenCV build has no GUI support (opencv-python-headless?): "
                     "install opencv-python.")
        cv2.resizeWindow(WINDOW, *_initial_size)
        if _position:
            cv2.moveWindow(WINDOW, *_position)  # several watchers side by side must not cover each other
        _window_created = True
    w, h = window_size()
    bar_h = BAR_H + (PROGRESS_H if progress else 0)
    if label and h > 3 * bar_h:
        canvas = np.full((h, w, 3), 40, np.uint8)
        canvas[:h - bar_h] = letterbox(view, (w, h - bar_h))
        if progress:
            draw_progress(canvas, h - bar_h, progress)
        text_width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.35, 1)[0][0]
        font_scale = min(0.35, 0.35 * max(1, w - 12) / max(1, text_width))
        cv2.putText(canvas, label, (6, h - 7), cv2.FONT_HERSHEY_SIMPLEX, font_scale,
                    (0, 255, 0) if ok else (0, 165, 255), 1)
    else:
        canvas = letterbox(view, (w, h))
    cv2.imshow(WINDOW, canvas)
    end = time() + wait_ms / 1000
    while True:  # wait in short slices so 'q' and the X button react quickly
        key = cv2.waitKey(max(1, min(100, int((end - time()) * 1000))))
        if key & 0xFF == ord('q') or window_closed():
            return True
        if time() >= end:
            return False

def main(ip, port, interval, passive=False, display=None, title=None, position=None, size=None,
         render=None, stop_event=None):
    """display: {"points", "size"} of a device (see device_models) to show only its display.
    title: window title; position: (x, y) of the window on the screen."""
    global WINDOW, _initial_size, _position, _window_created, _window_seen
    if render is None:
        WINDOW = title or "Watcher"
        _initial_size = size or start_size(display)
        _position = position
    sock = None
    frame = None
    taken_at = None  # estimated time the shown picture was taken
    last_msg = None  # last state printed to the console

    def report(msg):
        """Print a state message only when it changes."""
        nonlocal last_msg
        if msg != last_msg:
            last_msg = msg
            print(msg)

    def render_view(view, wait_ms, label=None, ok=True, progress=None):
        if render is None:
            return show(view, wait_ms, label, ok, progress)
        render(view, label, ok, progress)
        return stop_event.wait(wait_ms / 1000) if stop_event else False

    def placeholder_view(message):
        return placeholder(message, size=(TILE_SIZE[1], TILE_SIZE[0]) if render is not None else None)

    try:
        while True:
            if stop_event and stop_event.is_set():
                break
            if sock is None:
                try:
                    sock = connect(ip, port)
                    print(f"Watcher connected to {ip}:{port}")
                except OSError as e:
                    report(f"Cannot connect to {ip}:{port} ({e}), retrying every {RECONNECT_DELAY:.0f}s")
                    if render_view(placeholder_view(f"No connection to the Raspberry Pi {ip}:{port}, retrying..."),
                                   int(RECONNECT_DELAY * 1000), "Offline", False):
                        break
                    continue
            try:
                status = fetch_status(sock)
                use_live = status.live_supported and not passive
                # showing only the display needs the full-resolution picture (it is a part of the frame)
                jpg = fetch_live(sock, CAMERA_REF_WIDTH if display else None) if use_live else fetch_last(sock)
            except OSError as e:  # includes timeout and ConnectionError
                report(f"Connection lost ({e}), reconnecting...")
                sock.close()
                sock = None
                if render_view(placeholder_view("Connection lost, reconnecting..."), int(RECONNECT_DELAY * 1000),
                               "Offline", False):
                    break
                continue
            live_mode = use_live and (not status.test_busy or (status.independent_live and status.camera_on))

            if jpg is not None:
                img = cv2.imdecode(np.frombuffer(jpg, np.uint8), cv2.IMREAD_COLOR)
                if img is None:
                    print("Decoding failed, skipping image")
                else:
                    if display:
                        try:
                            img = crop_display(img, display["points"], display["size"])
                        except cv2.error as e:
                            report(f"Invalid display calibration ({e}), showing the whole picture")
                            display = None
                    # a live picture is fresh; otherwise it is the last image a test took
                    frame, taken_at = img, time() - (0 if live_mode else max(status.age, 0))

            if live_mode and status.live_failed:
                msg = "Cannot start the camera for the live view (see the Pi log)"
            elif live_mode:
                msg = "Live view" if frame is not None else "Starting the camera for the live view..."
            elif status.test_busy and not status.camera_on:
                msg = "Test is connected, waiting for the camera"
            elif not status.camera_on:
                msg = "Camera not connected (no test running)"
            elif status.age < 0:
                msg = "Camera connected, waiting for a test to take an image"
            elif frame is None:
                msg = "Waiting for the first image..."
            else:
                msg = "Receiving test images"
            report(msg)

            # a test run that keeps reporting progress is Busy for its whole duration, also while the camera
            # is reset between tests (the camera's own test flag is then off for a moment)
            run_active = status.test_busy or status.progress is not None
            label = ("Unknown" if not status.live_supported else
                     "Busy" if run_active else "Available")
            ok = status.live_supported and not run_active
            view = placeholder_view(msg) if frame is None else frame
            if status.live_failed:
                label, ok = f"{label} | Camera error", False
            elif frame is not None:
                shown_age = time() - taken_at
                if (live_mode and shown_age >= LIVE_STALE_AFTER or
                        not live_mode and (not status.camera_on or shown_age >= STALE_AFTER)):
                    label, ok = f"{label} | Stale", False
            # the progress follows the test runner, not the camera's Busy/Available state (tests switch the
            # camera off and on between them); the server drops it when the runner says idle or stops reporting
            progress = status.progress
            if render_view(view, int(interval * 1000), label, ok, progress):
                break
    except KeyboardInterrupt:
        pass
    finally:
        if sock is not None:
            sock.close()
        if render is None:
            cv2.destroyAllWindows()
            _window_created = False
            _window_seen = False

def parse_args(argv):
    p = argparse.ArgumentParser(description="Show what the RPi camera sees without disturbing the tests.")
    p.add_argument("ip", nargs="?", help="Raspberry Pi IP; omit to find cameras automatically")
    p.add_argument("port", nargs="?", type=int, default=PORT, help="Pi server port")
    p.add_argument("interval", nargs="?", type=float, default=POLL_INTERVAL, help="seconds between polls")
    p.add_argument("--passive", action="store_true", help="never start the camera, only follow the tests")
    p.add_argument("--model", help="show only the display of this device (from configuration.json)")
    p.add_argument("--config", help="configuration.json of OvenDeviceConnect")
    p.add_argument("--title", help="window title (default: the model name)")
    p.add_argument("--pos", help="window position on the screen as X,Y")
    p.add_argument("--size", help="window drawing area as WIDTH,HEIGHT")
    return p.parse_args(argv)

def parse_position(text):
    """'X,Y' -> (x, y); None for an empty value; SystemExit with a clear message when malformed."""
    if not text:
        return None
    try:
        x, y = (int(v) for v in text.split(","))
    except ValueError:
        sys.exit(f"--pos must be X,Y (two whole numbers), got '{text}'")
    return x, y

def auto_watch(args):
    import tkinter as tk
    from tkinter import ttk
    if __package__:
        from . import watcher_gui as launcher
    else:
        import watcher_gui as launcher

    local_ip = launcher.get_local_ip()
    base_ip = local_ip.rsplit('.', 1)[0]
    if base_ip == '10.0.1':
        base_ip = '10.0.10'
    config_path = Path(args.config) if args.config else find_config()
    models, remembered = {}, {}
    requested_model = None
    if config_path:
        try:
            models = device_models(load_config(config_path))
            remembered = json.loads(launcher.DEVICES_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if args.model:
        requested_model, _ = display_for_model(args.model, args.config)

    root = tk.Tk()
    root.title("STATUS AUTO TESTS")
    columns = min(5, max(1, root.winfo_screenwidth() // (TILE_SIZE[0] + TILE_GAP + 8)))
    rows = (5 + columns - 1) // columns
    window_width = root.winfo_screenwidth()
    window_height = min(root.winfo_screenheight() - 80, rows * (TILE_SIZE[1] + TILE_GAP + 90) + 30) // 2
    # full screen width, half the full height, at the top of the screen
    root.geometry(f"{window_width}x{window_height}+0+0")
    root.minsize(320, 220)
    status_text = tk.StringVar(value=f"Searching {base_ip}.1-255 ...")
    tk.Label(root, textvariable=status_text, anchor="w").pack(fill="x", padx=6, pady=3)
    container = tk.Frame(root)
    container.pack(fill="both", expand=True)
    canvas = tk.Canvas(container, highlightthickness=0, bg="#171717")
    vertical = tk.Scrollbar(container, orient="vertical", command=canvas.yview)
    horizontal = tk.Scrollbar(container, orient="horizontal", command=canvas.xview)
    canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
    vertical.pack(side="right", fill="y")
    horizontal.pack(side="bottom", fill="x")
    canvas.pack(side="left", fill="both", expand=True)
    content = tk.Frame(canvas, bg="#171717")
    canvas.create_window((0, 0), window=content, anchor="nw")
    content.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))

    stop_event = threading.Event()
    events = queue.Queue()
    frames, frame_lock = {}, threading.Lock()
    tiles, seen_hosts = {}, set()
    tile_parts = []
    tile_size = list(TILE_SIZE)  # current tile size; shrinks to fit the window
    layout_columns = [columns]
    hosts_lock = threading.Lock()
    fallback = False
    can_lookup = importlib.util.find_spec("paramiko") is not None
    password = os.environ.get("RPI_SSH_PASSWORD", launcher.DEFAULT_SSH_PASSWORD)

    def found_camera(ip):
        if stop_event.is_set():
            return
        print(f"Found camera at {ip}", flush=True)
        hostname = launcher.get_rpi_hostname_retry(ip, password, stop_event=stop_event) if can_lookup else None
        hostname_key = hostname.strip().lower() if hostname else None
        model = requested_model or remembered.get(hostname) or launcher.detect_model(hostname, models)
        if model not in models:
            model = None
        title = " - ".join(part for part in (model or "Watcher", hostname or ip) if part)
        with hosts_lock:
            if stop_event.is_set():
                return
            if hostname_key and hostname_key in seen_hosts:
                print(f"Skipping duplicate camera at {ip} ({hostname})", flush=True)
                return
            if hostname_key:
                seen_hosts.add(hostname_key)
            events.put(("found", ip, title, models.get(model)))

    def report_progress(checked, total):
        if checked == 1 or checked % 10 == 0 or checked == total:
            print(f"Scanned {checked}/{total} addresses", flush=True)
            events.put(("progress", checked, total))

    def scan():
        print(f"Searching for cameras on {base_ip}.1-255:{args.port} ...", flush=True)
        try:
            with ThreadPoolExecutor(max_workers=8) as lookup_pool:
                discover_cameras(base_ip, args.port,
                                 on_found=lambda ip: lookup_pool.submit(found_camera, ip),
                                 on_progress=report_progress, stop_event=stop_event)
            if not stop_event.is_set():
                events.put(("done",))
        except Exception as error:
            events.put(("scan_error", str(error)))

    def run_camera(ip, display):
        def render(view, label, ok, progress=None):
            image = letterbox(view, tuple(tile_size))
            encoded_ok, encoded = cv2.imencode(".png", image)
            if not encoded_ok:
                raise ValueError("could not encode camera image")
            with frame_lock:
                frames[ip] = (encoded.tobytes(), label, ok, progress)

        try:
            main(ip, args.port, args.interval, passive=args.passive, display=display,
                 render=render, stop_event=stop_event)
        except Exception as error:
            events.put(("camera_error", ip, str(error)))

    def fit_tiles(event=None):
        """Pick the column count and tile size at which all cameras (at least 5) fit in the window,
        never bigger than TILE_SIZE, so a small laptop screen shows everything too."""
        available_w = max(200, canvas.winfo_width() - 4)
        available_h = max(200, canvas.winfo_height() - 4)
        count = max(5, len(tile_parts))
        best_width, best_columns = 0, 1
        for cols in range(1, count + 1):
            rows = -(-count // cols)
            width = min(TILE_SIZE[0], available_w // cols - TILE_GAP - 8,
                        int((available_h // rows - TILE_GAP - 90) * TILE_SIZE[0] / TILE_SIZE[1]))
            if width >= best_width:  # on a tie prefer more columns
                best_width, best_columns = width, cols
        width = max(160, best_width)
        new_size = [width, round(width * TILE_SIZE[1] / TILE_SIZE[0])]
        if new_size == tile_size and best_columns == layout_columns[0]:
            return
        tile_size[:] = new_size
        layout_columns[0] = best_columns
        for index, (tile, image_frame, progress_bar, progress_label) in enumerate(tile_parts):
            tile.grid(row=index // best_columns, column=index % best_columns)
            image_frame.config(width=width, height=new_size[1])
            progress_bar.config(length=width)
            progress_label.config(wraplength=width)

    canvas.bind("<Configure>", fit_tiles)

    def add_camera(ip, title, display):
        index = len(tiles)
        tile = tk.Frame(content, bg="#282828", padx=3, pady=3)
        tile.grid(row=index // layout_columns[0], column=index % layout_columns[0], sticky="nw",
                  padx=TILE_GAP // 2, pady=TILE_GAP // 2)
        tk.Label(tile, text=title, anchor="w", bg="#282828", fg="white").pack(fill="x")
        image_frame = tk.Frame(tile, width=tile_size[0], height=tile_size[1], bg="black")
        image_frame.pack()
        image_frame.pack_propagate(False)
        image_label = tk.Label(image_frame, text="Connecting...", bg="black", fg="white")
        image_label.pack(fill="both", expand=True)
        status_label = tk.Label(tile, text="Connecting", anchor="w", bg="#282828", fg="#ffbd6a")
        status_label.pack(fill="x")
        # slider and time left while a test run on this device reports its progress (hidden otherwise)
        progress_bar = ttk.Progressbar(tile, maximum=1000, length=tile_size[0])
        progress_label = tk.Label(tile, text="", anchor="w", justify="left", wraplength=tile_size[0],
                                  bg="#282828", fg="white")
        tiles[ip] = (image_label, status_label, progress_bar, progress_label)
        tile_parts.append((tile, image_frame, progress_bar, progress_label))
        if len(tile_parts) > 5:
            fit_tiles()
        print(f"Opening {title} ({ip})", flush=True)
        threading.Thread(target=run_camera, args=(ip, display), daemon=True).start()

    def poll_events():
        nonlocal fallback
        try:
            while True:
                event = events.get_nowait()
                if event[0] == "found":
                    add_camera(*event[1:])
                elif event[0] == "progress":
                    status_text.set(f"Scanned {event[1]}/{event[2]} addresses | {len(tiles)} cameras")
                elif event[0] == "done":
                    print(f"Search complete: {len(tiles)} cameras opened", flush=True)
                    status_text.set(f"{len(tiles)} cameras")
                    if not tiles:
                        from tkinter import messagebox
                        status_text.set("No cameras found - wrong Wi-Fi network selected?")
                        messagebox.showwarning(
                            "STATUS AUTO TESTS",
                            "No cameras were found.\n\n"
                            "The correct Wi-Fi network is probably not selected.\n"
                            f"Connect this computer to the network of the digital boxes "
                            f"(currently searched: {base_ip}.1-255) and try again.",
                            parent=root)
                        fallback = True
                        stop_event.set()
                        root.destroy()
                        return
                elif event[0] == "camera_error":
                    if event[1] in tiles:
                        tiles[event[1]][1].config(text="Camera error", fg="#ffbd6a")
                    print(f"Camera {event[1]} error: {event[2]}", flush=True)
                elif event[0] == "scan_error":
                    status_text.set(f"Search failed: {event[1]}")
                    print(f"Search failed: {event[1]}", flush=True)
        except queue.Empty:
            pass
        with frame_lock:
            pending = frames.copy()
            frames.clear()
        for ip, (data, label, ok, progress) in pending.items():
            if ip in tiles:
                image_label, status_label, progress_bar, progress_label = tiles[ip]
                photo = tk.PhotoImage(data=data, format="png")
                image_label.config(image=photo, text="")
                image_label.image = photo
                status_label.config(text=label or "Unknown", fg="#84d89a" if ok else "#ffbd6a")
                if progress:
                    progress_bar["value"] = progress.pct
                    progress_label.config(text=progress_text(progress)
                                          + (f"\n{progress.name}" if progress.name else ""))
                    if not progress_bar.winfo_ismapped():
                        progress_bar.pack(fill="x")
                        progress_label.pack(fill="x")
                elif progress_bar.winfo_ismapped():
                    progress_bar.pack_forget()
                    progress_label.pack_forget()
        root.after(100, poll_events)

    def close():
        stop_event.set()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.bind("<KeyPress-q>", lambda event: close())
    root.after(100, poll_events)
    threading.Thread(target=scan, daemon=True).start()
    try:
        root.mainloop()
    except KeyboardInterrupt:
        close()
    finally:
        stop_event.set()
    if fallback:
        launcher.main(["--config", args.config] if args.config else [])

def display_for_model(name, config=None):
    """Display calibration of `name` (case-insensitive); exits with a clear message when impossible."""
    path = Path(config) if config else find_config()
    if path is None or not path.is_file():
        sys.exit("configuration.json not found: use --config FILE or set " + CONFIG_ENV)
    models = device_models(load_config(path))
    by_lower = {m.lower(): m for m in models}
    if name.lower() not in by_lower:
        sys.exit(f"Unknown model '{name}'. Available: {', '.join(models)}")
    return by_lower[name.lower()], models[by_lower[name.lower()]]

def cli(argv=None):
    args = parse_args(argv)
    ensure_display()
    if args.ip is None:
        auto_watch(args)
    else:
        model, display = (display_for_model(args.model, args.config) if args.model else (None, None))
        size = parse_position(args.size)
        if size and (size[0] <= 0 or size[1] <= 0):
            sys.exit("--size must contain two positive whole numbers")
        main(args.ip, args.port, args.interval, passive=args.passive, display=display,
             title=args.title or model, position=parse_position(args.pos), size=size)


if __name__ == "__main__":
    cli()
