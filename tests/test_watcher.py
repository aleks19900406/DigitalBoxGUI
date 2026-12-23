"""Camera launch modes must not require an external Python in frozen builds."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src import main, paths, watcher_gui, watcher_rpi_camera


class WatcherLaunchTests(unittest.TestCase):
    def test_frozen_watcher_uses_same_exe_without_python_or_script(self):
        with tempfile.TemporaryDirectory(prefix="camera app ") as directory:
            root = Path(directory)
            executable = str(root / "BOX_GUI.exe")
            with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", executable), patch.object(paths, "APPLICATION_ROOT", root), patch.dict(os.environ, {"PATH": "", "WATCHER_PYTHON": "missing-python.exe"}):
                command, cwd, _ = paths.watcher_command()
            self.assertEqual(command, [executable, "--camera-watcher"])
            self.assertEqual(cwd, str(root))

    def test_source_watcher_uses_current_interpreter(self):
        with patch.object(sys, "frozen", False, create=True):
            command, cwd, _ = paths.watcher_command()
        self.assertEqual(command, [sys.executable, str(paths.PROJECT_ROOT / "src" / paths.WATCHER_SCRIPT)])
        self.assertEqual(cwd, str(paths.PROJECT_ROOT / "src"))

    def test_watcher_dispatch_bypasses_main_gui(self):
        with patch.object(sys, "argv", ["BOX_GUI.exe", "--camera-watcher", "127.0.0.1", "--passive"]), patch.object(watcher_rpi_camera, "cli", return_value=0) as cli, patch.dict(sys.modules, {"src.launcher": None}):
            self.assertEqual(main.main(), 0)
        cli.assert_called_once_with(["127.0.0.1", "--passive"])

    def test_camera_cli_without_ip_starts_auto_watch(self):
        with patch.object(watcher_rpi_camera, "ensure_display"), patch.object(watcher_rpi_camera, "auto_watch") as auto_watch:
            watcher_rpi_camera.cli(["--passive"])
        self.assertIsNone(auto_watch.call_args.args[0].ip)
        self.assertTrue(auto_watch.call_args.args[0].passive)

    def test_launcher_child_uses_bundled_mode_and_preserves_arguments(self):
        window = MagicMock()
        window._running.return_value = False
        window.only_display_var.get.return_value = False
        window.passive_var.get.return_value = True
        window.found = {}
        window.place.return_value = (10, 20)
        with patch.object(sys, "frozen", True, create=True), patch.object(sys, "executable", "BOX_GUI.exe"):
            self.assertTrue(watcher_gui.Launcher.launch(window, "127.0.0.1"))
        command, errors = window.spawn.call_args.args
        self.addCleanup(errors.close)
        self.assertEqual(command[:3], ["BOX_GUI.exe", "--camera-watcher", "127.0.0.1"])
        self.assertIn("--passive", command)
        self.assertIn("10,20", command)


if __name__ == "__main__":
    unittest.main()
