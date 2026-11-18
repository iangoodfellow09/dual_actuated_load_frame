"""Historical plots retain source identity, extrema, quality, and bounded memory."""

import base64
import csv
import json
from pathlib import Path
import struct
import zlib

import pytest

from loadframe.errors import ValidationError
from loadframe.history import read_run_data, save_plot
from loadframe.recording import COLUMNS


def recorded_run(tmp_path, name="run-a", count=1000, parts=2):
    """Create deterministic recorded CSV parts with independently identifiable runs."""
    directory = tmp_path / name
    directory.mkdir()
    metadata = {"run_uuid": name, "specimen": f"Specimen {name}", "operator": "Operator",
                "created_utc": "2026-11-18T15:00:00Z", "status": "complete", "termination_reason": "Programmed duration completed",
                "sample_count": count, "recipe": {"rate_hz": 100, "duration_s": count / 100},
                "simulated": True, "calibration_ids": ["cell-one", "cell-two"], "parts": []}
    offset = 0
    for part_index in range(parts):
        name = f"samples_{part_index + 1:04}.csv"
        length = count // parts if part_index < parts - 1 else count - offset
        metadata["parts"].append({"file": name, "rows": length})
        with (directory / name).open("w", newline="") as stream:
            writer = csv.DictWriter(stream, COLUMNS)
            writer.writeheader()
            for index in range(offset, offset + length):
                force = 900 if index == 137 else float(index % 71)
                force2 = -900 if index == 713 else -float(index % 53)
                row = {"run_id": metadata["run_uuid"], "sample_seq": index + 1,
                       "elapsed_s": (index - 2) / 100, "device_time_us": index * 10000,
                       "cell1_force_N": force + 10, "cell2_force_N": force2 - 5,
                       "cell1_net_force_N": force, "cell2_net_force_N": force2,
                       "axis1_position_est_mm": (index % 300) / 100,
                       "axis2_position_est_mm": -(index % 200) / 100,
                       "quality_flags": 243}
                writer.writerow(row)
        offset += length
    (directory / "metadata.json").write_text(json.dumps(metadata))
    return directory


def png_url(width=2, height=2):
    """Generate a minimal actual PNG, with bounded dimensions and valid chunk CRCs."""
    def chunk(kind, payload):
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    pixels = b"\0\xff\xff\xff\xff\xff\xff" * height
    image = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")
    return "data:image/png;base64," + base64.b64encode(image).decode()


def test_preview_is_bounded_and_preserves_extrema_across_parts(tmp_path):
    directory = recorded_run(tmp_path, count=10000)
    result = read_run_data(directory, max_points=200)
    assert result["run_uuid"] == "run-a"
    assert result["metadata"]["specimen"] == "Specimen run-a"
    assert result["source_rows"] == result["selected_rows"] == 10000
    assert 1 < len(result["points"]) <= 200
    assert result["decimated"]
    assert max(point["cell1_net_force_N"] for point in result["points"]) == 900
    assert min(point["cell2_net_force_N"] for point in result["points"]) == -900
    assert result["points"][0]["elapsed_s"] == -.02
    assert result["points"][-1]["sample_seq"] == 10000


def test_interval_and_run_identity_never_use_another_run(tmp_path):
    first = recorded_run(tmp_path, "run-a")
    second = recorded_run(tmp_path, "run-b", count=400)
    result = read_run_data(first, start_s=.5, end_s=1.2, max_points=200)
    assert result["run_uuid"] == "run-a"
    assert result["run_dir"] == str(first)
    assert all(.5 <= point["elapsed_s"] <= 1.2 for point in result["points"])
    other = read_run_data(second, max_points=200)
    assert other["run_uuid"] == "run-b"
    assert other["metadata"]["sample_count"] == 400
    assert result["metadata"]["sample_count"] == 1000


