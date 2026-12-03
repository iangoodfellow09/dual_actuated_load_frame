"""Manual operator controls against production firmware over a PTY, never hardware."""
import time

import pytest
from loadframe.errors import ValidationError
from test_unloaded_gui_core import raw_core, native_bridge


def wait_idle(c, timeout=5):
    deadline = time.monotonic() + timeout
    while c.manual_control.motion or c.device.status['state'] != 'IDLE':
        assert time.monotonic() < deadline, c.state(False)
        time.sleep(.02)


def enable(c):
    c.command({'action': 'manual_enable', 'warning_acknowledged': True, 'unloaded_clear': True})


def command(c, action, **values):
    session = c.manual_control.snapshot()
    return c.command({'action': action, 'control_id': session['control_id'],
                      'motion_epoch': session['motion_epoch'], **values})


def test_warning_before_configuration_and_holding(raw_core):
    c = raw_core
    for payload in ({}, {'warning_acknowledged': True}, {'unloaded_clear': True}):
        with pytest.raises(ValidationError, match='warning'):
            c.command({'action': 'manual_enable', **payload})
    assert c.device.status['axis_config_mask'] == 0 and not c.device.status['enabled']
    enable(c)
    assert c.device.status['enabled'] and c.device.status['state'] == 'IDLE'
    assert c.device.status['position1_steps'] == c.device.status['position2_steps'] == 0
    assert all(cal and cal.source == 'nominal' and not cal.ready for cal in c.calibrations) and c.device.status['calibration_mask'] == 0


def test_variable_full_steps_both_axes_and_all_speed_presets(raw_core):
    c = raw_core; enable(c)
    expected = [0, 0]
    for axis, direction, amount, speed in [(1, 1, 3, 'slow'), (2, -1, 7, 'medium'), (1, -1, 13, 'fast')]:
        r = command(c, 'manual_step', axis=axis, direction=direction, full_steps=amount, speed=speed)
        assert r['STEP_pulses'] == amount * 8
        expected[axis - 1] += direction * amount * 8
        wait_idle(c)
        assert [c.device.status[f'position{i}_steps'] for i in (1, 2)] == expected
    assert c.latest['axis1_position_est_mm'] is None
    assert c.device.status['calibration_mask'] == 0 and not c.device.status['fault_mask']
    c.command({'action': 'manual_disable'})
    assert not c.device.status['enabled'] and c.device.status['reference_mask'] == 0


def test_extended_speed_presets_and_625_step_rate_on_production_core(raw_core):
    c = raw_core; enable(c)
    assert list(c.manual_control.snapshot()['speeds'].values()) == [5, 25, 50, 100, 250, 375, 500, 625]
    original = c.device.command
    wire_speeds = []
    def tracked(opcode, *values):
        from loadframe.protocol import Opcode
        if opcode == Opcode.JOG:
            wire_speeds.append(values[2])
        return original(opcode, *values)
    c.device.command = tracked
    # Renew through the unchanged acceleration ramp, then measure device-time rate.
    identity = 'firmware-ceiling-jog-test'
    started = time.monotonic(); first = None; last = None
    while time.monotonic() - started < 2.1:
        command(c, 'manual_jog', axis=1, direction=1, speed='rate625', jog_id=identity)
        from loadframe.protocol import Opcode
        c.device.command(Opcode.GET_STATE)
        if time.monotonic() - started > 1.7:
            if first is None: first = dict(c.device.status)
            last = dict(c.device.status)
        time.sleep(.05)
    c.command({'action': 'manual_stop', 'jog_id': identity})
    wait_idle(c)
    elapsed = (last['device_time_us'] - first['device_time_us']) / 1e6
    measured_full_steps_s = (last['position1_steps'] - first['position1_steps']) / 8 / elapsed
    assert 615 <= measured_full_steps_s <= 635
    assert wire_speeds and set(wire_speeds) == {5000.0}
    assert not c.device.status['fault_mask'] and c.device.status['position2_steps'] == 0
    before = c.device.status['position1_steps']; time.sleep(.3)
    assert c.device.status['position1_steps'] == before


