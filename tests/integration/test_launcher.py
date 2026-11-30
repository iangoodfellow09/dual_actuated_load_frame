"""Check private single-launch service startup and stop/save lifecycle without hardware."""

from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[2]


def load_launcher():
    """Import launcher helpers without creating a service or native window."""
    specification = importlib.util.spec_from_file_location("loadframe_launcher", ROOT / "scripts/launch_load_frame.py")
    launcher = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(launcher)
    return launcher


def wait_until(predicate, timeout=5):
    """Bound asynchronous launcher/process checks without using the operator window."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError("The isolated launcher did not reach its expected state")


def test_startup_errors_use_system_dialog_environment(monkeypatch):
    """Startup failures remain visible without a terminal under a bundled editor."""
    specification = importlib.util.spec_from_file_location("loadframe_launcher", ROOT / "scripts/launch_load_frame.py")
    launcher = importlib.util.module_from_spec(specification)
    specification.loader.exec_module(launcher)
    monkeypatch.setenv("DISPLAY", ":77")
    monkeypatch.setenv("GSETTINGS_SCHEMA_DIR", "/snap/editor/usr/share/glib-2.0/schemas")
    monkeypatch.setenv("GDK_PIXBUF_MODULE_FILE", "/snap/editor/pixbuf.cache")
    monkeypatch.setattr(launcher.shutil, "which", lambda _: "/usr/bin/zenity")
    calls = []
    monkeypatch.setattr(launcher.subprocess, "run", lambda arguments, **options: calls.append((arguments, options)))
    launcher.show_error("The native application is missing. Ask the technician to install it.")
    assert len(calls) == 1
    arguments, options = calls[0]
    assert "--error" in arguments
    assert "GSETTINGS_SCHEMA_DIR" not in options["env"]
    assert "GDK_PIXBUF_MODULE_FILE" not in options["env"]
    assert options["env"]["DISPLAY"] == ":77"


def test_native_preferences_are_private_fresh_and_ignore_saved_application_settings(tmp_path, monkeypatch):
    """A reopen cannot reuse shared CEF storage, saved captions, or debugging flags."""
    launcher = load_launcher()
    checkout = tmp_path / "checkout"
    (checkout / "labview").mkdir(parents=True)
    (checkout / "build/labview").mkdir(parents=True)
    (checkout / "labview/LoadFrame.runtime.conf").write_text(
        "[LoadFrame]\nWebServer.Enabled=False\nxwmShellRect.Title=0x0+0+37\n"
        "WebBrowser.allowChromeRemoteDebugging=True\nWebBrowser.remoteDebuggingPort=59887\n")
    (checkout / "build/labview/LoadFrame.conf").write_text("SavedApplicationSettings=must-not-be-read\n")
    monkeypatch.setattr(launcher, "ROOT", checkout)
    runtime = launcher.private_directory(tmp_path / "runtime with spaces")
    first_directory, first = launcher.prepare_native_preferences(runtime)
    second_directory, second = launcher.prepare_native_preferences(runtime)
    assert first_directory != second_directory
    assert first.read_text() != second.read_text()
    for directory, preference in ((first_directory, first), (second_directory, second)):
        contents = preference.read_text()
        assert "WebServer.Enabled=False" in contents
        assert "SavedApplicationSettings" not in contents
        assert "xwmShellRect" not in contents
        assert "remoteDebuggingPort" not in contents
        assert "WebBrowser.allowChromeRemoteDebugging=False" in contents
        cache_value = next(line.split("=", 1)[1] for line in contents.splitlines()
                           if line.startswith("WebBrowser.rootCachePath="))
        cache = Path(json.loads(cache_value))
        assert cache == directory / "cef"
        assert preference.stat().st_mode & 0o777 == 0o600
        assert directory.stat().st_mode & 0o777 == cache.stat().st_mode & 0o777 == 0o700


def test_native_debugging_requires_explicit_validated_port(tmp_path):
    """Only the technician's requested launch gets browser diagnostics."""
    launcher = load_launcher()
    _, preference = launcher.prepare_native_preferences(tmp_path, launcher.browser_debug_port("59887"))
    contents = preference.read_text()
    assert "WebBrowser.allowChromeRemoteDebugging=True" in contents
    assert "WebBrowser.remoteDebuggingPort=59887" in contents
    for value in ("1023", "65536", "not-a-port"):
        with pytest.raises(launcher.argparse.ArgumentTypeError):
            launcher.browser_debug_port(value)


