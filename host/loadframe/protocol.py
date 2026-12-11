"""Bounded, incremental implementation of load-frame COBS/CRC serial framing."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, IntFlag
import struct

VERSION = 1
MAX_DECODED = 192
HEADER = struct.Struct("<BBHII")
DATA = struct.Struct("<IIQHHiiiiBH")
CRC = struct.Struct("<H")
MAX_ENCODED = MAX_DECODED + 1


class MessageType(IntEnum):
    """Top-level packet types; payload layouts are defined by command opcode."""

    COMMAND = 1
    ACK = 2
    ERROR = 3
    DATA = 4
    EVENT = 5
    STATUS = 6
    DATA_BATCH = 7
    DATA_DELTA = 8


class Quality(IntFlag):
    """Stable per-scan quality flags shared with CSV and the operator interface."""

    CELL1_VALID = 1 << 0
    CELL2_VALID = 1 << 1
    CELL1_CLIPPED = 1 << 2
    CELL2_CLIPPED = 1 << 3
    REFERENCE1_VALID = 1 << 4
    REFERENCE2_VALID = 1 << 5
    CALIBRATION1_VALID = 1 << 6
    CALIBRATION2_VALID = 1 << 7
    OVERRUN = 1 << 8
    HOST_LOST = 1 << 9
    CALIBRATION1_OUT_OF_RANGE = 1 << 10
    CALIBRATION2_OUT_OF_RANGE = 1 << 11
    SIMULATED = 1 << 15


class Opcode(IntEnum):
    """Frozen command identifiers mirrored from firmware Protocol.h."""

    HELLO = 1
    CAPS = 2
    GET_STATE = 3
    HEARTBEAT = 4
    SET_AXIS = 10
    REFERENCE = 11
    ZERO = 12
    SET_CAL = 13
    SET_FORCE_LIMIT = 14
    SET_ACQ = 15
    SET_RECIPE = 16
    SET_TEST = 17
    CLEAR_REFERENCES = 18
    ENABLE = 20
    DISABLE = 21
    MOVE = 22
    JOG = 23
    JOG_STOP = 24
    TARE = 25
    ARM = 30
    RUN_START = 31
    RUN_STOP = 32
    STOP_ALL = 33
    RESET_FAULT = 34
    ACQ_START = 35
    ACQ_STOP = 36


class MachineState(IntEnum):
    """Device-owned states; operator workflow phases are reported separately."""

    DISARMED = 0
    IDLE = 1
    ARMED = 2
    RUNNING = 3
    STOPPING = 4
    FAULT = 5
    MANUAL = 6


class EventCode(IntEnum):
    """Asynchronous controller events."""

    RUN_STARTED = 1
    MOTION_STOPPED = 2
    ACQ_ENDED = 3
    FAULT = 4
    REFERENCE_SET = 5
    MANUAL_COMPLETED = 6


ACK = struct.Struct("<BBBH")
CAPS = struct.Struct("<BBBBHHHfIIIBB")
STATUS = struct.Struct("<QBHBBBBBBBBIIHfiiiiiiffIIIIIIIIQHH")
EVENT = struct.Struct("<BQIIBH")
COMMAND_STRUCTS = {
    Opcode.HEARTBEAT: struct.Struct("<B"),
    Opcode.SET_AXIS: struct.Struct("<BfffffB"),
    Opcode.REFERENCE: struct.Struct("<Bf"),
    Opcode.ZERO: struct.Struct("<B"),
    Opcode.SET_CAL: struct.Struct("<BIfffff"),
    Opcode.SET_FORCE_LIMIT: struct.Struct("<Bff"),
    Opcode.SET_ACQ: struct.Struct("<Hf"),
    Opcode.SET_RECIPE: struct.Struct("<IBffffffff"),
    Opcode.SET_TEST: struct.Struct("<IBB" + "ffffffffffffb" * 2),
    Opcode.MOVE: struct.Struct("<Bff"),
    Opcode.JOG: struct.Struct("<BbfH"),
    Opcode.JOG_STOP: struct.Struct("<B"),
    Opcode.TARE: struct.Struct("<B"),
    Opcode.ARM: struct.Struct("<I"),
}

STATUS_FIELDS = (
    "device_time_us", "state_code", "fault_mask", "enabled", "acq_active", "axis_config_mask",
    "reference_mask", "calibration_mask", "force_limit_mask", "wiring_confirmed", "interlock_active_mask",
    "run_token", "sample_seq", "rate_hz", "adc_reference_V", "position1_steps", "position2_steps",
    "target1_steps", "target2_steps", "display_zero1_steps", "display_zero2_steps", "steps_per_mm1",
    "steps_per_mm2", "calibration_id1", "calibration_id2", "scheduled_scans", "acquired_scans",
    "overrun_count", "rx_error_count", "tx_drop_count", "final_sample_seq", "final_acq_time_us", "raw1", "raw2",
)


def decode_status(payload: bytes) -> dict:
    """Decode the frozen status structure with a readable machine-state name."""
    if len(payload) != STATUS.size:
        raise ValueError(f"STATUS payload must contain {STATUS.size} bytes")
    result = dict(zip(STATUS_FIELDS, STATUS.unpack(payload)))
    result["state"] = MachineState(result["state_code"]).name
    return result


def decode_capabilities(payload: bytes) -> dict:
    """Decode the controller capability ACK extension."""
    if len(payload) != CAPS.size:
        raise ValueError("Invalid capability payload")
    fields = ("board_code", "adc_bits", "channels", "wiring_confirmed", "minimum_rate_hz", "maximum_rate_hz",
              "rate_hz", "adc_reference_V", "max_step_sps", "maximum_duration_ms", "feature_flags",
              "axis_config_mask", "calibration_mask")
    result = dict(zip(fields, CAPS.unpack(payload)))
    result["board"] = "Arduino Mega 2560" if result["board_code"] == 1 else "Unknown controller"
    result["limit_contact_type"] = "normally_open" if result["feature_flags"] & 0x80 else "normally_closed"
    result["emergency_stop_monitored"] = not bool(result["feature_flags"] & 0x100)
    result["emergency_stop_contact_type"] = "normally_closed" if result["emergency_stop_monitored"] else "external_power_cutoff"
    # Firmware v1 currently advertises a single qualified profile, not an arbitrary range.
    result["supported_rates_hz"] = ([rate for rate in (100, 200, 250, 500, 1000) if rate <= result["maximum_rate_hz"]] if result["feature_flags"] & 0x400 else [result["maximum_rate_hz"]])
    result["test_control_supported"] = bool(result["feature_flags"] & 0x200)
    result["held_setup_supported"] = bool(result["feature_flags"] & 0x800)
    result["maximum_motion_rate_hz"] = 250 if result["feature_flags"] & 0x1000 else result["maximum_rate_hz"]
    result["experimental_rates_hz"] = [rate for rate in result["supported_rates_hz"] if rate > 100]
    return result


def crc16(data: bytes) -> int:
    """Return CRC-16/CCITT-FALSE, including check vector 123456789 -> 0x29B1."""
    value = 0xFFFF
    for byte in data:
        value ^= byte << 8
        for _ in range(8):
            value = ((value << 1) ^ 0x1021) & 0xFFFF if value & 0x8000 else (value << 1) & 0xFFFF
    return value


def cobs_encode(data: bytes) -> bytes:
    """Encode one payload without its final zero delimiter."""
    out = bytearray([0])
    code_index, code = 0, 1
    for byte in data:
        if byte == 0:
            out[code_index] = code
            code_index = len(out)
            out.append(0)
            code = 1
        else:
            out.append(byte)
            code += 1
            if code == 0xFF:
                out[code_index] = code
                code_index = len(out)
                out.append(0)
                code = 1
    out[code_index] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes:
    """Decode one bounded COBS payload, rejecting internal zeros/truncation."""
    if not data or b"\0" in data:
        raise ValueError("Invalid COBS frame")
    out = bytearray()
    index = 0
    while index < len(data):
        code = data[index]
        index += 1
        end = index + code - 1
        if end > len(data):
            raise ValueError("Truncated COBS frame")
        out.extend(data[index:end])
        index = end
        if code != 0xFF and index < len(data):
            out.append(0)
    return bytes(out)


@dataclass(frozen=True)
class Packet:
    """Verified protocol envelope without framing/CRC bytes."""

    kind: MessageType
    session_id: int
    message_id: int
    payload: bytes = b""

    def encode(self) -> bytes:
        """Serialize one packet and terminate it with zero."""
        if len(self.payload) > MAX_DECODED - HEADER.size - CRC.size:
            raise ValueError("Payload exceeds protocol maximum")
        raw = HEADER.pack(VERSION, int(self.kind), len(self.payload), self.session_id, self.message_id) + self.payload
        return cobs_encode(raw + CRC.pack(crc16(raw))) + b"\0"

    @classmethod
    def decode(cls, encoded: bytes) -> "Packet":
        """Verify COBS, version, bounded length, CRC, and message type."""
        if len(encoded) > MAX_ENCODED:
            raise ValueError("Oversized packet")
        raw = cobs_decode(encoded)
        if not HEADER.size + CRC.size <= len(raw) <= MAX_DECODED:
            raise ValueError("Invalid packet length")
        version, kind, length, session, message = HEADER.unpack_from(raw)
        if version != VERSION:
            raise ValueError("Unsupported protocol version")
        if length != len(raw) - HEADER.size - CRC.size:
            raise ValueError("Payload length mismatch")
        if CRC.unpack_from(raw, len(raw) - CRC.size)[0] != crc16(raw[:-CRC.size]):
            raise ValueError("CRC mismatch")
        return cls(MessageType(kind), session, message, raw[HEADER.size:-CRC.size])


class StreamDecoder:
    """Persistent bounded parser accepting arbitrary serial read chunks."""

    def __init__(self) -> None:
        """Start with an empty frame and zero diagnostics."""
        self._buffer = bytearray()
        self._discard = False
        self.bad_frames = 0
        self.oversized_frames = 0

    def feed(self, chunk: bytes) -> list[Packet]:
        """Return complete valid packets and discard corrupt frames at delimiters."""
        packets = []
        for byte in chunk:
            if byte == 0:
                if self._buffer and not self._discard:
                    try:
                        packets.append(Packet.decode(bytes(self._buffer)))
                    except ValueError:
                        self.bad_frames += 1
                self._buffer.clear()
                self._discard = False
            elif not self._discard:
                self._buffer.append(byte)
                if len(self._buffer) > MAX_ENCODED:
                    self._buffer.clear()
                    self._discard = True
                    self.oversized_frames += 1
        return packets


@dataclass(frozen=True)
class Sample:
    """One actual two-channel scan and its device-time motion snapshot."""

    run_id: int
    sequence: int
    device_time_us: int
    raw1: int
    raw2: int
    position1_steps: int
    position2_steps: int
    target1_steps: int
    target2_steps: int
    state: int
    quality: int

    def payload(self) -> bytes:
        """Encode the fixed 39-byte sample payload."""
        return DATA.pack(*self.__dict__.values())

    @classmethod
    def from_payload(cls, payload: bytes) -> "Sample":
        """Decode an exact DATA payload; reject implicit truncation/extensions."""
        if len(payload) != DATA.size:
            raise ValueError("DATA payload must contain 39 bytes")
        return cls(*DATA.unpack(payload))


def decode_sample_packet(packet: Packet) -> list[Sample]:
    """Recover the original scans exactly; reject malformed compressed batches."""
    payload = packet.payload
    if packet.kind == MessageType.DATA:
        return [Sample.from_payload(payload)]
    if packet.kind == MessageType.DATA_BATCH:
        if not payload or len(payload) % DATA.size or len(payload) > 4 * DATA.size:
            raise ValueError("Invalid batched sample length")
        return [Sample.from_payload(payload[n:n + DATA.size]) for n in range(0, len(payload), DATA.size)]
    if packet.kind != MessageType.DATA_DELTA or len(payload) < 1 + DATA.size:
        raise ValueError("Invalid compressed scan packet")
    count = payload[0]
    delta = struct.Struct("<HHbbbbBBH")
    if not 1 <= count <= 12 or len(payload) != 1 + DATA.size + (count - 1) * delta.size:
        raise ValueError("Invalid compressed scan count or length")
    scans = [Sample.from_payload(payload[1:1 + DATA.size])]
    for offset in range(1 + DATA.size, len(payload), delta.size):
        raw1, raw2, p1, p2, t1, t2, ticks, state, quality = delta.unpack_from(payload, offset)
        if not ticks:
            raise ValueError("Compressed scan time must advance")
        old = scans[-1]
        positions = [old.position1_steps + p1, old.position2_steps + p2, old.target1_steps + t1, old.target2_steps + t2]
        if any(not -2147483648 <= value <= 2147483647 for value in positions):
            raise ValueError("Compressed scan position overflow")
        scans.append(Sample(old.run_id, (old.sequence + 1) & 0xFFFFFFFF, old.device_time_us + ticks * 100,
                            raw1, raw2, *positions, state, quality))
    return scans
