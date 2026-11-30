"""Test the bounded commissioning check against production Core over a PTY only."""
import importlib.util
import os
from pathlib import Path
import pty
import subprocess
import tty

import pytest
from loadframe.device import SerialDevice
from test_core_serial import native_bridge

ROOT = Path(__file__).resolve().parents[2]
specification = importlib.util.spec_from_file_location('unloaded_step_check', ROOT / 'scripts/check_unloaded_steps.py')
check = importlib.util.module_from_spec(specification)
specification.loader.exec_module(check)


def test_bounded_steps_both_axes_return_and_clear_references(native_bridge):
    master, slave = pty.openpty(); tty.setraw(slave)
    process = subprocess.Popen([str(native_bridge)], stdin=master, stdout=master, stderr=subprocess.PIPE)
    device = None
    try:
        device = SerialDevice(os.ttyname(slave), lambda *_: None)
        report = check.run_step_check(device, check.plan())
        assert report['counter_checks_passed'] and len(report['counter_checks']) == 4
        assert report['counter_checks'][-1]['after_steps'] == [500, 500]
        assert report['physical_movement_observed'] is None
        assert not device.status['enabled'] and device.status['reference_mask'] == 0
        assert device.status['calibration_mask'] == 0
    finally:
        if device: device.close()
        process.terminate(); process.wait(timeout=3)
        if process.stderr: process.stderr.close()
        os.close(master); os.close(slave)


@pytest.mark.parametrize('stroke,reference', [(1000, 0), (1000, 999), (9, 5), (1000, True)])
def test_step_plan_rejects_insufficient_or_ambiguous_clearance(stroke, reference):
    with pytest.raises(ValueError):
        check.plan(stroke, reference)
