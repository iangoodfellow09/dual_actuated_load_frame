#include <Arduino.h>
#include <string.h>
#include "Communication.h"
#include "Protocol.h"
#include "Config.h"
#include "Controller.h"
#include "MotorController.h"
#include "Acquisition.h"

namespace loadframe {
namespace {
struct WireFrame { uint16_t length; uint8_t bytes[MAX_WIRE_BYTES]; };
struct FrameQueue {
    WireFrame frames[3];
    uint8_t read = 0, write = 0, count = 0;
    bool available() const { return count < 3; }
    bool push(const Packet &packet) {
        if (!available()) return false;
        WireFrame &frame = frames[write];
        frame.length = encodePacket(packet, frame.bytes, sizeof(frame.bytes));
        if (!frame.length) return false;
        write = (write + 1) % 3;
        ++count;
        return true;
    }
    bool pop(WireFrame &frame) {
        if (!count) return false;
        frame = frames[read];
        read = (read + 1) % 3;
        --count;
        return true;
    }
};
struct CachedReply {
    bool valid;
    uint32_t id;
    uint16_t requestLength;
    uint8_t request[MAX_PAYLOAD_BYTES];
    Packet response;
};
FrameQueue priorityQueue, dataQueue;
WireFrame currentFrame;
uint16_t transmitOffset = 0;
bool transmitting = false;
uint8_t receiveWire[MAX_WIRE_BYTES], receiveDecoded[MAX_PACKET_BYTES];
uint16_t receiveLength = 0;
bool discardingFrame = false;
uint32_t sessionId = 0, lastRequestId = 0, asynchronousId = 0;
CachedReply replies[2] = {};
uint8_t nextReply = 0;
uint64_t lastStatusUs = 0;
DeltaBatch batch;

void cacheReply(const Packet &request, const Packet &response) {
    CachedReply &entry = replies[nextReply];
    entry.valid = true;
    entry.id = request.id;
    entry.requestLength = request.length;
    memcpy(entry.request, request.payload, request.length);
    entry.response = response;
    nextReply = (nextReply + 1) % 2;
}

void makeResponse(const Packet &request, ErrorCode error, Packet &response, const uint8_t *extra, uint16_t extraLength) {
    response.type = error == NO_ERROR ? ACK : ERROR;
    response.session = request.session;
    response.id = request.id;
    Writer writer(response.payload, sizeof(response.payload));
    uint8_t opcode = request.length ? request.payload[0] : 0;
    writer.u8(opcode);
    bool asynchronous = opcode == MOVE || opcode == JOG || opcode == RUN_START || opcode == RUN_STOP || opcode == ACQ_STOP;
    writer.u8(error ? static_cast<uint8_t>(error) : (asynchronous ? 1 : 0));
    writer.u8(controllerCore.state());
    writer.u16(controllerCore.faults());
    if (!error && extraLength) writer.bytes(extra, extraLength);
    response.length = writer.length;
}

void handleRequest(const Packet &request) {
    if (!priorityQueue.available()) return;
    Packet response;
    ErrorCode error = NO_ERROR;
    uint8_t opcode = request.length ? request.payload[0] : 0;
    if (request.type != COMMAND || !request.length || !request.id || !request.session) error = BAD_LENGTH;
    // STOP_ALL is intentionally accepted from an unbound/new session so a newly
    // opened operator interface can request a stop without taking over motion.
    bool emergency = opcode == STOP_ALL && error == NO_ERROR;
    if (!error && opcode == HELLO) {
        if (request.session != sessionId) {
            if (controllerCore.acquisitionActive() || controllerCore.state() == RUNNING
                || controllerCore.state() == ARMED || controllerCore.state() == MANUAL
                || controllerCore.state() == STOPPING) {
                controllerCore.latchFault(FAULT_HOST_TIMEOUT, deviceTimeUs());
                error = BUSY;
            } else {
                sessionId = request.session;
                lastRequestId = 0;
                for (uint8_t index = 0; index < 2; ++index) replies[index].valid = false;
            }
        }
    } else if (!error && !emergency && (!sessionId || request.session != sessionId)) error = BAD_SESSION;
    if (!error && !emergency && request.id <= lastRequestId) {
        for (uint8_t index = 0; index < 2; ++index) {
            CachedReply &entry = replies[index];
            if (entry.valid && entry.id == request.id) {
                if (entry.requestLength == request.length && !memcmp(entry.request, request.payload, request.length)) {
                    priorityQueue.push(entry.response);
                    return;
                }
                break;
            }
        }
        error = ID_REUSE;
    }
    uint8_t extra[MAX_PAYLOAD_BYTES - 5];
    Writer writer(extra, sizeof(extra));
    if (!error) {
        Reader reader(request.payload + 1, request.length - 1);
        error = controllerCore.command(opcode, reader, writer, deviceTimeUs());
        if (!error && opcode != HELLO && opcode != GET_CAPABILITIES && opcode != GET_STATE)
            writer.bytes(request.payload + 1, request.length - 1);
        if (!writer.ok) error = BAD_LENGTH;
    }
    makeResponse(request, error, response, extra, writer.length);
    priorityQueue.push(response);
    if (request.session == sessionId && request.id > lastRequestId) {
        lastRequestId = request.id;
        cacheReply(request, response);
    }
}

void serviceReceive() {
    uint8_t budget = 64;
    while (budget-- && Serial.available() > 0 && priorityQueue.available()) {
        uint8_t byte = Serial.read();
        if (!byte) {
            if (!discardingFrame && receiveLength) {
                size_t length = cobsDecode(receiveWire, receiveLength, receiveDecoded, sizeof(receiveDecoded));
                Packet request;
                if (length && decodePacket(receiveDecoded, length, request)) handleRequest(request);
                else controllerCore.reportRxError();
            }
            receiveLength = 0;
            discardingFrame = false;
        } else if (!discardingFrame) {
            if (receiveLength >= sizeof(receiveWire)) {
                controllerCore.reportRxError();
                discardingFrame = true;
                receiveLength = 0;
            } else receiveWire[receiveLength++] = byte;
        }
    }
}

void serviceEvents() {
    if (!sessionId || !priorityQueue.available()) return;
    DeviceEvent event;
    if (!controllerCore.popEvent(event)) return;
    Packet packet;
    packet.type = EVENT;
    packet.session = sessionId;
    packet.id = ++asynchronousId;
    Writer writer(packet.payload, sizeof(packet.payload));
    writer.u8(event.code);
    writer.u64(event.timeUs);
    writer.u32(event.runId);
    writer.u32(event.sequence);
    writer.u8(event.state);
    writer.u16(event.reason);
    if (event.code == RUN_STARTED) {
        writer.f32(event.startForceN[0]); writer.f32(event.startForceN[1]);
    }
    if (event.code == ACQUISITION_ENDED) {
        writer.u32(event.scheduled);
        writer.u32(event.acquired);
        writer.u32(event.overruns);
    }
    packet.length = writer.length;
    if (!priorityQueue.push(packet)) controllerCore.reportTxDrop(deviceTimeUs());
}

void flushBatch() {
    if (!batch.count()) return;
    batch.packet.type = DATA_DELTA;
    batch.packet.session = sessionId;
    batch.packet.id = ++asynchronousId;
    if (!dataQueue.push(batch.packet)) controllerCore.reportTxDrop(deviceTimeUs());
    batch.clear();
}

void serviceSamples() {
    if (!sessionId) return;
    // Safety consumes every acquired scan independently of UART capacity.
    // A full output queue must report a transport fault, not make fresh ADC
    // samples wait until the controller diagnoses them as stale.
    const bool batched = true;
    RawScan scan;
    if (!popAcquisitionScan(scan)) {
        if (batch.count() && !controllerCore.acquisitionRequested()) flushBatch();
        return;
    }
    uint16_t quality = controllerCore.acceptSample(scan);
    Packet packet;
    packet.type = DATA;
    packet.session = sessionId;
    packet.id = ++asynchronousId;
    Writer writer(packet.payload, sizeof(packet.payload));
    writer.u32(scan.runId); writer.u32(scan.sequence); writer.u64(scan.timeUs);
    writer.u16(scan.raw[0]); writer.u16(scan.raw[1]);
    writer.i32(scan.position[0]); writer.i32(scan.position[1]);
    writer.i32(scan.target[0]); writer.i32(scan.target[1]);
    writer.u8(scan.state); writer.u16(quality);
    packet.length = writer.length;
    if (batched) {
        if (!batch.append(packet.payload, packet.length)) {
            // A state/quality change, large move or discontinuity starts a new
            // full record. No field is approximated, omitted or averaged.
            flushBatch();
            if (!batch.append(packet.payload, packet.length)) {
                controllerCore.reportTxDrop(deviceTimeUs()); return;
            }
        }
        const uint8_t maximum = controllerCore.sampleRate() >= 500 ? 12 : controllerCore.sampleRate() >= 200 ? 4 : 2;
        if (batch.count() >= maximum) flushBatch();
    } else if (!dataQueue.push(packet)) controllerCore.reportTxDrop(deviceTimeUs());
}

void serviceStatus() {
    uint64_t now = deviceTimeUs();
    if (!sessionId || now - lastStatusUs < 1000000ULL || !priorityQueue.available()) return;
    Packet packet;
    packet.type = STATUS;
    packet.session = sessionId;
    packet.id = ++asynchronousId;
    Writer writer(packet.payload, sizeof(packet.payload));
    controllerCore.writeStatus(writer, now);
    packet.length = writer.length;
    priorityQueue.push(packet);
    lastStatusUs = now;
}

void serviceTransmit() {
    // Fill available UART space across frame boundaries. Returning after the
    // last few bytes of one frame left most of the TX ring empty while the
    // motion planner ran, despite ample physical serial bandwidth.
    uint8_t budget = 64;
    while (budget) {
        if (!transmitting) {
            if (!priorityQueue.pop(currentFrame) && !dataQueue.pop(currentFrame)) return;
            transmitOffset = 0;
            transmitting = true;
        }
        int space = Serial.availableForWrite();
        if (space <= 0) return;
        uint16_t remaining = currentFrame.length - transmitOffset;
        uint16_t count = remaining < static_cast<uint16_t>(space) ? remaining : static_cast<uint16_t>(space);
        if (count > budget) count = budget;
        Serial.write(currentFrame.bytes + transmitOffset, count);
        transmitOffset += count;
        budget -= count;
        if (transmitOffset == currentFrame.length) transmitting = false;
    }
}
}

void initializeCommunication() { Serial.begin(SERIAL_BAUD_RATE); }

void processSerialCommunication() {
    serviceTransmit();
    // Catch up a bounded producer ring before commands/planning inspect freshness.
    for (uint8_t n = 0; n < ADC_BUFFER_SCANS && acquisitionScanAvailable(); ++n) serviceSamples();
    serviceSamples();  // Also flush the last partial batch after acquisition ends.
    serviceReceive();
    serviceEvents();
    serviceStatus();
    serviceTransmit();
}
}
