"""Session references and automatic tests must use the physical setup explicitly."""
import csv
import json
import pytest

from loadframe.errors import ValidationError
from loadframe.models import AxisConfig, Recipe
from loadframe.protocol import Opcode
from conftest import wait_for


def prepare(c, positions=(5, 10), force_polarity=1):
    c.command({"action": "machine_config", "setup_confirmed": True, "axes": [dict(steps_per_mm=100, minimum_mm=0, maximum_mm=30,
        max_speed_mm_s=5, acceleration_mm_s2=20)] * 2})
    for axis in (1, 2):
        c.command({"action": "confirm_axis_setup", "axis": axis, "confirmed": True,
                   "positive_is_extension": True, "scale_measured": True,
                   "extends": "up" if axis == 1 else "down", "force_polarity": force_polarity})
        c.command({"action": "machine_zero", "axis": axis, "confirmed": True,
                   "fully_retracted": True, "specimen_released": True})
    with c.device._lock:
        c.device._position = c.device._target = list(positions)
        c.device._update_status()
    for axis in (1, 2):
        c.command({"action": "specimen_zero", "axis": axis, "confirmed": True, "contact_confirmed": True})
    wait_for(lambda: c.latest and c.latest["axis1_machine_est_mm"] == positions[0])


def plan(mode="displacement_cycle", duration=1):
    return dict(control_mode=mode, duration_s=duration, sync_mode="in_phase", axes=[
        dict(target_mm=delta, frequency_hz=1, ramp_s=.5, force_low_N=0, force_high_N=.5,
             control_min_mm=center-1, control_max_mm=center+1)
        for delta, center in ((-.5,5),(.5,10))])


def test_both_origin_stages_are_independent_and_display_zero_cannot_pass(coordinator):
    c=coordinator
    c.test_setup.origins=[None,None]; c.test_setup.specimen=[None,None]
    c.command({"action":"zero","axis":0})
    with pytest.raises(ValidationError, match="machine zero"):
        c.command({"action":"specimen_zero","axis":1,"confirmed":True,"contact_confirmed":True})
    with pytest.raises(ValidationError, match="both zeros|zero"):
        c.command({"action":"configure","recipe":plan()})
    prepare(c)
    before=c.test_setup.snapshot()
    c.command({"action":"zero","axis":1})
    assert c.test_setup.snapshot()==before
    c.command({"action":"disable"})
    assert all(a["machine_zero"] is None and a["specimen_zero"] is None for a in c.test_setup.snapshot()["axes"])


def test_retracted_confirmation_and_observed_scale_cannot_be_assumed(coordinator):
    c=coordinator
    with pytest.raises(ValidationError,match="Observe positive"):
        c.command({"action":"confirm_axis_setup","axis":1,"confirmed":True,"positive_is_extension":False,"scale_measured":True})
    prepare(c)
    with pytest.raises(ValidationError,match="specimen released"):
        c.command({"action":"machine_zero","axis":1,"confirmed":True,"fully_retracted":True})
    c.configs[0].invert_direction=True
    assert not c.test_setup.valid_observation(0)


@pytest.mark.parametrize("mode",["displacement_cycle","displacement_once"])
def test_specimen_test_starts_without_approach_and_records_both_coordinates(coordinator,mode):
    c=coordinator;prepare(c)
    c.command({"action":"configure","recipe":plan(mode)})
    assert [a.center_mm for a in c.recipe.axes]==[5,10]
    calls=[]; original=c.device.command
    def tracked(op,*args):
        calls.append(op);return original(op,*args)
    c.device.command=tracked
    c.command({"action":"start","specimen":"own zeros"})
    wait_for(lambda:c.logger.finalized)
    assert c.logger.manifest["status"]=="complete"
    assert Opcode.MOVE not in calls and Opcode.SET_TEST in calls
    with (c.logger.directory/"samples_0001.csv").open() as source:
        rows=list(csv.DictReader(source))
    valid=[r for r in rows if r["axis1_test_est_mm"]]
    assert valid and float(valid[0]["axis1_machine_est_mm"])==pytest.approx(5,abs=.01)
    assert min(float(r["axis1_test_est_mm"]) for r in valid)<0
    assert min(float(r["axis2_test_up_mm"]) for r in valid)<0 # extension is down for axis 2
    meta=json.loads((c.logger.directory/"metadata.json").read_text())
    assert meta["test_setup"]["axes"][0]["specimen_zero"]["position_steps"]==500
    assert meta["test_setup"]["axes"][0]["machine_zero"]["position_steps"]==0
    with c.device._lock:
        c.device._position[0] += .1
        c.device._target[0] = c.device._position[0]
        c.device._update_status()
    with pytest.raises(ValidationError,match="return to specimen zero"):
        c.command({"action":"start"})


