"""Golden vectors and hostile framing exercise the actual device transport codec."""
import pytest
from loadframe.protocol import (Packet, MessageType, Sample, StreamDecoder, crc16,
                                cobs_encode, cobs_decode, MAX_ENCODED, DATA, CAPS, decode_capabilities)


@pytest.mark.parametrize('flags,contact_type', [(0x7f, 'normally_closed'), (0xff, 'normally_open'), (0x1ff, 'normally_open')])
def test_limit_contact_profile_preserves_legacy_capabilities(flags, contact_type):
    payload = CAPS.pack(1, 10, 2, 1, 100, 100, 100, 5, 5000, 86400000, flags, 0, 0)
    capabilities = decode_capabilities(payload)
    assert capabilities['limit_contact_type'] == contact_type
    assert capabilities['emergency_stop_monitored'] == (flags != 0x1ff)
    assert capabilities['emergency_stop_contact_type'] == ('external_power_cutoff' if flags == 0x1ff else 'normally_closed')


def test_crc_and_cobs_vectors():
    assert crc16(b"123456789") == 0x29B1
    for raw, encoded in [(b"", b"\x01"), (b"\0", b"\x01\x01"),
                         (b"ab\0cd", b"\x03ab\x03cd"), (bytes(range(192)), None)]:
        actual = cobs_encode(raw)
        if encoded is not None:
            assert actual == encoded
        assert cobs_decode(actual) == raw


def test_split_combined_corrupted_and_oversize_frames():
    packet = Packet(MessageType.COMMAND, 0x12345678, 7, b"\x01\0\xff")
    wire = packet.encode()
    decoder = StreamDecoder()
    assert decoder.feed(wire[:3]) == []
    assert decoder.feed(wire[3:] + wire) == [packet, packet]
    bad = bytearray(wire)
    bad[-3] ^= 1
    assert decoder.feed(bytes(bad) + b"x" * (MAX_ENCODED + 5) + b"\0" + wire) == [packet]
    assert decoder.bad_frames == 1
    assert decoder.oversized_frames == 1


def test_sample_64_bit_time_roundtrip_and_wire_budget():
    sample = Sample(23, 8_640_000, 86_400_000_000, 512, 600, -123, 200, 100, -500, 3, 0x8033)
    assert Sample.from_payload(sample.payload()) == sample
    assert DATA.size == 39
    assert len(Packet(MessageType.DATA, 13, 900, sample.payload()).encode()) == 55


@pytest.mark.parametrize("frame", [b"\0", b"\x04a", b"\x02\0", b"\x01" * 300])
def test_invalid_payload_rejected(frame):
    with pytest.raises(ValueError):
        Packet.decode(frame)
