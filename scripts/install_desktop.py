#!/usr/bin/env python3
"""Install the operator's desktop launcher without system-wide changes."""

from pathlib import Path
import os
import subprocess
import sys


def main() -> None:
    """Write application-menu and desktop launchers pointing to this checkout."""
    root = Path(__file__).resolve().parents[1]
    text = ('[Desktop Entry]\nType=Application\nVersion=1.0\nName=Load Frame\n'
            'Comment=Calibrate, position, run, and record the dual-actuator load frame\n'
            f'Exec="{sys.executable}" "{root / "scripts" / "launch_load_frame.py"}"\n'
            f'Icon={root / "assets" / "load-frame.svg"}\nTerminal=false\nCategories=Science;Education;\nStartupNotify=true\n')
    application_dir = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "applications"
    application_dir.mkdir(parents=True, exist_ok=True)
    targets = [application_dir / "load-frame.desktop", Path.home() / "Desktop" / "Load Frame.desktop"]
    for target in targets:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        target.chmod(0o755)
        if target.parent.name == "Desktop":
            subprocess.run(["gio", "set", str(target), "metadata::trusted", "true"], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        print(target)


if __name__ == "__main__":
    main()