@pytest.mark.parametrize("parent_exits", [False, True])
def test_native_cleanup_finishes_owned_children_without_stopping_another_session(tmp_path, parent_exits):
    """Leftover/stubborn CEF-like children cannot race the next launch or lose its profile."""
    launcher = load_launcher()
    marker = tmp_path / "child-ready.json"
    child_code = (
        "import json,os,signal,time; from pathlib import Path; "
        "signal.signal(signal.SIGTERM,signal.SIG_IGN); "
        f"Path({str(marker)!r}).write_text(json.dumps({{'pid':os.getpid()}})); time.sleep(60)"
    )
    parent_code = (
        "import subprocess,sys,time; "
        f"subprocess.Popen([sys.executable,'-c',{child_code!r}]); "
        + ("time.sleep(.1)" if parent_exits else "time.sleep(60)")
    )
    native = subprocess.Popen([sys.executable, "-c", parent_code], start_new_session=True)
    unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], start_new_session=True)
    try:
        wait_until(marker.exists)
        if parent_exits:
            assert native.wait(timeout=3) == 0
        launcher.stop_native(native)
        assert native.poll() is not None
        assert launcher.native_session_processes(native.pid) == []
        assert unrelated.poll() is None
    finally:
        for identity in launcher.native_session_processes(native.pid):
            try:
                os.kill(identity, launcher.signal.SIGKILL)
            except ProcessLookupError:
                pass
        native.wait(timeout=3)
        unrelated.terminate()
        unrelated.wait(timeout=3)


def test_service_only_interruption_cleans_up_before_reopening(tmp_path):
    """An interrupted session removes credentials and releases the same launch lock."""
    runtime = tmp_path / "runtime"
    for _ in range(2):
        process = subprocess.Popen([sys.executable, str(ROOT / "scripts/launch_load_frame.py"),
            "--service-only", "--runtime-dir", str(runtime), "--state-dir", str(tmp_path / "state"),
            "--output-dir", str(tmp_path / "runs")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, env={**os.environ, "DISPLAY": ""})
        try:
            wait_until(lambda: (runtime / "service.json").exists() or process.poll() is not None)
            assert process.poll() is None
            process.terminate()
            assert process.wait(timeout=10) == 0
            assert not (runtime / "service.json").exists()
            assert not (runtime / "token").exists()
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=3)


def test_private_service_startup_auth_and_shutdown(tmp_path):
    """The desktop launcher owns one disconnected service and cleans session credentials."""
    runtime = tmp_path / "runtime"
    process = subprocess.Popen([sys.executable, str(ROOT / "scripts/launch_load_frame.py"),
        "--service-only", "--runtime-dir", str(runtime), "--state-dir", str(tmp_path / "state"),
        "--output-dir", str(tmp_path / "runs")], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env={**os.environ, "DISPLAY": ""})
    try:
        deadline = time.monotonic() + 10
        ready = runtime / "service.json"
        while not ready.exists():
            assert process.poll() is None, process.stderr.read()
            assert time.monotonic() < deadline
            time.sleep(.03)
        details = json.loads(ready.read_text())
        token_file = runtime / "token"
        token = token_file.read_text().strip()
        assert token and token not in ready.read_text()
        assert token_file.stat().st_mode & 0o777 == 0o600
        assert ready.stat().st_mode & 0o777 == 0o600
        assert runtime.stat().st_mode & 0o777 == 0o700
        url = details["url"].rstrip("/")
        try:
            urllib.request.urlopen(url + "/api/v1/state", timeout=2)
        except urllib.error.HTTPError as error:
            assert error.code == 401
        else:
            raise AssertionError("State must require the launch session token")
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
        request = urllib.request.Request(url + "/api/v1/state", headers=headers)
        state = json.load(urllib.request.urlopen(request, timeout=2))["state"]
        assert not state["connection"]["connected"]
        request = urllib.request.Request(url + "/api/v1/command", headers=headers,
                                        data=b'{"action":"shutdown"}', method="POST")
        urllib.request.urlopen(request, timeout=5).close()
        assert process.wait(timeout=10) == 0
        assert not ready.exists()
        assert not token_file.exists()
        output, error = process.communicate(timeout=2)
        assert token not in output + error
    finally:
        if process.poll() is None:
            process.terminate()
            process.wait(timeout=10)
        if process.stdout:
            process.stdout.close()
        if process.stderr:
            process.stderr.close()
