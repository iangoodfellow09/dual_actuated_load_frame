"""Operator-invoked native path selection, kept outside acquisition/stop tasks."""

from __future__ import annotations

from pathlib import Path
import os
import secrets
import shutil
import subprocess
import threading
from typing import Any

from .errors import ValidationError

_picker_lock = threading.Lock()


def native_dialog_environment() -> dict[str, str]:
    """Use system GTK libraries/data while preserving the user's desktop session."""
    environment = os.environ.copy()
    # Editors installed through Snap can export a complete private GTK stack.
    # Passing it to /usr/bin/zenity mixes incompatible schemas and glibc modules.
    for key in list(environment):
        if key.startswith(("GTK_", "GIO_", "GDK_PIXBUF_", "GSETTINGS_", "LD_")) or key == "LOCPATH":
            environment.pop(key)
    original = environment.get("XDG_DATA_DIRS_VSCODE_SNAP_ORIG")
    data_dirs = (original or environment.get("XDG_DATA_DIRS", "")).split(os.pathsep)
    data_dirs = [path for path in data_dirs if path and "/snap/" not in path]
    for path in ("/usr/local/share", "/usr/share"):
        if path not in data_dirs:
            data_dirs.append(path)
    environment["XDG_DATA_DIRS"] = os.pathsep.join(data_dirs)
    # The native LabVIEW window uses X11, including XWayland desktops. Keep its
    # picker on the same display so activation and keyboard focus behave alike.
    if environment.get("DISPLAY"):
        environment["GDK_BACKEND"] = "x11"
    return environment


def choose_path(jobs: dict[str, dict[str, Any]], request: dict[str, Any]) -> dict[str, str]:
    """Open a native chooser asynchronously after an explicit Browse button action."""
    kind = request.get("kind", "directory")
    if kind not in {"directory", "csv"}:
        raise ValidationError("Choose a results folder or a CSV filename")
    picker = shutil.which("zenity")
    if not picker:
        raise ValidationError("The native file chooser is unavailable. Enter the folder or filename in the field.")
    initial = request.get("initial_path", "")
    if not isinstance(initial, str) or "\x00" in initial or len(initial) > 4096:
        raise ValidationError("The initial path is invalid")
    if not _picker_lock.acquire(blocking=False):
        raise ValidationError("A file chooser is already open; finish or cancel it first")
    identity = secrets.token_hex(8)
    jobs[identity] = {"kind": "path_picker", "status": "working"}

    def select() -> None:
        """Wait for the desktop dialog without holding the coordinator operation lock."""
        try:
            command = [picker, "--file-selection", "--title=" +
                       ("Choose results folder" if kind == "directory" else "Choose a new CSV filename")]
            command.append("--directory" if kind == "directory" else "--save")
            if kind == "csv":
                command.extend(["--file-filter=CSV files | *.csv", "--file-filter=All files | *"])
            if initial:
                path = Path(initial).expanduser()
                filename = str(path)
                if kind == "directory" and path.is_dir():
                    filename += os.sep
                command.append("--filename=" + filename)
            result = subprocess.run(command, capture_output=True, text=True, timeout=180,
                                    env=native_dialog_environment(), check=False)
            if result.returncode == 1:
                jobs[identity] = {"kind": "path_picker", "status": "complete",
                                  "result": {"cancelled": True, "path": None}}
            elif result.returncode:
                jobs[identity] = {"kind": "path_picker", "status": "error",
                                  "error": "The file chooser could not open. Enter the path in the field."}
            else:
                selected = result.stdout.rstrip("\r\n")
                jobs[identity] = {"kind": "path_picker", "status": "complete",
                                  "result": {"cancelled": not bool(selected), "path": selected or None}}
        except subprocess.TimeoutExpired:
            jobs[identity] = {"kind": "path_picker", "status": "error",
                              "error": "File selection timed out; press Browse to try again."}
        except OSError:
            jobs[identity] = {"kind": "path_picker", "status": "error",
                              "error": "The file chooser could not start. Enter the path in the field."}
        finally:
            _picker_lock.release()

    threading.Thread(target=select, name="loadframe-path-picker", daemon=True).start()
    return {"job_id": identity}
