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
sys.path.insert(0, str(ROOT / "host"))

from loadframe.dialogs import native_dialog_environment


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
        subprocess.run(["zenity", "--error", "--title=Load Frame", "--text=" + message],
                       env=native_dialog_environment(), check=False)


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


def browser_debug_port(value: str) -> int:
    """Validate the optional technician-only browser diagnostics port."""
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Browser diagnostics port must be an integer") from exc
    if not 1024 <= port <= 65535:
        raise argparse.ArgumentTypeError("Browser diagnostics port must be between 1024 and 65535")
    return port


def browser_command(url: str, runtime: Path, executable: str | None = None,
                    debug_port: int | None = None) -> tuple[list[str], Path]:
    """Own an isolated browser window so closing it stops/saves the service.

    The portable Linux distribution uses this same operator interface without
    needing LabVIEW or a machine-specific compiled bootstrap path.
    """
    browser = executable or next((found for name in ("google-chrome", "google-chrome-stable",
        "chromium", "chromium-browser", "firefox") if (found := shutil.which(name))), None)
    if not browser or not Path(browser).is_file() or not os.access(browser, os.X_OK):
        raise RuntimeError("Install Google Chrome, Chromium or Firefox, then open Load Frame again.")
    firefox = "firefox" in Path(browser).name.lower()
    # Ubuntu's Snap wrappers cannot use arbitrary /run/user profile paths.
    snap_name = "firefox" if firefox else "chromium"
    snap = (str(Path(browser)).startswith("/snap/") or
            Path(browser).name in {"firefox", "chromium", "chromium-browser"}
            and Path(f"/snap/{snap_name}/current").exists())
    parent = private_directory(Path.home() / "snap" / snap_name / "common" / "loadframe") if snap else runtime
    profile = private_directory(Path(tempfile.mkdtemp(prefix="browser-", dir=parent)))
    # Keep the session token out of process arguments and shell history. The
    # private launch file can be opened only by this desktop account.
    launch_file = profile / 'start.html'
    atomic_private(launch_file, '<!doctype html><html><head><meta charset="utf-8">'
        '<meta http-equiv="refresh" content="0;url=' + html.escape(url, quote=True)
        + '"><title>Load Frame</title></head><body>Opening Load Frame…</body></html>\n')
    start_url = launch_file.as_uri()
    if firefox:
        if debug_port:
            shutil.rmtree(profile)
            raise RuntimeError("Browser debugging requires Chrome or Chromium; Firefox can run normally without that option.")
        command = [browser, "--no-remote", "--profile", str(profile), "--new-window", start_url]
    else:
        command = [browser, "--user-data-dir=" + str(profile), "--app=" + start_url,
            "--no-first-run", "--no-default-browser-check", "--disable-background-mode", "--disable-sync",
            "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
            "--disable-backgrounding-occluded-windows"]
        if debug_port:
            command.extend(["--remote-debugging-address=127.0.0.1", f"--remote-debugging-port={debug_port}"])
    return command, profile


def prepare_native_preferences(runtime: Path, debug_port: int | None = None) -> tuple[Path, Path]:
    """Isolate each native launch from saved window metrics and shared CEF state."""
    template = (ROOT / "labview" / "LoadFrame.runtime.conf").read_text(encoding="utf-8")
    directory = private_directory(Path(tempfile.mkdtemp(prefix="native-", dir=runtime)))
    cache = private_directory(directory / "cef")
    # Always start from the source template, never the mutable executable .conf.
    # That file can contain saved decoration metrics or prior debugging settings.
    overridden = {"webbrowser.rootcachepath", "webbrowser.allowchromeremotedebugging", "webbrowser.remotedebuggingport"}
    lines = [line for line in template.splitlines()
             if line.partition("=")[0].strip().lower() not in overridden
             and not line.lstrip().lower().startswith("xwmshellrect.")]
    lines.extend(["", "WebBrowser.rootCachePath=" + json.dumps(str(cache), ensure_ascii=False),
                  "WebBrowser.allowChromeRemoteDebugging=" + ("True" if debug_port else "False")])
    if debug_port:
        lines.append(f"WebBrowser.remoteDebuggingPort={debug_port}")
    preference = directory / "LoadFrame.conf"
    atomic_private(preference, "\n".join(lines) + "\n")
    return directory, preference


