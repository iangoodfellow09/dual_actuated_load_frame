"""Operator workflow coordinator: guarded motion, calibration, and complete run files."""

from __future__ import annotations

from collections import deque
import copy
from dataclasses import asdict
import hashlib
import json
import math
from pathlib import Path
import queue
import secrets
import statistics
import subprocess
import sys
import threading
from datetime import datetime
import time
from typing import Any

from .calibration import Calibration, CalibrationPoint, atomic_json, demo_calibration, utc_now
from .device import Device, SerialDevice, SimulatedDevice, serial_ports
from .errors import DeviceError, LoadFrameError, RecordingError, ValidationError
from .models import AxisConfig, Recipe, axis_index, finite
from .protocol import EventCode, MachineState, Opcode, Sample
from .recording import RunLogger, export_csv, sample_values

UI_HEALTH_TIMEOUT_S = 5.0


class Coordinator:
    """One application coordinator with bounded acquisition and independent health checks."""

    def __init__(self, state_dir: Path, output_dir: Path | None = None, require_ui_health: bool = True) -> None:
        """Start disconnected; no real serial device is selected or opened automatically."""
        self.state_dir = state_dir.expanduser().resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.output_dir = (output_dir or Path.home() / "Documents" / "LoadFrameRuns").expanduser().resolve()
        self.require_ui_health = require_ui_health
        self.device: Device | None = None
        self.configs = [AxisConfig(), AxisConfig()]
        self.recipe = Recipe()
        self.calibrations: list[Calibration | None] = [None, None]
        self.calibration_drafts: list[Calibration | None] = [None, None]
        self._stable_raw: list[deque[int]] = [deque(maxlen=100), deque(maxlen=100)]
        self.tares_N = [0.0, 0.0]
        self.zeros_steps = [0, 0]
        self.latest: dict[str, Any] | None = None
        self.plot: deque[dict[str, Any]] = deque(maxlen=1200)
        self.events: deque[dict[str, Any]] = deque(maxlen=100)
        self.logger: RunLogger | None = None
        self.last_run: dict[str, Any] | None = None
        self.phase = "Disconnected"
        self.error: str | None = None
        self.capture: dict[str, Any] = {"active": False, "status": "idle", "progress": 0}
        self.jobs: dict[str, dict[str, Any]] = {}
        self._capture_raw: list[int] = []
        self._capture_times: list[int] = []
        self._capture_request: dict[str, Any] = {}
        self._lock = threading.RLock()
        self._operations = threading.Lock()
        self._generation = 0
        self._inbox: queue.Queue[tuple[int, str, Any]] = queue.Queue(maxsize=4096)
        self._stop = threading.Event()
        self._last_ui = time.monotonic()
        self._worker_alive_at = time.monotonic()
        self._active_token: int | None = None
        self._terminal_event: dict[str, Any] | None = None
        self._last_acq_event: dict[str, Any] | None = None
        self._acq_event_counter = 0
        self._last_any_sequence: int | None = None
        self._run_reason: str | None = None
        self._cancel_start = threading.Event()
        self._terminal_received_at = 0.0
        self._received_run_count = 0
        self._last_run_sequence: int | None = None
        self._last_sample_at = 0.0
        self._known_run_dirs: set[Path] = set()
        self._fatal_error: str | None = None
        self._restore_settings()
        self._worker = threading.Thread(target=self._process_loop, name="loadframe-acquisition", daemon=True)
        self._supervisor = threading.Thread(target=self._health_loop, name="loadframe-health", daemon=True)
        self._worker.start()
        self._supervisor.start()

    def _restore_settings(self) -> None:
        """Restore operator settings without claiming that a physical device is referenced."""
        try:
            mechanical = self.state_dir / "machine.json"
            if mechanical.exists():
                axes = json.loads(mechanical.read_text())["axes"]
                if len(axes) != 2:
                    raise ValidationError("Saved mechanics must contain both actuators")
                self.configs = [AxisConfig.from_dict(item) for item in axes]
            saved_recipe = self.state_dir / "last_recipe.json"
            if saved_recipe.exists():
                self.recipe = Recipe.from_dict(json.loads(saved_recipe.read_text()))
                self.recipe.validate_motion(self.configs)
        except (OSError, ValueError, KeyError, TypeError, LoadFrameError) as exc:
            self.error = f"Saved settings need review: {exc}"

    def touch_ui(self) -> None:
        """Renew the single application UI lease after an authenticated request."""
        self._last_ui = time.monotonic()

    def _callback(self, kind: str, value: Any, generation: int | None = None) -> None:
        """Queue device notifications without performing file I/O or commands in the reader."""
        try:
            if kind == "sample":
                value = (value, utc_now())
            self._inbox.put_nowait((self._generation if generation is None else generation, kind, value))
        except queue.Full:
            self._fatal_error = "Acquisition processing queue filled; stopping the test"

    def _require_device(self) -> Device:
        """Return a connected device or a clear operator instruction."""
        if not self.device or not self.device.connected:
            raise DeviceError("Connect the controller or select Simulation first")
        return self.device

    def _require_stationary(self, allow_capture: bool = False) -> Device:
        """Guard configuration/zero/calibration against active or uncertain motion."""
        device = self._require_device()
        if device.status.get("state") in {"RUNNING", "ARMED", "STOPPING", "MANUAL"} or self.phase in {"Starting", "Approaching start position", "Stopping", "Saving Results"}:
            raise ValidationError("Stop motion before changing this setting")
        if self.logger and not self.logger.finalized:
            raise ValidationError("Wait for the current run to finish saving")
        if self.capture.get("active") and not allow_capture:
            raise ValidationError("Wait for or cancel the current calibration capture")
        return device

    def _motion_busy(self) -> bool:
        """Identify any operation that may move, arm, or finalize a current test."""
        return bool(self.device and self.device.status.get("state") in
                    {"RUNNING", "ARMED", "STOPPING", "MANUAL"}) or self.phase in {
                    "Starting", "Approaching start position", "Stopping", "Saving Results"} or bool(
                    self.logger and not self.logger.finalized)

    def _confirm_setup(self, request: dict[str, Any], device: Device,
                       changing_calibration: bool = False) -> None:
        """Require explicit operator acknowledgement before disarming or invalidating calibration."""
        if (device.status.get("enabled") or changing_calibration) and request.get("setup_confirmed") is not True:
            raise ValidationError("Confirm the setup change: drivers may be disabled and references or calibrations must be restored")

    def _draft(self, channel: int) -> Calibration:
        """Return only the editable draft; saved active conversions remain unchanged."""
        draft = self.calibration_drafts[channel - 1]
        if draft is None:
            raise ValidationError("Begin a new calibration or edit a copy of the active calibration first")
        return draft

    def _stability(self, channel: int) -> dict[str, Any]:
        """Describe a bounded recent voltage window without claiming a physical sensor check."""
        raw = list(self._stable_raw[channel - 1])
        device = self.device
        reference = device.capabilities.get("adc_reference_V", 5) if device else 5
        bits = device.capabilities.get("adc_bits", 10) if device else 10
        maximum = (1 << bits) - 1
        std = statistics.stdev(raw) * reference / maximum if len(raw) > 1 else None
        clipped = bool(raw and (min(raw) == 0 or max(raw) >= maximum))
        stable = len(raw) >= 50 and not clipped and std is not None and std <= max(.01, reference / maximum * 3)
        return {"stable": stable, "count": len(raw), "std_voltage_V": std,
                "voltage_V": statistics.fmean(raw) * reference / maximum if raw else None,
                "message": "Voltage stable" if stable else "At ADC limit" if clipped else "Allow the load to settle"}

    @staticmethod
    def _fault_details(mask: int) -> list[dict[str, Any]]:
        """Translate device fault bits into operator-readable causes and recovery steps."""
        definitions = [
            (1, "Emergency-stop circuit open", "Check the physical stop and wiring; reset and establish both references again."),
            (2, "Actuator 1 minimum limit", "Inspect travel, then reset and move away from the minimum switch when safe."),
            (4, "Actuator 1 maximum limit", "Inspect travel, then reset and move away from the maximum switch when safe."),
            (8, "Actuator 2 minimum limit", "Inspect travel, then reset and move away from the minimum switch when safe."),
            (16, "Actuator 2 maximum limit", "Inspect travel, then reset and move away from the maximum switch when safe."),
            (32, "Force stop limit exceeded", "Reduce applied load and check untared force limits before reset."),
            (64, "Invalid or stale sensor reading", "Check both conditioner voltages, calibration ranges, and acquisition status."),
            (128, "Controller heartbeat lost", "Restore the application connection, inspect machine state, then reset."),
            (256, "Acquisition buffer overrun", "Review acquisition/link diagnostics; the affected run is incomplete."),
            (512, "Motion timing or internal controller fault", "Stop and inspect machine/controller diagnostics before reset."),
            (1024, "Machine configuration fault", "Check mechanical calibration, travel limits, and physical references."),
            (2048, "Electronic Stop All activated", "Clear the stop in Machine Setup; start a new operation explicitly."),
        ]
        return [{"bit": bit, "name": name, "recovery": recovery} for bit, name, recovery in definitions if mask & bit]

    def _event(self, name: str, detail: Any = None, device_time_us: int | None = None) -> None:
        """Publish a bounded event history and stream the corresponding run event."""
        item = {"event": name, "detail": detail, "host_utc": utc_now(), "device_time_us": device_time_us}
        self.events.append(item)
        if self.logger and not self.logger.closed:
            self.logger.event(name, detail if detail is not None else {}, device_time_us)

    def _process_loop(self) -> None:
        """Process scans/events in arrival order with bounded memory and short work units."""
        while not self._stop.is_set():
            self._worker_alive_at = time.monotonic()
            try:
                generation, kind, value = self._inbox.get(timeout=0.05)
            except queue.Empty:
                self._consider_finalize()
                continue
            try:
                with self._lock:
                    if generation != self._generation:
                        continue
                    if kind == "sample":
                        self._sample(*value)
                    elif kind == "event":
                        self._device_event(value)
                    elif kind == "disconnect":
                        self.error = str(value)
                        self.phase = "Device state unknown"
                        self._fatal_error = self.error
                    elif kind == "protocol_error":
                        self._event("protocol_error", str(value))
            except Exception as exc:
                self._fatal_error = f"Acquisition processing failed: {exc}"
            finally:
                self._inbox.task_done()
            self._consider_finalize()

    def _sample(self, sample: Sample, host_rx_utc: str | None = None) -> None:
        """Convert one scan, route every run scan to disk, and update bounded UI data."""
        device = self.device
        if not device:
            return
        self._last_sample_at = time.monotonic()
        self._last_any_sequence = sample.sequence
        reference = device.capabilities.get("adc_reference_V", 5.0)
        bits = device.capabilities.get("adc_bits", 10)
        self._stable_raw[0].append(sample.raw1)
        self._stable_raw[1].append(sample.raw2)
        values = sample_values(sample, self.calibrations, self.configs, self.zeros_steps, self.tares_N, reference, bits)
        start = self.logger.start_time_us if self.logger and self.logger.start_time_us is not None else None
        self.latest = {"sample_seq": sample.sequence, "device_time_us": sample.device_time_us,
                       "elapsed_s": (sample.device_time_us - start) / 1e6 if start is not None else sample.device_time_us / 1e6,
                       "run_token": sample.run_id, "host_rx_utc": host_rx_utc or utc_now(),
                       "simulated": device.simulated, **values}
        # Every scan reaches the logger; the display has a bounded rolling history only.
        self.plot.append(dict(self.latest))
        if self.logger and not self.logger.closed and self._active_token is not None:
            if sample.run_id in (0, self._active_token):
                self.logger.append(sample, host_rx_utc)
                self._received_run_count += 1
                self._last_run_sequence = sample.sequence
        if self.capture.get("active"):
            channel = self._capture_request["channel"]
            if not sample.quality & (1 << (channel - 1)):
                self.capture.update(active=False, status="error", error="Controller reported invalid sensor data")
                return
            self._capture_raw.append(sample.raw1 if channel == 1 else sample.raw2)
            self._capture_times.append(sample.device_time_us)
            target = self._capture_request["samples"]
            self.capture["progress"] = min(1, len(self._capture_raw) / target)
            if len(self._capture_raw) >= target:
                self._finish_capture()

    def _device_event(self, event: dict[str, Any]) -> None:
        """React to actual device transitions rather than assuming GUI intent succeeded."""
        code = event["code"]
        self._event(event["event"], event, event.get("device_time_us"))
        if code == EventCode.ACQ_ENDED:
            self._last_acq_event = dict(event)
            self._acq_event_counter += 1
        if code == EventCode.RUN_STARTED and self.logger and event["run_token"] == self._active_token:
            self.logger.set_start(event["device_time_us"], event["run_token"])
            self.phase = "Running"
        elif code == EventCode.MOTION_STOPPED and self._active_token is not None and event["run_token"] == self._active_token:
            self.phase = "Stopping"
            if self.logger:
                self.logger.set_motion_stopped(event["device_time_us"])
            # The supervisor sends ACQ_STOP; commands never execute inside the reader callback.
        elif code == EventCode.ACQ_ENDED and self._active_token is not None and event["run_token"] == self._active_token:
            self._terminal_event = event
            self._terminal_received_at = time.monotonic()
            self.phase = "Saving Results"
        elif code == EventCode.FAULT:
            self.phase = "Fault"
            details = self._fault_details(int(event.get("reason", 0)))
            description = "; ".join(item["name"] for item in details) or "Unknown controller fault"
            self.error = self.error or description + ". Clear the cause and reset before restarting."

    def _consider_finalize(self) -> None:
        """Wait for the final acquisition barrier and earlier DATA before finalizing files."""
        with self._lock:
            if not self._terminal_event or not self.logger or self.logger.finalized or self._active_token is None:
                return
            event = self._terminal_event
            received = self._last_run_sequence == event["sample_seq"]
            timed_out = time.monotonic() - self._terminal_received_at > 2.0
            if not received and not timed_out:
                return
            logger = self.logger
            self._active_token = None
            self._terminal_event = None
            reason = self.error or self._run_reason or "Programmed duration completed"
            complete = received and not self.error and not event.get("overrun_count")
        def finalize() -> None:
            """Drain file writes in a dedicated task so state/stop controls remain responsive."""
            manifest = logger.finish(reason, event["sample_seq"], event.get("acquired_scans"), complete)
            with self._lock:
                self.last_run = {**logger.summary(), "manifest": manifest}
                self.phase = "Complete" if manifest["status"] == "complete" else "Incomplete"
        threading.Thread(target=finalize, name="loadframe-finalize", daemon=True).start()

    def _health_loop(self) -> None:
        """Send heartbeats only while the UI, coordinator, samples, and logger are healthy."""
        last_status = 0.0
        while not self._stop.wait(0.1):
            device = self.device
            if not device or not device.connected:
                continue
            now = time.monotonic()
            moving = device.status.get("state") in {"RUNNING", "ARMED", "MANUAL", "STOPPING"}
            fatal = self._fatal_error
            if moving and self.require_ui_health and now - self._last_ui > UI_HEALTH_TIMEOUT_S:
                fatal = "Operator interface stopped responding; motion stopped"
            if moving and now - self._worker_alive_at > 0.5:
                fatal = "Acquisition processor stopped responding"
            if self.logger and self._active_token is not None:
                if self.logger.error:
                    fatal = self.logger.error
                elif not self.logger.closed and now - self.logger.worker_alive_at > 2:
                    fatal = "CSV writer stopped responding; motion stopped"
            if self._active_token is not None and self.phase == "Running" and now - self._last_sample_at > 0.5:
                fatal = "Acquisition data became stale; motion stopped"
            try:
                if fatal:
                    self.error = fatal
                    self._fatal_error = None
                    device.command(Opcode.STOP_ALL)
                    self.phase = "Fault"
                    if device.status.get("acq_active"):
                        device.command(Opcode.ACQ_STOP)
                else:
                    device.command(Opcode.HEARTBEAT, 1)
                if self.phase in {"Stopping", "Fault"} and self._active_token is not None:
                    if device.status.get("state") not in {"RUNNING", "MANUAL", "STOPPING", "ARMED"}:
                        device.command(Opcode.ACQ_STOP)
                if now - last_status > 0.25:
                    device.command(Opcode.GET_STATE)
                    self.zeros_steps = [device.status.get("display_zero1_steps", 0), device.status.get("display_zero2_steps", 0)]
                    last_status = now
                # Keep operator measurements current between runs. Configuration
                # owns _operations, so this cannot restart ADC midway through SET_ACQ.
                if (not device.status.get("acq_active") and self._active_token is None
                        and self.phase in {"Complete", "Incomplete", "Connected/Disarmed", "Fault"}
                        and (self.logger is None or self.logger.finalized)
                        and self._operations.acquire(blocking=False)):
                    try:
                        if not device.status.get("acq_active") and not self._motion_busy():
                            device.command(Opcode.ACQ_START)
                    finally:
                        self._operations.release()
            except Exception as exc:
                self.error = str(exc)
                if moving or self._active_token is not None:
                    self.phase = "Device state unknown"
                    if self.logger and not self.logger.closed and not device.connected:
                        self._finish_lost_device(str(exc))

    def _finish_lost_device(self, reason: str) -> None:
        """Preserve accepted data after transport loss without claiming a confirmed stop."""
        with self._lock:
            logger = self.logger
            self._active_token = None
            self._terminal_event = None
        if logger and not logger.finalized:
            logger.finish(reason, complete=False)
            self.last_run = logger.summary()

    def _calibration_ui(self, channel: int, draft: bool = False) -> dict[str, Any] | None:
        """Return a small stable wizard schema with fit and per-point aliases."""
        calibration = (self.calibration_drafts if draft else self.calibrations)[channel - 1]
        if calibration is None:
            if draft:
                return None
            return {"channel": channel, "ready": False, "points": [], "fit": None}
        result = calibration.to_dict(include_raw=False)
        result["draft"] = draft
        for point in result["points"]:
            point.update(mean_voltage_V=point["voltage_V"], stddev_voltage_V=point["voltage_std_V"], sample_count=point["count"])
            point["residual_N"] = calibration.force(point["voltage_V"]) - point["force_N"] if calibration.slope_N_per_V is not None else None
        result["fit"] = None if calibration.slope_N_per_V is None else {
            "slope_N_per_V": calibration.slope_N_per_V, "intercept_N": calibration.intercept_N,
            "max_error_N": calibration.maximum_residual_N, "rms_error_N": calibration.rms_residual_N,
            "valid_voltage_min": calibration.minimum_voltage_V, "valid_voltage_max": calibration.maximum_voltage_V,
            "verified": calibration.ready}
        return result

    def readiness(self) -> list[dict[str, Any]]:
        """Explain exactly why Start is enabled or blocked, without hiding device faults."""
        device = self.device
        checks = [{"code": "connection", "ready": bool(device and device.connected), "message": "Controller connected" if device and device.connected else "Connect a controller or choose Simulation"}]
        if not device or not device.connected:
            return checks
        status = device.status
        checks.extend([
            {"code": "interlocks", "ready": bool(status.get("wiring_confirmed")) and not status.get("interlock_active_mask", 0),
             "message": "Interlocks ready" if status.get("wiring_confirmed") and not status.get("interlock_active_mask", 0) else "Connect/check the emergency stop and travel-limit inputs"},
            {"code": "fault", "ready": not status.get("fault_mask"), "message": "No latched fault" if not status.get("fault_mask") else "Clear the fault cause and press Reset Fault"},
            {"code": "axes", "ready": status.get("axis_config_mask") == 3, "message": "Machine settings verified" if status.get("axis_config_mask") == 3 else "Set mechanical calibration and travel limits"},
            {"code": "reference", "ready": status.get("reference_mask") == 3, "message": "Machine reference set" if status.get("reference_mask") == 3 else "Establish each actuator's physical reference"},
            {"code": "calibration", "ready": all(cal and cal.ready and cal.calibration_id for cal in self.calibrations),
             "message": "Both load cells calibrated" if all(cal and cal.ready and cal.calibration_id for cal in self.calibrations) else "Calibrate, independently verify, and save both load cells"},
            {"code": "idle", "ready": status.get("state") in {"IDLE", "DISARMED"} and self.phase not in {"Starting", "Approaching start position", "Stopping", "Saving Results"},
             "message": "Ready for a new test" if status.get("state") in {"IDLE", "DISARMED"} else "Stop the current motion before starting another test"},
        ])
        checks.append({"code": "capture", "ready": not self.capture.get("active"),
                       "message": "No calibration capture in progress" if not self.capture.get("active") else "Finish or cancel the calibration capture before motion"})
        latest = self.latest or {}
        flags = int(latest.get("quality_flags", 0))
        fresh = time.monotonic() - self._last_sample_at <= .5
        valid = bool(latest) and flags & 3 == 3 and not flags & (12 | 256 | 512 | 1024 | 2048)
        forces = [latest.get("cell1_force_N"), latest.get("cell2_force_N")]
        within = all(value is not None and lo <= value <= hi for value, lo, hi in
                     zip(forces, self.recipe.force_min_N, self.recipe.force_max_N))
        checks.append({"code": "sensors", "ready": valid and fresh and within,
                       "message": "Fresh calibrated loads are within the stop limits" if valid and fresh and within
                       else "Wait for fresh voltage readings" if not fresh or not latest
                       else "Check sensor voltage and calibrated range" if not valid
                       else "Applied load is outside the configured untared force limits"})
        try:
            self.recipe.validate_motion(self.configs)
            checks.append({"code": "recipe", "ready": True, "message": "Motion envelope, speed, and acceleration are within limits"})
        except ValidationError as exc:
            checks.append({"code": "recipe", "ready": False, "message": str(exc)})
        return checks

    def state(self, include_plot: bool = True) -> dict[str, Any]:
        """Return bounded operator state; no full run or raw calibration arrays are returned."""
        with self._lock:
            device = self.device
            machine = dict(device.status) if device else {"state": "DISCONNECTED", "fault_mask": 0}
            if device:
                machine["simulated"] = device.simulated
            run = self.logger.summary() if self.logger else self.last_run
            if run is not None:
                run = dict(run)
                elapsed = self.latest.get("elapsed_s", 0) if self.latest else 0
                if self.logger and self.logger.finalized:
                    manifest = self.logger.manifest
                    start = manifest.get("device_start_time_us")
                    end = manifest.get("last_device_time_us")
                    elapsed = (end - start) / 1e6 if start is not None and end is not None else 0
                run.update(active=bool(self._active_token is not None or self.phase in {"Starting", "Approaching start position", "Stopping", "Saving Results"}),
                           phase=self.phase, rows_written=run.get("rows", 0), elapsed_s=max(0, elapsed),
                           duration_s=self.recipe.duration_s, specimen=self.logger.manifest.get("specimen") if self.logger else None)
            times = [point["device_time_us"] for point in self.plot]
            measured_rate = (len(times) - 1) * 1e6 / (times[-1] - times[0]) if len(times) > 1 and times[-1] > times[0] else None
            return {"connection": {"connected": bool(device and device.connected),
                                   "simulated": bool(device and device.simulated), "port": getattr(device, "port", "Simulation" if device else ""),
                                   "capabilities": dict(device.capabilities) if device else {}},
                    "machine": machine, "phase": self.phase, "error": self.error,
                    "fault_details": self._fault_details(int(machine.get("fault_mask", 0))),
                    "recipe": self.recipe.to_dict(), "axes_config": [asdict(config) for config in self.configs],
                    "zeros_steps": list(self.zeros_steps), "tares_N": list(self.tares_N),
                    "calibrations": [self._calibration_ui(1), self._calibration_ui(2)],
                    "calibration_drafts": [self._calibration_ui(1, True), self._calibration_ui(2, True)],
                    "stability": [self._stability(1), self._stability(2)], "capture": dict(self.capture),
                    "latest": dict(self.latest) if self.latest else None,
                    "plot": list(self.plot)[-600:] if include_plot else [], "events": list(self.events)[-20:],
                    "run": run, "measured_rate_hz": measured_rate,
                    "capabilities": dict(device.capabilities) if device else {},
                    "readiness": self.readiness(), "ports": serial_ports(), "output_dir": str(self.output_dir),
                    "jobs": {key: {field: item for field, item in job.items()
                                   if not (field == "result" and job.get("kind") == "read_run_data")}
                             for key, job in list(self.jobs.items())}, "ui_health_timeout_s": UI_HEALTH_TIMEOUT_S}

    def _upload_calibration(self, channel: int, calibration: Calibration | None = None) -> None:
        """Read back a bounded calibration representation used for local force decisions."""
        device = self._require_device()
        calibration = calibration or self.calibrations[channel - 1]
        if not calibration or not calibration.ready or not calibration.calibration_id:
            raise ValidationError("Save a verified calibration first")
        if calibration.simulated != device.simulated:
            raise ValidationError("Simulation and physical sensor calibrations must not be mixed")
        if calibration.channel != channel:
            raise ValidationError("Saved calibration belongs to a different load-cell channel")
        if calibration.adc_bits != device.capabilities.get("adc_bits", 10) or abs(calibration.reference_V - device.capabilities.get("adc_reference_V", 5)) > 1e-5:
            raise ValidationError("Calibration ADC/reference settings differ from this controller; recalibrate the measurement chain")
        identity = int(hashlib.sha256(calibration.calibration_id.encode()).hexdigest()[:8], 16) or 1
        device.command(Opcode.SET_CAL, channel, identity, calibration.slope_N_per_V, calibration.intercept_N,
                       calibration.minimum_voltage_V, calibration.maximum_voltage_V, self.tares_N[channel - 1])
        device.command(Opcode.GET_STATE)
        if device.status.get(f"calibration_id{channel}") != identity:
            raise DeviceError("Controller calibration readback does not match the selected sensor calibration")

    def _start_capture(self, request: dict[str, Any], verification: bool = False) -> dict[str, Any]:
        """Start an asynchronous bounded reference-weight capture without blocking Stop All."""
        device = self._require_stationary()
        if self.capture.get("active"):
            raise ValidationError("Wait for the current weight capture to finish")
        channel = axis_index(request.get("channel"))
        calibration = self._draft(channel)
        duration = finite(request.get("duration_s", 1.0), "Capture duration (s)", 0.1, 30)
        gravity = finite(request.get("gravity_m_s2", 9.80665), "Gravity (m/s²)", 9, 10)
        mass = None
        if "force_N" in request:
            force = finite(request["force_N"], "Reference force (N)", -1e9, 1e9)
        else:
            mass = finite(request.get("mass_kg", 0), "Reference mass (kg)", 0, 1e8)
            sign = finite(request.get("direction", 1), "Load direction", -1, 1)
            if sign not in (-1, 1):
                raise ValidationError("Load direction must be +1 or -1")
            force = mass * gravity * sign
        point_index = request.get("point_index")
        if point_index is not None:
            if isinstance(point_index, bool) or not isinstance(point_index, int) or not 0 <= point_index < len(calibration.points):
                raise ValidationError("Select an existing point to recapture")
            if verification:
                raise ValidationError("Independent verification cannot replace a fit point")
            if not str(request.get("reason", "")).strip():
                raise ValidationError("Enter a reason for recapturing this point")
        if not verification and point_index is None and len(calibration.points) >= 128:
            raise ValidationError("This calibration already has 128 points; fit or begin a new calibration")
        if verification and calibration.slope_N_per_V is None:
            raise ValidationError("Fit the calibration before checking an independent weight")
        self._capture_raw, self._capture_times = [], []
        self._capture_request = {"channel": channel, "samples": max(10, round(duration * self.recipe.rate_hz)),
                                 "force_N": force, "mass_kg": mass, "gravity": gravity, "verification": verification,
                                 "point_index": point_index, "reason": str(request.get("reason", ""))[:500],
                                 "tolerance_N": finite(request.get("tolerance_N", 1), "Verification tolerance", 1e-6, 1e9)}
        self.capture = {"active": True, "progress": 0, "status": "capturing", "channel": channel,
                        "force_N": force, "verification": verification}
        if not device.status.get("acq_active"):
            device.command(Opcode.ACQ_START)
        return dict(self.capture)

    def _finish_capture(self) -> None:
        """Validate a completed stable window and update its calibration wizard state."""
        request = self._capture_request
        channel = request["channel"]
        calibration = self._draft(channel)
        try:
            point = CalibrationPoint.capture(self._capture_raw, self._capture_times, request["force_N"],
                                             calibration.reference_V, calibration.adc_bits, request["mass_kg"], request["gravity"])
            if request["verification"]:
                result = calibration.verify(point, request["tolerance_N"])
            else:
                index = request.get("point_index")
                if index is None:
                    calibration.points.append(point)
                else:
                    calibration.audit("recapture", request["reason"], asdict(calibration.points[index]), index)
                    calibration.points[index] = point
                calibration.invalidate_fit()
                result = asdict(point)
                result.pop("raw_samples", None)
            self.capture.update(active=False, progress=1, status="complete", result=result)
        except ValidationError as exc:
            self.capture.update(active=False, progress=1, status="error", error=str(exc))

    def _list_runs(self) -> list[dict[str, Any]]:
        """Enumerate run manifests without loading sample CSV files into memory."""
        runs = []
        roots = {self.output_dir, *(directory.parent for directory in self._known_run_dirs)}
        for root in roots:
            if not root.exists():
                continue
            for manifest in sorted(root.glob("*/metadata.json"), reverse=True)[:200]:
                try:
                    data = json.loads(manifest.read_text())
                    self._known_run_dirs.add(manifest.parent.resolve())
                    runs.append({"directory": str(manifest.parent), "run_id": data["run_uuid"],
                                 "specimen": data.get("specimen", ""), "created_utc": data.get("created_utc"),
                                 "status": data.get("status"), "sample_count": data.get("sample_count", 0), "rows": data.get("sample_count", 0),
                                 "simulated": data.get("simulated", False), "termination_reason": data.get("termination_reason")})
                except (OSError, ValueError, KeyError):
                    continue
        return sorted(runs, key=lambda run: str(run.get("created_utc") or ""), reverse=True)[:200]

    def _known_run(self, value: Any) -> Path:
        """Restrict run file operations to application-created or discovered run directories."""
        directory = Path(str(value)).expanduser().resolve()
        self._list_runs()
        if directory not in self._known_run_dirs:
            raise ValidationError("Select a run listed in Results")
        return directory

    def _persist_active_calibrations(self, device: Device) -> None:
        """Update only this transport mode's active selection, preserving saved revisions."""
        paths = []
        for item in self.calibrations:
            candidate = self.state_dir / "calibration" / f"cell{item.channel}_{item.calibration_id}.json" if item and item.calibration_id else None
            paths.append(str(candidate) if candidate and candidate.is_file() else None)
        path = self.state_dir / "active_calibrations.json"
        try:
            registry = json.loads(path.read_text()) if path.exists() else {}
        except (OSError, ValueError):
            registry = {}
        if "paths" in registry:
            registry.setdefault("serial", registry.pop("paths"))
        registry["simulation" if device.simulated else "serial"] = paths
        atomic_json(path, registry)

    def _saved_calibrations(self, channel: int, sensor_id: str = "") -> list[dict[str, Any]]:
        """List verified immutable files compatible with this channel and measurement mode."""
        device = self._require_device()
        result = []
        for path in (self.state_dir / "calibration").glob(f"cell{channel}_*.json"):
            try:
                calibration = Calibration.from_dict(json.loads(path.read_text()))
                if (calibration.channel != channel or calibration.simulated != device.simulated
                        or not calibration.ready or not calibration.calibration_id
                        or calibration.adc_bits != device.capabilities.get("adc_bits", 10)
                        or abs(calibration.reference_V - device.capabilities.get("adc_reference_V", 5)) > 1e-5
                        or sensor_id and calibration.sensor_id.casefold() != sensor_id.casefold()):
                    continue
                result.append({"calibration_id": calibration.calibration_id, "channel": channel,
                               "sensor_id": calibration.sensor_id, "conditioner_id": calibration.conditioner_id,
                               "created_utc": calibration.created_utc, "reference_V": calibration.reference_V,
                               "simulated": calibration.simulated, "path": str(path)})
            except (OSError, ValueError, TypeError, LoadFrameError):
                continue
        return sorted(result, key=lambda item: item["created_utc"], reverse=True)

    def _point_change(self, request: dict[str, Any]) -> dict[str, Any]:
        """Correct a draft observation while retaining its original evidence and reason."""
        self._require_stationary()
        if self.capture.get("active"):
            raise ValidationError("Wait for the current capture before changing a point")
        channel = axis_index(request.get("channel"))
        draft = self._draft(channel)
        index = request.get("index")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(draft.points):
            raise ValidationError("Select an existing calibration point")
        operation = request.get("operation")
        if operation not in {"edit", "exclude", "include", "delete"}:
            raise ValidationError("Choose edit, include, exclude, or delete")
        reason = str(request.get("reason", "")).strip()[:500]
        point = copy.deepcopy(draft.points[index])
        if operation == "edit":
            if "force_N" in request:
                point.force_N = finite(request["force_N"], "Reference force", -1e9, 1e9)
                point.mass_kg = None
            elif "mass_kg" in request:
                point.mass_kg = finite(request["mass_kg"], "Reference mass", 0, 1e8)
                gravity = finite(request.get("gravity_m_s2", point.gravity_m_s2), "Gravity", 9, 10)
                sign = finite(request.get("direction", -1 if point.force_N < 0 else 1), "Load direction")
                if sign not in (-1, 1):
                    raise ValidationError("Load direction must be +1 or -1")
                point.gravity_m_s2 = gravity
                point.force_N = point.mass_kg * gravity * sign
            else:
                raise ValidationError("Enter the corrected force or mass")
        elif operation in {"include", "exclude"}:
            point.included = operation == "include"
        draft.audit(operation, reason, asdict(draft.points[index]), index)
        if operation == "delete":
            draft.points.pop(index)
        else:
            point.note = reason
            draft.points[index] = point
        draft.invalidate_fit()
        return self._calibration_ui(channel, True)

    def _start_job(self, kind: str, function) -> dict[str, str]:
        """Run bounded background file work without blocking acquisition or the stop path."""
        if sum(job.get("status") == "working" for job in self.jobs.values()) >= 2:
            raise ValidationError("Wait for an existing file operation to finish")
        job_id = secrets.token_hex(8)
        for old_id, old in list(self.jobs.items())[:-49]:
            if old.get("status") != "working":
                self.jobs.pop(old_id, None)
        self.jobs[job_id] = {"status": "working", "kind": kind}
        def worker() -> None:
            """Publish completion as one assignment so polling never sees a partial result."""
            try:
                result = function()
                self.jobs[job_id] = {"status": "complete", "kind": kind, "result": result}
            except Exception as exc:
                self.jobs[job_id] = {"status": "error", "kind": kind, "error": str(exc)}
        threading.Thread(target=worker, name=f"loadframe-{kind}", daemon=True).start()
        return {"job_id": job_id}

    def _presets(self) -> list[dict[str, Any]]:
        """Read a bounded set of named recipes, rejecting malformed stored entries."""
        path = self.state_dir / "recipes.json"
        try:
            data = json.loads(path.read_text()) if path.exists() else []
            if not isinstance(data, list):
                raise ValueError("Recipe storage is not a list")
            valid = []
            for item in data[:100]:
                recipe = Recipe.from_dict(item["recipe"])
                valid.append({"name": str(item["name"])[:100], "recipe": recipe.to_dict(),
                              "updated_utc": str(item.get("updated_utc", ""))})
            return valid
        except (OSError, ValueError, TypeError, KeyError, LoadFrameError) as exc:
            raise ValidationError(f"Saved test presets need review: {exc}") from exc

    def command(self, request: dict[str, Any]) -> Any:
        """Dispatch one authenticated GUI action, validating all operator values."""
        self.touch_ui()
        action = request.get("action")
        if action == "connect" and self._motion_busy():
            raise ValidationError("Stop the current motion and finish saving before changing the connection")
        # Stop has its own short path and is never queued behind calibration/export work.
        if action in {"stop_all", "stop"}:
            device = self._require_device()
            self._cancel_start.set()
            self._run_reason = "Electronic Stop All" if action == "stop_all" else "Operator stopped test"
            self.phase = "Stopping"
            device.command(Opcode.STOP_ALL if action == "stop_all" else Opcode.RUN_STOP)
            if action == "stop_all":
                if self.capture.get("active"):
                    self.capture.update(active=False, status="cancelled", error="Capture cancelled by Electronic Stop All")
                self.error = "Electronic Stop All activated; reset before restarting"
                self.phase = "Fault"
            if self._active_token is None:
                self.phase = "Fault" if action == "stop_all" else "Connected/Disarmed"
            return {"stop_requested": True, "state": device.status.get("state")}
        if action == "read_job":
            identity = str(request.get("job_id", ""))
            job = self.jobs.get(identity)
            if job is None:
                raise ValidationError("This file operation is no longer available")
            result = dict(job)
            if request.get("consume") is True and job.get("status") != "working":
                self.jobs.pop(identity, None)
            return result
        if action == "read_run_data":
            from .history import read_run_data
            directory = self._known_run(request.get("run_dir"))
            return self._start_job("read_run_data", lambda: read_run_data(directory,
                request.get("start_s"), request.get("end_s"), request.get("max_points", 1200)))
        if action == "save_plot":
            from .history import save_plot
            directory = self._known_run(request.get("run_dir"))
            return save_plot(directory, request.get("data_url", ""), request.get("plot_type", "force_time"),
                             request.get("start_s"), request.get("end_s"),
                             expected_run_uuid=request.get("run_uuid"))
        if action == "choose_path":
            from .dialogs import choose_path
            return choose_path(self.jobs, request)
        if action == "disconnect" and self._motion_busy() and request.get("stop_and_save") is True:
            self._cancel_start.set()
            self._run_reason = "Application disconnected"
            self.phase = "Stopping"
            self._require_device().command(Opcode.RUN_STOP)
        with self._operations:
            if action == "connect":
                mode = request.get("mode", "simulation")
                if mode not in {"simulation", "serial"}:
                    raise ValidationError("Choose Simulation or Arduino USB serial")
                if self._motion_busy():
                    raise ValidationError("Stop the current motion and finish saving before changing the connection")
                self.disconnect()
                self.error = None
                self._generation += 1
                generation = self._generation
                callback = lambda kind, value: self._callback(kind, value, generation)
                self.device = SimulatedDevice(callback) if mode == "simulation" else SerialDevice(str(request.get("port", "")), callback)
                self.calibrations = [demo_calibration(1), demo_calibration(2)] if self.device.simulated else [None, None]
                self.calibration_drafts = [None, None]
                self._stable_raw = [deque(maxlen=100), deque(maxlen=100)]
                active = self.state_dir / "active_calibrations.json"
                if active.exists():
                    try:
                        registry = json.loads(active.read_text())
                        # Older registries contained only hardware paths. Simulation is isolated.
                        paths = registry.get(mode, registry.get("paths", []) if mode == "serial" else [])
                        for index, path in enumerate(paths):
                            if index >= 2 or not path:
                                continue
                            calibration = Calibration.from_dict(json.loads(Path(path).read_text()))
                            if calibration.simulated == self.device.simulated:
                                self.calibrations[index] = calibration
                    except (OSError, ValueError, TypeError, KeyError, LoadFrameError) as exc:
                        self.error = f"Saved calibration needs review: {exc}"
                self.phase = "Connected/Disarmed"
                self.zeros_steps = [0, 0]
                self.tares_N = [0.0, 0.0]
                self.plot.clear()
                self.latest = None
                self.device.command(Opcode.ACQ_START)
                return {"simulated": self.device.simulated, "capabilities": self.device.capabilities}
            if action == "disconnect":
                if self._motion_busy() and request.get("stop_and_save") is not True:
                    raise ValidationError("Confirm Stop and Save before disconnecting an active operation")
                self.disconnect()
                return {"disconnected": True}
            if action == "configure":
                device = self._require_stationary()
                recipe = Recipe.from_dict(request.get("recipe", request), tuple(device.capabilities.get("supported_rates_hz", [100])))
                recipe.validate_motion(self.configs)
                self.recipe = recipe
                atomic_json(self.state_dir / "last_recipe.json", recipe.to_dict())
                return recipe.to_dict()
            if action == "machine_config":
                device = self._require_stationary()
                axes = request.get("axes", [])
                if not isinstance(axes, list) or len(axes) != 2:
                    raise ValidationError("Provide both actuator machine configurations")
                configs = [AxisConfig.from_dict(item) for item in axes]
                self._confirm_setup(request, device)
                if device.status.get("enabled"):
                    device.command(Opcode.DISABLE)
                for index, config in enumerate(configs, 1):
                    device.command(Opcode.SET_AXIS, index, config.steps_per_mm, config.minimum_mm, config.maximum_mm,
                                   config.max_speed_mm_s, config.acceleration_mm_s2, int(config.invert_direction))
                self.configs = configs
                atomic_json(self.state_dir / "machine.json", {"axes": [asdict(item) for item in configs]})
                return [asdict(item) for item in configs]
            if action == "reference":
                device = self._require_stationary()
                axis = axis_index(request.get("axis"))
                position = finite(request.get("position_mm", 0), "Known machine coordinate")
                config = self.configs[axis - 1]
                if not config.minimum_mm <= position <= config.maximum_mm:
                    raise ValidationError("Known reference is outside machine travel")
                self._confirm_setup(request, device)
                if device.status.get("enabled"):
                    device.command(Opcode.DISABLE)
                device.command(Opcode.REFERENCE, axis, position)
                return {"axis": axis, "position_mm": position}
            if action == "set_adc_reference":
                device = self._require_stationary()
                reference = finite(request.get("reference_V"), "Measured ADC reference (V)", .1, 5.5)
                current = device.capabilities.get("adc_reference_V", 5)
                if abs(reference - current) < 1e-5:
                    return {"reference_V": current, "calibrations_invalidated": False}
                self._confirm_setup(request, device, any(self.calibrations) or any(self.calibration_drafts))
                self._stop_acquisition_and_drain(device)
                device.command(Opcode.SET_ACQ, self.recipe.rate_hz, reference)
                device.command(Opcode.CAPS)
                device.command(Opcode.GET_STATE)
                self.calibrations = [None, None]
                self.calibration_drafts = [None, None]
                self.tares_N = [0, 0]
                self._stable_raw = [deque(maxlen=100), deque(maxlen=100)]
                self._persist_active_calibrations(device)
                device.command(Opcode.ACQ_START)
                return {"reference_V": device.capabilities.get("adc_reference_V", reference),
                        "calibrations_invalidated": True}
            if action == "recipe_list":
                return self._presets()
            if action == "recipe_save":
                name = str(request.get("name", "")).strip()
                if not 1 <= len(name) <= 100:
                    raise ValidationError("Enter a test preset name of 1–100 characters")
                recipe = Recipe.from_dict(request.get("recipe", self.recipe.to_dict()))
                recipe.validate_motion(self.configs)
                presets = [item for item in self._presets() if item["name"] != name]
                if len(presets) >= 100:
                    raise ValidationError("At most 100 named test presets may be saved")
                presets.append({"name": name, "recipe": recipe.to_dict(), "updated_utc": utc_now()})
                atomic_json(self.state_dir / "recipes.json", presets)
                return presets[-1]
            if action == "recipe_load":
                matches = [item for item in self._presets() if item["name"] == request.get("name")]
                if not matches:
                    raise ValidationError("Select an existing saved test preset")
                recipe = Recipe.from_dict(matches[0]["recipe"])
                return recipe.to_dict()
            if action in {"enable", "disable", "reset_fault"}:
                device = self._require_device()
                result = device.command({"enable": Opcode.ENABLE, "disable": Opcode.DISABLE, "reset_fault": Opcode.RESET_FAULT}[action])
                if action == "reset_fault":
                    self.error = None
                    self.phase = "Connected/Disarmed"
                return result
            if action in {"jog", "move", "jog_stop", "zero", "tare"}:
                device = self._require_device()
                axis = axis_index(request.get("axis", request.get("channel", 0)), action in {"zero", "tare", "jog_stop"})
                if action == "jog_stop":
                    return device.command(Opcode.JOG_STOP, axis)
                if self.capture.get("active"):
                    raise ValidationError("Finish or cancel the calibration capture before positioning")
                if action in {"zero", "tare"}:
                    self._require_stationary()
                    if action == "zero":
                        result = device.command(Opcode.ZERO, axis)
                        device.command(Opcode.GET_STATE)
                        self.zeros_steps = [device.status["display_zero1_steps"], device.status["display_zero2_steps"]]
                        return result
                    if not device.status.get("acq_active"):
                        device.command(Opcode.ACQ_START)
                        self._wait_fresh_samples(device)
                    offsets = {}
                    for channel in (1, 2):
                        if axis not in (0, channel):
                            continue
                        value = self.latest.get(f"cell{channel}_force_N") if self.latest else None
                        if value is None:
                            raise ValidationError("A fresh valid calibrated force is required before tare")
                        offsets[channel] = finite(value, "Force tare")
                    for channel, offset in offsets.items():
                        # Send the same explicit tare to both conversions; a separate
                        # device TARE would sample a later ADC scan and could disagree.
                        self.tares_N[channel - 1] = offset
                        self._upload_calibration(channel)
                        device.command(Opcode.SET_FORCE_LIMIT, channel, self.recipe.force_min_N[channel - 1], self.recipe.force_max_N[channel - 1])
                    self._event("force_tare", {"offsets_N": offsets})
                    return {"tares_N": list(self.tares_N)}
                if device.status.get("state") not in {"IDLE", "DISARMED", "MANUAL"}:
                    raise ValidationError("Stop the automatic test before jogging")
                speed = finite(request.get("speed_mm_s", 0.5), "Jog/move speed", 0.001, self.configs[axis - 1].max_speed_mm_s)
                if device.status.get("state") != "MANUAL":
                    for channel in (1, 2):
                        self._upload_calibration(channel)
                        device.command(Opcode.SET_FORCE_LIMIT, channel, self.recipe.force_min_N[channel - 1], self.recipe.force_max_N[channel - 1])
                if not device.status.get("acq_active"):
                    device.command(Opcode.ACQ_START)
                    self._wait_fresh_samples(device)
                if not device.status.get("enabled"):
                    device.command(Opcode.ENABLE)
                if action == "move":
                    delta = finite(request.get("delta_mm", 0), "Move distance")
                    return device.command(Opcode.MOVE, axis, delta, speed)
                direction = finite(request.get("direction", 1), "Jog direction")
                if direction not in (-1, 1):
                    raise ValidationError("Jog direction must be +1 or -1")
                lease = finite(request.get("lease_ms", 200), "Jog lease", 50, 250)
                return device.command(Opcode.JOG, axis, int(direction), speed, int(lease))
            if action == "start":
                return self._start_run(request)
            if action == "calibration_begin":
                device = self._require_stationary()
                channel = axis_index(request.get("channel"))
                if self.capture.get("active"):
                    raise ValidationError("Wait for or cancel the current capture first")
                if request.get("copy_active") is True:
                    active = self.calibrations[channel - 1]
                    if active is None:
                        raise ValidationError("There is no active calibration to copy")
                    draft = copy.deepcopy(active)
                    original_id = draft.calibration_id
                    draft.calibration_id = None
                    draft.verification = None
                    draft.created_utc = utc_now()
                    draft.audit_log.append({"operation": "copy_active", "source_calibration_id": original_id, "utc": utc_now()})
                else:
                    draft = Calibration(channel, str(request.get("sensor_id", ""))[:200],
                        str(request.get("conditioner_id", ""))[:200], device.capabilities.get("adc_reference_V", 5),
                        device.capabilities.get("adc_bits", 10), simulated=device.simulated)
                self.calibration_drafts[channel - 1] = draft
                self.capture = {"active": False, "progress": 0, "status": "idle", "channel": channel}
                return self._calibration_ui(channel, True)
            if action == "calibration_cancel":
                self._require_stationary(allow_capture=True)
                channel = axis_index(request.get("channel"))
                with self._lock:
                    if self.capture.get("active") and self.capture.get("channel") == channel:
                        self.capture.update(active=False, status="cancelled", progress=0)
                    self.calibration_drafts[channel - 1] = None
                return {"cancelled": True, "active_calibration": self._calibration_ui(channel)}
            if action == "calibration_point":
                return self._point_change(request)
            if action == "calibration_list":
                return self._saved_calibrations(axis_index(request.get("channel")), str(request.get("sensor_id", "")).strip())
            if action == "calibration_load":
                device = self._require_stationary()
                if self.capture.get("active"):
                    raise ValidationError("Cancel or finish the weight capture before selecting a saved calibration")
                channel = axis_index(request.get("channel"))
                candidates = self._saved_calibrations(channel, str(request.get("sensor_id", "")).strip())
                selected = next((item for item in candidates if item["calibration_id"] == request.get("calibration_id")), None)
                if selected is None:
                    raise ValidationError("Select a verified calibration matching this sensor, channel, mode, and ADC reference")
                calibration = Calibration.from_dict(json.loads(Path(selected["path"]).read_text()))
                self._upload_calibration(channel, calibration)
                device.command(Opcode.SET_FORCE_LIMIT, channel, self.recipe.force_min_N[channel - 1], self.recipe.force_max_N[channel - 1])
                self.calibrations[channel - 1] = calibration
                self.calibration_drafts[channel - 1] = None
                self._persist_active_calibrations(device)
                return self._calibration_ui(channel)
            if action in {"calibration_capture", "calibration_verify"}:
                return self._start_capture(request, action == "calibration_verify")
            if action == "calibration_fit":
                self._require_stationary()
                channel = axis_index(request.get("channel"))
                if self.capture.get("active"):
                    raise ValidationError("Wait for the weight capture to finish")
                return self._draft(channel).fit(request.get("tolerance_N", 1))
            if action == "calibration_save":
                device = self._require_stationary()
                channel = axis_index(request.get("channel"))
                if self.capture.get("active"):
                    raise ValidationError("Wait for the weight capture to finish")
                calibration = self._draft(channel)
                path = calibration.save(self.state_dir / "calibration")
                self._upload_calibration(channel, calibration)
                device.command(Opcode.SET_FORCE_LIMIT, channel, self.recipe.force_min_N[channel - 1], self.recipe.force_max_N[channel - 1])
                self.calibrations[channel - 1] = calibration
                self.calibration_drafts[channel - 1] = None
                self._persist_active_calibrations(device)
                return {"path": str(path), "calibration_id": calibration.calibration_id}
            if action == "set_simulated_load":
                device = self._require_stationary()
                if not isinstance(device, SimulatedDevice):
                    raise ValidationError("Reference load simulation is unavailable on real hardware")
                channel = axis_index(request.get("channel"))
                force = finite(request.get("force_N", 0), "Simulated force", -240, 240)
                device.set_load(channel, force)
                return {"channel": channel, "force_N": force, "simulated": True}
            if action == "list_runs":
                return self._list_runs()
            if action == "read_manifest":
                return json.loads((self._known_run(request.get("run_dir")) / "metadata.json").read_text())
            if action == "open_folder":
                directory = self._known_run(request.get("run_dir"))
                command = ["open", str(directory)] if sys.platform == "darwin" else ["xdg-open", str(directory)]
                if sys.platform == "win32":
                    import os
                    os.startfile(str(directory))
                else:
                    subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return {"directory": str(directory)}
            if action == "export":
                directory = self._known_run(request.get("run_dir"))
                output_value = str(request.get("output_path", "")).strip()
                output = Path(output_value).expanduser() if output_value else directory / f"export_{datetime.now():%Y%m%d_%H%M%S}_{secrets.token_hex(3)}.csv"
                return self._start_job("export", lambda: export_csv(directory, output,
                    request.get("columns", request.get("channels")), request.get("start_s"),
                    request.get("end_s"), request.get("average_hz")))
            if action == "shutdown":
                self.disconnect()
                return {"shutdown": True}
            raise ValidationError(f"Unknown application action: {action}")

    def _start_run(self, request: dict[str, Any]) -> dict[str, Any]:
        """Preflight files before any approach, then start one reconciled acquisition generation."""
        device = self._require_stationary()
        failed = [check["message"] for check in self.readiness() if not check["ready"]]
        if failed:
            raise ValidationError("; ".join(failed))
        self.recipe.validate_motion(self.configs)
        output_value = str(request.get("output_dir", "")).strip()
        output = Path(output_value).expanduser().resolve() if output_value else self.output_dir
        # Nothing may move if paths, calibration snapshots, or disk preflight fail.
        try:
            logger = RunLogger(output, str(request.get("specimen", "specimen"))[:200],
                               str(request.get("operator", ""))[:200], self.recipe, self.calibrations,
                               self.configs, device.session_id, device.simulated,
                               device.capabilities.get("adc_reference_V", 5), device.capabilities.get("adc_bits", 10),
                               self.zeros_steps, self.tares_N)
        except OSError as exc:
            raise RecordingError(f"Cannot create run files: {exc}") from exc
        self.output_dir = output
        self.logger = logger
        self._known_run_dirs.add(logger.directory)
        self._active_token = None
        self.error = None
        self.phase = "Starting"
        self._cancel_start.clear()
        self._run_reason = None
        self.plot.clear()
        self._received_run_count = 0
        self._last_run_sequence = None
        self._terminal_event = None
        try:
            self._stop_acquisition_and_drain(device)
            for channel in (1, 2):
                self._upload_calibration(channel)
                device.command(Opcode.SET_FORCE_LIMIT, channel, self.recipe.force_min_N[channel - 1], self.recipe.force_max_N[channel - 1])
            device.command(Opcode.SET_ACQ, self.recipe.rate_hz, device.capabilities.get("adc_reference_V", 5))
            values = []
            mask = 0
            for index, axis in enumerate(self.recipe.axes):
                if axis.enabled:
                    mask |= 1 << index
                values.extend((axis.center_mm, axis.amplitude_mm, axis.frequency_hz, axis.phase_deg))
            device.command(Opcode.SET_RECIPE, round(self.recipe.duration_s * 1000), mask, *values)
            # Approach monitoring protects the fixture but is separate from recorded test scans.
            device.command(Opcode.ACQ_START)
            self._wait_fresh_samples(device)
            if self._cancel_start.is_set():
                raise ValidationError("Start cancelled by operator")
            if not device.status.get("enabled"):
                device.command(Opcode.ENABLE)
            self.phase = "Approaching start position"
            self._event("approach_started", {"centers_mm": [axis.center_mm for axis in self.recipe.axes]})
            for index, axis in enumerate(self.recipe.axes):
                if self._cancel_start.is_set():
                    raise ValidationError("Start cancelled by operator")
                if not axis.enabled:
                    continue
                device.command(Opcode.GET_STATE)
                actual = device.status[f"position{index+1}_steps"] / self.configs[index].steps_per_mm
                delta = axis.position(0) - actual
                if abs(delta) > 1 / self.configs[index].steps_per_mm:
                    speed = min(1.0, self.configs[index].max_speed_mm_s)
                    device.command(Opcode.MOVE, index + 1, delta, speed)
                    deadline = time.monotonic() + abs(delta) / speed + 10
                    while device.status.get("state") == "MANUAL":
                        if self._cancel_start.is_set():
                            raise ValidationError("Start cancelled by operator")
                        if time.monotonic() > deadline:
                            raise DeviceError("Approach move did not finish within its expected time")
                        time.sleep(0.02)
                        device.command(Opcode.GET_STATE)
                    if device.status.get("state") != "IDLE":
                        raise DeviceError("The controller stopped the approach; inspect its fault state")
            self._stop_acquisition_and_drain(device)
            self._event("approach_completed")
            # No old monitor frame can remain before the new acquisition starts.
            self.plot.clear()
            self._active_token = secrets.randbelow(0xFFFFFFFE) + 1
            device.command(Opcode.ACQ_START)
            self._wait_fresh_samples(device)
            if self._cancel_start.is_set():
                raise ValidationError("Start cancelled by operator")
            device.command(Opcode.ARM, self._active_token)
            device.command(Opcode.RUN_START)
            self._event("operator_start", {"recipe": self.recipe.to_dict()})
            return logger.summary()
        except Exception as exc:
            # Make rollback responsible for every startup stage, including approach/configuration.
            cancelled = self._cancel_start.is_set() and self._run_reason == "Operator stopped test"
            self._active_token = None
            self._terminal_event = None
            self.error = None if cancelled else str(exc)
            try:
                device.command(Opcode.RUN_STOP if cancelled else Opcode.STOP_ALL)
                deadline = time.monotonic() + 3
                while device.status.get("state") in {"RUNNING", "MANUAL", "ARMED", "STOPPING"}:
                    if time.monotonic() >= deadline:
                        device.command(Opcode.STOP_ALL)
                        break
                    time.sleep(0.02)
                    device.command(Opcode.GET_STATE)
                device.command(Opcode.ACQ_STOP)
            except Exception as stop_error:
                self.error = f"{exc}; stop confirmation unavailable: {stop_error}"
            manifest = logger.finish("Start cancelled by operator" if cancelled else f"Start failed: {exc}", complete=False)
            self.last_run = {**logger.summary(), "manifest": manifest}
            self.phase = "Incomplete" if cancelled else "Fault"
            raise

    def _wait_fresh_samples(self, device: Device) -> None:
        """Wait for a real new acquisition scan while keeping the GUI stop path available."""
        started_at = time.monotonic()
        deadline = started_at + 2
        while self._last_sample_at < started_at:
            if self._cancel_start.is_set():
                raise ValidationError("Start cancelled by operator")
            if time.monotonic() >= deadline:
                raise DeviceError("Controller did not deliver fresh sensor readings")
            time.sleep(0.005)

    def _stop_acquisition_and_drain(self, device: Device) -> None:
        """Reconcile the old acquisition final sequence before accepting a new generation."""
        device.command(Opcode.GET_STATE)
        if not device.status.get("acq_active"):
            return
        marker = self._acq_event_counter
        device.command(Opcode.ACQ_STOP)
        deadline = time.monotonic() + 2
        while True:
            event = self._last_acq_event
            if self._acq_event_counter > marker and event is not None:
                if event.get("acquired_scans", 0) == 0 or self._last_any_sequence == event["sample_seq"]:
                    return
            if time.monotonic() > deadline:
                raise DeviceError("Previous acquisition did not finish draining; reconnect before starting")
            time.sleep(0.005)

    def disconnect(self) -> None:
        """Confirm motion stop, drain acquisition, and close transport while preserving holding torque."""
        device = self.device
        self._cancel_start.set()
        if device:
            self._run_reason = self._run_reason or "Application disconnected"
            try:
                device.command(Opcode.RUN_STOP)
                stop_deadline = time.monotonic() + 3
                while device.status.get("state") in {"RUNNING", "MANUAL", "ARMED", "STOPPING"}:
                    if time.monotonic() >= stop_deadline:
                        device.command(Opcode.STOP_ALL)
                        self.error = "Controlled stop did not complete before disconnect; electronic stop applied"
                        break
                    time.sleep(0.02)
                    device.command(Opcode.GET_STATE)
                device.command(Opcode.ACQ_STOP)
            except Exception as exc:
                self.error = f"Disconnect: {exc}; device state may be unknown"
            # Final-count events can overtake DATA; require their barrier before normal finalization.
            deadline = time.monotonic() + 2.2
            while self._active_token is not None and time.monotonic() < deadline:
                self._consider_finalize()
                time.sleep(0.01)
            if self.logger and not self.logger.finalized:
                self._finish_lost_device("Application disconnected before a complete final barrier")
            # Do not drop holding torque merely because an operator closes a window.
            # Firmware's local heartbeat-loss response inhibits motion independently.
            device.close()
        self.device = None
        self.capture["active"] = False
        self.phase = "Disconnected"

    def close(self) -> None:
        """Close the application using the same stop/save workflow as the operator GUI."""
        self.disconnect()
        self._stop.set()
        self._worker.join(timeout=1)
        self._supervisor.join(timeout=1)
