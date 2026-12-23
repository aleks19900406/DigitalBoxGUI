"""Watcher launcher: finds the RPi over SSH (the same way as OvenDeviceConnect), lets you pick the
device and then shows only that device's display (calibration from OvenDeviceConnect's
configuration.json). The watcher itself is in watcher_rpi_camera.py.

Usage: python watcher_gui.py [--config FILE]
When the window opens it searches the network for RPi right away (ping + SSH login as pi, like
OvenDeviceConnect). The SSH password is preset to the default; type another one into the window
or set RPI_SSH_PASSWORD.
"""
import argparse
import importlib.util
import ipaddress
import json
import os
import platform
import queue
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__:
    from . import watcher_rpi_camera as w
    from .local_settings import load_rpi_password
    from .paths import watcher_command
else:
    import watcher_rpi_camera as w
    from local_settings import load_rpi_password
    from paths import watcher_command

SSH_USER = "pi"
DEFAULT_SSH_PASSWORD = load_rpi_password()  # from local_settings.json / $DIGITAL_BOX_PASSWORD, never from the code
DEVICES_FILE = Path(__file__).with_name("watcher_devices.json")  # RPi name -> device, remembered answers
_DEFAULT_SCAN_CONFIG = {
    'ranges': [
        {'prefix': '192.168.', 'base_ip': None, 'start': 10, 'end': 30},
        {'prefix': '10.0.', 'base_ip': '10.0.10', 'start': 100, 'end': 130},
    ],
    'default': {'base_ip': None, 'start': 1, 'end': 254},
    'all': {'base_ip': None, 'start': 10, 'end': 200},
}
# the model is recognised from the RPi's host name, e.g. "craftg-12" -> CraftG
_HOSTNAME_MODELS = (("craftg", "CraftG"), ("craftf", "CraftF"), ("elements", "Elements"),
                    ("hi7", "Hi7"), ("g800", "G800"))


# ---------------------------------------------------------------- RPi discovery (same as OvenDeviceConnect)
def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(('8.8.8.8', 80))
        return s.getsockname()[0]
    except OSError:
        return '127.0.0.1'
    finally:
        s.close()

def get_scan_config(ip, scan_config=None, all_ip=False):
    """(base_ip, start, end) to scan: the range of configuration.json whose prefix matches our own IP."""
    first_three = '.'.join(ip.split('.')[:3])
    config = scan_config or _DEFAULT_SCAN_CONFIG
    if all_ip:
        selected_range = config.get('all', _DEFAULT_SCAN_CONFIG['all'])
    else:
        matching_ranges = [item for item in config.get('ranges', []) if ip.startswith(str(item.get('prefix', '')))]
        selected_range = (max(matching_ranges, key=lambda item: len(str(item.get('prefix', ''))))
                          if matching_ranges else config.get('default', _DEFAULT_SCAN_CONFIG['default']))
    base_ip = selected_range.get('base_ip') or first_three
    start, end = int(selected_range['start']), int(selected_range['end'])
    if start > end:
        raise ValueError('IP scan start must not exceed end')
    return base_ip, start, end

