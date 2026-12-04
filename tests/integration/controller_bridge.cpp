/** Native-only PTY fixture: executes the actual firmware Core and wire codec.
 *  No Arduino pins or real hardware are used. Not a replacement firmware driver.
 */
#include "ControllerCore.h"
#include "Protocol.h"
#include <chrono>
#include <cerrno>
#include <cstring>
#include <fcntl.h>
#include <poll.h>
#include <thread>
#include <unistd.h>

using namespace loadframe;
static ControllerCore core;
static uint32_t session = 0, asynchronousId = 0;
static DeltaBatch batch;

/** Send one actual firmware-coded frame across the test pseudo-terminal. */
static void sendPacket(Packet &packet) {
    uint8_t wire[MAX_WIRE_BYTES];
    size_t size = encodePacket(packet, wire, sizeof(wire)), offset = 0;
    while (offset < size) {
        ssize_t count = write(STDOUT_FILENO, wire + offset, size - offset);
        if (count > 0) offset += count;
        else if (errno == EAGAIN || errno == EWOULDBLOCK) {
            pollfd descriptor = {STDOUT_FILENO, POLLOUT, 0}; poll(&descriptor, 1, 100);
        } else _exit(0);
    }
}

/** Handle a real typed request through ControllerCore::command. */
static void request(const Packet &packet, uint64_t now) {
    if (packet.type != COMMAND || packet.length < 1) return;
    uint8_t opcode = packet.payload[0];
    if (opcode == HELLO) session = packet.session;
    uint8_t extra[MAX_PAYLOAD_BYTES - 5]; Writer body(extra, sizeof(extra));
    Reader input(packet.payload + 1, packet.length - 1);
    ErrorCode error = session == packet.session ? core.command(opcode, input, body, now) : BAD_SESSION;
    Packet response = {}; response.type = error == NO_ERROR ? ACK : ERROR;
    response.session = packet.session; response.id = packet.id;
    Writer writer(response.payload, sizeof(response.payload));
    writer.u8(opcode); writer.u8(error); writer.u8(core.state()); writer.u16(core.faults());
    if (error == NO_ERROR) writer.bytes(extra, body.length);
    response.length = writer.length; sendPacket(response);
}

/** Publish the same per-scan payload as the Mega adapter. */
static void sample(uint64_t now, uint32_t sequence) {
    RawScan scan = {}; MotionSnapshot motion; core.snapshot(motion);
    scan.sequence = sequence; scan.timeUs = now; scan.runId = core.runId();
    scan.raw[0] = scan.raw[1] = 512; scan.state = core.state();
    for (uint8_t index = 0; index < 2; ++index) {
        scan.position[index] = motion.position[index]; scan.target[index] = motion.target[index];
    }
    uint16_t quality = core.acceptSample(scan);
    Packet packet = {}; packet.type = DATA; packet.session = session; packet.id = ++asynchronousId;
    Writer writer(packet.payload, sizeof(packet.payload));
    writer.u32(scan.runId); writer.u32(scan.sequence); writer.u64(scan.timeUs);
    writer.u16(scan.raw[0]); writer.u16(scan.raw[1]);
    writer.i32(scan.position[0]); writer.i32(scan.position[1]);
    writer.i32(scan.target[0]); writer.i32(scan.target[1]);
    writer.u8(scan.state); writer.u16(quality); packet.length = writer.length;
    if(core.sampleRate()>=200){
        if(!batch.append(packet.payload,packet.length)){
            batch.packet.type=DATA_DELTA;batch.packet.session=session;batch.packet.id=++asynchronousId;
            sendPacket(batch.packet);batch.clear();
            if(!batch.append(packet.payload,packet.length))_exit(10);
        }
        if(batch.count()>=(core.sampleRate()>=500?8:4)){
            batch.packet.type=DATA_DELTA;batch.packet.session=session;batch.packet.id=++asynchronousId;
            sendPacket(batch.packet);batch.clear();
        }
    } else sendPacket(packet);
}

/** Relay asynchronous actual-Core events, including final sample counts. */
static void events() {
    DeviceEvent event;
    while (core.popEvent(event)) {
        Packet packet = {}; packet.type = EVENT; packet.session = session; packet.id = ++asynchronousId;
        Writer writer(packet.payload, sizeof(packet.payload));
        writer.u8(event.code); writer.u64(event.timeUs); writer.u32(event.runId);
        writer.u32(event.sequence); writer.u8(event.state); writer.u16(event.reason);
        if (event.code == RUN_STARTED) { writer.f32(event.startForceN[0]); writer.f32(event.startForceN[1]); }
        if (event.code == ACQUISITION_ENDED) {
            writer.u32(event.scheduled); writer.u32(event.acquired); writer.u32(event.overruns);
        }
        packet.length = writer.length; sendPacket(packet);
    }
}

/** Service deterministic virtual ticks while serial commands use the real clock. */
int main() {
    fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
    const auto epoch = std::chrono::steady_clock::now();
    uint64_t nextPulse = 0, nextService = 0, nextScan = 0;
    uint32_t sequence = 0; bool acquiring = false;
    uint8_t encoded[MAX_WIRE_BYTES], decoded[MAX_PACKET_BYTES]; size_t length = 0;
    for (;;) {
        uint64_t now = std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - epoch).count();
        while (nextPulse <= now) {
            core.pulseTick(0);  // Virtual NC contacts healthy; no physical I/O.
            if (nextPulse >= nextService) { core.service(nextPulse, 0); nextService = nextPulse + 1000; }
            if (core.acquisitionRequested() && !acquiring) { acquiring = true; sequence = 0; nextScan = nextPulse + 1000000 / core.sampleRate(); }
            if (!core.acquisitionRequested() && acquiring) {
                if(batch.count()){batch.packet.type=DATA_DELTA;batch.packet.session=session;batch.packet.id=++asynchronousId;sendPacket(batch.packet);batch.clear();}
                core.finishAcquisition(nextPulse, sequence, sequence, sequence, 0); acquiring = false;
            }
            if (acquiring && nextPulse >= nextScan) { sample(nextScan, ++sequence); nextScan += 1000000 / core.sampleRate(); }
            nextPulse += PULSE_TICK_US;
        }
        uint8_t bytes[512]; ssize_t count = read(STDIN_FILENO, bytes, sizeof(bytes));
        if (count == 0) return 0;
        if (count < 0 && errno != EAGAIN && errno != EWOULDBLOCK && errno != EINTR) return 0;
        for (ssize_t index = 0; index < count; ++index) {
            uint8_t byte = bytes[index];
            if (byte && length < sizeof(encoded)) encoded[length++] = byte;
            else if (!byte) {
                size_t size = cobsDecode(encoded, length, decoded, sizeof(decoded)); Packet packet = {};
                if (size && decodePacket(decoded, size, packet)) request(packet, now);
                length = 0;
            } else length = 0;
        }
        events();
        std::this_thread::sleep_for(std::chrono::microseconds(100));
    }
}
