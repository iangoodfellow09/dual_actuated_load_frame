#!/usr/bin/env python3
"""One-time portable Linux setup; normal operation uses the desktop shortcut."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_FILES = ("machine.json", "last_recipe.json", "recipes.json", "manual-driver.json",
                  "axis-observations.json", "adc-reference.json", "active_calibrations.json",
                  "commissioning-draft.json")


def restore_frame_settings(source: Path, destination: Path) -> bool:
    """Import a supplied frame snapshot once; never overwrite an existing setup.

    Session references, tares, credentials and acquisition data are not migrated.
    Saved calibration paths are resolved in the recipient's own state directory.
    """
    if not source.is_dir():
        return False
    if destination.is_symlink():
        raise RuntimeError("The settings directory must not be a symbolic link")
    if any((destination / name).exists() for name in SETTINGS_FILES) or (destination / "calibration").exists():
        print("Existing machine settings retained. Supplied snapshot is in frame-settings/.")
        return False
    files = {name: (source / name).read_bytes() for name in SETTINGS_FILES if (source / name).is_file()}
    calibration_dir = source / "calibration"
    if calibration_dir.is_dir():
        for path in calibration_dir.rglob("*"):
            if path.is_file() and not path.is_symlink():
                files[path.relative_to(source).as_posix()] = path.read_bytes()
    if "active_calibrations.json" in files:
        active = json.loads(files["active_calibrations.json"])
        for key, paths in active.items():
            if not isinstance(paths, list) or len(paths) != 2:
                raise RuntimeError("Invalid calibration selection in the supplied settings")
            for i, value in enumerate(paths):
                if value is None:
                    continue
                relative = Path(value)
                if relative.is_absolute() or ".." in relative.parts or relative.as_posix() not in files:
                    raise RuntimeError("Supplied calibration selection does not match a bundled calibration")
                paths[i] = str((destination / relative).resolve())
        files["active_calibrations.json"] = (json.dumps(active, indent=2) + "\n").encode()
    # Parse configuration before creating any recipient files.
    for name, contents in files.items():
        if name.endswith('.json'):
            json.loads(contents)
    destination.mkdir(parents=True, mode=0o700, exist_ok=True)
    if destination.stat().st_uid != os.getuid():
        raise RuntimeError("The settings directory belongs to another user")
    destination.chmod(0o700)
    for name, contents in files.items():
        target = destination / name
        target.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
        with target.open('xb') as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(contents)
    print("Frame settings imported. Confirm physical machine/specimen zeros on this computer.")
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-frame-settings', action='store_true', help='Start without the supplied same-frame settings')
    parser.add_argument('--no-shortcut', action='store_true', help='Technician validation: do not install a desktop shortcut')
    args = parser.parse_args()
    if sys.platform != 'linux' or sys.version_info < (3, 10):
        raise RuntimeError("Use Linux with Python 3.10 or newer")
    if os.geteuid() == 0:
        raise RuntimeError("Run this installer as your normal desktop user, without sudo")
    if not any(shutil.which(name) for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'firefox')):
        raise RuntimeError("Install Google Chrome, Chromium or Firefox first")
    environment = ROOT / '.venv'
    python = environment / 'bin/python'
    # Repeating venv creation also repairs a partial install after the operator
    # installs a previously missing python3-venv package.
    result = subprocess.run([sys.executable, '-m', 'venv', str(environment)])
    if result.returncode:
        raise RuntimeError("Install python3-venv (sudo apt install python3-venv), then retry")
    wheels = ROOT / 'wheels'
    command = [str(python), '-m', 'pip', 'install', '--disable-pip-version-check']
    if (wheels / 'pyserial-3.5-py2.py3-none-any.whl').is_file():
        command.extend(['--no-index', '--find-links', str(wheels)])
    command.append('pyserial==3.5')
    subprocess.run(command, check=True)
    if not args.no_frame_settings:
        state = Path(os.environ.get('XDG_STATE_HOME', str(Path.home() / '.local/state'))) / 'loadframe'
        restore_frame_settings(ROOT / 'frame-settings', state)
    if not args.no_shortcut:
        subprocess.run([str(python), str(ROOT / 'scripts/install_desktop.py'), '--browser'], check=True)
    if not shutil.which('zenity'):
        print("Optional: install zenity for native Browse dialogs; paths can also be typed.")
    print("Ready. Open Load Frame from the application menu or desktop.")
    print("Keep this folder in its installed location. Normal use needs no terminal or LabVIEW.")
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError, ValueError) as exc:
        print(f"Installation failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
