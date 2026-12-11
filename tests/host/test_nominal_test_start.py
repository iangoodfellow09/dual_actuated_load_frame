"""Default conversion can operate tests without inventing measured calibration."""
import copy
import json
import time
import pytest
from loadframe.errors import ValidationError
from loadframe.loadcell_defaults import nominal_calibration
from loadframe.protocol import Opcode
from conftest import wait_for


def defaults(c):
    c.calibrations=[nominal_calibration(i,simulated=True) for i in (1,2)]
    wait_for(lambda:c.latest['cell1_force_N']>1)


def test_default_conversion_runs_and_records_unverified_provenance(coordinator):
    c=coordinator;defaults(c)
    c.command({'action':'configure','recipe':{'control_mode':'displacement_cycle','duration_s':1,
        'sync_mode':'in_phase','axes':[{'target_mm':.1,'frequency_hz':.2}]*2}})
    check=next(x for x in c.readiness() if x['code']=='calibration')
    assert check['ready'] and check['warning']
    c.command({'action':'start','specimen':'nominal defaults'})
    wait_for(lambda:c.logger.finalized)
    assert c.logger.manifest['status']=='complete'
    assert c.logger.manifest['force_conversion_sources']==['nominal','nominal']
    assert c.logger.manifest['calibration_ids']==[None,None]
    assert c.device.status['calibration_mask']==3 and c.device.status['force_limit_mask']==3
    assert all(not cal.ready and not cal.verification for cal in c.calibrations)
    snapshot=json.loads((c.logger.directory/'calibration_cell1.json').read_text())
    assert snapshot['source']=='nominal' and not snapshot['ready'] and snapshot['points']==[]


def test_default_conversion_keeps_local_force_stops(coordinator):
    c=coordinator;defaults(c)
    c.command({'action':'configure','recipe':{'control_mode':'displacement_cycle','duration_s':5,
        'sync_mode':'in_phase','axes':[{'target_mm':.1,'frequency_hz':.2}]*2}})
    c.command({'action':'start'})
    c.device.set_load(1,25) # synthetic voltage exceeds the separate 100 N nominal limit
    wait_for(lambda:c.device.status['fault_mask']&32)
    wait_for(lambda:c.logger.finalized)
    assert c.logger.manifest['status']=='incomplete'


def test_operator_confirmed_handoff_restores_references_without_motion(coordinator):
    from dataclasses import asdict
    c=coordinator;defaults(c)
    snapshot=c.test_setup.snapshot()
    checkpoint={'device_identity':c._adc_identity(c.device),'created_at':time.time(),
        'axes_config':[asdict(x) for x in c.configs], 'axes':copy.deepcopy(snapshot['axes']),
        'positions_steps':[0,0],'tares_N':list(c.tares_N),
        'profiles':[{'source':cal.source,'id':cal.calibration_id,'reference_V':cal.reference_V} for cal in c.calibrations]}
    c.command({'action':'disable'})
    with pytest.raises(ValidationError,match='operator must confirm'):
        c.command({'action':'restore_confirmed_positions','checkpoint':checkpoint})
    calls=[];original=c.device.command
    def tracked(op,*values):calls.append(op);return original(op,*values)
    c.device.command=tracked
    c.command({'action':'restore_confirmed_positions','checkpoint':checkpoint,'positions_unchanged_confirmed':True})
    assert c.device.status['reference_mask']==3
    assert all(a['machine_zero'] and a['specimen_zero'] for a in c.test_setup.snapshot()['axes'])
    assert not c.device.status['enabled']
    assert not {Opcode.MOVE,Opcode.JOG,Opcode.ENABLE,Opcode.RUN_START}.intersection(calls)


def test_nominal_profile_at_measured_reference_uploads_reachable_range(coordinator):
    c=coordinator
    c.command({'action':'set_adc_reference','reference_V':4.971,'setup_confirmed':True})
    c.calibrations=[nominal_calibration(i,c.device.capabilities['adc_reference_V'],simulated=True) for i in (1,2)]
    c._upload_calibration(1)
    assert c.device._cal_ranges[0][1]==pytest.approx(c.device.capabilities['adc_reference_V'])
