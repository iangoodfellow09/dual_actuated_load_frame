"""Regression coverage for operator setup, calibration drafts, and connection guards."""

from dataclasses import asdict
import copy
import hashlib
import json
import threading
import time

import pytest

from conftest import wait_for
from loadframe.calibration import Calibration, CalibrationPoint
from loadframe.errors import ValidationError
from loadframe.models import AxisConfig


def enable_at_rest(coordinator):
    """Use a finite jog to leave the virtual machine stationary with holding torque."""
    coordinator.command({"action": "jog", "axis": 1, "direction": 1,
                         "speed_mm_s": .5, "lease_ms": 50})
    wait_for(lambda: coordinator.device.status["state"] == "IDLE")
    assert coordinator.device.status["enabled"]


@pytest.mark.parametrize("action,payload", [
    ("machine_config", {"axes": [{"minimum_mm": 10, "maximum_mm": 0}, {}]}),
    ("machine_config", {"axes": [{"steps_per_mm": 1e6, "minimum_mm": -1e6}, {}]}),
    ("reference", {"axis": 1, "position_mm": 1000}),
    ("reference", {"axis": 1, "position_mm": float("nan")}),
])
def test_invalid_setup_cannot_disable_drivers_or_erase_references(coordinator, action, payload):
    """Validation precedes every device mutation, even when explicit setup was confirmed."""
    enable_at_rest(coordinator)
    before = dict(coordinator.device.status)
    with pytest.raises(ValidationError):
        coordinator.command({"action": action, "setup_confirmed": True, **payload})
    assert coordinator.device.status["enabled"] == before["enabled"]
    assert coordinator.device.status["reference_mask"] == before["reference_mask"]
    assert coordinator.device.status["position1_steps"] == before["position1_steps"]


def test_setup_requires_deliberate_disarm_when_drivers_enabled(coordinator):
    """Valid setup changes explain their state transition instead of silently dropping enable."""
    enable_at_rest(coordinator)
    axes = [asdict(AxisConfig()), asdict(AxisConfig())]
    with pytest.raises(ValidationError, match="Confirm the setup"):
        coordinator.command({"action": "machine_config", "axes": axes})
    assert coordinator.device.status["enabled"]
    coordinator.command({"action": "machine_config", "axes": axes, "setup_confirmed": True})
    assert not coordinator.device.status["enabled"]
    assert coordinator.device.status["reference_mask"] == 0


def test_connect_cannot_replace_a_manual_session(coordinator):
    """An ordinary Connect click must not stop or switch the current moving device."""
    coordinator.command({"action": "move", "axis": 1, "delta_mm": 2, "speed_mm_s": .5})
    current = coordinator.device
    with pytest.raises(ValidationError, match="Stop the current motion"):
        coordinator.command({"action": "connect", "mode": "simulation"})
    assert coordinator.device is current
    assert current.status["state"] == "MANUAL"
    with pytest.raises(ValidationError, match="Confirm Stop and Save"):
        coordinator.command({"action": "disconnect"})
    assert coordinator.device is current
    coordinator.command({"action": "stop"})
    wait_for(lambda: current.status["state"] == "IDLE")
    assert not current.status["fault_mask"]


def test_connect_is_rejected_immediately_during_an_approach(coordinator):
    """A connection request cannot wait behind Start and replace the new test later."""
    coordinator.command({"action": "configure", "recipe": {"duration_s": 5, "axes": [
        {"center_mm": 2, "amplitude_mm": .1, "frequency_hz": .5},
        {"center_mm": 2, "amplitude_mm": .1, "frequency_hz": .5}]}})
    errors = []
    def start():
        """Run the visible approach while another request checks connection state."""
        try:
            coordinator.command({"action": "start"})
        except Exception as exc:
            errors.append(exc)
    thread = threading.Thread(target=start)
    thread.start()
    wait_for(lambda: coordinator.phase == "Approaching start position")
    before = time.monotonic()
    with pytest.raises(ValidationError, match="Stop the current motion"):
        coordinator.command({"action": "connect", "mode": "simulation"})
    assert time.monotonic() - before < .2
    coordinator.command({"action": "stop"})
    thread.join(timeout=4)
    assert not thread.is_alive()
    assert errors


