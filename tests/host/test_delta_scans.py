"""Compressed transport must round-trip the full scan schema without averaging."""
import struct
import pytest
from loadframe.protocol import MessageType,Packet,Sample,decode_sample_packet


def test_lossless_signed_differences_and_24_hour_timestamp_sequence_wrap():
    first=Sample(7,0xffffffff,86400000000,501,702,1000,-1000,1010,-1010,3,0xff)
    body=bytes([3])+first.payload()+struct.pack('<HHbbbbBBH',1,1023,7,-7,10,-10,20,5,0x123)+struct.pack('<HHbbbbBBH',1023,0,-128,127,0,0,19,0,0xf)
    p=Packet(MessageType.DATA_DELTA,1,1,body)
    scans=decode_sample_packet(Packet.decode(p.encode()[:-1]))
    assert scans==[first,Sample(7,0,86400002000,1,1023,1007,-1007,1020,-1020,5,0x123),
                   Sample(7,1,86400003900,1023,0,879,-880,1020,-1020,0,0xf)]


@pytest.mark.parametrize('body',[b'',bytes([0])+bytes(39),bytes([17])+bytes(39),bytes([2])+bytes(39),bytes([1])+bytes(40),bytes([2])+bytes(39)+bytes(12)])
def test_malformed_compressed_data_never_manufactures_a_valid_scan(body):
    with pytest.raises(ValueError):decode_sample_packet(Packet(MessageType.DATA_DELTA,1,1,body))
