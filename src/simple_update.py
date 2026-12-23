"""Simple GitHub update checker - replaces old GitLab update."""

from PyQt6.QtWidgets import QMessageBox, QProgressDialog
from PyQt6.QtCore import QThread, pyqtSignal, Qt
from pathlib import Path
import base64
import os
import subprocess
import sys

try:
    import requests
    from packaging import version
except ImportError:
    requests = None
    version = None


FILES_HEADINGS = ("datoteke", "files", "assets")
MAX_NOTES = 15


def release_notes(body: str) -> list:
    """Bullet points of the release description, without the section that lists the attached files."""
    notes = []
    in_files = False
    for line in (body or "").splitlines():
        text = line.strip()
        if not text:
            continue
        if text[:2] in ("- ", "* "):
            if not in_files:
                notes.append(text[2:].strip())
        elif line[:1] in (" ", "\t"):
            if notes and not in_files:
                notes[-1] += " " + text
        else:
            in_files = text.lower().rstrip(":").startswith(FILES_HEADINGS)
    return notes[:MAX_NOTES]


class CheckUpdateThread(QThread):
    """Background thread to check for GitHub updates."""

    update_checked = pyqtSignal(dict)

    def __init__(self, current_version: str):
        super().__init__()
        self.current_version = current_version
        self.daemon = True

    def run(self):
        """Check GitHub for updates."""
        if requests is None or version is None:
            self.update_checked.emit({
                "has_update": False,
                "version": None,
                "error": "requests or packaging not installed",
            })
            return

        try:
            url = "https://api.github.com/repos/aleks19900406/DigitalBoxGUI/releases/latest"
            response = requests.get(url, timeout=5)
            response.raise_for_status()

            release = response.json()
            latest_tag = release.get("tag_name", "").lstrip("v")

            try:
                has_update = version.parse(latest_tag) > version.parse(self.current_version)
            except Exception:
                has_update = False

            download_url = None
            installer_url = None
            for asset in release.get("assets", []):
                name = asset.get("name", "")
                if not name.lower().endswith(".exe"):
                    continue
                if "installer" in name.lower():
                    installer_url = installer_url or asset.get("browser_download_url")
                else:
                    download_url = download_url or asset.get("browser_download_url")

            self.update_checked.emit({
                "has_update": has_update,
                "version": latest_tag,
                "download_url": download_url,
                "installer_url": installer_url,
                "notes": release_notes(release.get("body")),
                "error": None,
            })

        except requests.HTTPError as e:
            if e.response is not None and e.response.status_code == 404:
                error = ("GitHub has no public release for this application (404).\n"
                         "The repository is private or no release has been published yet.")
            else:
                error = str(e)
            self.update_checked.emit({"has_update": False, "version": None, "error": error})
        except Exception as e:
            self.update_checked.emit({
                "has_update": False,
                "version": None,
                "error": str(e),
            })
        finally:
            self.quit()


class GitUpdateThread(QThread):
    """Updates a source installation (not the packaged exe): git pull in the application folder."""

    def __init__(self, folder: Path):
        super().__init__()
        self.folder = folder
        self.success = False
        self.message = ""

    def run(self):
        self.success, self.message = git_update(self.folder)


