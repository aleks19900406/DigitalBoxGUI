"""Exercise selective updates (BOX_GUI, OvenDeviceConnect, update) with real, local Git repositories."""

import base64
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication
from src import simple_update
from update import update_repository


class UpdateTests(unittest.TestCase):
    def git(self, directory, *arguments):
        result = subprocess.run(
            ["git", "-C", str(directory), "-c", "user.name=Update Test", "-c", "user.email=update@example.invalid", *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if result.returncode:
            self.fail(result.stderr)
        return result.stdout.strip()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="update test ")
        self.addCleanup(self.temporary.cleanup)
        root = Path(self.temporary.name)
        self.remote = root / "remote.git"
        self.author = root / "author"
        self.local = root / "local"
        self.remote.mkdir()
        self.git(self.remote, "init", "--bare")
        self.git(root, "clone", str(self.remote), str(self.author))
        self.write(self.author, {
            "BOX_GUI.exe": "old gui", "update.exe": "old update",
            "OvenDeviceConnect/dist/OvenDeviceConnect.exe": "old oven",
            "code.py": "old code", "updater_notes.txt": "old notes",
            "data/value.txt": "old data", "config_file/settings.json": "old config",
        })
        self.git(self.author, "add", ".")
        self.git(self.author, "commit", "-m", "initial")
        self.git(self.author, "push", "-u", "origin", "HEAD")
        self.git(root, "clone", str(self.remote), str(self.local))

    def write(self, directory, files):
        for name, text in files.items():
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def read(self, name):
        return (self.local / name).read_text(encoding="utf-8")

    def publish_update(self):
        self.write(self.author, {
            "BOX_GUI.exe": "new gui", "update.exe": "new update",
            "OvenDeviceConnect/dist/OvenDeviceConnect.exe": "new oven",
            "OvenDeviceConnect/dist/new.dll": "new dll",
            "code.py": "new code", "updater_notes.txt": "new notes",
            "data/value.txt": "remote data", "config_file/settings.json": "remote config",
        })
        self.git(self.author, "add", ".")
        self.git(self.author, "commit", "-m", "update")
        self.git(self.author, "push")

    def test_only_selected_items_are_updated(self):
        self.write(self.local, {"data/value.txt": "local data", "BOX_GUI.exe": "local gui", "code.py": "local code"})
        self.publish_update()
        update_repository(self.local)
        self.assertEqual(self.read("BOX_GUI.exe"), "new gui")
        self.assertEqual(self.read("update.exe"), "new update")
        self.assertEqual(self.read("OvenDeviceConnect/dist/OvenDeviceConnect.exe"), "new oven")
        self.assertEqual(self.read("OvenDeviceConnect/dist/new.dll"), "new dll")
        self.assertEqual(self.read("code.py"), "local code")
        self.assertEqual(self.read("updater_notes.txt"), "old notes")
        self.assertEqual(self.read("data/value.txt"), "local data")
        self.assertEqual(self.read("config_file/settings.json"), "old config")
        update_repository(self.local)
        self.assertEqual(self.read("BOX_GUI.exe"), "new gui")

    def test_update_from_subdirectory(self):
        self.write(self.author, {"app/BOX_GUI.exe": "old gui", "app/code.py": "old code"})
        self.git(self.author, "add", ".")
        self.git(self.author, "commit", "-m", "app")
        self.git(self.author, "push")
        self.git(self.local, "pull")
        self.write(self.author, {"app/BOX_GUI.exe": "new gui", "app/code.py": "new code"})
        self.publish_update()
        update_repository(self.local / "app")
        self.assertEqual(self.read("app/BOX_GUI.exe"), "new gui")
        self.assertEqual(self.read("app/code.py"), "old code")
        self.assertEqual(self.read("BOX_GUI.exe"), "old gui")

    def test_unavailable_remote_changes_nothing(self):
        original_head = self.git(self.local, "rev-parse", "HEAD")
        self.git(self.local, "remote", "set-url", "origin", str(self.local.parent / "missing.git"))
        with self.assertRaises(RuntimeError):
            update_repository(self.local)
        self.assertEqual(self.read("BOX_GUI.exe"), "old gui")
        self.assertEqual(self.git(self.local, "rev-parse", "HEAD"), original_head)


class GithubUpdateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_download_does_not_block_event_loop(self):
        release = threading.Event()
        loop = QEventLoop()
        ticks = []

        def download(url, executable, progress):
            return release.wait(2)

        with patch.object(simple_update, "download_and_update", side_effect=download):
            worker = simple_update.DownloadUpdateThread("url", None, Path("app.exe"))
            worker.finished.connect(loop.quit)
            QTimer.singleShot(20, lambda: (ticks.append(True), release.set()))
            worker.start()
            loop.exec()
            self.assertTrue(worker.success)
            self.assertTrue(ticks)

    def test_failed_replacement_restores_original(self):
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "app.exe"
            executable.write_bytes(b"old")
            response = unittest.mock.Mock(headers={"content-length": "3"}, status_code=200)
            response.iter_content.return_value = [b"new"]
            original_rename = Path.rename

            def rename(path, destination):
                if path.name == ".update_temp.exe":
                    raise OSError("replacement failed")
                return original_rename(path, destination)

            with patch.object(simple_update.requests, "get", return_value=response), patch.object(Path, "rename", rename):
                self.assertFalse(simple_update.download_and_update("url", executable))
            self.assertEqual(executable.read_bytes(), b"old")

    def test_release_notes_skip_files_section(self):
        body = (
            "Digital Box GUI 5.5.1\r\n\r\nPopravki posodabljanja\r\n"
            "- Prenos poteka v ozadju; prikazan je napredek.\r\n"
            "- Posodobitev prek gumba Update zdaj deluje:\r\n  - dodan uvoz `sys`;\r\n  zaprejo se okna.\r\n"
            "* Naslov okna kaže različico.\r\n\r\nDatoteke\r\n"
            "- DigitalBoxGUI.exe: uporablja jo gumb Update\r\n"
        )
        self.assertEqual(simple_update.release_notes(body), [
            "Prenos poteka v ozadju; prikazan je napredek.",
            "Posodobitev prek gumba Update zdaj deluje:",
            "dodan uvoz `sys`; zaprejo se okna.",
            "Naslov okna kaže različico.",
        ])
        self.assertEqual(simple_update.release_notes(None), [])

    def test_installer_waits_for_current_process(self):
        executable = Path("C:/Program Files/DigitalBoxGUI/DigitalBoxGUI.exe")
        with patch.object(simple_update.subprocess, "Popen") as launch:
            simple_update.schedule_update_restart(executable, executable.parent / ".update_installer.exe")
        command = base64.b64decode(launch.call_args.args[0][-1]).decode("utf-16le")
        self.assertIn("Wait-Process -Id", command)
        self.assertIn("-Wait -PassThru", command)
        self.assertIn("/S /D=", command)
        self.assertIn(str(executable), command)
        self.assertEqual(launch.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")


if __name__ == "__main__":
    unittest.main()