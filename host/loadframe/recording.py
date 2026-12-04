"""Bounded streaming CSV recording, atomic manifests, and chunked run export."""

from __future__ import annotations

import csv
from collections import deque
from dataclasses import asdict
from datetime import datetime
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import threading
import time
from typing import Any, Iterable
import uuid

from .calibration import Calibration, atomic_json, utc_now
from .errors import RecordingError, ValidationError
from .models import AxisConfig, Recipe, finite
from .protocol import Quality, Sample
from .loadcell_defaults import LBF_TO_N, over_warning, profile_spec
from .filtering import FILTERED_COLUMNS, MeasurementFilter, filter_spec

COLUMNS = [
    "run_id", "session_id", "sample_seq", "device_time_us", "elapsed_s", "host_rx_utc",
    "cell1_adc_raw", "cell2_adc_raw", "cell1_voltage_V", "cell2_voltage_V",
    "cell1_force_N", "cell2_force_N", "cell1_net_force_N", "cell2_net_force_N",
    "cell1_force_lbf", "cell2_force_lbf", "cell1_net_force_lbf", "cell2_net_force_lbf",
    "cell1_over_200lbf", "cell2_over_200lbf",
    "axis1_position_est_steps", "axis2_position_est_steps", "axis1_position_est_mm", "axis2_position_est_mm",
    "axis1_target_steps", "axis2_target_steps", "axis1_target_mm", "axis2_target_mm", "machine_state", "quality_flags",
]
EVENT_COLUMNS = ["host_utc", "device_time_us", "event", "detail"]
COLUMNS.extend(FILTERED_COLUMNS)
TEST_COLUMNS = [name for axis in (1, 2) for name in (
    f"axis{axis}_machine_est_mm", f"axis{axis}_test_est_mm", f"axis{axis}_test_up_mm",
    f"cell{axis}_target_net_force_N")]
COLUMNS.extend(TEST_COLUMNS)


def sample_values(sample: Sample, calibrations: list[Calibration | None], configs: list[AxisConfig],
                  zeros_steps: list[int], tares_N: list[float], reference_V: float, adc_bits: int) -> dict[str, Any]:
    """Convert raw counts without confusing invalid readings or estimates with measurements."""
    raws = [sample.raw1, sample.raw2]
    volts = [raw * reference_V / ((1 << adc_bits) - 1) for raw in raws]
    forces: list[float | None] = []
    net: list[float | None] = []
    for index, (raw, voltage, calibration) in enumerate(zip(raws, volts, calibrations)):
        valid_bit = 1 << index
        invalid_bits = (int(Quality.CELL1_CLIPPED | Quality.CALIBRATION1_OUT_OF_RANGE) if index == 0 else int(Quality.CELL2_CLIPPED | Quality.CALIBRATION2_OUT_OF_RANGE))
        valid = bool(sample.quality & valid_bit) and not bool(sample.quality & invalid_bits)
        if calibration and calibration.minimum_voltage_V is not None and calibration.maximum_voltage_V is not None:
            valid = valid and calibration.minimum_voltage_V <= voltage <= calibration.maximum_voltage_V
        if valid and calibration and calibration.conversion_available:
            force = calibration.force(voltage)
            forces.append(force)
            net.append(force - tares_N[index])
        else:
            forces.append(None)
            net.append(None)
    positions = [sample.position1_steps, sample.position2_steps]
    referenced = [bool(sample.quality & int(Quality.REFERENCE1_VALID)),
                  bool(sample.quality & int(Quality.REFERENCE2_VALID))]
    return {
        "cell1_adc_raw": raws[0], "cell2_adc_raw": raws[1],
        "cell1_voltage_V": volts[0] if sample.quality & 1 else None,
        "cell2_voltage_V": volts[1] if sample.quality & 2 else None,
        "cell1_force_N": forces[0], "cell2_force_N": forces[1],
        "cell1_net_force_N": net[0], "cell2_net_force_N": net[1],
        "cell1_force_lbf": forces[0] / LBF_TO_N if forces[0] is not None else None,
        "cell2_force_lbf": forces[1] / LBF_TO_N if forces[1] is not None else None,
        "cell1_net_force_lbf": net[0] / LBF_TO_N if net[0] is not None else None,
        "cell2_net_force_lbf": net[1] / LBF_TO_N if net[1] is not None else None,
        "cell1_over_200lbf": over_warning(forces[0]), "cell2_over_200lbf": over_warning(forces[1]),
        "axis1_position_est_steps": positions[0], "axis2_position_est_steps": positions[1],
        "axis1_position_est_mm": (positions[0] - zeros_steps[0]) / configs[0].steps_per_mm if referenced[0] else None,
        "axis2_position_est_mm": (positions[1] - zeros_steps[1]) / configs[1].steps_per_mm if referenced[1] else None,
        "axis1_target_steps": sample.target1_steps, "axis2_target_steps": sample.target2_steps,
        "axis1_target_mm": (sample.target1_steps - zeros_steps[0]) / configs[0].steps_per_mm if referenced[0] else None,
        "axis2_target_mm": (sample.target2_steps - zeros_steps[1]) / configs[1].steps_per_mm if referenced[1] else None,
        "machine_state": sample.state, "quality_flags": sample.quality,
    }


