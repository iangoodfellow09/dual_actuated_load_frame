#!/usr/bin/env python3
"""Build and verify an Arduino Mega source/HEX package without opening a board."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
FQBN = "arduino:avr:mega:cpu=atmega2560"
SKETCH_NAME = "load_frame_controller"
SOURCE_SUFFIXES = {".ino", ".h", ".cpp"}


def sha256(data: bytes) -> str:
    """Return a portable checksum used by the package and its manifest."""
    return hashlib.sha256(data).hexdigest()


def source_digest(files: dict[str, bytes]) -> str:
    """Hash sorted path/content pairs so the digest identifies the exact source tree."""
    digest = hashlib.sha256()
    for name, content in sorted(files.items()):
        digest.update(name.encode("utf-8") + b"\0")
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def validate_hex(content: bytes) -> int:
    """Check Intel HEX records/checksums and reject data in the Mega bootloader region."""
    address_base = 0
    byte_count = 0
    ended = False
    for line in content.decode("ascii").splitlines():
        if not line:
            continue
        if ended or not line.startswith(":"):
            raise ValueError("Invalid Intel HEX record order")
        record = bytes.fromhex(line[1:])
        if len(record) < 5 or len(record) != record[0] + 5 or sum(record) & 255:
            raise ValueError("Invalid Intel HEX length/checksum")
        length, kind = record[0], record[3]
        address = (record[1] << 8) | record[2]
        if kind == 0:
            if address_base + address + length > 253952:
                raise ValueError("Normal sketch HEX contains data beyond the application region")
            byte_count += length
        elif kind == 1:
            if length or address:
                raise ValueError("Invalid Intel HEX EOF")
            ended = True
        elif kind in (2, 4):
            if length != 2 or address:
                raise ValueError("Invalid Intel HEX extended address")
            address_base = int.from_bytes(record[4:6], "big") << (4 if kind == 2 else 16)
        elif kind not in (3, 5):
            raise ValueError("Unknown Intel HEX record type")
    if not ended or not byte_count:
        raise ValueError("Intel HEX has no application data or EOF")
    return byte_count


def verify_package(archive: Path) -> dict:
    """Verify every archived file, source digest, sketch layout, and normal HEX image."""
    with ZipFile(archive) as package:
        names = package.namelist()
        if not names or any(Path(name).is_absolute() or ".." in Path(name).parts for name in names):
            raise ValueError("Archive contains an invalid path")
        roots = {Path(name).parts[0] for name in names}
        if len(roots) != 1:
            raise ValueError("Archive must contain one package folder")
        prefix = roots.pop() + "/"
        manifest = json.loads(package.read(prefix + "manifest.json"))
        source_files: dict[str, bytes] = {}
        for entry in manifest["files"]:
            content = package.read(prefix + entry["path"])
            if sha256(content) != entry["sha256"] or len(content) != entry["bytes"]:
                raise ValueError(f"Checksum mismatch: {entry['path']}")
            if entry["path"].startswith("firmware/") and Path(entry["path"]).suffix in SOURCE_SUFFIXES:
                source_files[entry["path"]] = content
        if source_digest(source_files) != manifest["source_tree_sha256"]:
            raise ValueError("Source-tree checksum mismatch")
        required = f"firmware/{SKETCH_NAME}/{SKETCH_NAME}.ino"
        if required not in source_files:
            raise ValueError("Arduino sketch folder/filename does not match")
        if not any(name.endswith(".cpp") for name in source_files) or not any(name.endswith(".h") for name in source_files):
            raise ValueError("Modular sketch source is incomplete")
        if any("with_bootloader" in name for name in names):
            raise ValueError("Normal upload package must not include a bootloader replacement image")
        validate_hex(package.read(prefix + manifest["normal_sketch_hex"]))
        expected_names = {prefix + item["path"] for item in manifest["files"]}
        expected_names.update({prefix + "manifest.json", prefix + "SHA256SUMS.txt"})
        if set(names) != expected_names:
            raise ValueError("Archive has missing or unlisted files")
        for line in package.read(prefix + "SHA256SUMS.txt").decode().splitlines():
            checksum, name = line.split("  ", 1)
            if sha256(package.read(prefix + name)) != checksum:
                raise ValueError(f"SHA256SUMS mismatch: {name}")
        return manifest


def build_package(output_dir: Path, cli: str = "arduino-cli", root: Path = ROOT) -> Path:
    """Compile a staged source snapshot, package it, and validate the completed archive."""
    executable = shutil.which(cli)
    if executable is None:
        raise RuntimeError("arduino-cli was not found; install the Arduino CLI and Arduino AVR Boards core")
    sketch = root / "firmware" / SKETCH_NAME
    configuration = (sketch / "Config.h").read_text()
    match = re.search(r'FIRMWARE_VERSION\[\]\s*=\s*"([0-9.]+)"', configuration)
    if match is None:
        raise ValueError("Could not determine the firmware version")
    version = match.group(1)
    package_name = f"load-frame-mega2560-v{version}"
    snapshot = {f"firmware/{SKETCH_NAME}/{path.name}": path.read_bytes()
                for path in sorted(sketch.iterdir()) if path.is_file() and path.suffix in SOURCE_SUFFIXES}
    docs = ["ARDUINO_UPLOAD.md", "HARDWARE_WIRING.md", "SERIAL_PROTOCOL_V1.md"]
    output_dir = output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    cli_version = subprocess.run([executable, "version"], check=True, capture_output=True, text=True).stdout.strip()
    core_report = subprocess.run([executable, "core", "list"], check=True, capture_output=True, text=True).stdout
    with tempfile.TemporaryDirectory(prefix="loadframe-firmware-package-") as temporary:
        staging = Path(temporary) / package_name
        for name, content in snapshot.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        for name in docs:
            target = staging / "docs" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(root / "docs" / name, target)
        binaries = Path(temporary) / "binaries"
        command = [executable, "compile", "--fqbn", FQBN, "--output-dir", str(binaries), str(staging / "firmware" / SKETCH_NAME)]
        result = subprocess.run(command, check=True, capture_output=True, text=True)
        report = cli_version + "\n\nInstalled board cores:\n" + core_report + "\nCompilation:\n" + result.stdout + result.stderr
        (staging / "BUILD_REPORT.txt").write_text(report)
        hex_source = binaries / f"{SKETCH_NAME}.ino.hex"
        hex_data = hex_source.read_bytes()
        image_bytes = validate_hex(hex_data)
        compiled = staging / "compiled"
        compiled.mkdir()
        shutil.copyfile(hex_source, compiled / hex_source.name)
        (staging / "README_FIRST.md").write_text(
            "# Load frame Arduino Mega upload package\n\n"
            f"Firmware {version}; board Arduino Mega 2560 / ATmega2560.\n\n"
            "Open docs/ARDUINO_UPLOAD.md for the graphical Arduino IDE upload steps.\n"
            f"The sketch to open is firmware/{SKETCH_NAME}/{SKETCH_NAME}.ino.\n"
            "Keep every .h and .cpp file in that sketch folder.\n\n"
            "Load cell 1 conditioned voltage output: A0. Load cell 2: A1.\n"
            "Use analog pins A0/A1, not digital pins D0/D1.\n"
            "Signal range: 0–5 V; conditioner signal return connects to Mega GND\n"
            "according to the conditioner wiring instructions.\n\n"
            "The compiled/ directory contains the normal sketch HEX for technicians.\n"
            "The package does not replace or burn a bootloader, and its build process\n"
            "does not upload firmware or open a physical board.\n")
        files = []
        for path in sorted(staging.rglob("*")):
            if path.is_file():
                content = path.read_bytes()
                files.append({"path": path.relative_to(staging).as_posix(), "bytes": len(content), "sha256": sha256(content)})
        manifest = {
            "schema_version": 1, "firmware_version": version,
            "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "board": "Arduino Mega 2560 (ATmega2560)", "fqbn": FQBN,
            "arduino_cli": cli_version, "compile_succeeded": True,
            "upload_performed": False, "protocol_version": 1, "serial_baud": 115200,
            "scan_rate_hz_per_channel": [100, 200, 250, 500],
            "higher_rates_qualification": "Experimental; qualify on the actual hardware with motion and full recording",
            "normal_sketch_hex": f"compiled/{hex_source.name}", "application_image_bytes": image_bytes,
            "source_tree_sha256": source_digest(snapshot),
            "analog_inputs": {"load_cell_1_conditioned_voltage": "A0", "load_cell_2_conditioned_voltage": "A1", "signal_return": "GND", "signal_range_V": [0, 5]},
            "interlock_pins": {"emergency_stop_auxiliary": 22, "axis_1_minimum": 23, "axis_1_maximum": 24, "axis_2_minimum": 25, "axis_2_maximum": 26},
            "interlock_contact_types": {"emergency_stop": "normally_closed" if re.search(r'MONITOR_ESTOP_AUXILIARY\s*=\s*true', configuration) else "external_power_cutoff_unmonitored", "travel_limits": "normally_closed" if re.search(r'LIMIT_SWITCHES_NORMALLY_CLOSED\s*=\s*true', configuration) else "normally_open"},
            "files": files,
        }
        manifest_data = json.dumps(manifest, indent=2, sort_keys=True).encode() + b"\n"
        (staging / "manifest.json").write_bytes(manifest_data)
        sums = [f"{item['sha256']}  {item['path']}" for item in files]
        sums.append(f"{sha256(manifest_data)}  manifest.json")
        (staging / "SHA256SUMS.txt").write_text("\n".join(sums) + "\n")
        archive_temporary = Path(temporary) / (package_name + ".zip")
        with ZipFile(archive_temporary, "w", ZIP_DEFLATED) as archive:
            for path in sorted(staging.rglob("*")):
                if path.is_file():
                    archive.write(path, package_name + "/" + path.relative_to(staging).as_posix())
        verify_package(archive_temporary)
        archive_path = output_dir / archive_temporary.name
        shutil.copyfile(archive_temporary, archive_path)
        (output_dir / (archive_path.name + ".sha256")).write_text(f"{sha256(archive_path.read_bytes())}  {archive_path.name}\n")
        (output_dir / (package_name + "-manifest.json")).write_bytes(manifest_data)
        print(result.stdout.strip())
        if result.stderr.strip():
            print(result.stderr.strip())
        return archive_path


def main() -> None:
    """Build a firmware archive, or independently verify a previously built archive."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "dist" / "firmware")
    parser.add_argument("--arduino-cli", default="arduino-cli")
    parser.add_argument("--verify", type=Path, help="Verify an existing archive without compiling or opening hardware")
    args = parser.parse_args()
    if args.verify:
        manifest = verify_package(args.verify)
        print(f"Verified {args.verify}: firmware {manifest['firmware_version']}, {len(manifest['files'])} listed files")
    else:
        archive = build_package(args.output_dir, args.arduino_cli)
        print(f"Verified firmware package: {archive}")
        print("No board was opened and no firmware was uploaded.")


if __name__ == "__main__":
    main()
