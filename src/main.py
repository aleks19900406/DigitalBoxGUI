"""Application entry point: python -m src.main."""

import sys

if not __package__:
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def _preload_system_icu():
    # Conda envs ship their own icuuc.dll that shadows the Windows one pip's
    # PyQt6 links against, causing "DLL load failed while importing QtCore".
    if sys.platform != "win32":
        return
    import ctypes
    import os

    system_icu = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icuuc.dll")
    try:
        ctypes.WinDLL(system_icu)
    except OSError:
        pass


def main():
    if sys.argv[1:2] == ["--camera-watcher"]:
        if getattr(sys, "frozen", False) and sys.stderr is None:
            from src.paths import APPLICATION_ROOT

            log_dir = APPLICATION_ROOT / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            sys.stderr = open(log_dir / "watcher.log", "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = sys.stderr
        try:
            from src.watcher_rpi_camera import cli

            return cli(sys.argv[2:])
        except Exception:
            import traceback

            traceback.print_exc()
            return 1

    _preload_system_icu()
    from src.launcher import launch

    return launch()


if __name__ == "__main__":
    raise SystemExit(main())
