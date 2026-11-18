#!/usr/bin/env python3
"""Launch the local control service and the single native LabVIEW operator window."""

from __future__ import annotations

import argparse
import ctypes
import ctypes.util
import fcntl
import html
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]


def private_directory(path: Path) -> Path:
    """Create an owner-only runtime directory without following a preexisting symlink."""
    if path.is_symlink():
        raise RuntimeError(f"Runtime directory must not be a symbolic link: {path}")
    path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.stat().st_uid != os.getuid():
        raise RuntimeError("The application runtime directory belongs to a different user")
    path.chmod(0o700)
    return path


def atomic_private(path: Path, contents: str) -> None:
    """Replace session/bootstrap material atomically with owner-only permissions."""
    descriptor, temporary = tempfile.mkstemp(prefix=path.name + ".", dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def show_error(message: str) -> None:
    """Show a startup error without requiring the operator to read a terminal."""
    print(message, file=sys.stderr)
    if os.environ.get("DISPLAY") and shutil.which("zenity"):
        subprocess.run(["zenity", "--error", "--title=Load Frame", "--text=" + message], check=False)


def native_windows() -> list[int] | None:
    """Find the native Load Frame top-level X11 window, including XWayland sessions."""
    library = ctypes.util.find_library("X11")
    if not library or not os.environ.get("DISPLAY"):
        return None
    x11 = ctypes.CDLL(library)
    x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
    x11.XOpenDisplay.restype = ctypes.c_void_p
    x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    x11.XDefaultRootWindow.restype = ctypes.c_ulong
    x11.XQueryTree.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
                              ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.POINTER(ctypes.c_ulong)),
                              ctypes.POINTER(ctypes.c_uint)]
    x11.XFetchName.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_char_p)]
    x11.XFree.argtypes = [ctypes.c_void_p]
    x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
    display = x11.XOpenDisplay(None)
    if not display:
        return None
    found: list[int] = []
    try:
        root, parent = ctypes.c_ulong(), ctypes.c_ulong()
        children, count = ctypes.POINTER(ctypes.c_ulong)(), ctypes.c_uint()
        if not x11.XQueryTree(display, x11.XDefaultRootWindow(display), ctypes.byref(root),
                             ctypes.byref(parent), ctypes.byref(children), ctypes.byref(count)):
            return []
        try:
            for window in children[:count.value]:
                name = ctypes.c_char_p()
                if x11.XFetchName(display, window, ctypes.byref(name)) and name.value:
                    title = name.value.decode("utf-8", errors="replace")
                    x11.XFree(name)
                    if title == "Load Frame" or title.startswith("Load Frame —"):
                        found.append(window)
        finally:
            if children:
                x11.XFree(children)
    finally:
        x11.XCloseDisplay(display)
    return found


def native_command() -> tuple[list[str], bool]:
    """Prefer a built native executable; otherwise open the validated run-on-open VI."""
    deployment_file = ROOT / "labview" / "deployment.json"
    if deployment_file.exists():
        deployment = json.loads(deployment_file.read_text())
        executable = ROOT / deployment["executable"]
        if executable.is_file() and os.access(executable, os.X_OK):
            return [str(executable)], True
    candidates = [ROOT / "build" / "labview" / "LoadFrame" / "LoadFrame",
                  ROOT / "labview" / "build" / "LoadFrame" / "LoadFrame"]
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return [str(candidate)], True
    application = Path(os.environ.get("LOADFRAME_LABVIEW", "/usr/local/natinst/LabVIEW-2026-64/labview"))
    vi = ROOT / "labview" / "LoadFrame.vi"
    if not application.exists() or not vi.exists():
        raise RuntimeError("LabVIEW or the Load Frame VI is missing. Ask the technician to install the application.")
    return [str(application), str(vi)], False


def stop_service(url: str, token: str, service: subprocess.Popen) -> None:
    """Ask the coordinator to stop/save before bounded process cleanup."""
    if service.poll() is not None:
        return
    try:
        request = urllib.request.Request(url.rstrip("/") + "/api/v1/command",
            data=b'{"action":"shutdown"}', headers={"Authorization": "Bearer " + token,
            "Content-Type": "application/json"}, method="POST")
        urllib.request.urlopen(request, timeout=12).close()
    except Exception:
        pass
    try:
        service.wait(timeout=15)
    except subprocess.TimeoutExpired:
        service.terminate()
        try:
            service.wait(timeout=3)
        except subprocess.TimeoutExpired:
            service.kill()
            service.wait(timeout=3)


