"""Operator manual movement in full motor steps, independent of a millimetre scale."""
from __future__ import annotations

from collections import deque
import json
import secrets
import threading
import time

from .errors import ValidationError
from .models import axis_index, finite
from .calibration import atomic_json
from .protocol import Opcode

MICROSTEPS = 8
SPEEDS = {"slow": 5, "medium": 25, "rate50": 50, "fast": 100,
          "rate250": 250, "rate375": 375, "rate500": 500, "rate625": 625,
          "rate1000": 1000, "rate2000": 2000, "rate3500": 3500, "rate5000": 5000}  # Full motor steps / second.
MAX_INCREMENT = 1000
COUNTER_BOUND = 1_000_000  # Numeric guard only; these are not physical travel limits.


class ManualControl:
    """One acknowledged manual session; jogs use the firmware's expiring lease."""

    def __init__(self, coordinator):
        self.owner = coordinator
        self.dispatch = threading.RLock()
        self.cancelled = deque(maxlen=256)
        self.motion = None
        self.stop_generation = 0
        self.microsteps = MICROSTEPS
        self.acceleration = 400.0
        try:
            saved = json.loads((coordinator.state_dir / 'manual-driver.json').read_text())
            if type(saved.get('microsteps')) is int and saved['microsteps'] in (1, 8):
                self.microsteps = saved['microsteps']
            self.acceleration = finite(saved.get('acceleration_full_steps_s2', 400), 'Manual acceleration', 10, 100000)
        except (OSError, ValueError, TypeError, ValidationError):
            pass

    @property
    def mode(self):
        mode = self.owner.unloaded_check
        return mode if mode and mode.get("kind") == "manual" else None

    def snapshot(self):
        microsteps = self.mode['microsteps_per_full_step'] if self.mode else self.microsteps
        return {"enabled": self.mode is not None, "microsteps": microsteps,
                "speeds": self.available_speeds(microsteps), "maximum_increment": MAX_INCREMENT,
                "pulse_limit": self.pulse_limit(), "available_microsteps": [1, 8],
                "acceleration_full_steps_s2": self.mode['acceleration_full_steps_s2'] if self.mode else self.acceleration,
                "motion": dict(self.motion) if self.mode and self.motion else None,
                "motion_epoch": self.stop_generation,
                "control_id": self.mode["control_id"] if self.mode else None,
                "origin_steps": list(self.mode["origin_steps"]) if self.mode else None}

    def pulse_limit(self):
        device = self.owner.device
        return min(5000, int(device.capabilities.get('max_step_sps', 5000))) if device else 5000

    def available_speeds(self, microsteps):
        return {name: rate for name, rate in SPEEDS.items() if rate * microsteps <= self.pulse_limit()}

    def enable(self, request):
        c = self.owner
        device = c._require_stationary()
        if request.get("warning_acknowledged") is not True or request.get("unloaded_clear") is not True:
            raise ValidationError("Read and acknowledge the manual-movement warning with the mechanism clear and unloaded")
        if c.unloaded_check is not None:
            raise ValidationError("Disable the current manual or commissioning session first")
        microsteps = request.get('microsteps', self.microsteps)
        if type(microsteps) is not int or microsteps not in (1, 8):
            raise ValidationError('Select full-step or 8× microstepping to match both physical drivers')
        if microsteps != self.microsteps and request.get('driver_setting_confirmed') is not True:
            raise ValidationError('Confirm both physical driver DIP settings match the selected resolution')
        acceleration = finite(request.get('acceleration_full_steps_s2', self.acceleration), 'Manual acceleration', 10, 100000)
        device.command(Opcode.GET_STATE)
        c._check_unloaded_inputs(device, allow_travel_inputs=True)
        if device.status.get('rate_hz', 100) > device.capabilities.get('maximum_motion_rate_hz', 500):
            raise ValidationError('Apply 250 Hz or lower in Test setup before manual movement; 500 Hz is stationary only')
        positions = [int(device.status[f"position{i}_steps"]) for i in (1, 2)]
        if any(abs(value) >= COUNTER_BOUND for value in positions):
            raise ValidationError("Controller counters need review before enabling manual movement")
        c._cancel_start.clear()
        c._mechanics_need_reapply = True
        c.unloaded_check = {"kind": "manual", "origin_steps": positions,
                            "session_id": device.session_id, "control_id": secrets.token_hex(12),
                            "microsteps_per_full_step": microsteps,
                            "acceleration_full_steps_s2": acceleration,
                            "physical_travel_limits_verified": False}
        self.motion = None
        try:
            if device.status.get("enabled") and not device.capabilities.get("held_setup_supported"):
                raise ValidationError("Update the Mega to firmware 0.5.1 before changing manual controls while holding")
            for axis, position in enumerate(positions, 1):
                device.command(Opcode.SET_AXIS, axis, 1.0, -float(COUNTER_BOUND), float(COUNTER_BOUND),
                               float(self.pulse_limit()), float(acceleration * microsteps),
                               int(c.configs[axis - 1].invert_direction))
                device.command(Opcode.REFERENCE, axis, float(position))
            c._enable_unloaded_holding()
            c.phase = "Manual motor-step control"
            self.microsteps, self.acceleration = microsteps, acceleration
            atomic_json(c.state_dir / 'manual-driver.json', {'microsteps': microsteps,
                        'acceleration_full_steps_s2': acceleration, 'operator_confirmed': True})
            c._event("manual_controls_enabled", {"microsteps": microsteps, "acceleration_full_steps_s2": acceleration,
                                                 "force_calibration_bypassed": True})
            return self.snapshot()
        except Exception:
            c.unloaded_check = None
            device.command(Opcode.STOP_ALL)
            raise

    def _require(self, request):
        c = self.owner
        device = c._require_device()
        mode = self.mode
        epoch = request.get("motion_epoch")
        if (mode is None or request.get("control_id") != mode["control_id"]
                or device.session_id != mode["session_id"] or isinstance(epoch, bool)
                or not isinstance(epoch, int) or epoch != self.stop_generation):
            raise ValidationError("Enable manual controls and use the current session before moving")
        c._check_unloaded_inputs(device, allow_travel_inputs=True)
        if (device.status.get("reference_mask") != 3
                or any(device.status.get(f"steps_per_mm{i}") != 1 for i in (1, 2))):
            raise ValidationError("Manual controller settings changed; disable and enable manual controls again")
        if device.status.get('rate_hz', 100) > device.capabilities.get('maximum_motion_rate_hz', 500):
            raise ValidationError('Apply 250 Hz or lower in Test setup before manual movement; 500 Hz is stationary only')
        return device

    def _values(self, request):
        axis = axis_index(request.get("axis"))
        direction, speed = request.get("direction"), request.get("speed", "slow")
        if isinstance(direction, bool) or direction not in (-1, 1):
            raise ValidationError("Choose Jog/Step In or Out")
        microsteps = self.mode['microsteps_per_full_step']
        if not isinstance(speed, str) or speed not in self.available_speeds(microsteps):
            raise ValidationError("Choose a displayed speed within the current driver resolution and controller pulse limit")
        return axis, int(direction), SPEEDS[speed] * microsteps

    def _direction_ready(self, device, axis, direction):
        bit = 1 << ((1 if axis == 1 else 3) + (1 if direction > 0 else 0))
        if device.status.get("interlock_active_mask", 0) & bit:
            raise ValidationError("This travel limit is active; move away from the limit")

    def step(self, request):
        generation = self.stop_generation
        device = self._require(request)
        axis, direction, speed = self._values(request)
        self._direction_ready(device, axis, direction)
        amount = request.get("full_steps")
        if isinstance(amount, bool) or not isinstance(amount, int) or not 1 <= amount <= MAX_INCREMENT:
            raise ValidationError(f"Step amount must be a whole number from 1 to {MAX_INCREMENT}")
        if self.motion or device.status.get("state") not in {"IDLE", "DISARMED"}:
            raise ValidationError("Stop the current manual movement before starting another step")
        if not device.status.get("enabled"):
            self.owner._enable_unloaded_holding()
        with self.dispatch:
            self._require(request)
            if generation != self.stop_generation:
                raise ValidationError("Step request cancelled by Stop Motion")
            device.command(Opcode.GET_STATE)
            if device.status.get("state") not in {"IDLE", "DISARMED"}:
                raise ValidationError("Wait for manual motion to stop")
            before = [device.status[f"position{i}_steps"] for i in (1, 2)]
            pulses = amount * self.mode['microsteps_per_full_step']
            expected = list(before); expected[axis - 1] += direction * pulses
            if any(abs(value) > COUNTER_BOUND for value in expected):
                raise ValidationError("Move exceeds the controller counter range")
            device.command(Opcode.MOVE, axis, float(direction * pulses), float(speed))
            self.motion = {"kind": "step", "axis": axis, "direction": direction,
                           "full_steps": amount, "expected_steps": expected,
                           "started_at": time.monotonic()}
        self.owner._event("manual_step_requested", {"axis": axis, "full_steps": direction * amount,
                                                   "STEP_pulses": direction * pulses})
        return {"accepted": True, "full_steps": amount, "STEP_pulses": pulses}

    def jog(self, request):
        device = self._require(request)
        axis, direction, speed = self._values(request)
        self._direction_ready(device, axis, direction)
        identity = request.get("jog_id")
        if not isinstance(identity, str) or not 8 <= len(identity) <= 80:
            raise ValidationError("Jog request needs a new button-press identifier")
        with self.dispatch:
            if identity in self.cancelled:
                raise ValidationError("Jog button was released; press it again to move")
            if self.motion and (self.motion["kind"] != "jog" or self.motion.get("jog_id") != identity):
                raise ValidationError("Move one actuator at a time; release or stop the current motion first")
            if not device.status.get("enabled"):
                self.owner._enable_unloaded_holding()
            self._require(request)
            device.command(Opcode.JOG, axis, direction, float(speed), 200)
            self.motion = {"kind": "jog", "axis": axis, "direction": direction,
                           "jog_id": identity, "started_at": time.monotonic()}
        return {"accepted": True, "lease_ms": 200}

    def stop(self, request=None):
        """Serialize with the short jog dispatch, never with a long-running step."""
        request = request or {}
        with self.dispatch:
            identity = request.get("jog_id")
            if identity:
                self.cancelled.append(identity)
                if not self.motion or self.motion.get("jog_id") != identity:
                    return {"stopped": True}
            device = self.owner._require_device()
            device.command(Opcode.JOG_STOP, self.motion["axis"] if identity and self.motion else 0)
            # Return a post-stop counter snapshot, particularly at high pulse rates.
            device.command(Opcode.GET_STATE)
            if self.motion and self.motion.get("jog_id"):
                self.cancelled.append(self.motion["jog_id"])
            self.motion = None
            if not identity:
                self.stop_generation += 1
            return {"stopped": True}

    def disable(self):
        if self.mode:
            self.stop()
            device = self.owner._require_device()
            device.command(Opcode.RUN_STOP)
            deadline = time.monotonic() + 2
            while device.status.get("state") in {"MANUAL", "STOPPING"}:
                if time.monotonic() > deadline:
                    raise ValidationError("Manual movement has not stopped; holding remains enabled")
                time.sleep(.01)
                device.command(Opcode.GET_STATE)
            if not device.capabilities.get("held_setup_supported"):
                raise ValidationError("Update the Mega to firmware 0.5.1 to exit manual controls without releasing holding")
            # Restore real units while held. Physical origins must be confirmed
            # again because the commissioning session bypassed the travel model.
            for axis, cfg in enumerate(self.owner.configs, 1):
                device.command(Opcode.SET_AXIS, axis, cfg.steps_per_mm, cfg.minimum_mm, cfg.maximum_mm,
                               cfg.max_speed_mm_s, cfg.acceleration_mm_s2, int(cfg.invert_direction))
            device.command(Opcode.GET_STATE)
            self.owner.unloaded_check = None
            self.owner._mechanics_need_reapply = False
            self.owner.test_setup.origins = [None, None]
            self.owner.test_setup.specimen = [None, None]
            self.owner.phase = "Connected/Disarmed"
        self.motion = None
        return {"enabled": False, "holding_preserved": True}

    def observe(self, status):
        if not self.mode:
            self.motion = None
            return
        with self.dispatch:
            motion = self.motion
            if not motion or time.monotonic() - motion["started_at"] < .2:
                return
            if status.get("state") in {"IDLE", "DISARMED", "FAULT"}:
                if motion.get("jog_id"):
                    self.cancelled.append(motion["jog_id"])
                if motion["kind"] == "step":
                    actual = [status.get(f"position{i}_steps") for i in (1, 2)]
                    self.owner._event("manual_step_finished", {"axis": motion["axis"],
                        "counter_target_reached": actual == motion["expected_steps"], "position_steps": actual})
                self.motion = None