def ping(ip):
    param = '-n' if platform.system().lower() == 'windows' else '-c'
    timeout = ['-w', '500'] if param == '-n' else ['-W', '1']
    return subprocess.call(['ping', param, '1', *timeout, ip],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0

def get_rpi_hostname(ip, password):
    """Host name of the RPi at `ip` (SSH login as pi), None when it is not an RPi we can log in to."""
    import paramiko
    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        ssh.connect(ip, username=SSH_USER, password=password, timeout=2)
        _, stdout, _ = ssh.exec_command('hostname')
        return stdout.read().decode().strip()
    except Exception:
        return None
    finally:
        ssh.close()

def get_rpi_hostname_retry(ip, password, attempts=4, stop_event=None):
    """get_rpi_hostname, tried again when the SSH login fails once (an RPi that is busy answers late)."""
    for attempt in range(attempts):
        hostname = get_rpi_hostname(ip, password)
        if hostname:
            return hostname
        if attempt < attempts - 1:
            if stop_event is None:
                time.sleep(1)
            elif stop_event.wait(1):
                break
    return None

def scan_rpi(base_ip, start, end, password, on_found, on_done):
    """Ping every address in the range and try an SSH login on those that answer."""
    def check(i):
        ip = f'{base_ip}.{i}'
        if ping(ip):
            hostname = get_rpi_hostname(ip, password)
            if hostname:
                on_found(ip, hostname)
    with ThreadPoolExecutor(max_workers=32) as pool:
        list(pool.map(check, range(start, end + 1)))
    on_done()

def detect_model(hostname, models):
    """Model of the device from the RPi host name; None when unknown or not in the configuration."""
    hostname = (hostname or '').lower()
    for key, name in _HOSTNAME_MODELS:
        if key in hostname:
            return name if name in models else None
    return None


# ---------------------------------------------------------------- window
class Launcher:
    def __init__(self, root, config_path=None, spawn=None, autoscan=True, devices_file=None):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.root = root
        self.spawn = spawn or self._spawn  # spawn(cmd, errors_file) -> process; replaceable for tests
        self.procs = []  # the watchers started from this window
        self.config_path = None
        self.devices_file = Path(devices_file) if devices_file else DEVICES_FILE
        self.remembered = self._load_remembered()
        self.models = {}
        self.ip_scan = {}
        self.found = {}  # hostname -> {"ip", "hostname"}
        self.scanning = False
        self._events = queue.Queue()  # what the scan thread reports; Tk is only touched by this thread

        root.title("Watcher - select RPi")
        pad = {"padx": 8, "pady": 4}
        self.config_var = tk.StringVar()
        self.password_var = tk.StringVar(value=os.environ.get("RPI_SSH_PASSWORD", DEFAULT_SSH_PASSWORD))
        self.ip_var = tk.StringVar()
        self.only_display_var = tk.BooleanVar(value=True)
        self.passive_var = tk.BooleanVar(value=False)
        self.status_var = tk.StringVar()

        tk.Label(root, text="Configuration:").grid(row=0, column=0, sticky="e", **pad)
        tk.Label(root, textvariable=self.config_var, anchor="w", justify="left", wraplength=340,
                 fg="#555555").grid(row=0, column=1, sticky="we", **pad)
        tk.Button(root, text="Browse...", command=self.browse_config).grid(row=0, column=2, **pad)

        tk.Label(root, text="SSH password:").grid(row=1, column=0, sticky="e", **pad)
        tk.Entry(root, textvariable=self.password_var, show="*").grid(row=1, column=1, sticky="we", **pad)

        tk.Label(root, text="RPi (ip):").grid(row=2, column=0, sticky="e", **pad)
        self.ip_box = ttk.Combobox(root, textvariable=self.ip_var)
        self.ip_box.grid(row=2, column=1, sticky="we", **pad)
        self.ip_box.bind("<<ComboboxSelected>>", self.ip_selected)
        self.ip_box.bind("<KeyRelease>", lambda e: self.update_watch_button())
        buttons = tk.Frame(root)
        buttons.grid(row=2, column=2, **pad)
        self.scan_btn = tk.Button(buttons, text="Scan IP", command=self.start_scan)
        self.scan_btn.pack(side="left", padx=2)
        self.scan_all_btn = tk.Button(buttons, text="Scan all", command=lambda: self.start_scan(True))
        self.scan_all_btn.pack(side="left", padx=2)

        tk.Label(root, textvariable=self.status_var, anchor="w", justify="left", wraplength=500).grid(
            row=3, column=0, columnspan=3, sticky="we", **pad)

        # the window is as big as its content (no fixed size) so nothing is cut off
        tk.Checkbutton(root, text="Show only the display", variable=self.only_display_var).grid(
            row=4, column=0, columnspan=3, sticky="w", **pad)
        tk.Checkbutton(root, text="Passive (never start the camera)", variable=self.passive_var).grid(
            row=5, column=0, columnspan=3, sticky="w", **pad)
        actions = tk.Frame(root)  # the buttons are created inside it: a frame made later would cover them
        actions.grid(row=6, column=0, columnspan=3, pady=8)
        self.watch_btn = tk.Button(actions, text="Watch", command=self.watch, state="disabled", width=16)
        self.watch_btn.pack(side="left", padx=6)
        self.watch_all_btn = tk.Button(actions, text="Watch all found", command=self.watch_all,
                                       state="disabled", width=16)
        self.watch_all_btn.pack(side="left", padx=6)

        tk.Label(root, text="Watching:").grid(row=7, column=0, sticky="ne", **pad)
        self.running_box = tk.Listbox(root, height=4, exportselection=False, selectmode="extended")
        self.running_box.grid(row=7, column=1, sticky="we", **pad)
        stop_row = tk.Frame(root)
        stop_row.grid(row=7, column=2, sticky="n", **pad)
        tk.Button(stop_row, text="Stop selected", command=self.stop_selected).pack(fill="x")
        tk.Button(stop_row, text="Stop all", command=self.stop_all).pack(fill="x", pady=2)
        root.columnconfigure(1, weight=1)
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.load_config(config_path or w.find_config())
        root.after(100, self._poll_events)
        root.after(1000, self._poll_procs)
        if autoscan and self.password_var.get():
            root.after(200, self.start_scan)
        else:
            self.status_var.set("Enter the SSH password and press Scan IP, or type the RPi's IP address.")
        root.update_idletasks()
        root.minsize(root.winfo_reqwidth(), root.winfo_reqheight())  # it cannot be made too small to use

    # --- configuration
    def load_config(self, path):
        if not path:
            self.config_var.set("configuration.json not found - press Browse")
            self.set_models({})
            return
        try:
            cfg = w.load_config(path)
            models = w.device_models(cfg)
        except (OSError, ValueError) as e:
            from tkinter import messagebox
            messagebox.showerror("Configuration", f"Cannot use {path}:\n{e}")
            return
        self.config_var.set(str(path))
        self.config_path = Path(path)
        self.ip_scan = cfg.get("network", {}).get("ip_scan", {})
        self.set_models(models)

    def set_models(self, models):
        self.models = models
        self.update_watch_button()

    def browse_config(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="configuration.json", filetypes=[("JSON", "*.json")])
        if path:
            self.load_config(Path(path))

    # --- searching for the RPi
    def start_scan(self, all_ip=False):
        import threading
        from tkinter import messagebox
        if self.scanning:
            return
        if importlib.util.find_spec("paramiko") is None:
            messagebox.showwarning("Scan", "The scan needs paramiko (pip install paramiko).\n"
                                           "You can still type the RPi's IP address.")
            return
        password = self.password_var.get()
        if not password:
            self.status_var.set("Enter the SSH password first.")
            return
        try:
            base_ip, start, end = get_scan_config(get_local_ip(), self.ip_scan or None, all_ip=all_ip)
        except (ValueError, KeyError) as e:
            messagebox.showerror("Scan", f"Bad ip_scan configuration: {e}")
            return
        self.scanning = True
        self.found.clear()
        self.ip_box["values"] = []
        self.scan_btn.config(state="disabled", text="Scanning...")
        self.scan_all_btn.config(state="disabled")
        self.status_var.set(f"Scanning {base_ip}.{start}-{end} ...")
        self.update_watch_button()
        threading.Thread(
            target=scan_rpi, daemon=True,
            args=(base_ip, start, end, password,
                  lambda ip, host: self._events.put(("found", ip, host)),
                  lambda: self._events.put(("done",))),
        ).start()

    def _poll_events(self):
        """Handle what the scan thread reported (it must not call Tk itself)."""
        try:
            while True:
                kind, *args = self._events.get_nowait()
                (self.add_found if kind == "found" else self.scan_finished)(*args)
        except queue.Empty:
            pass
        try:
            self.root.after(100, self._poll_events)
        except self.tk.TclError:
            pass  # the window is gone

    def add_found(self, ip, hostname):
        octet = int(ip.split('.')[-1])
        if hostname in self.found and int(self.found[hostname]['ip'].split('.')[-1]) <= octet:
            return
        self.found[hostname] = {'ip': ip, 'hostname': hostname}
        values = [f"{d['ip']} ({h})" for h, d in sorted(self.found.items(), key=lambda kv: int(kv[1]['ip'].split('.')[-1]))]
        self.ip_box["values"] = values
        if len(self.found) == 1:
            self.ip_var.set(values[0])
            self.ip_selected()

    def scan_finished(self):
        self.scanning = False
        self.scan_btn.config(state="normal", text="Scan IP")
        self.scan_all_btn.config(state="normal")
        found = f"Found {len(self.found)} RPi" + ("" if self.found else " - check the password and the network")
        text = self.device_text()
        self.status_var.set(f"{found} - {text}" if text else found)
        self.update_watch_button()

    def selected_ip(self):
        try:
            ip = self.ip_var.get().strip().split()[0]
            ipaddress.ip_address(ip)
            return ip
        except (IndexError, ValueError):
            return None

    # --- which device is the RPi watching? (decides the display calibration)
    def _load_remembered(self):
        try:
            return json.loads(self.devices_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _remember(self, name, model):
        self.remembered[name] = model
        try:
            self.devices_file.write_text(json.dumps(self.remembered, indent=2), encoding="utf-8")
        except OSError:
            pass  # not writable: the answer just is not remembered

    def device_from_hostname(self, hostname):
        """Device of an RPi: an answer remembered for that name, else the model named in the host name."""
        remembered = self.remembered.get(hostname)
        return remembered if remembered in self.models else detect_model(hostname, self.models)

    def hostname_of(self, ip):
        """Host name of the RPi at `ip`: from the scan, else asked from the RPi over SSH."""
        for hostname, data in self.found.items():
            if data['ip'] == ip:
                return hostname
        password = self.password_var.get()
        if password and importlib.util.find_spec("paramiko") is not None:
            self.status_var.set(f"Asking {ip} for its host name ...")
            self.root.update_idletasks()
            return get_rpi_hostname(ip, password)
        return None

    def device_for(self, ip):
        """Device of the RPi at `ip` (so which display calibration to use); asks only when it cannot be told."""
        hostname = self.hostname_of(ip)
        return self.device_from_hostname(hostname) or self.ask_device(hostname or ip)

    def ask_device(self, name):
        """The device cannot be told from the name: ask once and remember the answer for this RPi."""
        tk = self.tk
        if not self.models:
            return None
        chosen = []
        dlg = tk.Toplevel(self.root)
        dlg.title("Which device?")
        dlg.transient(self.root)
        tk.Label(dlg, text=f"The device of '{name}' cannot be told from its name.\n"
                           "Which one is it? (remembered for this RPi)").pack(padx=14, pady=8)
        box = tk.Listbox(dlg, height=len(self.models), exportselection=False)
        for model in self.models:
            box.insert("end", model)
        box.selection_set(0)
        box.pack(padx=14)

        def accept(event=None):
            if box.curselection():
                chosen.append(box.get(box.curselection()[0]))
            dlg.destroy()
        box.bind("<Double-Button-1>", accept)
        row = tk.Frame(dlg)
        row.pack(pady=8)
        tk.Button(row, text="OK", width=8, command=accept).pack(side="left", padx=4)
        tk.Button(row, text="Cancel", width=8, command=dlg.destroy).pack(side="left", padx=4)
        try:
            dlg.grab_set()  # modal; some window managers refuse until the window is shown
        except tk.TclError:
            pass
        self.root.wait_window(dlg)
        if chosen:
            self._remember(name, chosen[0])
            return chosen[0]
        return None

    def device_text(self):
        """Which device the selected RPi is (empty when no scanned RPi is selected)."""
        ip = self.selected_ip()
        hostname = next((h for h, d in self.found.items() if d['ip'] == ip), None)
        model = self.device_from_hostname(hostname)
        if model:
            return f"{hostname}: device {model}"
        if hostname:
            return f"{hostname}: device not recognised from the name - you will be asked once"
        return ""

    def ip_selected(self, event=None):
        """A different RPi was chosen: say which device it is (its display calibration follows from that)."""
        text = self.device_text()
        if text:
            self.status_var.set(text)
        self.update_watch_button()

    def update_watch_button(self):
        idle = not self.scanning
        self.watch_btn.config(state="normal" if self.selected_ip() is not None and idle else "disabled")
        self.watch_all_btn.config(state="normal" if self.found and idle else "disabled")

    # --- watching: every RPi gets its own watcher process and window, so any number can run at once
    def launch(self, ip, hostname=None):
        """Start a watcher window for the RPi at `ip`. True when started."""
        from tkinter import messagebox
        if self._running(ip):
            self.status_var.set(f"{ip} is already being watched.")
            return False
        model = None
        if self.only_display_var.get():
            if not self.models or self.config_path is None:
                messagebox.showwarning("Configuration", "No device configuration loaded (configuration.json): "
                                                        "press Browse, or untick 'Show only the display'.")
                return False
            model = self.device_for(ip)
            if model is None:  # the question was cancelled
                self.status_var.set("Device not chosen - nothing started.")
                return False
        hostname = hostname or next((h for h, d in self.found.items() if d['ip'] == ip), None)
        title = " - ".join(part for part in (model or "Watcher", hostname or ip) if part)
        size = w.start_size(self.models[model] if model else None)
        pos = self.place(size)
        command = watcher_command()
        if command is None:
            messagebox.showerror("Watcher", "Camera watcher not found.")
            return False
        cmd = [*command[0], ip, str(w.PORT), str(w.POLL_INTERVAL),
               "--title", title, "--pos", f"{pos[0]},{pos[1]}"]
        if model:
            cmd += ["--model", model, "--config", str(self.config_path)]
        if self.passive_var.get():
            cmd.append("--passive")
        errors = tempfile.TemporaryFile()  # what the watcher says if it cannot start
        try:
            proc = self.spawn(cmd, errors)
        except OSError as e:
            messagebox.showerror("Watcher", f"Cannot start the watcher: {e}")
            return False
        self.procs.append({"proc": proc, "ip": ip, "title": title, "size": size, "pos": pos, "errors": errors})
        self.refresh_running()
        self.status_var.set(f"Watching {title}")
        return True

    def watch(self):
        ip = self.selected_ip()
        if ip is not None:
            self.launch(ip)

    def watch_all(self):
        """One watcher window for every RPi the search found (the device of each follows from its name)."""
        from tkinter import messagebox
        if self.only_display_var.get() and (not self.models or self.config_path is None):
            messagebox.showwarning("Configuration", "No device configuration loaded (configuration.json): "
                                                    "press Browse, or untick 'Show only the display'.")
            return
        for hostname, data in sorted(self.found.items(), key=lambda kv: int(kv[1]['ip'].split('.')[-1])):
            if not self._running(data['ip']):
                self.launch(data['ip'], hostname)

    @staticmethod
    def _spawn(cmd, errors):
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=errors)

    def _running(self, ip):
        return any(p["ip"] == ip and p["proc"].poll() is None for p in self.procs)

    def place(self, size):
        """Top-left corner for a new window: below the ones already open, then in the next column,
        so the windows do not cover each other."""
        gap, title_bar = 50, 40
        w_, h_ = size[0] + gap, size[1] + title_bar
        screen_w, screen_h = self.root.winfo_screenwidth(), self.root.winfo_screenheight() - 80
        taken = [(p["pos"][0], p["pos"][1], p["size"][0] + gap, p["size"][1] + title_bar)
                 for p in self.procs if p["proc"].poll() is None]
        x = gap
        while x + w_ <= screen_w:
            y = gap
            for tx, ty, tw, th in sorted((t for t in taken if abs(t[0] - x) < w_), key=lambda t: t[1]):
                if y + h_ <= ty:
                    break  # fits in the free space above this window
                y = max(y, ty + th)
            if y + h_ <= screen_h:
                return x, y
            x += w_
        n = len(taken) * 30  # the screen is full: cascade
        return gap + n, gap + n

    def refresh_running(self):
        self.running_box.delete(0, "end")
        for p in self.procs:
            self.running_box.insert("end", p["title"])

    def _poll_procs(self):
        """Forget watchers whose window was closed; tell why one could not start."""
        from tkinter import messagebox
        for p in list(self.procs):
            code = p["proc"].poll()
            if code is None:
                continue
            self.procs.remove(p)
            if code != 0 and not p.get("stopped"):  # a watcher that we stopped ourselves is not an error
                p["errors"].seek(0)
                text = p["errors"].read().decode("utf-8", "replace").strip()
                messagebox.showerror("Watcher", f"{p['title']} stopped ({code}):\n{text.splitlines()[-1] if text else ''}")
            p["errors"].close()
            self.refresh_running()
        try:
            self.root.after(1000, self._poll_procs)
        except self.tk.TclError:
            pass  # the window is gone

    def stop_selected(self):
        for index in reversed(self.running_box.curselection()):
            self._stop(self.procs[index])

    def stop_all(self):
        for p in list(self.procs):
            self._stop(p)

    @staticmethod
    def _stop(p):
        if p["proc"].poll() is None:
            p["stopped"] = True
            p["proc"].terminate()

    def close(self):
        """Closing the launcher closes the watcher windows that it started."""
        self.stop_all()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Select an RPi and watch the display of its device.")
    parser.add_argument("--config", help="configuration.json of OvenDeviceConnect")
    args = parser.parse_args(argv)
    try:
        import tkinter as tk
    except ImportError:
        sys.exit("tkinter is missing (Linux: sudo apt install python3-tk)")
    if args.config and not Path(args.config).is_file():
        sys.exit(f"configuration.json not found: {args.config}")
    w.ensure_display()
    root = tk.Tk()
    Launcher(root, Path(args.config) if args.config else None)
    root.mainloop()


if __name__ == "__main__":
    main()
