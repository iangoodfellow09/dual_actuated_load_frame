"""Serial device ownership and a non-hardware simulator sharing the wire schema."""

from __future__ import annotations

from dataclasses import asdict
import math
import secrets
import struct
import sys
import threading
import time
from typing import Any, Callable

from .errors import DeviceError, ValidationError
from .models import AxisConfig, Recipe
from .protocol import (ACK, CAPS, COMMAND_STRUCTS, DATA, EVENT, STATUS, STATUS_FIELDS, EventCode,
                       MachineState, MessageType, Opcode, Packet, Quality, Sample, StreamDecoder,
                       decode_capabilities, decode_status, decode_sample_packet)

Callback = Callable[[str, Any], None]


class ReplyTimeout(DeviceError):
    """No matching reply; callers may only recover explicitly idempotent requests."""


def serial_ports() -> list[dict[str, Any]]:
    """Enumerate serial device descriptions without opening or resetting hardware."""
    try:
        from serial.tools import list_ports
        ports = []
        for item in list_ports.comports():
            manufacturer = getattr(item, "manufacturer", None) or ""
            product = getattr(item, "product", None) or ""
            vid, pid = getattr(item, "vid", None), getattr(item, "pid", None)
            description = getattr(item, "description", None) or ""
            identity = " ".join((manufacturer, product, description)).lower()
            arduino = vid in {0x2341, 0x2A03} or "arduino" in identity
            mega = arduino and (pid == 0x0042 or "mega" in identity)
            usb = vid is not None or str(item.device).startswith(("/dev/ttyACM", "/dev/ttyUSB"))
            if mega:
                description = "Arduino Mega 2560"
            elif arduino:
                description = product or "Arduino USB controller"
            elif description.lower() in {"", "n/a", "unknown"}:
                description = "USB serial device" if usb else "Legacy serial port"
            ports.append({"port": item.device, "description": description,
                          "label": f"{description} · {item.device}",
                          "serial_number": getattr(item, "serial_number", None) or "",
                          "manufacturer": manufacturer, "product": product, "vid": vid, "pid": pid,
                          "usb": usb, "known_arduino": arduino, "preferred": False})
        known = [item for item in ports if item["known_arduino"]]
        if len(known) == 1:
            known[0]["preferred"] = True
        return sorted(ports, key=lambda item: (not item["preferred"], not item["known_arduino"],
                                              not item["usb"], item["port"]))
    except (ImportError, OSError):
        return []


class Device:
    """Common command/sample/event interface used by hardware and simulation."""

    simulated = False

    def __init__(self, callback: Callback) -> None:
        """Allocate a fresh session token and explicitly disconnected state."""
        self.callback = callback
        self.session_id = secrets.randbelow(0xFFFFFFFE) + 1
        self.connected = False
        self.capabilities: dict[str, Any] = {}
        self.status: dict[str, Any] = {}
        self.error: str | None = None

    def command(self, opcode: Opcode, *values: Any) -> dict[str, Any]:
        """Execute one request; implementations never automatically retry motion."""
        raise NotImplementedError

    def close(self) -> None:
        """Release device transport ownership."""
        raise NotImplementedError

    def _event(self, payload: bytes) -> None:
        """Decode common events, including the immutable acquisition-final barrier."""
        if len(payload) < EVENT.size:
            raise ValueError("Truncated device event")
        code, timestamp, run, sequence, state, reason = EVENT.unpack_from(payload)
        event = {"code": code, "event": EventCode(code).name, "device_time_us": timestamp,
                 "run_token": run, "sample_seq": sequence, "state_code": state,
                 "state": MachineState(state).name, "reason": reason}
        if code == EventCode.ACQ_ENDED:
            if len(payload) != EVENT.size + 12:
                raise ValueError("Invalid final acquisition event")
            event.update(zip(("scheduled_scans", "acquired_scans", "overrun_count"),
                             struct.unpack_from("<III", payload, EVENT.size)))
        if code == EventCode.RUN_STARTED and len(payload) == EVENT.size + 8:
            event["start_force_N"] = list(struct.unpack_from("<ff", payload, EVENT.size))
        self.callback("event", event)


