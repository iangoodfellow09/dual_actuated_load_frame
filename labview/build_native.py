#!/usr/bin/env python3
"""Build the native LabVIEW front panel and install its restricted runtime settings."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """Compile the canonical project with absolute source paths and bounded CLI execution."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labview", default="/usr/local/natinst/LabVIEW-2026-64/labview")
    parser.add_argument("--cli", default=shutil.which("LabVIEWCLI") or "LabVIEWCLI")
    parser.add_argument("--port", type=int, default=3363)
    parser.add_argument("--timeout", type=int, default=240)
    args = parser.parse_args()
    project = ROOT / "labview" / "LoadFrame.lvproj"
    destination = ROOT / "build" / "labview"
    destination.mkdir(parents=True, exist_ok=True)
    tree = ET.parse(project)
    root = tree.getroot()
    root.attrib.pop("URL", None)
    root.attrib.pop("Name", None)
    for item in root.iter("Item"):
        if item.get("Name") == "LoadFrame.vi":
            item.set("URL", str(project.parent / "LoadFrame.vi"))
        for prop in list(item):
            if prop.tag == "Property" and prop.get("Name") in {"App_serverConfig.httpPort", "App_serverType"}:
                item.remove(prop)
    ET.indent(tree, space="  ")
    # A fresh project path prevents an already-open development project from
    # retaining stale source resolution after a checkout has moved.
    descriptor, temporary_name = tempfile.mkstemp(prefix="LoadFrame-build-", suffix=".lvproj", dir=destination)
    os.close(descriptor)
    temporary_project = Path(temporary_name)
    tree.write(temporary_project, encoding="UTF-8", xml_declaration=True)
    command = [args.cli, "-OperationName", "ExecuteBuildSpec", "-ProjectPath", str(temporary_project),
               "-TargetName", "My Computer", "-BuildSpecName", "LoadFrame", "-BuildDirectory", str(destination),
               "-PortNumber", str(args.port), "-LabVIEWPath", args.labview]
    try:
        result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, timeout=args.timeout, check=False)
        (destination / "native-build.txt").write_text(result.stdout, encoding="utf-8")
        print(result.stdout, end="")
        if result.returncode:
            return result.returncode
        if "ExecuteBuildSpec operation succeeded" not in result.stdout:
            raise RuntimeError("LabVIEW did not confirm a successful application build")
        executable = destination / "LoadFrame"
        if not executable.exists():
            generated = [Path(line.strip()) for line in result.stdout.splitlines()
                         if line.strip().endswith("/LoadFrame") and Path(line.strip()).is_file()]
            if not generated:
                raise RuntimeError("Application Builder did not produce the expected executable")
            for source in generated[0].parent.iterdir():
                target = destination / source.name
                if source.resolve() != target.resolve():
                    shutil.copytree(source, target, dirs_exist_ok=True) if source.is_dir() else shutil.copy2(source, target)
        executable.chmod(executable.stat().st_mode | 0o111)
        shutil.copy2(ROOT / "labview" / "LoadFrame.runtime.conf", destination / "LoadFrame.conf")
        manifest_path = ROOT / "labview" / "deployment.json"
        manifest = json.loads(manifest_path.read_text())
        manifest["executable"] = str(executable.relative_to(ROOT))
        manifest["minimum_labview_version"] = "2026 Q3"
        manifest["runtime_configuration"] = "labview/LoadFrame.runtime.conf"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        print("Native executable ready:", executable)
        return 0
    except (subprocess.TimeoutExpired, OSError, RuntimeError) as exc:
        print(f"Native build failed: {exc}", file=sys.stderr)
        return 1
    finally:
        temporary_project.unlink(missing_ok=True)
        temporary_project.with_suffix(".aliases").unlink(missing_ok=True)
        temporary_project.with_suffix(".lvlps").unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