def test_decimated_missing_values_and_sequence_gaps_break_curves(tmp_path):
    directory = recorded_run(tmp_path, count=1000, parts=1)
    source = directory / "samples_0001.csv"
    with source.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    # These ordinary rows are unlikely to be retained as extrema in a coarse overview.
    rows[377]["cell1_net_force_N"] = ""
    rows[378]["cell1_net_force_N"] = ""
    for index in range(600, len(rows)):
        rows[index]["sample_seq"] = int(rows[index]["sample_seq"]) + 4
    with source.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader(); writer.writerows(rows)
    result = read_run_data(directory, max_points=100)
    points = result["points"]
    before = [point for point in points if point["elapsed_s"] < 3.75]
    after = [point for point in points if point["elapsed_s"] > 3.76]
    assert before and after
    first_after = after[0]
    assert first_after["series_break_mask"] & 1
    assert result["discontinuity_events"] == 1
    assert any(point["series_break_mask"] == 15 and point["sample_seq"] >= 605 for point in points)


def test_invalid_force_quality_is_not_plotted_as_valid(tmp_path):
    directory = recorded_run(tmp_path, count=50, parts=1)
    source = directory / "samples_0001.csv"
    with source.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[25]["quality_flags"] = str(243 | 1024)
    with source.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader(); writer.writerows(rows)
    result = read_run_data(directory, max_points=1000)
    bad = next(point for point in result["points"] if point["sample_seq"] == 26)
    assert bad["cell1_force_N"] is None
    assert bad["cell1_net_force_N"] is None
    assert bad["cell2_force_N"] is not None


def test_empty_or_unanchored_run_explains_missing_plot(tmp_path):
    directory = recorded_run(tmp_path, count=0, parts=1)
    result = read_run_data(directory)
    assert not result["points"]
    assert result["range"]["start_s"] is None
    assert "No device-anchored" in result["warnings"][0]


def test_lost_position_reference_breaks_distance_but_preserves_valid_force(tmp_path):
    directory = recorded_run(tmp_path, count=20, parts=1)
    source = directory / "samples_0001.csv"
    with source.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows[10]["quality_flags"] = str(243 & ~16)
    with source.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader(); writer.writerows(rows)
    result = read_run_data(directory, max_points=1000)
    affected = next(point for point in result["points"] if point["sample_seq"] == 11)
    assert affected["axis1_position_est_mm"] is None
    assert affected["cell1_net_force_N"] is not None
    assert affected["axis2_position_est_mm"] is not None
    assert affected["series_break_mask"] & 4


@pytest.mark.parametrize("arguments", [{"max_points": 20}, {"max_points": 100.5}, {"max_points": 100000},
                                        {"start_s": float("nan")}, {"start_s": 5, "end_s": 2}])
def test_review_rejects_invalid_limits(tmp_path, arguments):
    with pytest.raises(ValidationError):
        read_run_data(recorded_run(tmp_path), **arguments)


def test_review_rejects_part_path_escape_and_symlink(tmp_path):
    directory = recorded_run(tmp_path)
    metadata = json.loads((directory / "metadata.json").read_text())
    metadata["parts"][0]["file"] = "../outside.csv"
    (directory / "metadata.json").write_text(json.dumps(metadata))
    with pytest.raises(ValidationError):
        read_run_data(directory)
    metadata["parts"][0]["file"] = "outside.csv"
    (tmp_path / "outside.csv").write_text("elapsed_s,sample_seq\n0,1\n")
    (directory / "outside.csv").symlink_to(tmp_path / "outside.csv")
    (directory / "metadata.json").write_text(json.dumps(metadata))
    with pytest.raises(ValidationError):
        read_run_data(directory)


def test_selected_plot_is_exclusive_and_carries_source_provenance(tmp_path):
    first, second = recorded_run(tmp_path, "run-a"), recorded_run(tmp_path, "run-b")
    result = save_plot(first, png_url(), start_s=.2, end_s=2)
    image = Path(result["output"])
    metadata = json.loads(image.with_suffix(".png.metadata.json").read_text())
    assert image.parent == first
    assert metadata["run_uuid"] == "run-a"
    assert metadata["source_run"] == str(first)
    assert metadata["start_s"] == .2
    assert not list(second.glob("*.png"))
    another = save_plot(first, png_url(), plot_type="force_distance")
    assert another["output"] != result["output"]
    assert image.exists()
    with pytest.raises(ValidationError, match="source identity"):
        save_plot(second, png_url(), expected_run_uuid="run-a")


@pytest.mark.parametrize("image", ["not an image", "data:image/png;base64,AAA=", png_url(5000, 2)])
def test_plot_rejects_non_png_or_unbounded_image(tmp_path, image):
    with pytest.raises(ValidationError):
        save_plot(recorded_run(tmp_path), image)
