"""Signed conditioner specification, honest provenance, and untared load warnings."""

import csv
import json
import time

import pytest

from loadframe.calibration import Calibration, demo_calibration
from loadframe.errors import ValidationError
from loadframe.loadcell_defaults import LBF_TO_N, nominal_calibration, over_warning
from loadframe.models import AxisConfig, Recipe
from loadframe.protocol import Sample, Quality
from loadframe.recording import RunLogger, export_csv, sample_values


def scan(sequence=1, raw1=938, raw2=85, quality=3):
    return Sample(0, sequence, sequence * 10000, raw1, raw2, 0, 0, 0, 0, 0, quality)


@pytest.mark.parametrize("voltage,lbf", [(0, -300), (2.5, 0), (5, 300), (1, -180), (4, 180)])
def test_nominal_endpoints_signs_and_unverified_status(voltage, lbf, tmp_path):
    for channel in (1, 2):
        cal = nominal_calibration(channel)
        assert cal.force(voltage) / LBF_TO_N == pytest.approx(lbf)
        assert cal.conversion_available and not cal.ready
        assert not cal.points and cal.verification is None and cal.calibration_id is None
        restored = Calibration.from_dict(cal.to_dict())
        assert restored.source == "nominal" and not restored.ready
        with pytest.raises(ValidationError, match="independently verify"):
            cal.save(tmp_path)


@pytest.mark.parametrize("lbf,warning", [(-300, 1), (-200.01, 1), (-200, 0), (0, 0), (200, 0), (200.01, 1), (300, 1)])
def test_warning_is_strictly_over_200_in_both_directions(lbf, warning):
    assert over_warning(lbf * LBF_TO_N) == warning
    assert over_warning(None) is None


def test_tare_cannot_hide_warning_and_clipping_retains_voltage_evidence():
    cals = [nominal_calibration(1), nominal_calibration(2)]
    configs = [AxisConfig(), AxisConfig()]
    untared = sample_values(scan(), cals, configs, [0, 0], [0, 0], 5, 10)
    assert untared['cell1_force_lbf'] > 200 and untared['cell2_force_lbf'] < -200
    tares = [untared[f'cell{i}_force_N'] for i in (1, 2)]
    net = sample_values(scan(), cals, configs, [0, 0], tares, 5, 10)
    assert net['cell1_net_force_lbf'] == net['cell2_net_force_lbf'] == 0
    assert net['cell1_over_200lbf'] == net['cell2_over_200lbf'] == 1
    clipped = sample_values(scan(raw1=1023, quality=int(Quality.CELL1_VALID | Quality.CELL2_VALID | Quality.CELL1_CLIPPED)), cals, configs, [0, 0], tares, 5, 10)
    assert clipped['cell1_force_N'] is None and clipped['cell1_over_200lbf'] is None
    assert clipped['cell1_voltage_V'] == 5


def test_coordinator_warns_on_absolute_load_and_does_not_certify_nominal(coordinator):
    c = coordinator
    c._stop_acquisition_and_drain(c.device)
    # Feed deterministic scans directly, with acquisition logically active.
    c.device._stop.set()
    c.device._thread.join(timeout=1)
    c.device._acq = True
    c.device._update_status()
    c.calibrations = [nominal_calibration(1, simulated=True), nominal_calibration(2, simulated=True)]
    for sequence in range(1, 101):
        c._sample(scan(sequence))
    assert [cell['status'] for cell in c.state(False)['load_warnings']['cells']] == ['overload', 'overload']
    c.command({'action': 'tare', 'channel': 1})
    c._sample(scan(101))
    assert c.latest['cell1_net_force_lbf'] == 0
    assert c.latest['cell1_over_200lbf'] == 1
    assert next(check for check in c.readiness() if check['code'] == 'calibration')['ready']
    assert next(check for check in c.readiness() if check['code'] == 'calibration')['warning']
    assert not any(cal.ready for cal in c.calibrations)
    assert len([event for event in c.events if event['event'] == 'load_warning']) == 2
    c._last_sample_at = time.monotonic() - 1
    assert all(cell['status'] == 'unavailable' for cell in c.state(False)['load_warnings']['cells'])
    c._sample(scan(102, raw1=1023, quality=7))
    assert c.state(False)['load_warnings']['cells'][0]['status'] == 'saturated'


def test_nominal_csv_has_signed_lbf_provenance_and_averaging_retains_warning(tmp_path):
    logger = RunLogger(tmp_path, 'nominal', 'tester', Recipe(duration_s=1),
                       [nominal_calibration(1), nominal_calibration(2)], [AxisConfig(), AxisConfig()],
                       1, False, disk_reserve_bytes=0)
    logger.set_start(10000, 0)
    logger.append(scan(1))
    logger.append(scan(2, raw1=512, raw2=512))
    logger.finish('test fixture', complete=False)
    manifest = json.loads((logger.directory / 'metadata.json').read_text())
    assert manifest['force_conversion_sources'] == ['nominal', 'nominal']
    assert manifest['calibration_ids'] == [None, None]
    snapshot = json.loads((logger.directory / 'calibration_cell1.json').read_text())
    assert not snapshot['ready'] and snapshot['source'] == 'nominal' and not snapshot['points']
    output = logger.directory / 'averaged.csv'
    export_csv(logger.directory, output, average_hz=1)
    row = next(csv.DictReader(output.open()))
    assert row['cell1_over_200lbf'] == row['cell2_over_200lbf'] == '1'
    assert float(row['cell1_force_lbf']) > 0 and float(row['cell2_force_lbf']) < 0


def test_measured_calibration_serialization_keeps_existing_content_identity(tmp_path):
    cal = demo_calibration(1)
    cal.simulated = False
    cal.calibration_id = None
    path = cal.save(tmp_path)
    original = json.loads(path.read_text())
    assert 'source' not in original and 'nominal_spec' not in original
    loaded = Calibration.from_dict(original)
    assert loaded.ready and loaded.source == 'measured'
    assert loaded.to_dict() == original
