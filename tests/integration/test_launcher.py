"""Check private single-launch service startup and stop/save lifecycle without hardware."""

from pathlib import Path
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]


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
