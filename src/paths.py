"""Project resource locations."""

import os
import shutil
import sys
from pathlib import Path

PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
APPLICATION_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else PROJECT_ROOT
EXECUTABLE_SUFFIX = ".exe" if os.name == "nt" else ""
# web page of a digital box (RPi) where its services (e.g. das_service) can be restarted after an error
SERVICES_DEFAULT_IP = "192.168.88.12"
SERVICES_PORT = 9001
OVEN_DEVICE_CONNECT_PATHS = (
	APPLICATION_ROOT / f"OvenDeviceConnect{EXECUTABLE_SUFFIX}",
	APPLICATION_ROOT.parent / "OvenDeviceConnect" / "dist" / f"OvenDeviceConnect{EXECUTABLE_SUFFIX}",
)


def update_command():
    """Command that starts the updater: the packaged update program, or update.py when running from source."""
    packaged = APPLICATION_ROOT / f"update{EXECUTABLE_SUFFIX}"
    if packaged.is_file():
        return [str(packaged)]
    return [sys.executable, str(APPLICATION_ROOT / "update.py")]

QT_DESIGNER = PROJECT_ROOT / "QT_designer"

WATCHER_SCRIPT = "watcher_rpi_camera.py"


def _python_interpreter():
    """Python that can run the watcher script. The packaged application has none of its own
    (sys.executable is the application), so WATCHER_PYTHON or the first Python on PATH is used."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    configured = os.environ.get("WATCHER_PYTHON")
    if configured and Path(configured).is_file():
        return [configured]
    for name in ("pythonw", "python"):
        found = shutil.which(name)
        if found:
            return [found]
    launcher = shutil.which("py")
    return [launcher, "-3"] if launcher else None


def watcher_command():
    """(command, working directory, what it runs) of the camera watcher, or None when it cannot be started.

    The script watcher_rpi_camera.py is preferred; the packaged watcher_rpi_camera.exe is only the fallback
    when there is no script or no Python to run it with."""
    scripts = (
        APPLICATION_ROOT / WATCHER_SCRIPT,
        APPLICATION_ROOT.parent / "src" / WATCHER_SCRIPT,
        PROJECT_ROOT / "src" / WATCHER_SCRIPT,
    )
    script = next((path for path in scripts if path.is_file()), None)
    python = _python_interpreter() if script else None
    if script and python:
        return [*python, str(script)], str(script.parent), script.name
    packaged = APPLICATION_ROOT / f"watcher_rpi_camera{EXECUTABLE_SUFFIX}"
    if packaged.is_file():
        return [str(packaged)], str(packaged.parent), packaged.name
    return None

BOX_MARKS_PATH = os.path.join("data","boxMarks")

BOX_DIGITAL_POT_PATH = os.path.join("data","digitalPotTable")

BOX_DIGITAL_DAC_PATH = os.path.join("data","dacTable")

IMAGES_PATH = os.path.join("data","images","system")

IMAGE_PATH_OTHER =os.path.join("data","images","other")

DATA_SAVE = os.path.join("data","saveData")

AUTO_TEST_PATH = os.path.join("data","autoTest")