def test_full_step_profile_maps_one_pulse_per_step_and_persists_settings(raw_core):
    c = raw_core
    with pytest.raises(ValidationError, match='physical driver'):
        c.command({'action': 'manual_enable', 'warning_acknowledged': True,
                   'unloaded_clear': True, 'microsteps': 1})
    assert not c.device.status['enabled'] and c.device.status['axis_config_mask'] == 0
    c.command({'action': 'manual_enable', 'warning_acknowledged': True, 'unloaded_clear': True,
               'microsteps': 1, 'driver_setting_confirmed': True, 'acceleration_full_steps_s2': 5000})
    assert c.manual_control.snapshot()['microsteps'] == 1
    assert max(c.manual_control.snapshot()['speeds'].values()) == 5000
    r = command(c, 'manual_step', axis=1, direction=1, full_steps=40, speed='fast')
    wait_idle(c)
    assert r['STEP_pulses'] == 40 and c.device.status['position1_steps'] == 40
    c.command({'action': 'manual_disable'})
    import json
    saved = json.loads((c.state_dir / 'manual-driver.json').read_text())
    assert saved['microsteps'] == 1 and saved['acceleration_full_steps_s2'] == 5000


def test_full_step_maximum_5000_step_rate_and_stop(raw_core):
    c = raw_core
    c.command({'action': 'manual_enable', 'warning_acknowledged': True, 'unloaded_clear': True,
               'microsteps': 1, 'driver_setting_confirmed': True, 'acceleration_full_steps_s2': 10000})
    first = last = None; started = time.monotonic()
    from loadframe.protocol import Opcode
    while time.monotonic() - started < 1:
        command(c, 'manual_jog', axis=2, direction=-1, speed='rate5000', jog_id='full-step-ceiling-test')
        c.device.command(Opcode.GET_STATE)
        if time.monotonic() - started > .65:
            if first is None: first = dict(c.device.status)
            last = dict(c.device.status)
        time.sleep(.04)
    c.command({'action': 'manual_stop', 'jog_id': 'full-step-ceiling-test'}); wait_idle(c)
    elapsed = (last['device_time_us'] - first['device_time_us']) / 1e6
    rate = (first['position2_steps'] - last['position2_steps']) / elapsed
    assert 4950 <= rate <= 5050 and not c.device.status['fault_mask']
    before = c.device.status['position2_steps']; time.sleep(.3)
    assert c.device.status['position2_steps'] == before


def test_long_step_is_asynchronous_and_stop_keeps_holding(raw_core):
    c = raw_core; enable(c)
    old_session = c.manual_control.snapshot()
    start = time.monotonic()
    command(c, 'manual_step', axis=1, direction=1, full_steps=1000, speed='slow')
    assert time.monotonic() - start < .5
    with pytest.raises(ValidationError, match='current manual'):
        command(c, 'manual_step', axis=2, direction=1, full_steps=1)
    start = time.monotonic(); c.command({'action': 'stop'})
    assert time.monotonic() - start < .5
    wait_idle(c)
    before = c.device.status['position1_steps']; time.sleep(.35)
    assert c.device.status['position1_steps'] == before and c.device.status['enabled']
    # A delayed request from before Stop cannot restart movement.
    with pytest.raises(ValidationError, match='current session'):
        c.command({'action': 'manual_step', 'control_id': old_session['control_id'],
                   'motion_epoch': old_session['motion_epoch'], 'axis': 1, 'direction': 1, 'full_steps': 2})


def test_jog_lease_release_and_late_renewal(raw_core):
    c = raw_core; enable(c)
    command(c, 'manual_jog', axis=1, direction=1, speed='medium', jog_id='first-press-identifier')
    time.sleep(.6); wait_idle(c)
    assert c.device.status['position1_steps'] > 0
    assert c.device.status['position2_steps'] == 0
    with pytest.raises(ValidationError, match='released'):
        command(c, 'manual_jog', axis=1, direction=1, speed='medium', jog_id='first-press-identifier')
    # Release can overtake the initial HTTP request; the late press stays cancelled.
    c.command({'action': 'manual_stop', 'jog_id': 'released-before-arrival'})
    with pytest.raises(ValidationError, match='released'):
        command(c, 'manual_jog', axis=1, direction=-1, jog_id='released-before-arrival')
    command(c, 'manual_jog', axis=2, direction=-1, speed='fast', jog_id='second-press-identifier')
    time.sleep(.1); c.command({'action': 'manual_stop', 'jog_id': 'second-press-identifier'})
    wait_idle(c)
    before = c.device.status['position2_steps']; time.sleep(.3)
    assert c.device.status['position2_steps'] == before and before < 0


@pytest.mark.parametrize('field,value', [('full_steps', 0), ('full_steps', 1001), ('full_steps', 1.5),
                                        ('full_steps', True), ('speed', 'turbo'), ('direction', True)])
def test_invalid_values_cannot_move(raw_core, field, value):
    c = raw_core; enable(c)
    request = {'axis': 1, 'direction': 1, 'full_steps': 5, 'speed': 'slow', field: value}
    with pytest.raises(ValidationError):
        command(c, 'manual_step', **request)
    assert c.device.status['position1_steps'] == 0 and c.manual_control.motion is None
