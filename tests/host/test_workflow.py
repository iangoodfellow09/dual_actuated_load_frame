"""End-to-end coordinator tests exercise operator actions and final CSV evidence."""
import json
import time
import pytest
from loadframe.errors import ValidationError
from loadframe.recording import run_rows
from conftest import wait_for


def recipe(duration=1, center=0):
    return {"duration_s": duration, "rate_hz": 100, "sync_mode": "opposite",
            "axes": [{"enabled": True, "center_mm": center, "amplitude_mm": .2, "frequency_hz": .5},
                     {"enabled": True, "center_mm": center, "amplitude_mm": .2, "frequency_hz": .5}]}


def test_repeat_runs_include_preroll_and_finalize_exact_counts(coordinator):
    coordinator.command({"action": "configure", "recipe": recipe()})
    directories = []
    for index in range(2):
        result = coordinator.command({"action": "start", "specimen": f"repeat-{index}"})
        directories.append(result["directory"])
        wait_for(lambda: coordinator.logger.finalized, timeout=6)
        manifest = json.loads((coordinator.logger.directory / "metadata.json").read_text())
        rows = list(run_rows(coordinator.logger.directory))
        assert manifest["status"] == "complete", manifest
        assert len(rows) == manifest["expected_acquired"] == manifest["sample_count"]
        assert len(rows) >= 100
        assert all(int(b["sample_seq"]) == int(a["sample_seq"]) + 1 for a, b in zip(rows, rows[1:]))
        assert any(float(row["elapsed_s"]) < 0 for row in rows), "Device preroll must use the true run-start epoch"
    assert len(set(directories)) == 2


def test_offset_approach_stop_and_independent_jog_zero(coordinator):
    coordinator.command({"action": "jog", "axis": 1, "direction": 1, "speed_mm_s": 1, "lease_ms": 100})
    wait_for(lambda: coordinator.device.status["state"] == "IDLE")
    first = coordinator.device.status["position1_steps"]
    assert first > 0
    assert coordinator.device.status["position2_steps"] == 0
    coordinator.command({"action": "zero", "axis": 1})
    assert coordinator.zeros_steps[0] == first
    assert coordinator.device.status["position1_steps"] == first
    coordinator.command({"action": "configure", "recipe": recipe(duration=10, center=.2)})
    coordinator.command({"action": "start", "specimen": "offset"})
    wait_for(lambda: coordinator.phase == "Running")
    coordinator.command({"action": "stop"})
    wait_for(lambda: coordinator.logger.finalized)
    manifest = json.loads((coordinator.logger.directory / "metadata.json").read_text())
    assert manifest["status"] == "complete", manifest
    assert manifest["termination_reason"] == "Operator stopped test"


def test_stop_all_is_latched_and_marks_run_incomplete(coordinator):
    coordinator.command({"action": "configure", "recipe": recipe(duration=10)})
    coordinator.command({"action": "start", "specimen": "abort"})
    coordinator.command({"action": "stop_all"})
    wait_for(lambda: coordinator.logger.finalized)
    assert coordinator.device.status["state"] == "FAULT"
    assert coordinator.logger.manifest["status"] == "incomplete"
    with pytest.raises(ValidationError):
        coordinator.command({"action": "start"})
    coordinator.command({"action": "reset_fault"})
    assert coordinator.device.status["state"] in ("IDLE", "DISARMED")


def test_two_channel_calibration_capture_fit_independent_check(coordinator):
    for channel in (1, 2):
        coordinator.command({"action": "calibration_begin", "channel": channel,
                             "sensor_id": f"sensor-{channel}", "conditioner_id": f"conditioner-{channel}"})
        for force in (-30, 0, 30):
            coordinator.command({"action": "set_simulated_load", "channel": channel, "force_N": force})
            time.sleep(.02)
            coordinator.command({"action": "calibration_capture", "channel": channel, "force_N": force, "duration_s": .5})
            wait_for(lambda: not coordinator.capture["active"])
            assert coordinator.capture["status"] == "complete", coordinator.capture
        coordinator.command({"action": "calibration_fit", "channel": channel, "tolerance_N": .5})
        coordinator.command({"action": "set_simulated_load", "channel": channel, "force_N": 15})
        time.sleep(.02)
        coordinator.command({"action": "calibration_verify", "channel": channel, "force_N": 15,
                             "duration_s": .5, "tolerance_N": .5})
        wait_for(lambda: not coordinator.capture["active"])
        assert coordinator.capture["status"] == "complete", coordinator.capture
        saved = coordinator.command({"action": "calibration_save", "channel": channel})
        assert saved["calibration_id"]
        coordinator.command({"action": "set_simulated_load", "channel": channel, "force_N": 0})
    assert all(cal.ready and cal.calibration_id for cal in coordinator.calibrations)
    assert coordinator.calibrations[0].sensor_id == "sensor-1"
    assert coordinator.calibrations[1].sensor_id == "sensor-2"


