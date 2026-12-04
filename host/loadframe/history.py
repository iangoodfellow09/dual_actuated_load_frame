"""Bounded historical run previews and provenance-bound derived plot images."""

from __future__ import annotations

import base64
import binascii
import csv
from datetime import datetime
import json
import math
import os
from pathlib import Path
import secrets
import struct
from typing import Any, Callable, Iterator
import zlib

from .calibration import atomic_json, utc_now
from .errors import ValidationError
from .models import finite


SERIES = ("cell1_net_force_N", "cell2_net_force_N", "axis1_position_est_mm", "axis2_position_est_mm")
FILTERED_SERIES = ("cell1_filtered_net_force_N", "cell2_filtered_net_force_N")
ALL_SERIES_MASK = (1 << len(SERIES)) - 1
PLOT_TYPES = {"force_time", "force_distance"}
MAX_PNG_BYTES = 4 * 1024 * 1024


def _manifest(directory: Path) -> dict[str, Any]:
    """Read a bounded manifest and verify every measurement part stays within the run."""
    manifest_path = directory / "metadata.json"
    if manifest_path.stat().st_size > 2 * 1024 * 1024:
        raise ValidationError("Run metadata is too large to review")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValidationError("This run's metadata cannot be read") from exc
    if not isinstance(manifest, dict) or not isinstance(manifest.get("parts"), list):
        raise ValidationError("Run metadata has no valid sample-part list")
    if len(manifest["parts"]) > 4096:
        raise ValidationError("This run has too many sample parts to review")
    for part in manifest["parts"]:
        name = part.get("file") if isinstance(part, dict) else None
        if not isinstance(name, str) or Path(name).name != name:
            raise ValidationError("Run metadata contains an invalid sample-part path")
        path = (directory / name).resolve()
        if path.parent != directory or not path.is_file():
            raise ValidationError("A recorded sample part is missing or outside the run folder")
    return manifest


def _rows(directory: Path, manifest: dict[str, Any]) -> Iterator[dict[str, str]]:
    """Stream complete CSV rows without loading an entire part or run into memory."""
    for part in manifest["parts"]:
        with (directory / part["file"]).open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(line for line in stream if line.endswith(("\n", "\r")))
            if not reader.fieldnames or not {"elapsed_s", "sample_seq"}.issubset(reader.fieldnames):
                raise ValidationError("Recorded samples lack time or sequence columns")
            for row in reader:
                if None not in row and not any(value is None for value in row.values()):
                    yield row


def _optional(value: Any) -> float | None:
    """Return a finite recorded numeric value, preserving absent/invalid measurements."""
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _point(row: dict[str, str]) -> dict[str, Any] | None:
    """Convert the small historical plot schema without manufacturing missing values."""
    elapsed = _optional(row.get("elapsed_s"))
    sequence = _optional(row.get("sample_seq"))
    if elapsed is None or sequence is None or sequence != int(sequence) or not 0 <= sequence <= 0xFFFFFFFF:
        return None
    flags_value = _optional(row.get("quality_flags", 0))
    flags = int(flags_value) if flags_value is not None and flags_value == int(flags_value) else 0
    point: dict[str, Any] = {"elapsed_s": elapsed, "sample_seq": int(sequence), "quality_flags": flags}
    for key in (*SERIES, *FILTERED_SERIES, "cell1_force_N", "cell2_force_N", "cell1_filtered_force_N", "cell2_filtered_force_N"):
        point[key] = _optional(row.get(key))
    point["device_time_us"] = row.get("device_time_us") or None
    # Keep invalid data empty even if an older CSV happened to write a numeric force.
    for channel, invalid in ((1, 4 | 1024), (2, 8 | 2048)):
        if not flags & (1 << (channel - 1)) or flags & invalid:
            point[f"cell{channel}_net_force_N"] = point[f"cell{channel}_force_N"] = None
            point[f"cell{channel}_filtered_net_force_N"] = point[f"cell{channel}_filtered_force_N"] = None
        if not flags & (1 << (channel + 3)):
            point[f"axis{channel}_position_est_mm"] = None
    return point


def _summary(manifest: dict[str, Any]) -> dict[str, Any]:
    """Return operator-facing provenance rather than raw implementation diagnostics."""
    recipe = manifest.get("recipe", {})
    return {"run_uuid": manifest.get("run_uuid"), "specimen": manifest.get("specimen", "Recorded test"),
            "operator": manifest.get("operator", ""), "created_utc": manifest.get("created_utc"),
            "started_utc": manifest.get("started_utc"), "status": manifest.get("status", "unknown"),
            "termination_reason": manifest.get("termination_reason", ""),
            "simulated": bool(manifest.get("simulated")), "sample_count": manifest.get("sample_count", 0),
            "sequence_gap_count": manifest.get("sequence_gap_count", 0),
            "rate_hz": recipe.get("rate_hz"), "duration_s": recipe.get("duration_s"),
            "calibration_ids": manifest.get("calibration_ids", []),
            "position_source": manifest.get("position_source", "emitted_step_estimate"),
            "filtering": manifest.get("filtering"),
            "adc_reference_V": manifest.get("adc_reference_V"), "adc_bits": manifest.get("adc_bits")}


