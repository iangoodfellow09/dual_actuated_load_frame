"""Exercise the Python serial adapter against the actual native firmware Core.

The pseudo-terminal and synthetic ADC are test fixtures; these tests never open
a physical serial port or operate real motors.
"""

from pathlib import Path
import json
import os
import pty
import shutil
import subprocess
import time
import tty

import pytest

from loadframe.calibration import Calibration
from loadframe.coordinator import Coordinator

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def native_bridge(tmp_path_factory):
    """Compile the same production Core and protocol used by the Mega firmware."""
    compiler = shutil.which("g++")
    if not compiler:
        pytest.skip("A native C++ compiler is required for firmware conformance tests")
    executable = tmp_path_factory.mktemp("core-bridge") / "controller-bridge"
    subprocess.run([compiler, "-std=c++17", "-O2", "-Wall", "-Wextra",
                    "-I" + str(ROOT / "firmware/load_frame_controller"),
                    str(ROOT / "tests/integration/controller_bridge.cpp"),
                    str(ROOT / "firmware/load_frame_controller/ControllerCore.cpp"),
                    str(ROOT / "firmware/load_frame_controller/Protocol.cpp"),
                    "-o", str(executable)], check=True)
    return executable


@pytest.fixture
def serial_core(native_bridge, tmp_path):
    """Connect only an explicitly created PTY and initialize synthetic test calibration."""
    master, slave = pty.openpty()
    tty.setraw(slave)
    process = subprocess.Popen([str(native_bridge)], stdin=master, stdout=master,
                               stderr=subprocess.PIPE)
    coordinator = Coordinator(tmp_path / "state", tmp_path / "runs", require_ui_health=False)
    try:
        coordinator.command({"action": "connect", "mode": "serial", "port": os.ttyname(slave)})
        coordinator.command({"action": "machine_config", "axes": [
            {"steps_per_mm": 400, "minimum_mm": -20, "maximum_mm": 20,
             "max_speed_mm_s": 5, "acceleration_mm_s2": 20}] * 2})
        for channel in (1, 2):
            coordinator.command({"action": "reference", "axis": channel, "position_mm": 0})
            coordinator.calibrations[channel - 1] = Calibration(
                channel, "Native Core PTY synthetic ADC", slope_N_per_V=100,
                intercept_N=-250, minimum_voltage_V=1, maximum_voltage_V=4,
                verification={"passed": True}, calibration_id=f"pty-fixture-{channel}",
                simulated=False)
        # Read back after asynchronous reference/status notifications settle.
        deadline = time.monotonic() + 2
        while not all(item["ready"] for item in coordinator.readiness()):
            assert time.monotonic() < deadline, coordinator.state(False)
            time.sleep(0.02)
        yield coordinator
    finally:
        coordinator.close()
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        if process.stderr:
            process.stderr.close()
        os.close(master)
        os.close(slave)


def wait_finished(coordinator, timeout=8):
    """Wait for the actual final acquisition barrier and completed manifest write."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if coordinator.phase in {"Complete", "Incomplete", "Fault"}:
            return
        time.sleep(0.02)
    pytest.fail(f"Run did not finalize: {coordinator.state(False)}")


def test_explicit_center_approach_and_repeated_runs(serial_core):
    """Do not invalidate the reference, lose preroll counts, or accept stale barriers."""
    coordinator = serial_core
    coordinator.command({"action": "configure", "recipe": {
        "duration_s": 1, "rate_hz": 100, "sync_mode": "opposite",
        "axes": [{"enabled": True, "center_mm": .3, "amplitude_mm": .1,
                  "frequency_hz": .2, "phase_deg": phase} for phase in (0, 180)]}})
    directories = []
    for _ in range(2):
        coordinator.command({"action": "start", "specimen": "Core serial conformance"})
        wait_finished(coordinator)
        assert coordinator.phase == "Complete", coordinator.state(False)
        directory = coordinator.logger.directory
        directories.append(directory)
        manifest = json.loads((directory / "metadata.json").read_text())
        assert manifest["status"] == "complete"
        assert manifest["expected_acquired"] >= 100
        assert coordinator.logger.rows == manifest["expected_acquired"]
        assert coordinator.logger.gap_count == 0
        assert coordinator.device.status["reference_mask"] == 3
    assert directories[0] != directories[1]


def test_independent_jog_zero_and_latched_electronic_stop(serial_core):
    """Exercise real Core jog expiry, coordinate transform, and a latched Stop All."""
    coordinator = serial_core
    coordinator.command({"action": "jog", "axis": 1, "direction": 1,
                         "speed_mm_s": .5, "lease_ms": 250})
    time.sleep(.4)
    deadline = time.monotonic() + 2
    while coordinator.device.status["state"] == "MANUAL":
        assert time.monotonic() < deadline
        time.sleep(.02)
    first = coordinator.device.status["position1_steps"]
    assert first > 0
    assert coordinator.device.status["position2_steps"] == 0
    coordinator.command({"action": "zero", "axis": 1})
    assert coordinator.zeros_steps[0] == first
    assert coordinator.device.status["position1_steps"] == first
    assert coordinator.device.status["reference_mask"] == 3
    coordinator.command({"action": "stop_all"})
    assert coordinator.device.status["state"] == "FAULT"
    with pytest.raises(Exception):
        coordinator.command({"action": "jog", "axis": 2, "direction": 1,
                             "speed_mm_s": .5, "lease_ms": 250})
    coordinator.command({"action": "reset_fault"})
    assert coordinator.device.status["state"] in {"IDLE", "DISARMED"}
