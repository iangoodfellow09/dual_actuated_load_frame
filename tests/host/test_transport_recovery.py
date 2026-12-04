"""A damaged query may recover; uncertain actuation must never be replayed."""
import pytest
from loadframe.device import ReplyTimeout, SerialDevice
from loadframe.errors import DeviceError
from loadframe.protocol import Opcode


def device_with_loss(losses):
    device=object.__new__(SerialDevice)
    device.query_retries=0;device.connected=True;device.error=None;device.status={'state':'DISARMED'}
    calls=[]
    def once(opcode,*values,reply_timeout):
        calls.append((opcode,values,reply_timeout))
        if len(calls)<=losses:raise ReplyTimeout('injected damaged request frame')
        return {'state':'DISARMED'}
    device._command_once=once
    return device,calls


@pytest.mark.parametrize('opcode',[Opcode.HEARTBEAT,Opcode.GET_STATE,Opcode.CAPS,Opcode.STOP_ALL,Opcode.RUN_STOP,Opcode.JOG_STOP,Opcode.ACQ_STOP])
def test_queries_and_stops_recover_before_heartbeat_deadline(opcode):
    device,calls=device_with_loss(1)
    assert device.command(opcode)['state']=='DISARMED'
    assert len(calls)==2 and device.query_retries==1 and device.connected
    assert all(timeout==.1 for _,_,timeout in calls)


@pytest.mark.parametrize('opcode',[Opcode.MOVE,Opcode.JOG,Opcode.ENABLE,Opcode.ARM,Opcode.RUN_START,Opcode.SET_TEST,Opcode.REFERENCE])
def test_motion_and_setup_timeouts_remain_uncertain_and_are_not_repeated(opcode):
    device,calls=device_with_loss(1)
    with pytest.raises(DeviceError,match='Do not repeat motion'):
        device.command(opcode)
    assert len(calls)==1 and device.query_retries==0
    assert not device.connected and device.status['uncertain']


def test_repeated_query_loss_marks_connection_unknown():
    device,calls=device_with_loss(20)
    with pytest.raises(DeviceError,match='uncertain'):
        device.command(Opcode.HEARTBEAT,1)
    assert len(calls)==3 and device.query_retries==2 and not device.connected