def test_file_preflight_failure_prevents_approach(coordinator, monkeypatch):
    from loadframe.errors import RecordingError
    from loadframe.protocol import Opcode
    original = coordinator.device.command
    calls = []
    def tracked(opcode, *values):
        calls.append(opcode)
        return original(opcode, *values)
    coordinator.device.command = tracked
    coordinator.command({"action": "configure", "recipe": recipe(center=2)})
    def cannot_record(*args, **kwargs):
        raise RecordingError("disk is full")
    monkeypatch.setattr("loadframe.coordinator.RunLogger", cannot_record)
    with pytest.raises(RecordingError, match="disk is full"):
        coordinator.command({"action": "start"})
    assert Opcode.MOVE not in calls and Opcode.ENABLE not in calls
    assert coordinator.device.status["state"] == "DISARMED"


def test_stop_cancels_an_approach_without_blocking(coordinator):
    import threading
    coordinator.command({"action": "configure", "recipe": recipe(duration=10, center=3)})
    errors = []
    def start():
        try:
            coordinator.command({"action": "start", "specimen": "cancel approach"})
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=start)
    thread.start()
    wait_for(lambda: coordinator.device.status["state"] == "MANUAL")
    before = time.monotonic()
    coordinator.command({"action": "stop"})
    assert time.monotonic() - before < .5
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert errors
    assert coordinator.logger.finalized
    assert coordinator.logger.manifest["status"] == "incomplete"
    assert coordinator.phase == "Incomplete"


def test_saved_recipe_and_mechanics_restore_without_connection(tmp_path):
    from dataclasses import asdict
    from loadframe.calibration import atomic_json
    from loadframe.coordinator import Coordinator
    from loadframe.models import AxisConfig
    state = tmp_path / "state"
    atomic_json(state / "machine.json", {"axes": [asdict(AxisConfig(steps_per_mm=200)), asdict(AxisConfig())]})
    atomic_json(state / "last_recipe.json", recipe(duration=45))
    value = Coordinator(state, tmp_path / "runs", require_ui_health=False)
    try:
        assert value.recipe.duration_s == 45
        assert value.configs[0].steps_per_mm == 200
        assert not value.state()["connection"]["connected"]
    finally:
        value.close()


def test_ui_health_loss_stops_and_preserves_an_incomplete_run(coordinator):
    coordinator.require_ui_health = True
    coordinator.command({"action": "configure", "recipe": recipe(duration=10)})
    coordinator.command({"action": "start", "specimen": "lost UI"})
    coordinator._last_ui = time.monotonic() - 6
    wait_for(lambda: coordinator.logger.finalized)
    assert coordinator.logger.manifest["status"] == "incomplete"
    assert "interface stopped responding" in coordinator.logger.manifest["termination_reason"]
    assert coordinator.device.status["state"] == "FAULT"


def test_logger_write_failure_stops_motion(coordinator):
    coordinator.command({"action": "configure", "recipe": recipe(duration=10)})
    coordinator.command({"action": "start", "specimen": "writer failure"})
    coordinator.logger.error = "Injected disk write failure"
    wait_for(lambda: coordinator.logger.finalized)
    assert coordinator.logger.manifest["status"] == "incomplete"
    assert "disk write failure" in coordinator.logger.manifest["termination_reason"]
    assert coordinator.device.status["state"] == "FAULT"


def test_disconnect_during_run_confirms_stop_and_saves_data(coordinator):
    coordinator.command({"action": "configure", "recipe": recipe(duration=10)})
    coordinator.command({"action": "start", "specimen": "close test"})
    time.sleep(.08)
    coordinator.command({"action": "disconnect", "stop_and_save": True})
    assert coordinator.device is None
    assert coordinator.logger.finalized
    assert coordinator.logger.manifest["status"] == "complete"
    assert coordinator.logger.manifest["termination_reason"] == "Application disconnected"


def test_force_tare_is_shared_with_device_and_does_not_change_calibration(coordinator):
    before = coordinator.calibrations[0].calibration_id
    coordinator.command({"action": "set_simulated_load", "channel": 1, "force_N": 10})
    wait_for(lambda: coordinator.latest["cell1_force_N"] > 9 and len(coordinator._stable_raw[0]) >= 100 and len(set(list(coordinator._stable_raw[0])[-100:])) == 1)
    coordinator.command({"action": "tare", "channel": 1})
    wait_for(lambda: abs(coordinator.latest["cell1_net_force_N"]) < .001)
    assert coordinator.calibrations[0].calibration_id == before
    assert abs(coordinator.device._tares[0] - coordinator.tares_N[0]) < 1e-5
    assert coordinator.tares_N[1] == 0