def main() -> int:
    """Own the session service, native window, private bootstrap, and single-instance lock."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    parser.add_argument("--service-only", action="store_true", help="Technician testing: do not open LabVIEW")
    args = parser.parse_args()
    runtime_base = Path(os.environ.get("XDG_RUNTIME_DIR", tempfile.gettempdir()))
    runtime = private_directory(args.runtime_dir or runtime_base / f"loadframe-{os.getuid()}")
    lock = (runtime / "operator.lock").open("w")
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        show_error("Load Frame is already running. Return to the existing Load Frame window.")
        return 1
    state = args.state_dir or Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))) / "loadframe"
    state = private_directory(state)
    token = secrets.token_urlsafe(32)
    atomic_private(runtime / "token", token + "\n")
    ready = runtime / "service.json"
    ready.unlink(missing_ok=True)
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "host") + (os.pathsep + environment["PYTHONPATH"] if environment.get("PYTHONPATH") else "")
    environment["LOADFRAME_TOKEN"] = token
    command = [sys.executable, "-m", "loadframe.service", "--port", "0", "--ready-file", str(ready),
               "--token-file", str(runtime / "token"), "--data-dir", str(state), "--parent-pid", str(os.getpid())]
    if args.output_dir:
        command.extend(["--output-dir", str(args.output_dir)])
    service = None
    url = ""
    interrupted = False
    def interrupt(_number: int, _frame: object) -> None:
        """Route process interruption through the normal stop/save cleanup."""
        nonlocal interrupted
        interrupted = True
    signal.signal(signal.SIGTERM, interrupt)
    signal.signal(signal.SIGINT, interrupt)
    try:
        with (state / "startup.log").open("a", encoding="utf-8") as log:
            service = subprocess.Popen(command, cwd=ROOT, env=environment, stdin=subprocess.DEVNULL,
                                       stdout=log, stderr=subprocess.STDOUT)
            deadline = time.monotonic() + 15
            while not ready.exists():
                if interrupted or service.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError(f"The control service could not start. Technician details: {state / 'startup.log'}")
                time.sleep(0.05)
            details = json.loads(ready.read_text())
            url = details.get("url") or f"http://127.0.0.1:{details['port']}"
            if args.service_only:
                print(json.dumps({"url": url, "ready_file": str(ready)}), flush=True)
                while service.poll() is None and not interrupted:
                    time.sleep(0.2)
                return 0
            bootstrap = ROOT / "labview" / "bootstrap.html"
            target_url = url.rstrip("/") + "/?token=" + token
            atomic_private(bootstrap, '<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=' + html.escape(target_url, quote=True) + '"><title>Load Frame</title></head><body>Opening Load Frame…</body></html>\n')
            native_args, standalone = native_command()
            native = subprocess.Popen(native_args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
            window_seen, last_seen = False, time.monotonic()
            while service.poll() is None and not interrupted:
                if standalone and native.poll() is not None:
                    break
                windows = native_windows()
                if windows:
                    window_seen, last_seen = True, time.monotonic()
                elif window_seen and windows is not None and time.monotonic() - last_seen > 1:
                    break
                elif not window_seen and time.monotonic() - last_seen > 60:
                    raise RuntimeError("The Load Frame window did not open. Check the LabVIEW installation and startup log.")
                time.sleep(0.25)
            return 0
    except Exception as exc:
        show_error(str(exc))
        return 1
    finally:
        if service is not None:
            stop_service(url, token, service)
        ready.unlink(missing_ok=True)
        (runtime / "token").unlink(missing_ok=True)
        # Remove the session credential from the generated browser bootstrap.
        if not args.service_only:
            atomic_private(ROOT / "labview" / "bootstrap.html", '<!doctype html><title>Load Frame</title><p>Open Load Frame from its desktop launcher.</p>\n')
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