class SerialDevice(Device):
    """One serial reader and bounded framed request/response transport."""

    def __init__(self, port: str, callback: Callback, baud: int | None = None) -> None:
        """Open only an explicitly selected port and establish the binary handshake."""
        super().__init__(callback)
        try:
            import serial
        except ImportError as exc:
            raise DeviceError("Serial support is not installed; install the application dependencies") from exc
        self.port = port
        self.decoder = StreamDecoder()
        self._stop = threading.Event()
        self._pending: dict[int, dict[str, Any]] = {}
        self._pending_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._next_id = 1
        self.query_retries = 0
        self._exclusive_tty = False
        try:
            self.serial = serial.Serial(port, baud or 115200, timeout=0.02, write_timeout=0.1,
                                        bytesize=8, parity="N", stopbits=1)
            if sys.platform.startswith("linux"):
                import fcntl, termios
                fcntl.ioctl(self.serial.fileno(), termios.TIOCEXCL)
                self._exclusive_tty = True
        except Exception as exc:
            if hasattr(self, "serial"):
                self.serial.close()
            raise DeviceError(f"Cannot open controller {port}: {exc}") from exc
        self._thread = threading.Thread(target=self._read_loop, name="loadframe-serial", daemon=True)
        self._thread.start()
        try:
            # Opening a Mega USB serial port can reset it; await boot without issuing motion.
            time.sleep(1.5)
            try:
                self.command(Opcode.HELLO)
            except DeviceError:
                if baud is not None or self.serial.baudrate == 115200:
                    raise
                # Read-only handshake fallback for released 115200-baud controllers.
                self.serial.baudrate = 115200
                self.decoder = StreamDecoder()
                self.error = None
                self.command(Opcode.HELLO)
            self.command(Opcode.CAPS)
            self.command(Opcode.GET_STATE)
            self.connected = True
        except Exception:
            self.close()
            raise

    def command(self, opcode: Opcode, *values: Any) -> dict[str, Any]:
        """Recover queries/stops promptly; never replay a motion or setup operation."""
        recoverable = opcode in {Opcode.HEARTBEAT, Opcode.GET_STATE, Opcode.CAPS,
                                 Opcode.STOP_ALL, Opcode.RUN_STOP, Opcode.JOG_STOP, Opcode.ACQ_STOP}
        attempts = 3 if recoverable else 1
        for attempt in range(attempts):
            try:
                return self._command_once(opcode, *values, reply_timeout=.1 if recoverable else 1.0)
            except ReplyTimeout:
                if attempt + 1 < attempts:
                    self.query_retries += 1
                    continue
                self.error = f"No reply to {opcode.name}; device state is uncertain. Do not repeat motion automatically."
                self.connected = False
                self.status.update(state="UNKNOWN", uncertain=True)
                raise DeviceError(self.error)

    def _command_once(self, opcode: Opcode, *values: Any, reply_timeout: float = 1.0) -> dict[str, Any]:
        """Send one fresh request ID; a lost MOVE can never execute twice."""
        if self._stop.is_set():
            raise DeviceError(self.error or "Controller is disconnected")
        layout = COMMAND_STRUCTS.get(opcode)
        body = layout.pack(*values) if layout else b""
        # Allocation and wire transmission share one lock so concurrent heartbeat,
        # stop, and GUI requests cannot arrive with IDs out of order.
        with self._write_lock:
            with self._pending_lock:
                request_id = self._next_id
                self._next_id = 1 if request_id == 0xFFFFFFFF else request_id + 1
                pending = {"event": threading.Event(), "reply": None}
                self._pending[request_id] = pending
            try:
                wire = Packet(MessageType.COMMAND, self.session_id, request_id, bytes([opcode]) + body).encode()
                if self.serial.baudrate > 115200:
                    # High-rate acquisition needs a fast outbound UART. Commands
                    # arrive sparsely: separate their bytes across USB frames so
                    # the AVR can service RX between bounded timer/ADC ISRs.
                    # The frame is still serialized under the same write lock;
                    # no motion command is retried after an uncertain reply.
                    for octet in wire:
                        self.serial.write(bytes((octet,)))
                        time.sleep(.001)
                else:
                    self.serial.write(wire)
            except Exception:
                with self._pending_lock:
                    self._pending.pop(request_id, None)
                raise
        try:
            if not pending["event"].wait(reply_timeout):
                raise ReplyTimeout(f"No matching reply to {opcode.name}")
            packet = pending["reply"]
            if packet is None:
                raise DeviceError(self.error or "Controller connection closed")
            if len(packet.payload) < ACK.size:
                raise DeviceError("Controller returned a truncated acknowledgement")
            returned_opcode, result, state, fault = ACK.unpack_from(packet.payload)
            if returned_opcode != opcode:
                raise DeviceError("Controller acknowledgement opcode mismatch")
            self.status.update(state=MachineState(state).name, state_code=state, fault_mask=fault)
            if packet.kind == MessageType.ERROR:
                names = {1: "bad message length", 2: "invalid value", 3: "operation is not allowed in the current state",
                         4: "controller is not ready; check interlocks, reference, and configuration",
                         5: "motion or force limit exceeded", 6: "invalid session", 7: "unsupported operation",
                         8: "request ID reused", 9: "controller is busy"}
                raise DeviceError(f"{opcode.name}: {names.get(result, f'device error {result}')}")
            extra = packet.payload[ACK.size:]
            if opcode in (Opcode.HELLO, Opcode.CAPS):
                if len(extra) == CAPS.size:
                    self.capabilities = decode_capabilities(extra)
            if opcode == Opcode.GET_STATE:
                self.status = decode_status(extra)
            return {"opcode": opcode.name, "accepted": result == 1, "state": MachineState(state).name,
                    "fault_mask": fault, "extra": extra.hex()}
        except (OSError, struct.error) as exc:
            raise DeviceError(f"Serial command failed: {exc}") from exc
        finally:
            with self._pending_lock:
                self._pending.pop(request_id, None)

    def _read_loop(self) -> None:
        """Receive arbitrary chunks and route samples separately from request replies."""
        try:
            while not self._stop.is_set():
                chunk = self.serial.read(max(1, min(self.serial.in_waiting, 1024)))
                for packet in self.decoder.feed(chunk):
                    if packet.session_id != self.session_id:
                        continue
                    try:
                        if packet.kind in (MessageType.ACK, MessageType.ERROR):
                            with self._pending_lock:
                                pending = self._pending.get(packet.message_id)
                            if pending:
                                pending["reply"] = packet
                                pending["event"].set()
                        elif packet.kind in (MessageType.DATA, MessageType.DATA_BATCH, MessageType.DATA_DELTA):
                            for sample in decode_sample_packet(packet):
                                self.callback("sample", sample)
                        elif packet.kind == MessageType.EVENT:
                            self._event(packet.payload)
                        elif packet.kind == MessageType.STATUS:
                            self.status = decode_status(packet.payload)
                            self.callback("status", dict(self.status))
                    except (ValueError, struct.error) as exc:
                        self.callback("protocol_error", str(exc))
        except Exception as exc:
            if not self._stop.is_set():
                self.error = f"Serial connection lost: {exc}"
                self.connected = False
                self.callback("disconnect", self.error)
        finally:
            with self._pending_lock:
                for pending in self._pending.values():
                    pending["event"].set()

    def close(self) -> None:
        """Close port and stop its reader; local hardware watchdog remains responsible for loss."""
        self._stop.set()
        self.connected = False
        try:
            if self._exclusive_tty and self.serial.is_open:
                import fcntl, termios
                try:
                    fcntl.ioctl(self.serial.fileno(), termios.TIOCNXCL)
                except OSError:
                    pass  # A physically removed tty still needs its fd closed.
                self._exclusive_tty = False
            self.serial.close()
        finally:
            if threading.current_thread() is not self._thread:
                self._thread.join(timeout=1)


