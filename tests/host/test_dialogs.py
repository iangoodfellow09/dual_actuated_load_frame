"""Native folder selection must work when launched from a bundled editor runtime."""

import subprocess
import threading

from loadframe.dialogs import choose_path, native_dialog_environment


def test_system_dialog_does_not_inherit_snap_toolkit(monkeypatch):
    """Remove incompatible toolkit paths without losing desktop/session access."""
    bundled = {
        "GTK_PATH": "/snap/code/278/usr/lib/gtk-3.0",
        "GDK_PIXBUF_MODULE_FILE": "/home/operator/snap/code/pixbuf.cache",
        "GIO_MODULE_DIR": "/snap/code/278/usr/lib/gio",
        "GSETTINGS_SCHEMA_DIR": "/snap/code/278/usr/share/glib-2.0/schemas",
        "LD_LIBRARY_PATH": "/snap/code/278/usr/lib",
        "LOCPATH": "/snap/code/278/usr/lib/locale",
    }
    for key, value in bundled.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DISPLAY", ":77")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    monkeypatch.setenv("XDG_DATA_DIRS", "/snap/code/278/usr/share:/usr/share")
    monkeypatch.setenv("XDG_DATA_DIRS_VSCODE_SNAP_ORIG", "/usr/share/ubuntu:/usr/share")
    environment = native_dialog_environment()
    assert all(key not in environment for key in bundled)
    assert environment["DISPLAY"] == ":77"
    assert environment["GDK_BACKEND"] == "x11"
    assert environment["DBUS_SESSION_BUS_ADDRESS"] == "unix:path=/run/user/1000/bus"
    assert "/snap/" not in environment["XDG_DATA_DIRS"]
    assert "/usr/share/ubuntu" in environment["XDG_DATA_DIRS"].split(":")
    assert "/usr/share" in environment["XDG_DATA_DIRS"].split(":")


def test_picker_returns_without_blocking_and_cancellation_finishes(monkeypatch):
    """An open dialog must not hold the request/stop path; Cancel is a normal result."""
    opened, release = threading.Event(), threading.Event()
    def run(command, **options):
        assert command[:2] == ["/usr/bin/zenity", "--file-selection"]
        assert "--directory" in command
        assert "GSETTINGS_SCHEMA_DIR" not in options["env"]
        opened.set()
        assert release.wait(3)
        return subprocess.CompletedProcess(command, 1, "", "")
    monkeypatch.setattr("loadframe.dialogs.shutil.which", lambda _: "/usr/bin/zenity")
    monkeypatch.setattr("loadframe.dialogs.subprocess.run", run)
    jobs = {}
    result = choose_path(jobs, {"kind": "directory"})
    try:
        assert opened.wait(2)
        assert jobs[result["job_id"]]["status"] == "working"
    finally:
        release.set()
    from conftest import wait_for
    wait_for(lambda: jobs[result["job_id"]]["status"] != "working")
    assert jobs[result["job_id"]]["result"] == {"cancelled": True, "path": None}
