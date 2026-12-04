"""Regression checks for real endpoint dropouts, stale tare, and default recovery."""

import json

import pytest

from loadframe.calibration import Calibration, CalibrationPoint
from loadframe.errors import ValidationError
from loadframe.loadcell_defaults import nominal_calibration
from loadframe.models import AxisConfig
from loadframe.protocol import Opcode, Sample
from loadframe.recording import sample_values
from test_gui_fixes import ready_draft


def observation(raw_mean, force):
    return CalibrationPoint.capture([raw_mean - 4, raw_mean + 4] * 100,
                                     [n * 10000 for n in range(200)], force, 5, 10, filtered=True)


def test_endpoint_noise_uses_observed_raw_span_without_arbitrary_extrapolation():
    cal = Calibration(1, 'endpoint fixture', points=[observation(512, 0), observation(612, 50), observation(712, 100)])
    cal.fit(.001)
    cal.verify(observation(662, 75), .001)
    assert cal.minimum_voltage_V == pytest.approx(508 * 5 / 1023)
    assert cal.maximum_voltage_V == pytest.approx(716 * 5 / 1023)
    def force(raw):
        sample = Sample(0, 1, 10000, raw, 512, 0, 0, 0, 0, 0, 3)
        return sample_values(sample, [cal, nominal_calibration(2)], [AxisConfig(), AxisConfig()], [0, 0], [0, 0], 5, 10)
    assert force(510)['cell1_force_N'] is not None
    assert force(507)['cell1_force_N'] is None
    assert force(717)['cell1_force_N'] is None


def test_activating_and_reloading_calibration_clears_only_its_old_tare(coordinator):
    c = coordinator
    c.tares_N = [-37.8, 11.7]
    ready_draft(c)
    saved = c.command({'action': 'calibration_save', 'channel': 1})
    assert c.tares_N == [0, 11.7]
    assert c.device._tares[0] == 0
    c.tares_N[0] = 8
    c._upload_calibration(1)
    c.command({'action': 'calibration_load', 'channel': 1, 'calibration_id': saved['calibration_id']})
    assert c.tares_N == [0, 11.7]
    assert c.device._tares[0] == 0


def test_default_reset_preserves_full_calibrations_and_drafts_in_backup(coordinator):
    c = coordinator
    c.calibrations[0].save(c.state_dir / 'calibration')
    c._persist_active_calibrations(c.device)
    original = c.calibrations[0].calibration_id
    c.command({'action': 'calibration_begin', 'channel': 1})
    c.calibration_drafts[0].points.append(observation(512, 0))
    c.tares_N = [8, -12]
    result = c.command({'action': 'calibration_reset_defaults', 'confirmed': True})
    from pathlib import Path
    backup = json.loads(Path(result['calibration_reset_backup']).read_text())
    assert backup['calibrations'][0]['calibration_id'] == original
    assert len(backup['drafts'][0]['points'][0]['raw_samples']) == 200
    assert backup['tares_N'] == [8, -12]
    assert c.tares_N == [0, 0] and c.calibration_drafts == [None, None]
    assert (c.state_dir / 'calibration' / f'cell1_{original}.json').exists()
    assert not c.device.status['enabled']


def test_default_reset_requires_confirmation_and_disabled_holding(coordinator):
    c = coordinator;device = c.device
    generation = c._generation
    with pytest.raises(ValidationError, match='Confirm'):
        c.command({'action': 'calibration_reset_defaults'})
    assert c.device is device
    device.command(Opcode.ENABLE)
    with pytest.raises(ValidationError, match='Disable'):
        c.command({'action': 'calibration_reset_defaults', 'confirmed': True})
    assert c.device is device
    assert c._generation == generation and device.connected
    from conftest import wait_for
    previous = c.latest['sample_seq']
    wait_for(lambda: c.latest['sample_seq'] > previous)


def test_tare_uses_stable_average_and_can_be_cleared_explicitly(coordinator):
    c = coordinator;c._stop_acquisition_and_drain(c.device)
    c.device._stop.set();c.device._thread.join(timeout=1)
    c.device._acq = True;c.device._update_status()
    c.calibrations = [nominal_calibration(1), nominal_calibration(2)]
    for seq in range(1, 101):
        raw = 508 if seq % 2 else 516
        c._sample(Sample(0, seq, seq * 10000, raw, 512, 0, 0, 0, 0, 0, 3))
    expected = c.calibrations[0].force(512 * 5 / 1023)
    c.command({'action': 'tare', 'channel': 1})
    assert c.tares_N[0] == pytest.approx(expected)
    assert c.tares_N[0] != c.latest['cell1_force_N']
    c.command({'action': 'clear_tare', 'channel': 1})
    assert c.tares_N == [0, 0]


def test_measured_reference_is_restored_before_loading_profiles(coordinator):
    c = coordinator
    c.command({'action': 'set_adc_reference', 'reference_V': 4.8, 'setup_confirmed': True})
    saved = json.loads((c.state_dir / 'adc-reference.json').read_text())
    assert saved['simulation']['reference_V'] == pytest.approx(4.8)
    c.disconnect()
    c.command({'action': 'connect', 'mode': 'simulation'})
    assert c.device.capabilities['adc_reference_V'] == pytest.approx(4.8)
    assert all(cal.reference_V == pytest.approx(4.8) for cal in c.calibrations)
    assert c.state(False)['adc_reference_measurement']['measured_utc']


def test_reference_identity_follows_the_usb_serial_number(monkeypatch):
    from types import SimpleNamespace
    import loadframe.coordinator as module
    board = SimpleNamespace(simulated=False, port='/dev/ttyACM0')
    entries = [{'port': '/dev/ttyACM0', 'vid': 0x2341, 'pid': 0x0042, 'serial_number': 'same-board'}]
    monkeypatch.setattr(module, 'serial_ports', lambda: entries)
    first = module.Coordinator._adc_identity(board)
    board.port = '/dev/ttyACM1';entries[0]['port'] = '/dev/ttyACM1'
    assert module.Coordinator._adc_identity(board) == first
