"""Nominal real-serial fallback and verified-profile precedence using a PTY."""

import json
import time

from loadframe.calibration import Calibration, atomic_json
from test_unloaded_gui_core import raw_core, native_bridge


def test_serial_defaults_show_force_without_claiming_measured_verification(raw_core):
    c = raw_core
    assert all(cal.source == 'nominal' and not cal.ready for cal in c.calibrations)
    assert c.device.status['calibration_mask'] == 0
    assert all(abs(c.latest[f'cell{i}_force_lbf']) < 0.6 for i in (1, 2))
    assert all(cell['nominal'] for cell in c.state(False)['load_warnings']['cells'])
    deadline = time.monotonic() + 3
    while not c._stability(1)['stable']:
        assert time.monotonic() < deadline
        time.sleep(.01)
    c.command({'action': 'tare', 'channel': 1})
    deadline = time.monotonic() + 2
    while abs(c.latest['cell1_net_force_lbf']) > 1e-8:
        assert time.monotonic() < deadline
        time.sleep(.01)
    assert c.device.status['calibration_mask'] == 1  # nominal conversion uploaded for the same tare
    assert not any(cal.ready for cal in c.calibrations)
    assert not c.device.status['enabled']


def test_saved_verified_profile_takes_priority_over_nominal_on_reconnect(raw_core):
    c = raw_core
    cal = Calibration(1, 'TEST-FIXTURE-SENSOR', 'TEST-FIXTURE-CONDITIONER',
                      slope_N_per_V=100, intercept_N=-250,
                      minimum_voltage_V=.1, maximum_voltage_V=4.9,
                      verification={'passed': True, 'test_fixture': True})
    path = cal.save(c.state_dir / 'calibration')
    original = path.read_bytes()
    atomic_json(c.state_dir / 'active_calibrations.json', {'serial': [str(path), None]})
    port = c.device.port
    c.disconnect()
    c.command({'action': 'connect', 'mode': 'serial', 'port': port})
    assert c.calibrations[0].calibration_id == cal.calibration_id
    assert c.calibrations[0].ready and c.calibrations[0].source == 'measured'
    assert c.calibrations[1].source == 'nominal' and not c.calibrations[1].ready
    assert path.read_bytes() == original
    assert json.loads((c.state_dir / 'active_calibrations.json').read_text())['serial'][0] == str(path)