class RunLogger:
    """One asynchronous, fixed-queue recorder; never decimates acquired scans."""

    def __init__(self, output_dir: Path, specimen: str, operator: str, recipe: Recipe,
                 calibrations: list[Calibration | None], configs: list[AxisConfig], session_id: int,
                 simulated: bool, reference_V: float = 5.0, adc_bits: int = 10,
                 zeros_steps: list[int] | None = None, tares_N: list[float] | None = None,
                 rotate_rows: int = 1_000_000, queue_size: int = 4096,
                 disk_reserve_bytes: int = 100_000_000) -> None:
        """Preflight disk space and open every required output before motion may start."""
        self.run_uuid = str(uuid.uuid4())
        name = re.sub(r"[^A-Za-z0-9_.-]+", "_", specimen.strip())[:64] or "specimen"
        self.directory = output_dir.expanduser().resolve() / f"{datetime.now():%Y-%m-%d_%H%M%S}_{name}_{self.run_uuid[:8]}"
        output_dir.expanduser().mkdir(parents=True, exist_ok=True)
        estimated = int(recipe.duration_s * recipe.rate_hz * 1000) + disk_reserve_bytes
        if shutil.disk_usage(output_dir).free < estimated:
            raise RecordingError(f"Not enough free space; reserve at least {estimated / 1e9:.2f} GB for this run")
        self.directory.mkdir()
        self.recipe = recipe
        self.calibrations = calibrations
        self.configs = configs
        self.zeros_steps = list(zeros_steps or [0, 0])
        self.tares_N = list(tares_N or [0.0, 0.0])
        self.reference_V, self.adc_bits = reference_V, adc_bits
        self.session_id = session_id
        self.rotate_rows = max(1, rotate_rows)
        self.queue: queue.Queue[tuple[str, Any]] = queue.Queue(maxsize=queue_size)
        self.error: str | None = None
        self.rows = 0
        self.gap_count = 0
        self.first_sequence: int | None = None
        self.last_sequence: int | None = None
        self.start_time_us: int | None = None
        self.last_time_us: int | None = None
        self.high_water = 0
        self.worker_alive_at = time.monotonic()
        self.closed = False
        self._closing = False
        self._stop = threading.Event()
        self._file = None
        self._writer = None
        self._part_rows = 0
        self._preroll: deque[tuple[Sample, str, dict | None]] = deque()
        self._filter = MeasurementFilter(recipe.rate_hz)
        self._lock = threading.RLock()
        self._finish_lock = threading.Lock()
        self._finalized = False
        self.manifest: dict[str, Any] = {
            "schema_version": 1, "application_version": "1.0.0", "protocol_version": 1,
            "run_uuid": self.run_uuid, "specimen": specimen, "operator": operator,
            "session_id": session_id, "simulated": simulated, "created_utc": utc_now(),
            "status": "incomplete", "termination_reason": "Application did not finalize this run",
            "recipe": recipe.to_dict(), "axes": [asdict(config) for config in configs],
            "adc_reference_V": reference_V, "adc_bits": adc_bits,
            "position_source": "emitted_step_estimate", "zeros_steps": self.zeros_steps,
            "tares_N": self.tares_N, "parts": [], "sample_count": 0,
            "calibration_ids": [cal.calibration_id if cal else None for cal in calibrations],
            "force_conversion_sources": ["nominal" if cal and cal.source == "nominal" else
                                         "simulation" if cal and cal.simulated else
                                         "verified_calibration" if cal and cal.ready else "unavailable"
                                         for cal in calibrations],
            "load_cell_defaults": profile_spec(),
            "filtering": filter_spec(recipe.rate_hz),
            "acquisition_profile": {"requested_scans_per_channel_hz": recipe.rate_hz,
                "higher_rate_experimental": recipe.rate_hz > 100,
                "channel_timing": "Timestamp marks scan trigger. A0 then A1 sequential ADC conversions; not simultaneous.",
                "adc_resolution_bits": adc_bits, "raw_decimation": False},
            "firmware_expected_version": "0.5.0", "firmware_version_verified": False,
            "firmware_identity_note": "Protocol v1 controller does not report a firmware build identity",
            "flush_interval_s": 1.0, "maximum_unflushed_data_window": "up to one second plus filesystem buffering; fsync at each flush",
        }
        self._events_file = (self.directory / "events.csv").open("w", newline="", encoding="utf-8")
        self._event_writer = csv.DictWriter(self._events_file, EVENT_COLUMNS)
        self._event_writer.writeheader()
        try:
            for channel, calibration in enumerate(calibrations, 1):
                if calibration:
                    atomic_json(self.directory / f"calibration_cell{channel}.json", calibration.to_dict())
                    calibration.write_table(self.directory / f"calibration_cell{channel}.csv")
            self._open_part()
            self._save_manifest()
        except Exception:
            self._events_file.close()
            if self._file:
                self._file.close()
            raise
        self._thread = threading.Thread(target=self._write_loop, name="loadframe-csv", daemon=True)
        self._thread.start()

    def _save_manifest(self) -> None:
        """Snapshot metadata under its lock before filesystem work outside the acquisition path."""
        with self._lock:
            self.manifest.update(sample_count=self.rows, sequence_gap_count=self.gap_count,
                                 first_sequence=self.first_sequence, last_sequence=self.last_sequence,
                                 last_device_time_us=self.last_time_us, queue_high_water=self.high_water)
            snapshot = dict(self.manifest)
        atomic_json(self.directory / "metadata.json", snapshot)

    def set_motion_stopped(self, device_time_us: int) -> None:
        """Record confirmed motion stop without racing a periodic manifest serialization."""
        with self._lock:
            self.manifest["device_motion_stopped_time_us"] = device_time_us

    def _open_part(self) -> None:
        """Rotate CSV without resetting sequence numbers or sample chronology."""
        if self._file:
            self._file.flush()
            os.fsync(self._file.fileno())
            self._file.close()
        number = len(self.manifest["parts"]) + 1
        filename = f"samples_{number:04d}.csv"
        self.manifest["parts"].append({"file": filename, "rows": 0})
        self._file = (self.directory / filename).open("w", newline="", encoding="utf-8")
        self._writer = csv.DictWriter(self._file, COLUMNS)
        self._writer.writeheader()
        self._part_rows = 0

    def set_start(self, device_time_us: int, run_token: int) -> None:
        """Anchor elapsed time to confirmed device RUN_STARTED, not the GUI click."""
        with self._lock:
            self.start_time_us = device_time_us
            self.manifest.update(device_start_time_us=device_time_us, run_token=run_token,
                                 started_utc=utc_now(), status="recording")
        self.event("run_started", {"run_token": run_token}, device_time_us)

    def append(self, sample: Sample, host_rx_utc: str | None = None,
               processed_values: dict[str, Any] | None = None) -> None:
        """Queue a scan without blocking the serial reader; overflow is a fatal run error."""
        if self._closing or self.closed:
            raise RecordingError("Recording has already stopped")
        if self.error:
            raise RecordingError(self.error)
        try:
            self.queue.put_nowait(("sample", (sample, host_rx_utc or utc_now(), dict(processed_values) if processed_values is not None else None)))
            self.high_water = max(self.high_water, self.queue.qsize())
        except queue.Full as exc:
            self.error = "CSV writer queue filled; the test must stop"
            raise RecordingError(self.error) from exc

    def event(self, event: str, detail: dict[str, Any] | str, device_time_us: int | None = None) -> None:
        """Queue a structured event on the same writer that owns sample files."""
        if self.closed or self._closing:
            return
        try:
            self.queue.put_nowait(("event", {"host_utc": utc_now(), "device_time_us": device_time_us,
                                           "event": event, "detail": json.dumps(detail, allow_nan=False)}))
        except queue.Full as exc:
            self.error = "Event writer queue filled; the test must stop"
            raise RecordingError(self.error) from exc

    def _write_sample(self, sample: Sample, host_time: str, processed_values: dict | None = None) -> None:
        """Serialize exactly one acquired scan and account for sequence/time gaps."""
        if self.last_sequence is not None:
            expected = (self.last_sequence + 1) & 0xFFFFFFFF
            if sample.sequence != expected:
                missing = (sample.sequence - expected) & 0xFFFFFFFF
                if missing > 0x7FFFFFFF:
                    raise RecordingError("Duplicate or reversed sample sequence")
                self.gap_count += missing
                self._event_writer.writerow({"host_utc": host_time, "device_time_us": sample.device_time_us,
                                             "event": "sequence_gap", "detail": json.dumps({"missing": missing})})
            if sample.device_time_us <= self.last_time_us:
                raise RecordingError("Device acquisition time went backwards or repeated")
        if self.first_sequence is None:
            self.first_sequence = sample.sequence
        if self._part_rows >= self.rotate_rows:
            self._open_part()
        values = sample_values(sample, self.calibrations, self.configs, self.zeros_steps,
                               self.tares_N, self.reference_V, self.adc_bits)
        if processed_values is None:
            values.update(self._filter.process(values, sample.device_time_us, sample.sequence, self.calibrations, self.tares_N))
        else:
            values.update({key: processed_values[key] for key in FILTERED_COLUMNS})
            values.update({key: processed_values.get(key) for key in TEST_COLUMNS})
        row = {"run_id": self.run_uuid, "session_id": self.session_id, "sample_seq": sample.sequence,
               "device_time_us": sample.device_time_us,
               "elapsed_s": (sample.device_time_us - self.start_time_us) / 1e6 if self.start_time_us is not None else "",
               "host_rx_utc": host_time, **values}
        self._writer.writerow(row)
        self.rows += 1
        self._part_rows += 1
        self.manifest["parts"][-1]["rows"] = self._part_rows
        self.last_sequence, self.last_time_us = sample.sequence, sample.device_time_us

    def _flush(self) -> None:
        """Bound recoverable loss by flushing/fsyncing sample and event streams."""
        for stream in (self._file, self._events_file):
            stream.flush()
            os.fsync(stream.fileno())
        self._save_manifest()

    def _write_loop(self) -> None:
        """Drain a bounded queue until requested close, keeping all file I/O off acquisition."""
        last_flush = time.monotonic()
        try:
            while not self._stop.is_set() or not self.queue.empty():
                self.worker_alive_at = time.monotonic()
                try:
                    kind, value = self.queue.get(timeout=0.1)
                except queue.Empty:
                    kind = ""
                else:
                    try:
                        if kind == "sample":
                            if self.start_time_us is None and not self._stop.is_set():
                                if len(self._preroll) >= self.queue.maxsize:
                                    raise RecordingError("Run start was never confirmed before preroll filled")
                                self._preroll.append(value)
                            else:
                                while self._preroll:
                                    self._write_sample(*self._preroll.popleft())
                                self._write_sample(*value)
                        elif kind == "event":
                            self._event_writer.writerow(value)
                    finally:
                        self.queue.task_done()
                if time.monotonic() - last_flush >= 1:
                    self._flush()
                    last_flush = time.monotonic()
            while self._preroll:
                self._write_sample(*self._preroll.popleft())
            self._flush()
        except Exception as exc:
            self.error = f"Recording failed: {exc}"
            self.manifest["termination_reason"] = self.error
            self.manifest["status"] = "incomplete"
            try:
                self._save_manifest()
            except Exception:
                pass
        finally:
            for stream in (self._file, self._events_file):
                try:
                    stream.close()
                except Exception:
                    pass
            self.closed = True

    @property
    def finalized(self) -> bool:
        """Distinguish final metadata completion from the writer thread merely exiting."""
        return self._finalized

    def finish(self, reason: str, final_sequence: int | None = None, expected_acquired: int | None = None,
               complete: bool = True) -> dict[str, Any]:
        """Serialize finalization so close/disconnect cannot race a terminal-device barrier."""
        with self._finish_lock:
            if self._finalized:
                return dict(self.manifest)
            return self._finish_once(reason, final_sequence, expected_acquired, complete)

    def _finish_once(self, reason: str, final_sequence: int | None = None, expected_acquired: int | None = None,
               complete: bool = True) -> dict[str, Any]:
        """Drain writes and finalize only after device final-count/sequence reconciliation."""
        self._closing = True
        self._stop.set()
        self._thread.join(timeout=10)
        if self._thread.is_alive():
            self.error = "CSV writer did not drain within 10 seconds"
            complete = False
        if self.error or self.gap_count:
            complete = False
        if final_sequence is not None and self.last_sequence != final_sequence:
            complete = False
            reason += "; final sample sequence not received"
        if expected_acquired is not None and self.rows != expected_acquired:
            complete = False
            reason += "; device/host sample counts disagree"
        self.manifest.update(status="complete" if complete else "incomplete", termination_reason=reason,
                             finalized_utc=utc_now(), final_sequence=final_sequence,
                             expected_acquired=expected_acquired, recording_error=self.error)
        if not self._thread.is_alive():
            self._save_manifest()
        self._finalized = True
        return dict(self.manifest)

    def summary(self) -> dict[str, Any]:
        """Return small live writer status without exposing the full measurement data."""
        return {"run_id": self.run_uuid, "directory": str(self.directory), "rows": self.rows,
                "queue_depth": self.queue.qsize(), "queue_capacity": self.queue.maxsize,
                "error": self.error, "closed": self._finalized, "writer_closed": self.closed, "gaps": self.gap_count,
                "status": self.manifest["status"], "termination_reason": self.manifest["termination_reason"]}


