#pragma once

#include <stddef.h>
#include <stdint.h>

namespace loadframe {

constexpr uint8_t PROTOCOL_VERSION = 1;
constexpr size_t MAX_PACKET_BYTES = 192;
constexpr size_t HEADER_BYTES = 12;
constexpr size_t MAX_PAYLOAD_BYTES = MAX_PACKET_BYTES - HEADER_BYTES - 2;
constexpr size_t MAX_WIRE_BYTES = MAX_PACKET_BYTES + 2;

enum MessageType : uint8_t { COMMAND = 1, ACK = 2, ERROR = 3, DATA = 4, EVENT = 5, STATUS = 6, DATA_BATCH = 7, DATA_DELTA = 8 };
enum Opcode : uint8_t {
    HELLO = 1, GET_CAPABILITIES = 2, GET_STATE = 3, HEARTBEAT = 4,
    SET_AXIS = 10, REFERENCE = 11, ZERO = 12, SET_CALIBRATION = 13,
    SET_FORCE_LIMIT = 14, SET_ACQUISITION = 15, SET_RECIPE = 16, SET_TEST = 17, CLEAR_REFERENCES = 18,
    ENABLE = 20, DISABLE = 21, MOVE = 22, JOG = 23, JOG_STOP = 24, TARE = 25,
    ARM = 30, RUN_START = 31, RUN_STOP = 32, STOP_ALL = 33, RESET_FAULT = 34,
    ACQ_START = 35, ACQ_STOP = 36
};
enum ErrorCode : uint8_t {
    NO_ERROR = 0, BAD_LENGTH = 1, BAD_VALUE = 2, BAD_STATE = 3,
    NOT_READY = 4, LIMIT = 5, BAD_SESSION = 6, UNSUPPORTED = 7,
    ID_REUSE = 8, BUSY = 9
};
enum MachineState : uint8_t { DISARMED = 0, IDLE = 1, ARMED = 2, RUNNING = 3, STOPPING = 4, FAULT = 5, MANUAL = 6 };
enum EventCode : uint8_t { RUN_STARTED = 1, MOTION_STOPPED = 2, ACQUISITION_ENDED = 3, FAULT_LATCHED = 4, REFERENCE_SET = 5, MANUAL_COMPLETED = 6 };
enum FaultBits : uint16_t {
    FAULT_ESTOP = 1, FAULT_AXIS1_MIN = 2, FAULT_AXIS1_MAX = 4,
    FAULT_AXIS2_MIN = 8, FAULT_AXIS2_MAX = 16, FAULT_OVERFORCE = 32,
    FAULT_SENSOR = 64, FAULT_HOST_TIMEOUT = 128, FAULT_ACQ_OVERRUN = 256,
    FAULT_INTERNAL = 512, FAULT_CONFIGURATION = 1024,
    FAULT_FORCE_TRACKING = 4096, FAULT_FORCE_TRAVEL = 8192
};
enum QualityBits : uint16_t {
    VALID_CELL1 = 1, VALID_CELL2 = 2, CLIPPED_CELL1 = 4, CLIPPED_CELL2 = 8,
    REFERENCE1_VALID = 16, REFERENCE2_VALID = 32,
    CALIBRATION1_VALID = 64, CALIBRATION2_VALID = 128,
    ACQUISITION_OVERRUN = 256, HOST_LOST = 512,
    CALIBRATION1_OUT_OF_RANGE = 1024, CALIBRATION2_OUT_OF_RANGE = 2048
};

struct Packet {
    uint8_t type;
    uint32_t session;
    uint32_t id;
    uint16_t length;
    uint8_t payload[MAX_PAYLOAD_BYTES];
};

/** Lossless batches: one full 39-byte scan, then 12-byte bounded differences. */
struct DeltaBatch {
    Packet packet;
    uint8_t previous[39];
    DeltaBatch() : packet{}, previous{} {}
    uint8_t count() const { return packet.length ? packet.payload[0] : 0; }
    void clear() { packet.length = 0; }
    /** False means flush the current batch first; no input is consumed. */
    bool append(const uint8_t *sample, size_t length);
};

/** Fixed-buffer little-endian reader. Failed reads set ok false and return zero. */
class Reader {
public:
    Reader(const uint8_t *data, size_t size) : ok(true), data_(data), size_(size), offset_(0) {}
    uint8_t u8();
    int8_t i8() { return static_cast<int8_t>(u8()); }
    uint16_t u16();
    uint32_t u32();
    uint64_t u64();
    int32_t i32() { return static_cast<int32_t>(u32()); }
    float f32();
    bool finished() const { return ok && offset_ == size_; }
    bool ok;
private:
    const uint8_t *data_;
    size_t size_;
    size_t offset_;
};

/** Fixed-buffer little-endian writer; never writes beyond capacity. */
class Writer {
public:
    Writer(uint8_t *data, size_t capacity) : length(0), ok(true), data_(data), capacity_(capacity) {}
    void u8(uint8_t value);
    void u16(uint16_t value);
    void u32(uint32_t value);
    void u64(uint64_t value);
    void i32(int32_t value) { u32(static_cast<uint32_t>(value)); }
    void f32(float value);
    void bytes(const uint8_t *data, size_t size);
    size_t length;
    bool ok;
private:
    uint8_t *data_;
    size_t capacity_;
};

/** CRC-16/CCITT-FALSE, polynomial 0x1021, initial value 0xffff. */
uint16_t crc16(const uint8_t *data, size_t length);
/** COBS encode into a bounded buffer, excluding the zero delimiter. */
size_t cobsEncode(const uint8_t *input, size_t length, uint8_t *output, size_t capacity);
/** Decode one COBS frame, rejecting zero bytes, truncation, and overflow. */
size_t cobsDecode(const uint8_t *input, size_t length, uint8_t *output, size_t capacity);
/** Validate a complete decoded packet, including exact length/version/CRC. */
bool decodePacket(const uint8_t *decoded, size_t length, Packet &packet);
/** Encode a packet and append its zero delimiter. Returns zero on overflow. */
size_t encodePacket(const Packet &packet, uint8_t *wire, size_t capacity);

}  // namespace loadframe