def git_update(folder: Path, timeout: int = 180):
    """(success, message): the application folder is a git checkout that is brought to the newest version of its
    branch. Refuses (nothing is changed) when files of the program were edited here or the history diverged."""
    def git(*arguments):
        return subprocess.run(["git", "-C", str(folder), *arguments], capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    try:
        if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
            return False, "This installation is not a git checkout, so it cannot be updated automatically."
        changed = git("status", "--porcelain", "--untracked-files=no").stdout.strip()
        if changed:
            return False, "Program files were changed on this computer:\n" + changed[:400]
        result = git("pull", "--ff-only", "--tags")
        output = (result.stdout + result.stderr).strip()
        if result.returncode != 0:
            return False, output[-600:] or "git pull failed"
        return True, output[-600:]
    except FileNotFoundError:
        return False, "git is not installed on this computer."
    except (OSError, subprocess.SubprocessError) as error:
        return False, str(error)


def restart_source_application(folder: Path):
    """Start the application again after this process has ended (so the single-instance lock is free)."""
    code = ("import subprocess, sys, time; time.sleep(3); "
            "subprocess.Popen([sys.executable, '-m', 'src.main'], cwd=sys.argv[1])")
    kwargs = {"start_new_session": True} if os.name != "nt" else {
        "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)}
    subprocess.Popen([sys.executable, "-c", code, str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, **kwargs)


class DownloadUpdateThread(QThread):
    progress = pyqtSignal(object, object)

    def __init__(self, download_url, installer_url, current_exe):
        super().__init__()
        self.download_url = download_url
        self.installer_url = installer_url
        self.current_exe = current_exe
        self.success = False

    def run(self):
        if self.download_url:
            self.success = download_and_update(self.download_url, self.current_exe, self.progress.emit)
        else:
            self.success = download_installer(self.installer_url, self.current_exe, self.progress.emit)


def check_github_updates(parent_window, current_version: str = "5.6.0") -> bool:
    """Check GitHub for updates and show dialog."""
    if requests is None or version is None:
        QMessageBox.warning(
            parent_window,
            "Dependencies Missing",
            "requests or packaging library not installed.\n"
            "Run: pip install requests packaging"
        )
        return False

    progress = QProgressDialog("Checking for updates...", None, 0, 0, parent_window)
    progress.setWindowModality(Qt.WindowModality.WindowModal)
    progress.show()

    check_thread = CheckUpdateThread(current_version)
    parent_window._update_check_thread = check_thread

    def on_update_checked(result):
        progress.close()

        try:
            check_thread.quit()
            check_thread.wait()
        except:
            pass

        if result.get("error"):
            QMessageBox.warning(
                parent_window,
                "Update Check Failed",
                f"Could not check for updates:\n{result['error']}"
            )
            return

        if not result.get("has_update"):
            new_version = result.get("version", "unknown")
            QMessageBox.information(
                parent_window,
                "No Updates Available",
                f"You are using the latest version.\n"
                f"Current: {current_version}\n"
                f"Latest: {new_version}"
            )
            return

        new_version = result.get("version", "unknown")
        notes = result.get("notes") or []
        changes = "What is new:\n" + "\n".join(f"- {note}" for note in notes) + "\n\n" if notes else ""
        reply = QMessageBox.question(
            parent_window,
            "Update Available",
            f"A new version is available!\n\n"
            f"Current: {current_version}\n"
            f"Latest: {new_version}\n\n"
            f"{changes}"
            f"Update now?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            parent_window.perform_github_update(result)

    check_thread.update_checked.connect(on_update_checked)
    check_thread.start()

    return True


def download_installer(installer_url: str, current_exe: Path, progress=None) -> bool:
    """Download the NSIS installer to the application folder."""
    if requests is None:
        return False

    try:
        installer_path = current_exe.parent / ".update_installer.exe"
        response = requests.get(installer_url, stream=True, timeout=30)
        response.raise_for_status()
        total_size = int(response.headers.get("content-length", 0))
        downloaded = 0
        last_reported = 0
        with open(installer_path, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress and (downloaded - last_reported >= 1024 * 1024 or downloaded == total_size):
                        progress(downloaded, total_size)
                        last_reported = downloaded
        if total_size and downloaded != total_size:
            raise OSError("Incomplete installer download")
        return True
    except Exception as e:
        print(f"Installer update failed: {e}")
        return False


def schedule_update_restart(current_exe: Path, installer_path=None):
    def quote(value):
        return "'" + str(value).replace("'", "''") + "'"

    command = f"Wait-Process -Id {os.getpid()} -ErrorAction SilentlyContinue; "
    if installer_path is not None:
        command += (
            f"$installer = {quote(installer_path)}; "
            f"$arguments = '/S /D=' + {quote(current_exe.parent)}; "
            "$process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru; "
            "if ($process.ExitCode -ne 0) { "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.MessageBox]::Show('Update installation failed. Please run the installer manually.') } "
            "else { Remove-Item -LiteralPath $installer -ErrorAction SilentlyContinue }; "
        )
    command += f"Start-Process -FilePath {quote(current_exe)}"
    encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
    # without this the new exe reuses the temp folder of this exiting process and fails to import modules
    environment = os.environ.copy()
    environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
        env=environment,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def download_and_update(download_url: str, current_exe: Path, progress=None) -> bool:
    """Download new version and prepare update."""
    if requests is None:
        return False

    import logging
    logger = logging.getLogger(__name__)

    try:
        logger.info(f"DOWNLOAD: Starting download from {download_url}")
        temp_path = current_exe.parent / ".update_temp.exe"

        response = requests.get(download_url, stream=True, timeout=30)
        response.raise_for_status()
        logger.info(f"DOWNLOAD: Response status: {response.status_code}")

        # Download with progress
        total_size = int(response.headers.get('content-length', 0))
        logger.info(f"DOWNLOAD: File size: {total_size / (1024*1024):.2f} MB")

        with open(temp_path, "wb") as f:
            downloaded = 0
            last_reported = 0
            for chunk in response.iter_content(chunk_size=8192):
                if chunk:
                    f.write(chunk)
                    downloaded += len(chunk)
                    if progress and (downloaded - last_reported >= 1024 * 1024 or downloaded == total_size):
                        progress(downloaded, total_size)
                        last_reported = downloaded

        if total_size and downloaded != total_size:
            raise OSError("Incomplete update download")

        logger.info(f"DOWNLOAD: Downloaded to {temp_path}")
        logger.info(f"DOWNLOAD: Temp file size: {temp_path.stat().st_size / (1024*1024):.2f} MB")

        # Backup old exe
        old_path = current_exe.parent / ".update_old.exe"
        logger.info(f"DOWNLOAD: Old exe path: {old_path}")

        if old_path.exists():
            logger.info(f"DOWNLOAD: Removing old backup")
            old_path.unlink()

        if current_exe.exists():
            logger.info(f"DOWNLOAD: Renaming current exe to backup")
            current_exe.rename(old_path)
            logger.info(f"DOWNLOAD: Renamed {current_exe} to {old_path}")
        else:
            logger.warning(f"DOWNLOAD: Current exe doesn't exist: {current_exe}")
            return False

        # Move new exe to current location
        logger.info(f"DOWNLOAD: Moving new exe from {temp_path} to {current_exe}")
        try:
            temp_path.rename(current_exe)
        except OSError:
            old_path.rename(current_exe)
            raise
        logger.info(f"DOWNLOAD: Successfully replaced exe")
        logger.info(f"DOWNLOAD: New exe size: {current_exe.stat().st_size / (1024*1024):.2f} MB")

        # Clean up old backup (the running exe stays locked until it exits)
        if old_path.exists():
            logger.info(f"DOWNLOAD: Removing old backup file")
            try:
                old_path.unlink()
            except OSError:
                pass

        logger.info(f"DOWNLOAD: Update preparation complete")
        return True

    except Exception as e:
        logger.error(f"DOWNLOAD: Update failed: {e}", exc_info=True)
        print(f"Update failed: {e}")
        return False
