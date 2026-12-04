"""Filtering preserves raw evidence, dynamic response, and immediate protection."""

import copy
import csv
import json
import math

import pytest

from loadframe.calibration import Calibration, CalibrationPoint
from loadframe.errors import ValidationError
from loadframe.filtering import LowPass, MeasurementFilter, calibration_window
from loadframe.loadcell_defaults import nominal_calibration
from loadframe.models import AxisConfig, Recipe
from loadframe.protocol import Sample
from loadframe.recording import RunLogger, sample_values, export_csv
from loadframe.history import read_run_data


def converted(sequence, raw=512, flags=3):
    sample = Sample(0, sequence, sequence * 10000, raw, 512, 0, 0, 0, 0, 0, flags)
    values = sample_values(sample, [nominal_calibration(1), nominal_calibration(2)],
                           [AxisConfig(), AxisConfig()], [0, 0], [0, 0], 5, 10)
    return sample, values


def test_filter_preserves_dc_and_known_10Hz_amplitude_and_phase():
    filt = LowPass()
    for _ in range(30):
        assert filt.update(2.5) == pytest.approx(2.5)
    x = []; y = []
    for n in range(1000):
        value = math.sin(2 * math.pi * 10 * n / 100)
        output = filt.update(value)
        if n >= 500:
            x.append(n); y.append(output)
    sine = 2 / len(y) * sum(value * math.sin(2 * math.pi * .1 * n) for n, value in zip(x, y))
    cosine = 2 / len(y) * sum(value * math.cos(2 * math.pi * .1 * n) for n, value in zip(x, y))
    assert math.hypot(sine, cosine) == pytest.approx(.9944733468, abs=1e-9)
    assert math.degrees(math.atan2(cosine, sine)) == pytest.approx(-27.19152172, abs=1e-7)


def test_one_scan_overload_is_visible_raw_even_when_filtered_load_is_lower():
    bank = MeasurementFilter(); cals = [nominal_calibration(1), nominal_calibration(2)]
    for n in range(1, 30):
        sample, raw = converted(n)
        bank.process(raw, sample.device_time_us, n, cals, [0, 0])
    sample, raw = converted(30, 950)
    original = copy.deepcopy(raw)
    values = bank.process(raw, sample.device_time_us, 30, cals, [0, 0])
    assert raw == original
    assert raw['cell1_over_200lbf'] == 1
    assert raw['cell1_force_lbf'] > 200
    assert values['cell1_filtered_force_lbf'] < 200


def test_invalid_readings_and_scan_gaps_reset_filter_without_inventing_force():
    bank = MeasurementFilter(); cals = [nominal_calibration(1), nominal_calibration(2)]
    for n in range(1, 25):
        s, v = converted(n, 600)
        bank.process(v, s.device_time_us, n, cals, [0, 0])
    s, v = converted(25, 1023, 7)
    result = bank.process(v, s.device_time_us, 25, cals, [0, 0])
    assert result['cell1_filtered_voltage_V'] is None and result['cell1_filtered_force_N'] is None
    s, v = converted(26, 512)
    result = bank.process(v, s.device_time_us, 26, cals, [0, 0])
    assert result['cell1_filtered_voltage_V'] == pytest.approx(v['cell1_voltage_V'])
    assert result['cell1_filter_settled'] == 0
    s, v = converted(30, 700)
    result = bank.process(v, s.device_time_us, 30, cals, [0, 0])
    assert result['cell1_filtered_voltage_V'] == pytest.approx(v['cell1_voltage_V'])
    assert result['cell2_filter_settled'] == 0


def test_static_capture_accepts_averaged_noise_keeps_all_evidence_and_ui_is_read_only(tmp_path):
    raw = [512 + (8 if n % 2 else -8) for n in range(200)]
    times = [n * 10000 for n in range(200)]
    with pytest.raises(ValidationError, match='not stable'):
        CalibrationPoint.capture(raw, times, 0, 5, 10)
    point = CalibrationPoint.capture(raw, times, 0, 5, 10, filtered=True)
    assert point.raw_samples == raw
    assert point.voltage_std_V < 1e-12
    assert point.filtering['raw_voltage_std_V'] > .03
    assert point.filtering['raw_sample_times_us'] == times
    assert len(point.filtering['filtered_block_voltages_V']) == 20
    cal = Calibration(1, 'test', points=[point]); original = copy.deepcopy(point.filtering)
    ui = cal.to_dict(include_raw=False)
    assert 'raw_sample_times_us' not in ui['points'][0]['filtering']
    assert point.filtering == original
    path = tmp_path / 'capture.csv';point.write_capture(path, 5, 10)
    rows = list(csv.DictReader(path.open()))
    assert len(rows) == 200 and len({row['raw_voltage_V'] for row in rows}) == 2
    assert len({row['averaged_voltage_V'] for row in rows}) == 1
    assert json.loads(path.with_suffix('.json').read_text())['point']['raw_samples'] == raw
    cal.verification = {'passed': True, 'point': copy.deepcopy(cal.to_dict()['points'][0])}
    cal.slope_N_per_V = 100;cal.intercept_N = -250
    saved = cal.save(tmp_path / 'saved')
    assert Calibration.from_dict(json.loads(saved.read_text())).points[0].filtering == original


def test_static_filter_rejects_drift_clipping_and_missing_scans():
    times = [n * 10000 for n in range(200)]
    cases = [([450 + n // 2 for n in range(200)], times),
             ([0] + [512] * 199, times),
             ([512] * 200, times[:100] + [t + 100000 for t in times[100:]])]
    for raw, timestamps in cases:
        with pytest.raises(ValidationError):
            CalibrationPoint.capture(raw, timestamps, 0, 5, 10, filtered=True)
    assert not calibration_window([512] * 10, 5, 10)['stable']


def test_run_csv_uses_exact_live_filtered_values_and_raw_remains_accessible(tmp_path):
    cals = [nominal_calibration(1), nominal_calibration(2)];bank = MeasurementFilter()
    for n in range(1, 21):
        s, v = converted(n)
        bank.process(v, s.device_time_us, n, cals, [0, 0])
    logger = RunLogger(tmp_path, 'both signals', 'tester', Recipe(duration_s=1), cals,
                       [AxisConfig(), AxisConfig()], 1, False, disk_reserve_bytes=0)
    logger.set_start(210000, 0)
    expected = []
    for n in range(21, 25):
        s, v = converted(n, 800)
        v.update(bank.process(v, s.device_time_us, n, cals, [0, 0]));expected.append(v)
        logger.append(s, processed_values=v)
    manifest = logger.finish('fixture complete', complete=False)
    rows = list(csv.DictReader((logger.directory / 'samples_0001.csv').open()))
    for row, values in zip(rows, expected):
        assert float(row['cell1_filtered_force_N']) == values['cell1_filtered_force_N']
        assert float(row['cell1_voltage_V']) == values['cell1_voltage_V']
        assert row['cell1_adc_raw'] == '800'
    assert manifest['filtering']['cutoff_hz'] == 25
    history = read_run_data(logger.directory)
    assert history['metadata']['filtering']['enabled']
    assert history['points'][0]['cell1_filtered_net_force_N'] == expected[0]['cell1_filtered_net_force_N']
    export = logger.directory / 'averaged.csv';export_csv(logger.directory, export, average_hz=1)
    assert next(csv.DictReader(export.open()))['cell1_filter_settled'] == '1'
