"""Uncalibrated commissioning through the GUI coordinator and production Core PTY."""
import os
import pty
import subprocess
import time
import tty

import pytest
from loadframe.coordinator import Coordinator
from loadframe.errors import ValidationError
from loadframe.protocol import Opcode
from test_core_serial import native_bridge


@pytest.fixture
def raw_core(native_bridge, tmp_path):
    master, slave = pty.openpty(); tty.setraw(slave)
    process = subprocess.Popen([str(native_bridge)], stdin=master, stdout=master, stderr=subprocess.PIPE)
    coordinator = Coordinator(tmp_path / 'state', tmp_path / 'runs', require_ui_health=False)
    try:
        coordinator.command({'action': 'connect', 'mode': 'serial', 'port': os.ttyname(slave)})
        deadline = time.monotonic() + 2
        while coordinator.latest is None:
            assert time.monotonic() < deadline
            time.sleep(.01)
        yield coordinator
    finally:
        coordinator.close(); process.terminate(); process.wait(timeout=3)
        process.stderr.close(); os.close(master); os.close(slave)


def test_exact_twenty_steps_both_axes_and_firmware_bounds(raw_core):
    c = raw_core
    c.command({'action': 'unloaded_mode', 'enabled': True, 'unloaded_clear': True, 'step_count': 20})
    assert not c.device.status['enabled']
    assert all(cal and cal.source == 'nominal' and not cal.ready for cal in c.calibrations) and c.device.status['calibration_mask'] == 0
    for axis in (1, 2):
        result = c.command({'action': 'unloaded_step', 'axis': axis, 'direction': 1})
        assert result['after_steps'][axis - 1] == 20
        assert result['after_steps'][2 - axis] == (0 if axis == 1 else 20)
        with pytest.raises(ValidationError, match='boundary'):
            c.command({'action': 'unloaded_step', 'axis': axis, 'direction': 1})
    # Hardware bounds also reject a direct request beyond the check window.
    with pytest.raises(Exception, match='limit exceeded'):
        c.device.command(Opcode.MOVE, 1, 1.0, 5.0)
    assert c.device.status['fault_mask'] == 0
    assert c.latest['axis1_position_est_mm'] is None
    with pytest.raises(ValidationError, match='Exit unloaded'):
        c.command({'action': 'start'})
    c.command({'action': 'unloaded_mode', 'enabled': False})
    assert not c.device.status['enabled'] and c.device.status['reference_mask'] == 0
    assert all(cal and cal.source == 'nominal' and not cal.ready for cal in c.calibrations) and c._mechanics_need_reapply


def test_unloaded_check_requires_explicit_clearance_and_bounded_count(raw_core):
    for request in ({'enabled': True}, {'enabled': True, 'unloaded_clear': True, 'step_count': 100},
                    {'enabled': True, 'unloaded_clear': True, 'step_count': True}):
        with pytest.raises(ValidationError):
            raw_core.command({'action': 'unloaded_mode', **request})
    assert not raw_core.device.status['enabled'] and raw_core.unloaded_check is None


def test_twenty_full_motor_steps_use_160_pulses_with_explicit_stationary_holding(raw_core):
    c = raw_core
    c.command({'action': 'unloaded_mode', 'enabled': True, 'unloaded_clear': True, 'step_count': 160})
    c.command({'action': 'unloaded_holding'})
    assert c.device.status['enabled']
    assert c.device.status['position1_steps'] == c.device.status['position2_steps'] == 0
    result = c.command({'action': 'unloaded_step', 'axis': 1, 'direction': 1})
    assert result['after_steps'] == [160, 0]
    assert c.device.status['enabled'] and not c.device.status['fault_mask']
    c.command({'action': 'unloaded_mode', 'enabled': False})
    assert not c.device.status['enabled']


def test_forty_full_motor_steps_reverse_within_firmware_window(raw_core):
    c = raw_core
    c.command({'action': 'unloaded_mode', 'enabled': True, 'unloaded_clear': True, 'step_count': 320})
    result = c.command({'action': 'unloaded_step', 'axis': 2, 'direction': -1})
    assert result['after_steps'] == [0, -320]
    assert c.device.status['enabled'] and not c.device.status['fault_mask']
    with pytest.raises(ValidationError, match='boundary'):
        c.command({'action': 'unloaded_step', 'axis': 2, 'direction': -1})
