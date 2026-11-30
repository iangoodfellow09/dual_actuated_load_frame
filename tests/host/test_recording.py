"""Streaming file tests verify rotation, provenance, quality, and recovery behavior."""
import csv
import json
from pathlib import Path
import pytest
from loadframe.calibration import demo_calibration
from loadframe.errors import RecordingError, ValidationError
from loadframe.models import AxisConfig, Recipe
from loadframe.protocol import Sample, Quality
from loadframe.recording import RunLogger, run_rows, export_csv, sample_values


def sample(sequence, quality=0x80F3):
    return Sample(5, sequence, 86_400_000_000 + sequence * 10000, 512, 550,
                  sequence, -sequence, sequence + 1, -sequence - 1, 3, quality)


def recorder(tmp_path):
    return RunLogger(tmp_path, "rotating", "operator", Recipe(duration_s=1),
                     [demo_calibration(1), demo_calibration(2)], [AxisConfig(), AxisConfig()],
                     7, True, rotate_rows=3, disk_reserve_bytes=0)


def test_rotation_preroll_timestamp_and_derived_export(tmp_path):
    logger = recorder(tmp_path)
    logger.append(sample(1))
    logger.set_start(sample(2).device_time_us, 5)
    for index in range(2, 9):
        logger.append(sample(index))
    manifest = logger.finish("completed", final_sequence=8, expected_acquired=8)
    assert manifest["status"] == "complete"
    assert [part["rows"] for part in manifest["parts"]] == [3, 3, 2]
    rows = list(run_rows(logger.directory))
    assert len(rows) == 8
    assert float(rows[0]["elapsed_s"]) == -.01
    assert rows[0]["device_time_us"].startswith("86400")
    original = (logger.directory / "samples_0001.csv").read_bytes()
    exported = export_csv(logger.directory, logger.directory / "selected.csv",
                          columns=["sample_seq", "elapsed_s", "cell1_force_N"], start_s=.0, end_s=.025)
    assert exported["rows"] == 3
    assert (logger.directory / "samples_0001.csv").read_bytes() == original
    with pytest.raises(ValidationError):
        export_csv(logger.directory, logger.directory / "samples_0001.csv")
    with pytest.raises(ValidationError):
        export_csv(logger.directory, logger.directory / "selected.csv")
    assert logger.finish("a concurrent close must not overwrite completion", complete=False)["status"] == "complete"


def test_missing_sample_and_final_count_cannot_be_complete(tmp_path):
    logger = recorder(tmp_path)
    logger.set_start(sample(1).device_time_us, 5)
    logger.append(sample(1))
    logger.append(sample(3))
    manifest = logger.finish("gap", final_sequence=3, expected_acquired=3)
    assert manifest["status"] == "incomplete"
    assert manifest["sequence_gap_count"] == 1
    assert "counts disagree" in manifest["termination_reason"]


def test_force_invalidity_keeps_raw_evidence():
    value = sample_values(sample(1, int(Quality.CELL1_VALID | Quality.CELL2_VALID | Quality.CELL1_CLIPPED)),
                          [demo_calibration(1), demo_calibration(2)], [AxisConfig(), AxisConfig()],
                          [0, 0], [0, 0], 5, 10)
    assert value["cell1_force_N"] is None
    assert value["cell1_adc_raw"] == 512
    assert value["cell1_voltage_V"] is not None
    assert value["cell2_force_N"] is not None


@pytest.mark.parametrize('reference_bit', [Quality.REFERENCE1_VALID, Quality.REFERENCE2_VALID])
def test_unreferenced_position_does_not_claim_a_distance(reference_bit):
    flags = int(Quality.CELL1_VALID | Quality.CELL2_VALID | reference_bit)
    value = sample_values(sample(2, flags), [demo_calibration(1), demo_calibration(2)],
                          [AxisConfig(), AxisConfig()], [0, 0], [0, 0], 5, 10)
    referenced_axis = 1 if reference_bit == Quality.REFERENCE1_VALID else 2
    unreferenced_axis = 3 - referenced_axis
    assert value[f'axis{referenced_axis}_position_est_mm'] is not None
    assert value[f'axis{unreferenced_axis}_position_est_mm'] is None
    assert value[f'axis{unreferenced_axis}_target_mm'] is None
    assert value['axis1_position_est_steps'] == 2
    assert value['axis2_position_est_steps'] == -2
    assert value['cell1_force_N'] is not None


def test_export_averages_without_retaining_an_entire_day(tmp_path):
    logger = recorder(tmp_path)
    logger.set_start(sample(1).device_time_us, 5)
    for index in range(1, 9):
        logger.append(sample(index))
    logger.finish("completed", final_sequence=8, expected_acquired=8)
    exported = export_csv(logger.directory, logger.directory / "averaged.csv", average_hz=.00001)
    assert exported["rows"] == 1
    with (logger.directory / "averaged.csv").open() as stream:
        row = next(csv.DictReader(stream))
    assert float(row["axis1_position_est_steps"]) == 4.5
    assert int(row["quality_flags"]) == 0x80F3
    assert exported["averaging_method"]