def native_session_processes(session_id: int) -> list[int]:
    """Find live processes in the native session owned by this launcher on Linux."""
    processes = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != os.getuid():
                continue
            # A command name may contain spaces or parentheses; fields after its
            # closing parenthesis begin with state, parent, group, and session.
            fields = (entry / "stat").read_text().rsplit(") ", 1)[1].split()
            if fields[0] != "Z" and int(fields[3]) == session_id:
                processes.append(int(entry.name))
        except (OSError, ValueError, IndexError):
            continue
    return processes


def stop_native(native: subprocess.Popen | None) -> None:
    """Wait for or stop only our isolated native session, including CEF children."""
    if native is None:
        return
    for signum, duration in ((None, .5), (signal.SIGTERM, 2.0), (signal.SIGKILL, 2.0)):
        members = native_session_processes(native.pid)
        if signum is not None:
            for identity in members:
                try:
                    os.kill(identity, signum)
                except ProcessLookupError:
                    pass
        deadline = time.monotonic() + duration
        while True:
            native.poll()  # Reap the native parent if it has already exited.
            if not native_session_processes(native.pid):
                native.wait(timeout=1)
                return
            if time.monotonic() >= deadline:
                break
            time.sleep(.05)
    raise RuntimeError("The native application did not finish closing; its browser session is still running")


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
    parser.add_argument("--browser", action="store_true", help="Portable Linux operator window; no LabVIEW installation needed")
    parser.add_argument("--browser-executable", help="Optional Chrome/Chromium/Firefox executable for portable mode")
    parser.add_argument("--cef-debug-port", type=browser_debug_port, metavar="PORT",
                        help="Technician testing: enable local browser diagnostics")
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
    native = None
    native_directory = None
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
            target_url = url.rstrip("/") + "/?token=" + token
            if args.browser:
                native_args, native_directory = browser_command(target_url, runtime, args.browser_executable, args.cef_debug_port)
                standalone = True
            else:
                bootstrap = ROOT / "labview" / "bootstrap.html"
                atomic_private(bootstrap, '<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="refresh" content="0;url=' + html.escape(target_url, quote=True) + '"><title>Load Frame</title></head><body>Opening Load Frame…</body></html>\n')
                native_args, standalone = native_command()
                native_directory, preference = prepare_native_preferences(runtime, args.cef_debug_port)
                native_args.extend(["-pref", str(preference)])
            native = subprocess.Popen(native_args, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=log,
                                      stderr=subprocess.STDOUT, start_new_session=True,
                                      env=native_dialog_environment() if args.browser else None)
            window_seen, last_seen = False, time.monotonic()
            while service.poll() is None and not interrupted:
                if standalone and native.poll() is not None:
                    if native.returncode:
                        raise RuntimeError(f"The operator window could not start or exited unexpectedly. Technician details: {state / 'startup.log'}")
                    break
                if args.browser:
                    time.sleep(.25)
                    continue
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
        # Browser children must finish before their private profile is removed
        # and the single-instance lock becomes available to the next launch.
        stop_native(native)
        if native_directory is not None:
            shutil.rmtree(native_directory)
        ready.unlink(missing_ok=True)
        (runtime / "token").unlink(missing_ok=True)
        # Remove the session credential from the generated browser bootstrap.
        if not args.service_only and not args.browser:
            atomic_private(ROOT / "labview" / "bootstrap.html", '<!doctype html><title>Load Frame</title><p>Open Load Frame from its desktop launcher.</p>\n')
        lock.close()


if __name__ == "__main__":
    raise SystemExit(main())