class SimulatedDevice(Device):
    """Clearly marked, fixed-memory controller simulation with device-owned deadlines."""

    simulated = True

    def __init__(self, callback: Callback, clock: Callable[[], float] = time.monotonic) -> None:
        """Initialize simulated channels and actuators without touching real serial ports."""
        super().__init__(callback)
        self._clock = clock
        self._epoch = clock()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._last_heartbeat = clock()
        self._last_tick = clock()
        self._next_scan = clock()
        self._run_start = 0.0
        self._run_token = 0
        self._state = MachineState.DISARMED
        self._fault = 0
        self._enabled = False
        self._acq = False
        self._sequence = self._scheduled = self._acquired = 0
        self._position = [0.0, 0.0]
        self._target = [0.0, 0.0]
        self._zero_steps = [0, 0]
        self._reference_mask = 3  # virtual frame starts at a known simulated reference
        self._jogs: dict[int, tuple[int, float, float]] = {}
        self._moves: dict[int, tuple[float, float]] = {}
        self._applied_load = [0.0, 0.0]
        self._raw = [512, 512]
        self._tares = [0.0, 0.0]
        self._force_limits = [(-250.0, 250.0), (-250.0, 250.0)]
        self._cal = [(100.0, -250.0), (100.0, -250.0)]
        self._cal_ranges = [(0.1, 4.9), (0.1, 4.9)]
        self._cal_ids = [1, 2]
        self._calibration_mask = 3
        self._force_limit_mask = 3
        self.configs = [AxisConfig(), AxisConfig()]
        self.recipe = Recipe()
        self.capabilities = {"board": "SIMULATED Arduino Mega 2560", "board_code": 1,
                             "adc_bits": 10, "channels": 2, "wiring_confirmed": True,
                             "minimum_rate_hz": 100, "maximum_rate_hz": 500, "rate_hz": 100,
                             "adc_reference_V": 5.0, "max_step_sps": 5000, "maximum_duration_ms": 86_400_000,
                             "supported_rates_hz": [100, 200, 250, 500], "feature_flags": 0x6FF,
                             "test_control_supported": True, "held_setup_supported": True, "experimental_rates_hz": [200, 250, 500],
                             "limit_contact_type": "normally_open", "emergency_stop_contact_type": "normally_closed",
                             "emergency_stop_monitored": True,
                             "axis_config_mask": 3, "calibration_mask": 3}
        self.connected = True
        self._update_status()
        self._thread = threading.Thread(target=self._loop, name="loadframe-simulator", daemon=True)
        self._thread.start()

    def _time_us(self) -> int:
        """Return extended simulation time with the same units as the device wire clock."""
        return int((self._clock() - self._epoch) * 1_000_000)

    def _emit(self, code: EventCode, reason: int = 0) -> None:
        """Round-trip an event through the frozen event schema before host delivery."""
        payload = EVENT.pack(code, self._time_us(), self._run_token, self._sequence,
                             self._state, reason)
        if code == EventCode.ACQ_ENDED:
            payload += struct.pack("<III", self._scheduled, self._acquired, 0)
        if code == EventCode.RUN_STARTED:
            payload += struct.pack("<ff", *(a.force_start_N for a in self.recipe.axes))
        self._event(payload)

    def _update_status(self) -> None:
        """Expose the same state fields available from a physical controller."""
        self.status = {"device_time_us": self._time_us(), "state": self._state.name,
                       "state_code": int(self._state), "fault_mask": self._fault,
                       "enabled": self._enabled, "acq_active": self._acq,
                       "axis_config_mask": 3, "reference_mask": self._reference_mask, "calibration_mask": self._calibration_mask,
                       "force_limit_mask": self._force_limit_mask, "wiring_confirmed": True, "interlock_active_mask": 0,
                       "run_token": self._run_token, "sample_seq": self._sequence,
                       "rate_hz": self.recipe.rate_hz, "adc_reference_V": self.capabilities["adc_reference_V"],
                       "position1_steps": round(self._position[0] * self.configs[0].steps_per_mm),
                       "position2_steps": round(self._position[1] * self.configs[1].steps_per_mm),
                       "target1_steps": round(self._target[0] * self.configs[0].steps_per_mm),
                       "target2_steps": round(self._target[1] * self.configs[1].steps_per_mm),
                       "display_zero1_steps": self._zero_steps[0], "display_zero2_steps": self._zero_steps[1],
                       "steps_per_mm1": self.configs[0].steps_per_mm, "steps_per_mm2": self.configs[1].steps_per_mm,
                       "calibration_id1": self._cal_ids[0], "calibration_id2": self._cal_ids[1],
                       "scheduled_scans": self._scheduled, "acquired_scans": self._acquired,
                       "overrun_count": 0, "rx_error_count": 0, "tx_drop_count": 0,
                       "final_sample_seq": self._sequence, "final_acq_time_us": self._time_us(),
                       "raw1": self._raw[0], "raw2": self._raw[1]}

    def _require_idle(self) -> None:
        """Prevent configuration changes from silently replacing active motion."""
        if self._state in (MachineState.RUNNING, MachineState.MANUAL, MachineState.STOPPING, MachineState.ARMED):
            raise DeviceError("Stop motion before changing configuration")

    def command(self, opcode: Opcode, *values: Any) -> dict[str, Any]:
        """Execute the same typed operations as the physical controller with state guards."""
        layout = COMMAND_STRUCTS.get(opcode)
        if layout:
            values = layout.unpack(layout.pack(*values))  # match actual wire float precision
        with self._lock:
            if not self.connected:
                raise DeviceError("Simulator is disconnected")
            if opcode in (Opcode.HELLO, Opcode.CAPS, Opcode.GET_STATE):
                pass
            elif opcode == Opcode.HEARTBEAT:
                if values[0]:
                    self._last_heartbeat = self._clock()
            elif opcode == Opcode.SET_AXIS:
                self._require_idle()
                axis, steps, lo, hi, speed, accel, invert = values
                if self._fault:
                    raise DeviceError("Reset the fault before changing mechanical configuration")
                self._reference_mask &= ~(1 << (axis - 1))
                # Match the Core wire range. Raw-pulse coordinates can request
                # 5,000 coordinate units/s; normal GUI mechanics retain their bounds.
                self.configs[axis - 1] = AxisConfig.from_dict(dict(steps_per_mm=steps, minimum_mm=lo,
                    maximum_mm=hi, max_speed_mm_s=speed, acceleration_mm_s2=accel,
                    invert_direction=bool(invert)), maximum_speed=1_000_000)
            elif opcode == Opcode.CLEAR_REFERENCES:
                self._require_idle()
                self._reference_mask = 0
            elif opcode == Opcode.REFERENCE:
                self._require_idle()
                axis, position = values
                if self._fault:
                    raise DeviceError("Reset the fault before establishing a physical reference")
                self._position[axis - 1] = self._target[axis - 1] = position
                self._zero_steps[axis - 1] = round(position * self.configs[axis - 1].steps_per_mm)
                self._reference_mask |= 1 << (axis - 1)
                self._emit(EventCode.REFERENCE_SET)
            elif opcode == Opcode.ZERO:
                self._require_idle()
                for index in range(2):
                    if values[0] in (0, index + 1):
                        self._zero_steps[index] = round(self._position[index] * self.configs[index].steps_per_mm)
            elif opcode == Opcode.SET_CAL:
                self._require_idle()
                channel, identity, slope, intercept, lo, hi, tare = values
                self._cal[channel - 1] = (slope, intercept)
                self._cal_ranges[channel - 1] = (lo, hi)
                self._cal_ids[channel - 1] = identity
                self._calibration_mask |= 1 << (channel - 1)
                self._force_limit_mask &= ~(1 << (channel - 1))
                self.capabilities["calibration_mask"] = self._calibration_mask
                self._tares[channel - 1] = tare
            elif opcode == Opcode.SET_FORCE_LIMIT:
                self._require_idle()
                channel, lo, hi = values
                if lo >= hi:
                    raise DeviceError("Invalid force limits")
                self._force_limits[channel - 1] = (lo, hi)
                self._force_limit_mask |= 1 << (channel - 1)
            elif opcode == Opcode.SET_ACQ:
                self._require_idle()
                rate, reference = values
                if rate not in self.capabilities["supported_rates_hz"] or not math.isfinite(reference) or not .1 <= reference <= 5.5:
                    raise DeviceError("Choose a supported acquisition profile and a measured reference of 0.1–5.5 V")
                if self._acq:
                    raise DeviceError("Stop acquisition before changing the ADC reference")
                if reference != self.capabilities["adc_reference_V"]:
                    self._calibration_mask = self._force_limit_mask = 0
                    self.capabilities["calibration_mask"] = 0
                self.capabilities["adc_reference_V"] = reference
                self.recipe.rate_hz = rate
            elif opcode in (Opcode.SET_RECIPE, Opcode.SET_TEST):
                self._require_idle()
                duration, mask, *axis_values = values
                mode = "position_sine"
                if opcode == Opcode.SET_TEST:
                    mode = {1: "displacement_cycle", 2: "displacement_once", 3: "force_cycle"}.get(axis_values.pop(0))
                    if not mode: raise DeviceError("Unknown test control mode")
                axes = []
                for index in range(2):
                    if opcode == Opcode.SET_RECIPE:
                        center, amp, freq, phase = axis_values[index * 4:index * 4 + 4]
                        axes.append(dict(enabled=bool(mask & (1 << index)), center_mm=center, amplitude_mm=amp,
                                         frequency_hz=freq, phase_deg=phase))
                    else:
                        names = ("center_mm", "target_mm", "frequency_hz", "phase_deg", "ramp_s", "force_low_N", "force_high_N",
                                 "force_gain_mm_s_N", "control_speed_mm_s", "control_min_mm", "control_max_mm", "tracking_tolerance_N", "force_polarity")
                        axes.append(dict(zip(names, axis_values[index*13:index*13+13]), enabled=bool(mask & (1 << index))))
                self.recipe = Recipe.from_dict(dict(duration_s=duration / 1000, rate_hz=self.recipe.rate_hz,
                                                     sync_mode="independent", control_mode=mode, axes=axes), tuple(self.capabilities["supported_rates_hz"]))
                self.recipe.validate_motion(self.configs)
            elif opcode == Opcode.ENABLE:
                if self._fault:
                    raise DeviceError("Reset the latched fault before enabling")
                if self._state != MachineState.DISARMED:
                    raise DeviceError("Drivers may be enabled only from the disarmed state")
                self._enabled = True
                self._state = MachineState.IDLE
            elif opcode == Opcode.DISABLE:
                self._stop_motion()
                self._enabled = False
                self._reference_mask = 0
                self._state = MachineState.FAULT if self._fault else MachineState.DISARMED
            elif opcode in (Opcode.MOVE, Opcode.JOG):
                if self._fault or not self._enabled or self._state not in (MachineState.IDLE, MachineState.MANUAL):
                    raise DeviceError("Enable the actuators while idle before manual positioning")
                axis = values[0] - 1
                if not self._reference_mask & (1 << axis):
                    raise DeviceError("Establish this actuator's physical reference before moving")
                if not self._acq or self._acquired == 0:
                    raise DeviceError("Fresh acquisition is required for manual positioning")
                if opcode == Opcode.MOVE:
                    _, delta, speed = values
                    target = self._position[axis] + delta
                    if not self.configs[axis].minimum_mm <= target <= self.configs[axis].maximum_mm:
                        raise DeviceError("Manual move exceeds travel limits")
                    self._moves[axis] = (target, speed)
                else:
                    _, direction, speed, lease = values
                    if direction not in (-1, 1) or not 50 <= lease <= 250:
                        raise DeviceError("Invalid jog direction or lease")
                    self._jogs[axis] = (direction, speed, self._clock() + lease / 1000)
                self._state = MachineState.MANUAL
            elif opcode == Opcode.JOG_STOP:
                for index in range(2):
                    if values[0] in (0, index + 1):
                        self._jogs.pop(index, None)
                        self._moves.pop(index, None)
                if not self._jogs and not self._moves:
                    self._state = MachineState.IDLE if self._enabled else MachineState.DISARMED
            elif opcode == Opcode.TARE:
                self._require_idle()
                for index in range(2):
                    if values[0] in (0, index + 1):
                        slope, intercept = self._cal[index]
                        self._tares[index] = slope * self._raw[index] * self.capabilities["adc_reference_V"] / 1023 + intercept
            elif opcode == Opcode.ARM:
                if self._fault or not self._enabled or self._state != MachineState.IDLE:
                    raise DeviceError("Actuators must be enabled and idle before arming")
                if self._calibration_mask != 3 or self._force_limit_mask != 3:
                    raise DeviceError("Calibrate both load cells and configure force limits before arming")
                if not self._acq or self._acquired == 0:
                    raise DeviceError("Fresh acquisition is required before arming")
                self._run_token = values[0]
                self._state = MachineState.ARMED
            elif opcode == Opcode.RUN_START:
                if self._state != MachineState.ARMED:
                    raise DeviceError("Arm the recipe before starting")
                if not self._acq:
                    raise DeviceError("Start acquisition before motion")
                if any(axis.enabled and abs(axis.test_position(0, self.recipe.control_mode) - self._position[index]) > 1 / self.configs[index].steps_per_mm
                       for index, axis in enumerate(self.recipe.axes)):
                    raise DeviceError("Approach the initial waveform position before starting")
                self._state = MachineState.RUNNING
                self._run_start = self._clock()
                for i, axis in enumerate(self.recipe.axes):
                    axis.force_start_N = self._cal[i][0] * self._raw[i] * self.capabilities["adc_reference_V"] / 1023 + self._cal[i][1] - self._tares[i]
                self._emit(EventCode.RUN_STARTED)
            elif opcode == Opcode.RUN_STOP:
                self._stop_motion()
            elif opcode == Opcode.STOP_ALL:
                self._fault |= 2048
                self._stop_motion()
                self._state = MachineState.FAULT
                self._emit(EventCode.FAULT, self._fault)
            elif opcode == Opcode.RESET_FAULT:
                self._require_idle()
                self._fault = 0
                self._state = MachineState.IDLE if self._enabled else MachineState.DISARMED
            elif opcode == Opcode.ACQ_START:
                if self._state in (MachineState.ARMED, MachineState.RUNNING, MachineState.STOPPING):
                    raise DeviceError("Cannot restart acquisition while a test is armed or running")
                if not self._acq:
                    self._sequence = self._scheduled = self._acquired = 0
                    self._run_token = 0
                    self._acq = True
                    self._next_scan = self._clock() + 1 / self.recipe.rate_hz
            elif opcode == Opcode.ACQ_STOP:
                if self._state in (MachineState.ARMED, MachineState.RUNNING, MachineState.STOPPING):
                    raise DeviceError("Stop motion before stopping acquisition")
                if self._acq:
                    self._acq = False
                    self._emit(EventCode.ACQ_ENDED)
            else:
                raise DeviceError(f"Unsupported simulator opcode {opcode}")
            self._update_status()
            return {"opcode": opcode.name, "accepted": opcode in (Opcode.MOVE, Opcode.JOG),
                    "state": self._state.name, "fault_mask": self._fault}

    def _stop_motion(self) -> None:
        """Halt both simulated axes, preserving position and emitting a motion barrier."""
        moving = self._state in (MachineState.RUNNING, MachineState.ARMED, MachineState.MANUAL)
        self._jogs.clear()
        self._moves.clear()
        self._target = list(self._position)
        self._state = MachineState.FAULT if self._fault else (MachineState.IDLE if self._enabled else MachineState.DISARMED)
        if moving:
            self._emit(EventCode.MOTION_STOPPED, self._fault)

    def set_load(self, channel: int, force_N: float) -> None:
        """Apply a simulation-only independent reference force for wizard demonstrations."""
        with self._lock:
            self._applied_load[channel - 1] = force_N

    def _loop(self) -> None:
        """Service device deadlines independently of host GUI refresh timing."""
        while not self._stop.wait(0.001):
            with self._lock:
                now = self._clock()
                dt = max(0.0, min(0.1, now - self._last_tick))
                self._last_tick = now
                moving = self._state in (MachineState.ARMED, MachineState.RUNNING, MachineState.MANUAL)
                if moving and now - self._last_heartbeat > 0.5:
                    self._fault |= 128
                    self._stop_motion()
                    self._emit(EventCode.FAULT, self._fault)
                if self._state == MachineState.RUNNING:
                    elapsed = now - self._run_start
                    if elapsed >= self.recipe.duration_s:
                        self._stop_motion()
                    else:
                        for index, axis in enumerate(self.recipe.axes):
                            if axis.enabled:
                                if self.recipe.control_mode == "force_cycle":
                                    measured = self._cal[index][0] * self._raw[index] * self.capabilities["adc_reference_V"] / 1023 + self._cal[index][1] - self._tares[index]
                                    error = axis.force_target(elapsed) - measured
                                    speed = max(-axis.control_speed_mm_s, min(axis.control_speed_mm_s, error * axis.force_gain_mm_s_N * axis.force_polarity))
                                    proposed = self._position[index] + speed * dt
                                    if not axis.control_min_mm < proposed < axis.control_max_mm:
                                        self._fault |= 8192; self._stop_motion(); self._emit(EventCode.FAULT, self._fault); break
                                    self._position[index] = self._target[index] = proposed
                                else:
                                    self._target[index] = axis.test_position(elapsed, self.recipe.control_mode)
                                    self._position[index] = self._target[index]
                for index, (direction, speed, deadline) in list(self._jogs.items()):
                    if now >= deadline:
                        self._jogs.pop(index)
                    else:
                        position = self._position[index] + direction * speed * dt
                        config = self.configs[index]
                        self._position[index] = self._target[index] = max(config.minimum_mm, min(config.maximum_mm, position))
                for index, (target, speed) in list(self._moves.items()):
                    delta = target - self._position[index]
                    move = math.copysign(min(abs(delta), speed * dt), delta)
                    self._position[index] += move
                    self._target[index] = target
                    if abs(target - self._position[index]) < 1e-9:
                        self._moves.pop(index)
                if self._state == MachineState.MANUAL and not self._jogs and not self._moves:
                    self._state = MachineState.IDLE
                    self._emit(EventCode.MANUAL_COMPLETED)
                # Simulated force is explicitly synthetic; it is never a physical feedback claim.
                for index in range(2):
                    force = self._applied_load[index]
                    if self._state == MachineState.RUNNING:
                        force += self._position[index] * 2.0
                    voltage = 2.5 + force / 100.0
                    reference = self.capabilities["adc_reference_V"]
                    self._raw[index] = max(0, min(1023, round(voltage / reference * 1023)))
                    calibrated_force = self._cal[index][0] * self._raw[index] * reference / 1023 + self._cal[index][1]
                    if moving and self._force_limit_mask & (1 << index) and not self._force_limits[index][0] <= calibrated_force <= self._force_limits[index][1]:
                        self._fault |= 32
                        self._stop_motion()
                        self._emit(EventCode.FAULT, self._fault)
                if self._acq and now >= self._next_scan:
                    # Detect scheduling gaps rather than manufacture a backlog of identical readings.
                    missed = max(0, int((now - self._next_scan) * self.recipe.rate_hz))
                    self._sequence += 1 + missed
                    self._scheduled += 1 + missed
                    self._acquired += 1
                    self._next_scan += (1 + missed) / self.recipe.rate_hz
                    quality = int(Quality.CELL1_VALID | Quality.CELL2_VALID | Quality.SIMULATED)
                    if self._calibration_mask & 1:
                        quality |= int(Quality.CALIBRATION1_VALID)
                    if self._calibration_mask & 2:
                        quality |= int(Quality.CALIBRATION2_VALID)
                    if self._reference_mask & 1:
                        quality |= int(Quality.REFERENCE1_VALID)
                    if self._reference_mask & 2:
                        quality |= int(Quality.REFERENCE2_VALID)
                    positions = [round(self._position[i] * self.configs[i].steps_per_mm) for i in range(2)]
                    targets = [round(self._target[i] * self.configs[i].steps_per_mm) for i in range(2)]
                    sample = Sample(self._run_token, self._sequence, self._time_us(), *self._raw,
                                    *positions, *targets, int(self._state), quality)
                    self.callback("sample", Sample.from_payload(sample.payload()))
                self._update_status()

    def close(self) -> None:
        """Stop the simulator and release its worker without touching real hardware."""
        with self._lock:
            self._stop_motion()
            self._acq = False
            self.connected = False
        self._stop.set()
        if threading.current_thread() is not self._thread:
            self._thread.join(timeout=1)