def run_rows(directory: Path) -> Iterable[dict[str, str]]:
    """Iterate valid CSV rows from manifest-listed parts using constant memory."""
    manifest = json.loads((directory / "metadata.json").read_text())
    for part in manifest["parts"]:
        filename = part["file"]
        if Path(filename).name != filename:
            raise ValidationError("Run manifest contains an invalid CSV part path")
        with (directory / filename).open(newline="", encoding="utf-8") as stream:
            # Our writer always terminates complete rows. Ignore a crash-truncated tail.
            reader = csv.DictReader(line for line in stream if line.endswith(("\n", "\r")))
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    continue  # recover complete rows after a truncated final write
                yield row


def export_csv(directory: Path, output: Path, columns: list[str] | None = None,
               start_s: float | None = None, end_s: float | None = None,
               average_hz: float | None = None) -> dict[str, Any]:
    """Stream a derived CSV using constant-memory bucket statistics and preserve source files."""
    directory, output = directory.resolve(), output.expanduser().resolve()
    if output.parent == directory and output.name.startswith(("samples_", "events")):
        raise ValidationError("Exports cannot overwrite original run data")
    if output.exists():
        raise ValidationError("Choose a new export filename; existing files are never overwritten")
    selected = list(COLUMNS) if columns is None else columns
    if not isinstance(selected, list) or not selected or any(name not in COLUMNS for name in selected):
        raise ValidationError("Choose valid CSV columns")
    if len(set(selected)) != len(selected):
        raise ValidationError("CSV columns must not be repeated")
    start_s = finite(start_s, "Export start time") if start_s is not None else None
    end_s = finite(end_s, "Export end time") if end_s is not None else None
    if start_s is not None and end_s is not None and start_s > end_s:
        raise ValidationError("Export start time must precede end time")
    manifest = json.loads((directory / "metadata.json").read_text())
    source_rate = manifest.get("recipe", {}).get("rate_hz", 100)
    if average_hz is not None:
        average_hz = finite(average_hz, "Export averaging rate", 1e-12, source_rate)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name + ".partial")
    rows_written = skipped_unanchored = 0
    warning_columns = {"cell1_over_200lbf", "cell2_over_200lbf"} & set(selected)
    settled_columns = {"cell1_filter_settled", "cell2_filter_settled"} & set(selected)
    averaged_columns = set(selected) - {"run_id", "host_rx_utc", "sample_seq", "machine_state", "quality_flags", "session_id"} - warning_columns - settled_columns
    warnings: dict[str, int] = {}
    bucket_index: int | None = None
    first_row: dict[str, str] | None = None
    sums: dict[str, float] = {}
    counts: dict[str, int] = {}
    quality = 0

    def emit_bucket(writer: csv.DictWriter) -> None:
        """Write one bucket using bounded sums, counts, and its first record's identity."""
        nonlocal rows_written
        if first_row is None:
            return
        values: dict[str, Any] = {key: first_row.get(key, "") for key in selected}
        for key in averaged_columns:
            values[key] = sums[key] / counts[key] if counts.get(key, 0) else ""
        if "quality_flags" in selected:
            values["quality_flags"] = quality
        for key in warning_columns | settled_columns:
            values[key] = warnings.get(key, "")
        writer.writerow(values)
        rows_written += 1

    try:
        with temporary.open("x", newline="", encoding="utf-8") as stream:
            writer = csv.DictWriter(stream, selected)
            writer.writeheader()
            for row in run_rows(directory):
                raw_elapsed = row.get("elapsed_s", "")
                if not raw_elapsed:
                    if average_hz or start_s is not None or end_s is not None:
                        skipped_unanchored += 1
                        continue
                    writer.writerow({key: row.get(key, "") for key in selected})
                    rows_written += 1
                    continue
                elapsed = finite(raw_elapsed, "Recorded elapsed time")
                if start_s is not None and elapsed < start_s:
                    continue
                if end_s is not None and elapsed > end_s:
                    continue
                if not average_hz:
                    writer.writerow({key: row.get(key, "") for key in selected})
                    rows_written += 1
                    continue
                index = math.floor(elapsed * average_hz)
                if bucket_index != index:
                    emit_bucket(writer)
                    first_row = row
                    bucket_index = index
                    sums, counts, quality = {}, {}, 0
                    warnings = {}
                for key in warning_columns:
                    value = row.get(key, "")
                    if value != "":
                        warnings[key] = warnings.get(key, 0) | int(value)
                for key in settled_columns:
                    value = row.get(key, "")
                    if value != "":
                        warnings[key] = warnings.get(key, 1) & int(value)
                for key in averaged_columns:
                    value = row.get(key, "")
                    if value != "":
                        sums[key] = sums.get(key, 0.0) + finite(value, f"Recorded {key}")
                        counts[key] = counts.get(key, 0) + 1
                quality |= int(row["quality_flags"])
            if average_hz:
                emit_bucket(writer)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(output)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    result = {"source_run": str(directory), "output": str(output), "rows": rows_written,
              "columns": selected, "start_s": start_s, "end_s": end_s,
              "averaging_hz": average_hz, "skipped_unanchored_rows": skipped_unanchored,
              "averaging_method": "arithmetic mean per device-time bucket; quality and load warning flags OR; first identity/state" if average_hz else None,
              "exported_utc": utc_now()}
    atomic_json(output.with_suffix(output.suffix + ".metadata.json"), result)
    return result
