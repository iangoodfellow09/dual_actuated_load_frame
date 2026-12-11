"""Connection selection and positioning diagnostics do not require physical ports."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from conftest import wait_for
from loadframe.coordinator import Coordinator
from loadframe.device import SimulatedDevice, serial_ports
from loadframe.errors import DeviceError, ValidationError
from loadframe.protocol import MachineState, Opcode


def test_provisional_step_model_does_not_configure_or_reference_hardware(tmp_path):
    directory = tmp_path / 'state'
    directory.mkdir()
    (directory / 'commissioning-draft.json').write_text(json.dumps({
        'units': 'motor_steps', 'axes': [{'full_stroke_steps': 1000, 'proposed_current_reference_steps': 500}] * 2,
        'verified': True, 'applied_to_controller': True,
    }))
    coordinator = Coordinator(directory)
    try:
        state = coordinator.state(False)
        assert coordinator.device is None
        assert all(axis.steps_per_mm == 400 for axis in coordinator.configs)
        assert state['commissioning_draft']['axes'][0]['proposed_current_reference_steps'] == 500
        assert state['commissioning_draft']['millimeters_per_step'] is None
        assert state['commissioning_draft']['verified'] is False
        assert state['commissioning_draft']['applied_to_controller'] is False
    finally:
        coordinator.close()


def port(device, description="n/a", **metadata):
    """Describe an enumerated port without opening it."""
    return SimpleNamespace(device=device, description=description, **metadata)


def test_connected_mega_is_recommended_ahead_of_legacy_ports(monkeypatch):
    """A real USB identity must not be hidden among anonymous ttyS entries."""
    from serial.tools import list_ports
    monkeypatch.setattr(list_ports, "comports", lambda: [
        port("/dev/ttyS18"), port("/dev/ttyS4"),
        port("/dev/ttyUSB0", "USB Serial", vid=0x1A86, pid=0x7523),
        port("/dev/ttyACM0", "ttyACM0", vid=0x2341, pid=0x0042,
             manufacturer="Arduino (www.arduino.cc)", serial_number="test-mega"),
    ])
    ports = serial_ports()
    assert ports[0]["port"] == "/dev/ttyACM0"
    assert ports[0]["preferred"] and ports[0]["known_arduino"] and ports[0]["usb"]
    assert ports[0]["description"] == "Arduino Mega 2560"
    assert ports[0]["label"] == "Arduino Mega 2560 · /dev/ttyACM0"
    assert ports[1]["port"] == "/dev/ttyUSB0"
    assert {item["port"] for item in ports[2:]} == {"/dev/ttyS4", "/dev/ttyS18"}
    assert all(item["description"] == "Legacy serial port" for item in ports[2:])


def test_multiple_arduinos_are_never_arbitrarily_recommended(monkeypatch):
    from serial.tools import list_ports
    monkeypatch.setattr(list_ports, "comports", lambda: [
        port(f"/dev/ttyACM{index}", "Arduino Mega", vid=0x2341, pid=0x0042) for index in (1, 0)
    ])
    ports = serial_ports()
    assert all(item["known_arduino"] and not item["preferred"] for item in ports)


def test_repeated_connect_during_boot_is_rejected_without_queuing(monkeypatch, tmp_path):
    """Double clicking cannot schedule a disconnect/reset after the first boot succeeds."""
    coordinator = Coordinator(tmp_path / "state", require_ui_health=False)
    entered, finish_boot = threading.Event(), threading.Event()
    created, failures = [], []
    def construct(selected_port, callback):
        entered.set()
        assert finish_boot.wait(3)
        device = SimulatedDevice(callback)
        created.append(device)
        return device
    monkeypatch.setattr("loadframe.coordinator.SerialDevice", construct)
    def connect():
        try:
            coordinator.command({"action": "connect", "mode": "serial", "port": "VIRTUAL_PORT_ONLY"})
        except Exception as exc:
            failures.append(exc)
    thread = threading.Thread(target=connect)
    thread.start()
    try:
        assert entered.wait(2)
        assert coordinator.state(False)["connection"]["connecting"]
        before = time.monotonic()
        with pytest.raises(ValidationError, match="already in progress"):
            coordinator.command({"action": "connect", "mode": "simulation"})
        assert time.monotonic() - before < .2
        finish_boot.set()
        thread.join(3)
        assert not thread.is_alive() and not failures
        assert len(created) == 1 and coordinator.device is created[0]
        with pytest.raises(ValidationError, match="already connected"):
            coordinator.command({"action": "connect", "mode": "simulation"})
        assert coordinator.device is created[0] and created[0].connected
    finally:
        finish_boot.set()
        thread.join(3)
        coordinator.close()


def test_acquisition_setup_failure_closes_failed_connection(monkeypatch, tmp_path):
    """A failed Connect must not leave controls claiming a healthy connected session."""
    created = []
    class FailingAcquisition(SimulatedDevice):
        def command(self, opcode, *values):
            if opcode == Opcode.ACQ_START:
                raise DeviceError("Injected acquisition startup failure")
            return super().command(opcode, *values)
    def construct(selected_port, callback):
        device = FailingAcquisition(callback)
        created.append(device)
        return device
    monkeypatch.setattr("loadframe.coordinator.SerialDevice", construct)
    coordinator = Coordinator(tmp_path / "state", require_ui_health=False)
    try:
        with pytest.raises(DeviceError, match="acquisition startup failure"):
            coordinator.command({"action": "connect", "mode": "serial", "port": "VIRTUAL_PORT_ONLY"})
        assert coordinator.device is None
        assert not created[0].connected
        state = coordinator.state(False)
        assert not state["connection"]["connected"] and not state["connection"]["connecting"]
        assert state["phase"] == "Disconnected"
        assert "Connection failed" in state["error"]
    finally:
        coordinator.close()


def test_manual_fault_explains_protection_and_sends_no_motion(coordinator, monkeypatch):
    """The real initial open-stop state must not be misreported as an automatic test."""
    device = coordinator.device
    original_update = device._update_status
    def update_status():
        original_update()
        device.status["interlock_active_mask"] = 31
    with device._lock:
        monkeypatch.setattr(device, "_update_status", update_status)
        device._fault = 1
        device._state = MachineState.FAULT
        update_status()
    commands = []
    original = coordinator.device.command
    def command(opcode, *values):
        commands.append(opcode)
        return original(opcode, *values)
    monkeypatch.setattr(coordinator.device, "command", command)
    with pytest.raises(ValidationError, match="Emergency-stop circuit open") as raised:
        coordinator.command({"action": "move", "axis": 1, "delta_mm": .1, "speed_mm_s": .05})
    assert str(raised.value).count("Emergency-stop circuit open") == 1
    assert "Controller fault blocks positioning" not in str(raised.value)
    assert "D22" in str(raised.value)
    assert not any(opcode in commands for opcode in (Opcode.ENABLE, Opcode.MOVE, Opcode.SET_CAL, Opcode.SET_FORCE_LIMIT))
    assert not coordinator.device.status["enabled"]
    checks = coordinator.state(False)["manual_readiness_by_axis"]["1"]
    assert any(not item["ready"] and item["code"] == "interlocks" for item in checks)


def test_manual_requires_reference_and_calibration_before_enabling(coordinator, monkeypatch):
    """Missing commissioning details are reported before any motor/calibration writes."""
    coordinator.device._reference_mask = 0
    coordinator.device._update_status()
    coordinator.calibrations = [None, None]
    commands = []
    original = coordinator.device.command
    def command(opcode, *values):
        commands.append(opcode)
        return original(opcode, *values)
    monkeypatch.setattr(coordinator.device, "command", command)
    with pytest.raises(ValidationError, match="physical reference"):
        coordinator.command({"action": "jog", "axis": 1, "direction": 1, "speed_mm_s": .05})
    assert not any(opcode in commands for opcode in (Opcode.ENABLE, Opcode.JOG, Opcode.SET_CAL, Opcode.SET_FORCE_LIMIT))
    checks = coordinator.manual_readiness(1)
    assert {item["code"] for item in checks if not item["ready"]} >= {"reference", "calibration"}


def test_open_emergency_stop_cannot_be_reset_in_software(coordinator, monkeypatch):
    device = coordinator.device
    original_status = device._update_status
    def status():
        original_status()
        device.status['interlock_active_mask'] = 1
    monkeypatch.setattr(device, '_update_status', status)
    status()
    commands = []
    original_command = device.command
    def command(opcode, *values):
        commands.append(opcode)
        return original_command(opcode, *values)
    monkeypatch.setattr(device, 'command', command)
    with pytest.raises(ValidationError, match='D22 emergency-stop input is still open'):
        coordinator.command({'action': 'reset_fault'})
    assert Opcode.RESET_FAULT not in commands
    assert not device.status['enabled']


def test_missing_calibration_does_not_claim_an_overloaded_frame(coordinator):
    """In-range raw voltages cannot establish force before the weight calibration."""
    with coordinator._lock:
        coordinator.calibrations = [None, None]
        coordinator.latest.update(quality_flags=3, cell1_force_N=None, cell2_force_N=None)
        coordinator._last_sample_at = time.monotonic()
        sensors = next(item for item in coordinator.readiness() if item["code"] == "sensors")
        assert not sensors["ready"]
        assert sensors["reason"] == "calibration"
        assert "default calibration" in sensors["message"]
        assert "outside" not in sensors["message"]
        checks = coordinator.manual_readiness(1)
        assert next(item for item in checks if item["code"] == "sensors")["detail_of"] == "calibration"
        with pytest.raises(ValidationError) as raised:
            coordinator.command({"action": "move", "axis": 1, "delta_mm": .1, "speed_mm_s": .05})
        message = str(raised.value)
        assert message.lower().count("calibrat") == 1
        assert "outside" not in message
        assert not coordinator.device.status["enabled"]


def test_force_limit_message_requires_two_valid_calibrated_force_values(coordinator):
    """Unavailable force and a measured overload require different operator actions."""
    with coordinator._lock:
        coordinator.latest.update(quality_flags=3, cell1_force_N=None, cell2_force_N=0.0)
        coordinator._last_sample_at = time.monotonic()
        sensors = next(item for item in coordinator.readiness() if item["code"] == "sensors")
        assert not sensors["ready"] and sensors["reason"] == "force_unavailable"
        assert "outside" not in sensors["message"]
        coordinator.latest.update(cell1_force_N=coordinator.recipe.force_max_N[0] + 1)
        sensors = next(item for item in coordinator.readiness() if item["code"] == "sensors")
        assert not sensors["ready"] and sensors["reason"] == "force_limit"
        assert "outside the configured untared force limits" in sensors["message"]


@pytest.mark.parametrize("payload", [
    {"action": "move", "axis": 1, "delta_mm": 0},
    {"action": "move", "axis": 1, "delta_mm": float("nan")},
    {"action": "jog", "axis": 1, "direction": 0},
    {"action": "jog", "axis": 1, "direction": 1, "lease_ms": 1000},
])
def test_invalid_manual_parameters_never_enable_or_write_configuration(coordinator, monkeypatch, payload):
    """A rejected click/request must not change drive enable or force setup."""
    commands = []
    original = coordinator.device.command
    def command(opcode, *values):
        commands.append(opcode)
        return original(opcode, *values)
    monkeypatch.setattr(coordinator.device, "command", command)
    with pytest.raises(ValidationError):
        coordinator.command(payload)
    assert not any(opcode in commands for opcode in (Opcode.ENABLE, Opcode.MOVE, Opcode.JOG, Opcode.SET_CAL, Opcode.SET_FORCE_LIMIT))
    assert not coordinator.device.status["enabled"]