def test_draft_cancel_preserves_active_calibration_and_readings(coordinator):
    """Beginning or abandoning calibration never substitutes an unfinished conversion."""
    active = coordinator.calibrations[0]
    identity = active.calibration_id
    coordinator.command({"action": "calibration_begin", "channel": 1,
                         "sensor_id": "new-draft"})
    assert coordinator.calibrations[0] is active
    assert coordinator.state()["calibration_drafts"][0]["sensor_id"] == "new-draft"
    assert coordinator.state()["calibrations"][0]["calibration_id"] == identity
    coordinator.command({"action": "calibration_cancel", "channel": 1})
    assert coordinator.calibration_drafts[0] is None
    assert coordinator.calibrations[0] is active


def point(force):
    """Build known stable synthetic ADC evidence for a reference-weight table."""
    raw = round((2.5 + force / 100) / 5 * 1023)
    return CalibrationPoint.capture([raw] * 20, list(range(10000, 210000, 10000)), force, 5, 10)


def ready_draft(coordinator, channel=1):
    """Fit and independently verify a draft using deterministic known-load windows."""
    coordinator.command({"action": "calibration_begin", "channel": channel,
                         "sensor_id": f"verified-sensor-{channel}"})
    draft = coordinator.calibration_drafts[channel - 1]
    draft.points = [point(force) for force in (0, 50, 100)]
    coordinator.command({"action": "calibration_fit", "channel": channel, "tolerance_N": .5})
    draft.verify(point(75), .5)
    return draft


def test_point_edits_require_reason_invalidate_fit_and_preserve_evidence(coordinator):
    """Incorrect weight entries are correctable without deleting the original observation."""
    active_id = coordinator.calibrations[0].calibration_id
    draft = ready_draft(coordinator)
    before = asdict(draft.points[1])
    with pytest.raises(ValidationError, match="reason"):
        coordinator.command({"action": "calibration_point", "channel": 1, "index": 1,
                             "operation": "edit", "force_N": 49})
    assert draft.points[1].force_N == 50
    coordinator.command({"action": "calibration_point", "channel": 1, "index": 1,
                         "operation": "edit", "force_N": 49, "reason": "Corrected weight label"})
    assert draft.points[1].force_N == 49
    assert draft.slope_N_per_V is None and draft.verification is None
    assert draft.audit_log[-1]["before"] == before
    assert coordinator.calibrations[0].calibration_id == active_id
    coordinator.command({"action": "calibration_point", "channel": 1, "index": 1,
                         "operation": "exclude", "reason": "Wrong reference weight"})
    assert not draft.points[1].included
    coordinator.command({"action": "calibration_point", "channel": 1, "index": 1,
                         "operation": "delete", "reason": "Replace the failed capture"})
    assert len(draft.points) == 2
    assert draft.audit_log[-1]["before"]["raw_samples"]
    assert "raw_samples" not in coordinator.state()["calibration_drafts"][0]["audit_log"][-1]["before"]


def test_recapture_replaces_only_selected_point_and_keeps_original(coordinator):
    """A recapture has a reason, target index, and a retained prior raw window."""
    draft = ready_draft(coordinator)
    coordinator.command({"action": "set_simulated_load", "channel": 1, "force_N": 50})
    time.sleep(.03)
    original = asdict(draft.points[1])
    coordinator.command({"action": "calibration_capture", "channel": 1, "force_N": 50,
                         "duration_s": .5, "point_index": 1, "reason": "Repeat after settling"})
    wait_for(lambda: not coordinator.capture["active"])
    assert coordinator.capture["status"] == "complete"
    assert len(draft.points) == 3
    assert draft.audit_log[-1]["operation"] == "recapture"
    assert draft.audit_log[-1]["before"] == original
    assert draft.slope_N_per_V is None


def test_saved_selection_is_verified_channel_mode_and_sensor_specific(coordinator):
    """Verified immutable calibrations can be recovered after draft cancellation."""
    draft = ready_draft(coordinator)
    saved = coordinator.command({"action": "calibration_save", "channel": 1})
    assert coordinator.calibrations[0] is draft
    assert coordinator.calibration_drafts[0] is None
    items = coordinator.command({"action": "calibration_list", "channel": 1,
                                 "sensor_id": "verified-sensor-1"})
    assert items[0]["calibration_id"] == saved["calibration_id"]
    assert not coordinator.command({"action": "calibration_list", "channel": 2})
    assert not coordinator.command({"action": "calibration_list", "channel": 1, "sensor_id": "different"})
    coordinator.command({"action": "calibration_begin", "channel": 1})
    coordinator.command({"action": "calibration_load", "channel": 1, "calibration_id": saved["calibration_id"],
                         "sensor_id": "verified-sensor-1"})
    assert coordinator.calibration_drafts[0] is None
    assert coordinator.calibrations[0].calibration_id == saved["calibration_id"]


