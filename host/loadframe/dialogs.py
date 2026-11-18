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
            environment = os.environ.copy()
            # The system GTK dialog uses the system schema set, not a bundled one.
            environment.pop("GSETTINGS_SCHEMA_DIR", None)
            result = subprocess.run(command, capture_output=True, text=True, timeout=180,
                                    env=environment, check=False)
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
