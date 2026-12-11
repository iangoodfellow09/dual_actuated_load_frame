#!/usr/bin/env python3
"""Snapshot the current operator application for Linux transfer, without hardware access."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from zipfile import ZipFile, ZIP_DEFLATED

from install_linux import SETTINGS_FILES

ROOT = Path(__file__).resolve().parents[1]


def build(output: Path, wheel_directory: Path | None, state_directory: Path | None) -> Path:
    date = datetime.now(timezone.utc).strftime('%Y-%m-%d')
    name = 'load-frame-linux-' + date
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='loadframe-linux-package-') as temporary:
        app = Path(temporary) / name
        app.mkdir()
        # Copy working-tree contents, including uncommitted fixes. Never include
        # live bootstrap tokens, caches, virtualenvs, logs or acquired run files.
        for folder in ('host', 'scripts', 'assets', 'firmware'):
            shutil.copytree(ROOT / folder, app / folder, ignore=shutil.ignore_patterns(
                '__pycache__', '*.pyc', '*.egg-info', '.pytest_cache'))
        for file in ('pyproject.toml', 'install_linux.sh'):
            shutil.copy2(ROOT / file, app / file)
        (app / 'docs').mkdir()
        for file in ('LINUX_TRANSFER.md', 'OPERATOR_GUIDE.md', 'HARDWARE_WIRING.md', 'ARDUINO_UPLOAD.md', 'SERIAL_PROTOCOL_V1.md'):
            shutil.copy2(ROOT / 'docs' / file, app / 'docs' / file)
        shutil.copy2(ROOT / 'docs/LINUX_TRANSFER.md', app / 'START_HERE.md')
        for file in ROOT.glob('LICENSE*'):
            shutil.copy2(file, app / file.name)
        wheels = app / 'wheels'
        wheels.mkdir()
        filename = 'pyserial-3.5-py2.py3-none-any.whl'
        if wheel_directory and (wheel_directory / filename).is_file():
            shutil.copy2(wheel_directory / filename, wheels / filename)
        else:
            subprocess.run(['python3', '-m', 'pip', 'download', '--only-binary=:all:', '--no-deps',
                '--dest', str(wheels), 'pyserial==3.5'], check=True)
        if state_directory:
            snapshot = app / 'frame-settings'
            snapshot.mkdir()
            for file in SETTINGS_FILES:
                if (state_directory / file).is_file():
                    shutil.copy2(state_directory / file, snapshot / file)
            if (state_directory / 'calibration').is_dir():
                shutil.copytree(state_directory / 'calibration', snapshot / 'calibration')
            active_file = snapshot / 'active_calibrations.json'
            if active_file.exists():
                active = json.loads(active_file.read_text())
                for paths in active.values():
                    for i, value in enumerate(paths):
                        if value is not None:
                            path = Path(value).resolve()
                            relative = path.relative_to(state_directory.resolve())
                            if not (snapshot / relative).is_file():
                                raise RuntimeError('An active calibration was not included in the settings snapshot')
                            paths[i] = relative.as_posix()
                active_file.write_text(json.dumps(active, indent=2) + '\n')
        for path in (app / 'scripts').glob('*.py'):
            path.chmod(0o755)
        (app / 'install_linux.sh').chmod(0o755)
        try:
            revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
            dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True))
        except subprocess.CalledProcessError:
            revision, dirty = None, True
        version = re.search(r'FIRMWARE_VERSION\[\]\s*=\s*"([^"]+)"',
            (ROOT / 'firmware/load_frame_controller/Config.h').read_text()).group(1)
        manifest = {'created_utc': datetime.now(timezone.utc).isoformat(), 'git_revision': revision,
            'includes_working_tree_changes': dirty, 'interface': 'same operator UI in an owned browser window',
            'python_minimum': '3.10', 'firmware_source_version': version, 'labview_runtime_required': False,
            'frame_settings_included': bool(state_directory), 'session_positions_or_tares_included': False,
            'files': {}}
        for path in sorted(app.rglob('*')):
            if path.is_file():
                manifest['files'][path.relative_to(app).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        (app / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        archive = output / (name + '.zip')
        with ZipFile(archive, 'w', ZIP_DEFLATED) as zip_file:
            for path in sorted(app.rglob('*')):
                if path.is_file():
                    zip_file.write(path, name + '/' + path.relative_to(app).as_posix())
        with ZipFile(archive) as zip_file:
            for relative, expected in manifest['files'].items():
                assert hashlib.sha256(zip_file.read(name + '/' + relative)).hexdigest() == expected
        (output / (archive.name + '.sha256')).write_text(hashlib.sha256(archive.read_bytes()).hexdigest() + '  ' + archive.name + '\n')
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'dist')
    parser.add_argument('--wheel-dir', type=Path)
    parser.add_argument('--frame-state-dir', type=Path, help='Optional snapshot of this same frame\'s saved setup')
    args = parser.parse_args()
    print(build(args.output_dir, args.wheel_dir, args.frame_state_dir))
