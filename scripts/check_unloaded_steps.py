#!/usr/bin/env python3
"""Technician-only, bounded raw-pulse commissioning; no fabricated mm/force scale.

The normal GUI motion/calibration guards are unchanged. This separate check is
only for an unloaded, unobstructed mechanism at the user-confirmed midpoint.
Without --execute it prints a plan and never opens a serial port.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'host'))
from loadframe.device import SerialDevice
from loadframe.protocol import Opcode


def plan(stroke_steps: int = 1000, reference_steps: int = 500) -> dict:
    if isinstance(stroke_steps, bool) or isinstance(reference_steps, bool):
        raise ValueError('Stroke and reference must be whole motor steps')
    if int(stroke_steps) != stroke_steps or int(reference_steps) != reference_steps:
        raise ValueError('Stroke and reference must be whole motor steps')
    if not 10 <= stroke_steps <= 2_000_000 or not 5 <= reference_steps <= stroke_steps - 5:
        raise ValueError('The reference needs at least five steps of clearance on both sides')
    return {'units': 'motor_steps', 'stroke_steps': int(stroke_steps),
            'reference_steps': int(reference_steps), 'software_min_steps': int(reference_steps) - 5,
            'software_max_steps': int(reference_steps) + 5, 'speed_steps_s': 5,
            'acceleration_steps_s2': 10, 'moves': [{'axis': axis, 'delta_steps': delta}
            for axis in (1, 2) for delta in (5, -5)], 'force_protection_calibrated': False,
            'physical_motion_feedback_available': False}


def run_step_check(device, proposed: dict) -> dict:
    """Exercise exact production wire commands, with strict small-count bounds."""
    if proposed != plan(proposed['stroke_steps'], proposed['reference_steps']):
        raise ValueError('Use the fixed bounded step plan; arbitrary motion is unavailable')
    device.command(Opcode.GET_STATE)
    initial = dict(device.status)
    if (initial.get('enabled') or initial.get('fault_mask') or initial.get('interlock_active_mask')
            or initial.get('state') != 'DISARMED' or initial.get('axis_config_mask')
            or initial.get('reference_mask') or initial.get('calibration_mask')):
        raise ValueError('Requires a fresh, disabled, unconfigured controller with no active inputs or faults')
    results = []
    try:
        device.command(Opcode.HEARTBEAT, 1)
        if not initial.get('acq_active'):
            device.command(Opcode.ACQ_START)
        deadline = time.monotonic() + 2
        while not device.status.get('sample_seq'):
            if time.monotonic() >= deadline:
                raise RuntimeError('No fresh acquisition scan; drives remain disabled')
            time.sleep(.02)
            device.command(Opcode.HEARTBEAT, 1)
            device.command(Opcode.GET_STATE)
        for axis in (1, 2):
            # Internal controller coordinate units are pulses for this check.
            # They are never described or logged as physical millimeters.
            device.command(Opcode.SET_AXIS, axis, 1.0, 0.0, float(proposed['stroke_steps']), 5.0, 10.0, 0)
            device.command(Opcode.REFERENCE, axis, float(proposed['reference_steps']))
            device.command(Opcode.SET_AXIS, axis, 1.0, float(proposed['software_min_steps']),
                           float(proposed['software_max_steps']), 5.0, 10.0, 0)
            device.command(Opcode.REFERENCE, axis, float(proposed['reference_steps']))
        device.command(Opcode.ENABLE)
        for move in proposed['moves']:
            axis, delta = move['axis'], move['delta_steps']
            device.command(Opcode.GET_STATE)
            before = [device.status[f'position{i}_steps'] for i in (1, 2)]
            device.command(Opcode.MOVE, axis, float(delta), 5.0)
            deadline = time.monotonic() + 4
            while True:
                device.command(Opcode.HEARTBEAT, 1)
                device.command(Opcode.GET_STATE)
                current = dict(device.status)
                positions = [current[f'position{i}_steps'] for i in (1, 2)]
                if current.get('fault_mask') or current.get('interlock_active_mask'):
                    raise RuntimeError(f"Controller protection interrupted the step check: {current}")
                if not all(proposed['software_min_steps'] <= p <= proposed['software_max_steps'] for p in positions):
                    raise RuntimeError('Controller counter left the diagnostic window')
                if current['state'] == 'IDLE':
                    expected = list(before); expected[axis - 1] += delta
                    if positions != expected:
                        raise RuntimeError(f'Counter mismatch: expected {expected}, received {positions}')
                    results.append({'axis': axis, 'requested_delta_steps': delta,
                                    'before_steps': before, 'after_steps': positions})
                    break
                if current['state'] != 'MANUAL' or time.monotonic() >= deadline:
                    raise RuntimeError('Step check did not complete in its bounded time')
                time.sleep(.05)
        return {'plan': proposed, 'counter_checks': results, 'counter_checks_passed': True,
                'physical_movement_observed': None, 'force_accuracy_verified': False,
                'physical_distance_verified': False}
    except Exception:
        try:
            device.command(Opcode.STOP_ALL)
        except Exception:
            pass
        raise
    finally:
        device.command(Opcode.DISABLE)
        device.command(Opcode.GET_STATE)
        if device.status.get('enabled') or device.status.get('reference_mask'):
            raise RuntimeError('Could not confirm disabled drives and cleared temporary references')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port')
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--unloaded-clear', action='store_true')
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    proposed = plan()
    if not args.execute:
        print(json.dumps(proposed, indent=2))
        return 0
    if not args.unloaded_clear or not args.port or not args.output:
        parser.error('Execution requires --unloaded-clear, --port, and --output')
    device = SerialDevice(args.port, lambda *_: None)
    report = None
    try:
        report = run_step_check(device, proposed)
    finally:
        device.close()
        # Reopening the Mega resets away the temporary pulse-coordinate setup.
        restored = SerialDevice(args.port, lambda *_: None)
        try:
            state = restored.status
            if state.get('enabled') or state.get('axis_config_mask') or state.get('reference_mask') or state.get('calibration_mask'):
                raise RuntimeError('Temporary setup was not reset; leave the GUI disconnected and reset the board')
            if report is not None:
                report['restored_state'] = dict(state)
        finally:
            restored.close()
    if report is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