def test_calibration_cancel_can_interrupt_capture_without_touching_active(coordinator):
    """The operator can abandon a capture while active saved force conversion stays intact."""
    active = coordinator.calibrations[0]
    coordinator.command({"action": "calibration_begin", "channel": 1})
    coordinator.command({"action": "calibration_capture", "channel": 1, "duration_s": 2})
    with pytest.raises(ValidationError, match="capture"):
        coordinator.command({"action": "move", "axis": 1, "delta_mm": .1, "speed_mm_s": .5})
    coordinator.command({"action": "calibration_cancel", "channel": 1})
    assert not coordinator.capture["active"]
    assert coordinator.calibrations[0] is active


def test_named_presets_restore_without_changing_a_running_test(coordinator):
    """A saved preset becomes a GUI draft; reading it never changes active device settings."""
    recipe = coordinator.recipe.to_dict()
    recipe["duration_s"] = 30
    coordinator.command({"action": "recipe_save", "name": "Gentle test", "recipe": recipe})
    assert coordinator.command({"action": "recipe_list"})[0]["name"] == "Gentle test"
    loaded = coordinator.command({"action": "recipe_load", "name": "Gentle test"})
    assert loaded["duration_s"] == 30
    assert coordinator.recipe.duration_s != 30
    coordinator.command({"action": "move", "axis": 1, "delta_mm": 1, "speed_mm_s": .5})
    loaded = coordinator.command({"action": "recipe_load", "name": "Gentle test"})
    assert loaded["duration_s"] == 30
    assert coordinator.device.status["state"] == "MANUAL"


def test_adc_reference_change_is_confirmed_and_invalidates_old_calibrations(coordinator):
    """A measured reference changes conversion metadata and requires recalibration."""
    identities = [item.calibration_id for item in coordinator.calibrations]
    with pytest.raises(ValidationError, match="Confirm the setup"):
        coordinator.command({"action": "set_adc_reference", "reference_V": 4.8})
    assert [item.calibration_id for item in coordinator.calibrations] == identities
    result = coordinator.command({"action": "set_adc_reference", "reference_V": 4.8, "setup_confirmed": True})
    assert result["calibrations_invalidated"]
    assert abs(coordinator.device.capabilities["adc_reference_V"] - 4.8) < 1e-5
    assert coordinator.calibrations == [None, None]
    assert not next(item for item in coordinator.readiness() if item["code"] == "calibration")["ready"]
    assert coordinator.device.status["reference_mask"] == 3


def test_preexisting_overload_is_explained_before_start(coordinator):
    """The readiness list checks actual untared load before an approach can begin."""
    coordinator.command({"action": "set_simulated_load", "channel": 1, "force_N": 150})
    wait_for(lambda: coordinator.latest["cell1_force_N"] > 140)
    check = next(item for item in coordinator.readiness() if item["code"] == "sensors")
    assert not check["ready"] and "outside" in check["message"]
    with pytest.raises(ValidationError, match="outside"):
        coordinator.command({"action": "start"})
    assert coordinator.logger is None


def test_previous_schema_calibration_integrity_remains_compatible():
    """Adding audit metadata must not invalidate an otherwise intact older calibration."""
    calibration = Calibration(1, "old-schema", simulated=False)
    calibration.points = [point(force) for force in (0, 50, 100)]
    calibration.fit(.5)
    calibration.verify(point(75), .5)
    data = calibration.to_dict()
    data.pop("ready")
    data.pop("audit_log")
    data["calibration_id"] = None
    encoded = json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    data["calibration_id"] = hashlib.sha256(encoded).hexdigest()[:24]
    assert Calibration.from_dict(data).ready
    changed = copy.deepcopy(data)
    changed["slope_N_per_V"] += 1
    with pytest.raises(ValidationError, match="integrity"):
        Calibration.from_dict(changed)