def test_load_cycle_requires_force_polarity_and_separate_raw_limits(coordinator):
    c=coordinator;prepare(c,force_polarity=0)
    with pytest.raises(ValidationError,match="force response polarity"):
        c.command({"action":"configure","recipe":plan("force_cycle")})
    prepare(c)
    value=plan("force_cycle");value["axes"][0]["force_high_N"]=150
    c.command({"action":"configure","recipe":value})
    assert any(not x["ready"] and "force-stop" in x["message"] for x in c.readiness())
    with pytest.raises(ValidationError,match="force-stop"):
        c.command({"action":"start"})
    value["axes"][0]["force_high_N"]=.5
    c.command({"action":"configure","recipe":value})
    c.command({"action":"start","specimen":"load cycling"})
    wait_for(lambda:c.logger.finalized)
    with (c.logger.directory/"samples_0001.csv").open() as source:
        rows=list(csv.DictReader(source))
    targets=[float(r["cell1_target_net_force_N"]) for r in rows if r["cell1_target_net_force_N"]]
    assert targets and max(targets)>.2 and min(targets)<.2
    assert c.logger.manifest["force_control"]["update_hz"]==100


def test_high_daq_profiles_are_capability_checked_and_apply_to_monitoring(coordinator):
    c=coordinator
    for rate in (200,250,500):
        value=Recipe().to_dict();value["rate_hz"]=rate
        c.command({"action":"configure","recipe":value})
        assert c.device.recipe.rate_hz==rate
        assert c._measurement_filter.rate_hz==rate
    c.device.capabilities["supported_rates_hz"]=[100]
    with pytest.raises(ValidationError,match="supported acquisition"):
        c.command({"action":"configure","recipe":value})


def test_displacement_envelope_and_smooth_start_match_intent():
    for mode in ("displacement_cycle","displacement_once"):
        r=Recipe.from_dict(plan(mode,duration=2));a=r.axes[0]
        a.center_mm=5
        assert a.test_position(0,mode)==5
        assert a.test_position(.00001,mode)==pytest.approx(5,abs=1e-8)
        if mode=="displacement_once": assert a.test_position(1,mode)==4.5
        a.target_mm=-100
        with pytest.raises(ValidationError,match="travel"):
            r.validate_motion([AxisConfig(),AxisConfig()])


def test_attachment_direction_is_compiled_with_each_mounting_orientation(coordinator):
    prepare(coordinator)
    r=plan();r['axes'][0]['target_up_mm']=.5;r['axes'][1]['target_up_mm']=.5
    coordinator.command({'action':'configure','recipe':r})
    assert [a.target_mm for a in coordinator.recipe.axes]==[.5,-.5]


def test_recorded_force_targets_use_the_controller_wire_frequency(coordinator):
    import struct
    c=coordinator;prepare(c)
    value=plan('force_cycle',duration=2);value['axes'][0]['frequency_hz']=.123456789
    c.command({'action':'configure','recipe':value})
    c.command({'action':'start','specimen':'wire precision'})
    actual=struct.unpack('<f',struct.pack('<f',.123456789))[0]
    assert c.recipe.axes[0].frequency_hz==actual
    assert c.logger.manifest['recipe']['axes'][0]['frequency_hz']==actual
    assert c.logger.manifest['requested_recipe']['axes'][0]['frequency_hz']==.123456789
    import math
    a=c.recipe.axes[0]
    expected=a.force_low_N+(a.force_high_N-a.force_low_N)*.5*(1-math.cos(2*math.pi*actual*(86400-a.ramp_s)))
    assert a.force_target(86400)==pytest.approx(expected,abs=1e-12)
    c.command({'action':'stop'});wait_for(lambda:c.logger.finalized)


def test_reference_setup_and_uncertainty_never_release_holding(coordinator):
    c = coordinator
    c.command({'action': 'machine_config', 'axes': [dict(steps_per_mm=100,
        minimum_mm=0, maximum_mm=30, max_speed_mm_s=5, acceleration_mm_s2=20)] * 2})
    c.command({'action': 'enable'})
    calls = []; original = c.device.command
    def tracked(op, *values):
        calls.append(op); return original(op, *values)
    c.device.command = tracked
    for axis in (1, 2):
        c.command({'action': 'confirm_axis_setup', 'axis': axis, 'confirmed': True,
            'positive_is_extension': True, 'scale_measured': True, 'extends': 'up', 'force_polarity': 0})
        c.command({'action': 'machine_zero', 'axis': axis, 'confirmed': True,
            'fully_retracted': True, 'specimen_released': True})
        c.command({'action': 'specimen_zero', 'axis': axis, 'confirmed': True, 'contact_confirmed': True})
        assert c.device.status['enabled']
    assert c.device.status['reference_mask'] == 3
    c.command({'action': 'invalidate_positions'})
    assert c.device.status['enabled'] and c.device.status['reference_mask'] == 0
    assert c.device.status['fault_mask'] and all(a['machine_zero'] is None for a in c.test_setup.snapshot()['axes'])
    assert not {Opcode.DISABLE, Opcode.MOVE, Opcode.JOG, Opcode.RUN_START}.intersection(calls)
