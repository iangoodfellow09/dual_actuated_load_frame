#include "Protocol.h"

#include <string.h>

namespace loadframe {

bool DeltaBatch::append(const uint8_t *sample, size_t length) {
    if (length != 39) return false;
    if (!packet.length) {
        packet.payload[0] = 1;
        memcpy(packet.payload + 1, sample, 39);
        packet.length = 40;
    } else {
        if (static_cast<size_t>(packet.length) + 12 > MAX_PAYLOAD_BYTES) return false;
        Reader current(sample, length), old(previous, 39);
        if (current.u32() != old.u32()) return false;
        if (current.u32() != static_cast<uint32_t>(old.u32() + 1)) return false;
        uint64_t timestamp = current.u64(), prior = old.u64();
        if (timestamp <= prior || timestamp - prior > 25500 || (timestamp - prior) % 100) return false;
        uint16_t a = current.u16(), b = current.u16(); old.u16(); old.u16();
        int8_t delta[4];
        for (uint8_t i=0; i<4; ++i) {
            int64_t change = static_cast<int64_t>(current.i32()) - old.i32();
            if (change < -128 || change > 127) return false;
            delta[i] = static_cast<int8_t>(change);
        }
        const uint8_t state = current.u8();
        const uint16_t quality = current.u16();
        Writer writer(packet.payload + packet.length, MAX_PAYLOAD_BYTES - packet.length);
        writer.u16(a); writer.u16(b);
        for (uint8_t i=0; i<4; ++i) writer.u8(static_cast<uint8_t>(delta[i]));
        writer.u8(static_cast<uint8_t>((timestamp - prior) / 100));
        writer.u8(state); writer.u16(quality);
        packet.length += writer.length;
        ++packet.payload[0];
    }
    memcpy(previous, sample, 39);
    return true;
}

uint8_t Reader::u8() {
    if (offset_ >= size_) { ok = false; return 0; }
    return data_[offset_++];
}

uint16_t Reader::u16() {
    uint16_t value = u8();
    return value | static_cast<uint16_t>(u8()) << 8;
}

uint32_t Reader::u32() {
    uint32_t value = u16();
    return value | static_cast<uint32_t>(u16()) << 16;
}

uint64_t Reader::u64() {
    uint64_t value = u32();
    return value | static_cast<uint64_t>(u32()) << 32;
}

float Reader::f32() {
    uint32_t bits = u32();
    float value;
    memcpy(&value, &bits, sizeof(value));
    return value;
}

void Writer::u8(uint8_t value) {
    if (length >= capacity_) { ok = false; return; }
    data_[length++] = value;
}

void Writer::u16(uint16_t value) { u8(value); u8(value >> 8); }
void Writer::u32(uint32_t value) { u16(value); u16(value >> 16); }
void Writer::u64(uint64_t value) { u32(value); u32(value >> 32); }

void Writer::f32(float value) {
    uint32_t bits;
    memcpy(&bits, &value, sizeof(bits));
    u32(bits);
}

void Writer::bytes(const uint8_t *data, size_t size) {
    for (size_t index = 0; index < size; ++index) u8(data[index]);
}

uint16_t crc16(const uint8_t *data, size_t length) {
    uint16_t crc = 0xffff;
    for (size_t index = 0; index < length; ++index) {
        // Algebraically identical CCITT-FALSE update, without eight branchy
        // bit iterations for every transmitted byte on the 16 MHz Mega.
        uint8_t x = static_cast<uint8_t>(crc >> 8) ^ data[index];
        x ^= x >> 4;
        crc = static_cast<uint16_t>((crc << 8) ^ (static_cast<uint16_t>(x) << 12)
            ^ (static_cast<uint16_t>(x) << 5) ^ x);
    }
    return crc;
}

size_t cobsEncode(const uint8_t *input, size_t length, uint8_t *output, size_t capacity) {
    if (capacity == 0) return 0;
    size_t write = 1, codeIndex = 0;
    uint8_t code = 1;
    for (size_t read = 0; read < length; ++read) {
        if (input[read] == 0) {
            output[codeIndex] = code;
            if (write >= capacity) return 0;
            codeIndex = write++;
            code = 1;
        } else {
            if (write >= capacity) return 0;
            output[write++] = input[read];
            if (++code == 0xff) {
                output[codeIndex] = code;
                if (write >= capacity) return 0;
                codeIndex = write++;
                code = 1;
            }
        }
    }
    output[codeIndex] = code;
    return write;
}

size_t cobsDecode(const uint8_t *input, size_t length, uint8_t *output, size_t capacity) {
    size_t read = 0, write = 0;
    if (!length) return 0;
    while (read < length) {
        uint8_t code = input[read++];
        if (!code || static_cast<size_t>(code - 1) > length - read) return 0;
        for (uint8_t index = 1; index < code; ++index) {
            if (write >= capacity || input[read] == 0) return 0;
            output[write++] = input[read++];
        }
        if (code != 0xff && read < length) {
            if (write >= capacity) return 0;
            output[write++] = 0;
        }
    }
    return write;
}

bool decodePacket(const uint8_t *decoded, size_t length, Packet &packet) {
    if (length < HEADER_BYTES + 2 || length > MAX_PACKET_BYTES) return false;
    Reader reader(decoded, length);
    if (reader.u8() != PROTOCOL_VERSION) return false;
    packet.type = reader.u8();
    packet.length = reader.u16();
    packet.session = reader.u32();
    packet.id = reader.u32();
    if (packet.length > MAX_PAYLOAD_BYTES || packet.length + HEADER_BYTES + 2 != length) return false;
    uint16_t expected = decoded[length - 2] | static_cast<uint16_t>(decoded[length - 1]) << 8;
    if (crc16(decoded, length - 2) != expected) return false;
    memcpy(packet.payload, decoded + HEADER_BYTES, packet.length);
    return true;
}

size_t encodePacket(const Packet &packet, uint8_t *wire, size_t capacity) {
    if (packet.length > MAX_PAYLOAD_BYTES || capacity < 2) return 0;
    uint8_t decoded[MAX_PACKET_BYTES];
    Writer writer(decoded, sizeof(decoded));
    writer.u8(PROTOCOL_VERSION);
    writer.u8(packet.type);
    writer.u16(packet.length);
    writer.u32(packet.session);
    writer.u32(packet.id);
    writer.bytes(packet.payload, packet.length);
    writer.u16(crc16(decoded, writer.length));
    if (!writer.ok) return 0;
    size_t length = cobsEncode(decoded, writer.length, wire, capacity - 1);
    if (length) wire[length++] = 0;
    return length;
}

}  // namespace loadframe
