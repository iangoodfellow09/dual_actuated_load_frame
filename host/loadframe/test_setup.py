"""Observed machine origins and specimen coordinates, distinct from display offsets."""
from dataclasses import asdict
import copy
import json
import time

from .calibration import atomic_json, utc_now
from .errors import ValidationError
from .models import axis_index, finite
from .protocol import Opcode


class TestSetup:
    def __init__(self, coordinator):
        self.c = coordinator
        self.observations = [None, None]
        self.origins = [None, None]
        self.specimen = [None, None]

    def connect(self, device):
        self.observations = [None, None]
        self.origins = [None, None]
        self.specimen = [None, None]
        if device.simulated:
            for i in range(2):
                self.observations[i] = {"extends": "up", "force_polarity": 1, "verified_utc": utc_now(),
                                        "simulated": True, "config": asdict(self.c.configs[i])}
                self.origins[i] = {"position_steps": 0, "confirmed_utc": utc_now(), "simulated": True}
                self.specimen[i] = dict(self.origins[i])
            return
        path = self.c.state_dir / "axis-observations.json"
        try:
            data = json.loads(path.read_text()).get(self.c._adc_identity(device), [None, None])
            if isinstance(data, list) and len(data) == 2 and all(item is None or isinstance(item, dict) for item in data):
                self.observations = data
        except (OSError, ValueError, TypeError):
            pass

    def observe(self):
        device = self.c.device
        mask = device.status.get("reference_mask", 0) if device and device.connected else 0
        for i in range(2):
            if not mask & (1 << i) or self.c._mechanics_need_reapply:
                self.origins[i] = self.specimen[i] = None

    def valid_observation(self, i):
        item = self.observations[i]
        return bool(item and item.get("config") == asdict(self.c.configs[i]))

    def snapshot(self):
        self.observe()
        return {"axes": [{"axis": i + 1, "observation": copy.deepcopy(self.observations[i]),
                           "direction_scale_verified": self.valid_observation(i),
                           "machine_zero": copy.deepcopy(self.origins[i]),
                           "specimen_zero": copy.deepcopy(self.specimen[i])} for i in range(2)],
                "position_source": "emitted_step_estimate", "automatic_homing": False}

    def command(self, action, request):
        c = self.c
        device = c._require_stationary()
        if action == "restore_confirmed_positions":
            return self.restore_confirmed_positions(request, device)
        if c.manual_control.snapshot().get("enabled") or c.unloaded_check:
            raise ValidationError("Disable manual motor-step control before confirming test references")
        if action == "invalidate_positions":
            # Uncertain coordinates inhibit motion; gravity still needs holding.
            device.command(Opcode.STOP_ALL)
            if device.capabilities.get("held_setup_supported"):
                device.command(Opcode.CLEAR_REFERENCES)
            else:
                c._mechanics_need_reapply = True
            self.origins = [None, None]; self.specimen = [None, None]
            c._event("positions_invalidated", {"reason": str(request.get("reason", "Power interrupted or position uncertain"))[:200]})
            return self.snapshot()
        if device.status.get("fault_mask"):
            raise ValidationError("Clear the fault cause and reset the fault before confirming physical references")
        axis = axis_index(request.get("axis")); i = axis - 1
        if request.get("confirmed") is not True:
            raise ValidationError("Confirm the observed physical setup first")
        if c._mechanics_need_reapply or device.status.get("axis_config_mask", 0) & (1 << i) == 0:
            raise ValidationError("Apply measured mechanical settings before confirming test setup")
        if action == "confirm_axis_setup":
            if request.get("positive_is_extension") is not True or request.get("scale_measured") is not True:
                raise ValidationError("Observe positive motion extending the actuator and independently measure STEP pulses/mm")
            extends = request.get("extends")
            if extends not in ("up", "down"):
                raise ValidationError("Select whether extension moves this specimen attachment up or down")
            polarity = request.get("force_polarity")
            if polarity not in (-1, 0, 1) or isinstance(polarity, bool):
                raise ValidationError("Select a signed force response, or leave force response unverified for displacement tests")
            same_coordinates = self.valid_observation(i) and self.observations[i].get("extends") == extends
            self.observations[i] = {"extends": extends, "force_polarity": polarity,
                                    "verified_utc": utc_now(), "config": asdict(c.configs[i]), "simulated": device.simulated}
            path = c.state_dir / "axis-observations.json"
            try: data = json.loads(path.read_text())
            except (OSError, ValueError): data = {}
            data[c._adc_identity(device)] = self.observations
            atomic_json(path, data)
            if not same_coordinates:
                self.origins[i] = self.specimen[i] = None
        elif action == "machine_zero":
            if not self.valid_observation(i):
                raise ValidationError("Verify direction and measured scale for this actuator first")
            if not device.capabilities.get("held_setup_supported"):
                raise ValidationError("Update the Mega to firmware 0.5.1 to confirm references without releasing motor holding")
            if abs(c.configs[i].minimum_mm) > 1e-6:
                raise ValidationError("Set minimum machine travel to 0 mm at full retraction and enter the measured usable stroke")
            if request.get("fully_retracted") is not True or request.get("specimen_released") is not True:
                raise ValidationError("Confirm full retraction with the specimen released; this button does not move the actuator")
            if not device.status.get("enabled"):
                device.command(Opcode.ENABLE)
                time.sleep(.2)  # DM542T enable setup; no step pulses are sent.
            device.command(Opcode.REFERENCE, axis, 0)
            device.command(Opcode.GET_STATE)
            self.origins[i] = {"position_steps": 0, "confirmed_utc": utc_now(), "simulated": device.simulated,
                               "method": "operator_confirmed_fully_retracted"}
            self.specimen[i] = None
        elif action == "specimen_zero":
            self.observe()
            if not self.origins[i]:
                raise ValidationError("Establish this actuator's fully retracted machine zero first")
            if request.get("contact_confirmed") is not True:
                raise ValidationError("Confirm this actuator is at its own specimen attachment/contact position")
            device.command(Opcode.GET_STATE)
            steps = device.status[f"position{axis}_steps"]
            device.command(Opcode.ZERO, axis)
            self.specimen[i] = {"position_steps": steps, "confirmed_utc": utc_now(), "simulated": device.simulated}
            c.zeros_steps[i] = steps
        c._event(action, {"axis": axis, "setup": self.snapshot()["axes"][i]})
        return self.snapshot()

    def restore_confirmed_positions(self, request, device):
        """Explicit maintenance handoff; never used by normal power-on/connect."""
        c = self.c
        data = request.get("checkpoint", {})
        if request.get("positions_unchanged_confirmed") is not True:
            raise ValidationError("The operator must confirm unchanged actuator positions and power before restoring references")
        if (device.status.get("enabled") or device.status.get("reference_mask") or device.status.get("fault_mask")
                or c.manual_control.snapshot().get("enabled") or c.unloaded_check):
            raise ValidationError("Reference handoff requires a disarmed, fault-free controller with cleared references")
        if data.get("device_identity") != c._adc_identity(device) or data.get("axes_config") != [asdict(x) for x in c.configs]:
            raise ValidationError("Reference handoff does not match this controller and its measured mechanics")
        if not 0 <= time.time() - finite(data.get("created_at"), "Checkpoint time") <= 300:
            raise ValidationError("Reference handoff expired; confirm the physical positions again")
        axes = data.get("axes", [])
        positions = data.get("positions_steps", [])
        if len(axes) != 2 or len(positions) != 2:
            raise ValidationError("Reference handoff must contain both actuators")
        for i, (a, p) in enumerate(zip(axes, positions)):
            cfg = c.configs[i]
            finite(p, "Confirmed position steps", cfg.minimum_mm*cfg.steps_per_mm, cfg.maximum_mm*cfg.steps_per_mm)
            if (isinstance(p, bool) or int(p) != p or not self.valid_observation(i)
                    or a.get("observation") != self.observations[i] or not a.get("direction_scale_verified")
                    or not a.get("machine_zero") or not a.get("specimen_zero")
                    or a["machine_zero"].get("position_steps") != 0
                    or a["specimen_zero"].get("position_steps") != p):
                raise ValidationError("Only the operator-confirmed, unchanged specimen-zero positions can be restored")
        profiles = [{"source": cal.source, "id": cal.calibration_id, "reference_V": cal.reference_V} for cal in c.calibrations]
        if data.get("profiles") != profiles:
            raise ValidationError("The force conversions changed; establish fresh tares and references")
        tares = data.get("tares_N", [])
        if len(tares) != 2:
            raise ValidationError("Reference handoff is missing its force-zero snapshot")
        tares = [finite(x, "Saved force tare", -1e9, 1e9) for x in tares]
        try:
            for i, cfg in enumerate(c.configs, 1):
                device.command(Opcode.SET_AXIS, i, cfg.steps_per_mm, cfg.minimum_mm, cfg.maximum_mm,
                               cfg.max_speed_mm_s, cfg.acceleration_mm_s2, int(cfg.invert_direction))
                device.command(Opcode.REFERENCE, i, positions[i-1] / cfg.steps_per_mm)
            device.command(Opcode.GET_STATE)
            if any(device.status.get(f"position{i+1}_steps") != p for i, p in enumerate(positions)):
                raise ValidationError("Controller position readback does not match the confirmed checkpoint")
            for channel in (1, 2):
                c._upload_calibration(channel, tare_N=tares[channel-1])
                device.command(Opcode.SET_FORCE_LIMIT, channel, c.recipe.force_min_N[channel-1], c.recipe.force_max_N[channel-1])
        except Exception:
            device.command(Opcode.DISABLE)
            raise
        self.origins = [copy.deepcopy(a["machine_zero"]) for a in axes]
        self.specimen = [copy.deepcopy(a["specimen_zero"]) for a in axes]
        for item in self.origins + self.specimen:
            item["restored_utc"] = utc_now()
            item["restoration_basis"] = "operator confirmed no movement or actuator-power interruption during software update"
        c.zeros_steps = list(positions)
        c.tares_N = tares
        c._mechanics_need_reapply = False
        c._event("operator_confirmed_reference_handoff", {"positions_steps": positions, "setup": self.snapshot()})
        return self.snapshot()

    def bind(self, recipe):
        """Compile specimen-relative requests with current, independently observed orientation."""
        if recipe.control_mode == "position_sine":
            return
        self.observe()
        for i, a in enumerate(recipe.axes):
            if not a.enabled: continue
            if not self.valid_observation(i) or not self.origins[i] or not self.specimen[i]:
                raise ValidationError(f"Actuator {i+1}: verify direction/scale, retracted machine zero, then specimen zero")
            a.center_mm = self.specimen[i]["position_steps"] / self.c.configs[i].steps_per_mm
            if recipe.control_mode != "force_cycle" and a.target_up_mm is not None:
                a.target_mm = a.target_up_mm * (1 if self.observations[i]["extends"] == "up" else -1)
            if recipe.control_mode == "force_cycle" and self.observations[i].get("force_polarity") not in (-1, 1):
                raise ValidationError(f"Actuator {i+1}: observe and confirm force response polarity before load cycling")
            a.force_polarity = self.observations[i]["force_polarity"] or 1

    def checks(self, recipe):
        if recipe.control_mode == "position_sine": return []
        errors = []
        try:
            self.bind(copy.deepcopy(recipe))
            for i, a in enumerate(recipe.axes):
                if not a.enabled: continue
                zero = self.specimen[i]["position_steps"]
                if abs(a.center_mm * self.c.configs[i].steps_per_mm - zero) > .5:
                    raise ValidationError("Specimen zero changed; review and apply test settings again")
                actual = self.c.device.status.get(f"position{i+1}_steps", 2**40)
                if abs(actual - zero) > 1:
                    raise ValidationError(f"Actuator {i+1}: return to specimen zero before Start; Start does not reposition the specimen")
                if recipe.control_mode == "force_cycle":
                    tare = self.c.tares_N[i]
                    if not (recipe.force_min_N[i] < a.force_low_N + tare < a.force_high_N + tare < recipe.force_max_N[i]):
                        raise ValidationError(f"Cell {i+1}: target loads including tare must be strictly inside the separate force-stop limits")
                    if max(abs(a.force_low_N + tare), abs(a.force_high_N + tare)) > 889.644323052:
                        raise ValidationError("Absolute target load including tare cannot exceed 200 lbf")
                    cal = self.c.calibrations[i]
                    if cal and cal.conversion_available:
                        if not cal.slope_N_per_V:
                            raise ValidationError(f"Cell {i+1}: calibration gain is invalid")
                        targets = [(f + tare - cal.intercept_N) / cal.slope_N_per_V for f in (a.force_low_N, a.force_high_N)]
                        maximum = min(cal.maximum_voltage_V, self.c.device.capabilities.get("adc_reference_V", 5))
                        if min(targets) <= max(0, cal.minimum_voltage_V) or max(targets) >= maximum:
                            raise ValidationError(f"Cell {i+1}: targets exceed the active conversion / ADC voltage range")
            if not self.c.device.capabilities.get("test_control_supported"):
                raise ValidationError("Update the Mega to firmware 0.5.0 for specimen-relative and force-cycle tests")
        except ValidationError as exc:
            errors.append(str(exc))
        return [{"code": "test_setup", "ready": not errors, "message": errors[0] if errors else "Direction, measured scale, both zeros and specimen start positions confirmed"}]