def read_run_data(directory: Path, start_s: float | None = None, end_s: float | None = None,
                  max_points: int = 1200, progress: Callable[[int], None] | None = None) -> dict[str, Any]:
    """Read a full or selected interval using bounded min/max envelope decimation.

    Two streaming passes establish the actual recorded time range then preserve
    extrema for both forces and estimated positions. Prefix gap counters propagate
    discontinuities through omitted rows, so decimation never draws across an
    unrepresented invalid interval or missing sequence. At most max_points records
    are retained regardless of test duration.
    """
    directory = Path(directory).expanduser().resolve()
    manifest = _manifest(directory)
    series = SERIES + FILTERED_SERIES if manifest.get("filtering", {}).get("enabled") else SERIES
    all_series_mask = (1 << len(series)) - 1
    start_s = finite(start_s, "Review start time") if start_s is not None else None
    end_s = finite(end_s, "Review end time") if end_s is not None else None
    limit = finite(max_points, "Preview point limit", 100, 5000)
    if limit != int(limit):
        raise ValidationError("Preview point limit must be a whole number")
    limit = int(limit)
    if start_s is not None and end_s is not None and start_s > end_s:
        raise ValidationError("Review start time must precede end time")
    source_rows = valid_time_rows = 0
    first_time: float | None = None
    last_time: float | None = None
    for row in _rows(directory, manifest):
        source_rows += 1
        elapsed = _optional(row.get("elapsed_s"))
        if elapsed is not None:
            valid_time_rows += 1
            first_time = elapsed if first_time is None else min(first_time, elapsed)
            last_time = elapsed if last_time is None else max(last_time, elapsed)
        if progress and source_rows % 50000 == 0:
            progress(source_rows)
    lo = start_s if start_s is not None else first_time
    hi = end_s if end_s is not None else last_time
    result: dict[str, Any] = {"run_dir": str(directory), "run_uuid": manifest.get("run_uuid"),
        "metadata": _summary(manifest), "range": {"recorded_start_s": first_time, "recorded_end_s": last_time,
        "start_s": lo, "end_s": hi}, "source_rows": source_rows, "selected_rows": 0,
        "unanchored_rows": source_rows - valid_time_rows, "points": [], "max_points": limit,
        "decimated": False, "method": "time-bucket extrema; raw source unchanged", "warnings": []}
    if lo is None or hi is None:
        result["warnings"].append("No device-anchored elapsed time is available; raw CSV data remain accessible.")
        return result
    # Each bucket retains first/last plus min/max for four plotted series.
    bucket_count = max(1, limit // (2 + 2 * len(series)))
    buckets: dict[int, dict[str, Any]] = {}
    gaps = [0] * len(series)
    previous: dict[str, Any] | None = None
    missing_events = 0
    for order, row in enumerate(_rows(directory, manifest)):
        point = _point(row)
        if point is None:
            gaps = [gap + 1 for gap in gaps]
            continue
        elapsed = point["elapsed_s"]
        if elapsed < lo or elapsed > hi:
            continue
        if previous is not None:
            discontinuity = ((point["sample_seq"] - previous["sample_seq"]) & 0xFFFFFFFF) != 1 or elapsed <= previous["elapsed_s"]
            if discontinuity:
                gaps = [gap + 1 for gap in gaps]
                missing_events += 1
        for index, key in enumerate(series):
            if point[key] is None:
                gaps[index] += 1
        point["_order"], point["_gaps"] = order, tuple(gaps)
        result["selected_rows"] += 1
        index = min(bucket_count - 1, max(0, int((elapsed - lo) / (hi - lo) * bucket_count))) if hi > lo else 0
        bucket = buckets.setdefault(index, {"first": point, "last": point, "minimum": [None] * len(series), "maximum": [None] * len(series)})
        bucket["last"] = point
        for series_index, key in enumerate(series):
            value = point[key]
            if value is None:
                continue
            if bucket["minimum"][series_index] is None or value < bucket["minimum"][series_index][key]:
                bucket["minimum"][series_index] = point
            if bucket["maximum"][series_index] is None or value > bucket["maximum"][series_index][key]:
                bucket["maximum"][series_index] = point
        previous = point
    retained: dict[int, dict[str, Any]] = {}
    for bucket in buckets.values():
        for point in [bucket["first"], bucket["last"], *bucket["minimum"], *bucket["maximum"]]:
            if point is not None:
                retained[point["_order"]] = point
    prior_counts: tuple[int, ...] | None = None
    for point in sorted(retained.values(), key=lambda point: point["_order"]):
        counts = point.pop("_gaps")
        point.pop("_order")
        mask = all_series_mask if prior_counts is None else sum(1 << index for index, (before, after) in enumerate(zip(prior_counts, counts)) if before != after)
        point["series_break_mask"] = mask
        point["break_before"] = bool(mask)
        prior_counts = counts
        result["points"].append(point)
    result["decimated"] = result["selected_rows"] > len(result["points"])
    result["discontinuity_events"] = missing_events
    if missing_events:
        result["warnings"].append(f"{missing_events} sequence/time discontinuities are shown as breaks in the plots.")
    if not result["selected_rows"]:
        result["warnings"].append("No recorded scans fall within the selected interval.")
    if result["metadata"]["status"] != "complete":
        result["warnings"].append("This run is not marked complete; inspect its stop reason and data quality.")
    return result


def _validated_png(data_url: str) -> bytes:
    """Accept bounded actual PNG images, verifying chunk framing, CRC, and dimensions."""
    prefix = "data:image/png;base64,"
    if not isinstance(data_url, str) or not data_url.startswith(prefix) or len(data_url) > MAX_PNG_BYTES * 4 // 3 + 128:
        raise ValidationError("Provide a PNG plot image no larger than 4 MiB")
    try:
        image = base64.b64decode(data_url[len(prefix):], validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValidationError("Plot image contains invalid PNG encoding") from exc
    if len(image) > MAX_PNG_BYTES or not image.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("Plot image is not a valid PNG")
    offset, chunks, ended, has_data = 8, 0, False, False
    while offset + 12 <= len(image):
        length = struct.unpack_from(">I", image, offset)[0]
        end = offset + 12 + length
        if end > len(image):
            raise ValidationError("Plot image has a truncated PNG chunk")
        kind, data = image[offset + 4:offset + 8], image[offset + 8:offset + 8 + length]
        crc = struct.unpack_from(">I", image, offset + 8 + length)[0]
        if zlib.crc32(kind + data) & 0xFFFFFFFF != crc:
            raise ValidationError("Plot image PNG checksum failed")
        if chunks == 0:
            if kind != b"IHDR" or length != 13:
                raise ValidationError("Plot image lacks a valid PNG header")
            width, height = struct.unpack_from(">II", data)
            if not 1 <= width <= 4096 or not 1 <= height <= 4096:
                raise ValidationError("Plot image dimensions must be between 1 and 4096 pixels")
        elif kind == b"IHDR":
            raise ValidationError("Plot image contains repeated PNG headers")
        has_data |= kind == b"IDAT"
        chunks += 1
        offset = end
        if kind == b"IEND":
            ended = length == 0 and offset == len(image)
            break
    if not ended or not has_data:
        raise ValidationError("Plot image is incomplete")
    return image


def save_plot(directory: Path, data_url: str, plot_type: str = "force_time",
              start_s: float | None = None, end_s: float | None = None,
              expected_run_uuid: str | None = None, signal: str = "raw") -> dict[str, Any]:
    """Write a new derived PNG and provenance beside one known source run, never overwrite."""
    directory = Path(directory).expanduser().resolve()
    manifest = _manifest(directory)
    if expected_run_uuid is not None and expected_run_uuid != manifest.get("run_uuid"):
        raise ValidationError("The plot source identity differs from the selected run; reload its measurements")
    if plot_type not in PLOT_TYPES:
        raise ValidationError("Choose force/time or force/estimated-distance plot")
    if signal not in {"raw", "filtered"}:
        raise ValidationError("Choose raw or filtered force for the plot")
    if signal == "filtered" and not (manifest.get("filtering") or {}).get("enabled"):
        raise ValidationError("This older run has no recorded filtered measurements")
    start_s = finite(start_s, "Plot start time") if start_s is not None else None
    end_s = finite(end_s, "Plot end time") if end_s is not None else None
    if start_s is not None and end_s is not None and start_s > end_s:
        raise ValidationError("Plot start must precede plot end")
    image = _validated_png(data_url)
    destination = directory / f"plot_{plot_type}_{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(3)}.png"
    with destination.open("xb") as stream:
        stream.write(image)
        stream.flush()
        os.fsync(stream.fileno())
    metadata = {"source_run": str(directory), "run_uuid": manifest.get("run_uuid"),
                "plot_type": plot_type, "start_s": start_s, "end_s": end_s,
                "signal": signal, "filtering": manifest.get("filtering") if signal == "filtered" else None,
                "position_source": "emitted_step_estimate", "exported_utc": utc_now(),
            "note": "Derived display image; full-resolution measurement CSV is unchanged"}
    atomic_json(destination.with_suffix(".png.metadata.json"), metadata)
    return {"output": str(destination), "metadata": str(destination.with_suffix(".png.metadata.json")), **metadata}
