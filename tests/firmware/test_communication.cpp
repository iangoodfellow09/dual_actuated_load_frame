// Executes production Communication.cpp against a deterministic fake UART.
#include <algorithm>
#include <cassert>
#include <functional>
#include <iostream>
#include <vector>
#include <deque>
#include "Arduino.h"
#include "Communication.h"
#include "Controller.h"
#include "Acquisition.h"

MockSerial Serial;
namespace loadframe {
ControllerCore controllerCore;
uint64_t mockTimeUs = 1000;
uint64_t deviceTimeUs() { return mockTimeUs; }
std::deque<RawScan> fakeScans;
bool acquisitionScanAvailable() { return !fakeScans.empty(); }
bool popAcquisitionScan(RawScan &scan) {
    if(fakeScans.empty())return false;
    scan=fakeScans.front();fakeScans.pop_front();return true;
}
}

using namespace loadframe;
constexpr uint32_t SESSION = 0x12345678;
std::vector<uint8_t> receiver;

std::vector<uint8_t> request(uint8_t opcode, uint32_t id, uint32_t session = SESSION,
                             std::function<void(Writer &)> fill = nullptr) {
    Packet packet = {}; packet.type = COMMAND; packet.session = session; packet.id = id;
    Writer body(packet.payload, sizeof(packet.payload)); body.u8(opcode);
    if (fill) fill(body);
    assert(body.ok); packet.length = body.length;
    uint8_t encoded[MAX_WIRE_BYTES]; size_t size = encodePacket(packet, encoded, sizeof(encoded));
    assert(size); return std::vector<uint8_t>(encoded, encoded + size);
}

void inject(const std::vector<uint8_t> &bytes) { Serial.receive.insert(Serial.receive.end(), bytes.begin(), bytes.end()); }

std::vector<Packet> pump(int turns = 30) {
    for (int i = 0; i < turns; ++i) processSerialCommunication();
    receiver.insert(receiver.end(), Serial.transmitted.begin(), Serial.transmitted.end());
    Serial.transmitted.clear(); std::vector<Packet> packets;
    while (true) {
        auto delimiter = std::find(receiver.begin(), receiver.end(), 0);
        if (delimiter == receiver.end()) break;
        size_t count = delimiter - receiver.begin();
        assert(count > 0 && count < MAX_WIRE_BYTES);
        uint8_t decoded[MAX_PACKET_BYTES];
        size_t size = cobsDecode(receiver.data(), count, decoded, sizeof(decoded));
        Packet packet;
        assert(size && decodePacket(decoded, size, packet)); // catches any frame interleaving
        packets.push_back(packet);
        receiver.erase(receiver.begin(), delimiter + 1);
    }
    return packets;
}

Packet response(const std::vector<Packet> &packets, uint32_t id) {
    for (const Packet &packet : packets)
        if ((packet.type == ACK || packet.type == ERROR) && packet.id == id) return packet;
    assert(false && "Expected reply missing"); return {};
}

Packet transact(uint8_t opcode, uint32_t id, std::function<void(Writer &)> fill = nullptr,
                uint32_t session = SESSION) {
    inject(request(opcode, id, session, fill)); return response(pump(), id);
}

void expect(const Packet &packet, uint8_t kind, uint8_t opcode, uint8_t result) {
    assert(packet.type == kind && packet.length >= 5);
    assert(packet.payload[0] == opcode && packet.payload[1] == result);
}

int main() {
    initializeCommunication();
    auto hello = request(HELLO, 1);
    for (size_t i = 0; i + 1 < hello.size(); ++i) {
        inject({hello[i]}); assert(pump(1).empty());
    }
    inject({0}); auto packets = pump(); auto hello_reply = response(packets, 1);
    expect(hello_reply, ACK, HELLO, 0); assert(hello_reply.length == 5 + 28);

    // Concatenated requests and one-byte writes must remain separate valid frames.
    Serial.writeCapacity = 1;
    inject(request(GET_STATE, 2)); inject(request(GET_CAPABILITIES, 3));
    packets = pump(250);
    auto state = response(packets, 2); expect(state, ACK, GET_STATE, 0); assert(state.length == 5 + 109);
    expect(response(packets, 3), ACK, GET_CAPABILITIES, 0);
    assert(receiver.empty()); Serial.writeCapacity = 64;

    // Oversized/noisy input is discarded only to its delimiter; next command works.
    std::vector<uint8_t> noise(MAX_WIRE_BYTES + 100, 0x7e); noise.push_back(0);
    inject(noise); inject(request(GET_STATE, 4)); packets = pump(80);
    expect(response(packets, 4), ACK, GET_STATE, 0);
    auto broken = request(GET_STATE, 5); broken[broken.size() - 3] ^= 0x20;
    inject(broken); assert(pump().empty());
    expect(transact(GET_STATE, 6), ACK, GET_STATE, 0);

    expect(transact(SET_AXIS, 7, [](Writer &w) {
        w.u8(1); w.f32(400); w.f32(-10); w.f32(10); w.f32(5); w.f32(20); w.u8(0);
    }), ACK, SET_AXIS, 0);
    expect(transact(REFERENCE, 8, [](Writer &w) { w.u8(1); w.f32(0); }), ACK, REFERENCE, 0);
    expect(transact(ENABLE, 9), ACK, ENABLE, 0);

    // Replaying a cached move returns the same accepted reply, not BUSY/reexecution.
    auto move = request(MOVE, 10, SESSION, [](Writer &w) { w.u8(1); w.f32(1); w.f32(1); });
    inject(move); auto first = response(pump(), 10); expect(first, ACK, MOVE, 1);
    MotionSnapshot motion; controllerCore.snapshot(motion); assert(motion.target[0] == 400);
    inject(move); auto duplicate = response(pump(), 10);
    assert(duplicate.type == first.type && duplicate.length == first.length
        && std::equal(first.payload, first.payload + first.length, duplicate.payload));
    expect(transact(MOVE, 10, [](Writer &w) { w.u8(1); w.f32(2); w.f32(1); }), ERROR, MOVE, ID_REUSE);
    controllerCore.snapshot(motion); assert(motion.target[0] == 400);

    expect(transact(GET_STATE, 11, nullptr, SESSION + 1), ERROR, GET_STATE, BAD_SESSION);
    expect(transact(STOP_ALL, 1, nullptr, SESSION + 1), ACK, STOP_ALL, 0);
    assert(controllerCore.state() == FAULT);
    expect(transact(GET_STATE, 2, nullptr, SESSION + 1), ERROR, GET_STATE, BAD_SESSION);
    expect(transact(RESET_FAULT, 11), ACK, RESET_FAULT, 0);

    // A new HELLO cannot take over active acquisition even when the motors are idle.
    expect(transact(ACQ_START, 12), ACK, ACQ_START, 0);
    expect(transact(HELLO, 1, nullptr, SESSION + 2), ERROR, HELLO, BUSY);
    assert(controllerCore.faults() & FAULT_HOST_TIMEOUT);
    expect(transact(GET_STATE, 13), ACK, GET_STATE, 0);

    // Real transmitter: no sample is averaged/dropped by a four-scan batch;
    // an incomplete final batch must still reach the host before finalization.
    controllerCore.finishAcquisition(mockTimeUs,0,0,0,0);
    expect(transact(RESET_FAULT,14),ACK,RESET_FAULT,0);
    expect(transact(DISABLE,15),ACK,DISABLE,0);
    expect(transact(SET_ACQUISITION,16,[](Writer &w){w.u16(500);w.f32(5);}),ACK,SET_ACQUISITION,0);
    expect(transact(ACQ_START,17),ACK,ACQ_START,0);
    for(uint32_t seq=1;seq<=13;++seq) {
        RawScan scan={};scan.sequence=seq;scan.timeUs=seq*2000;scan.raw[0]=500+seq;scan.raw[1]=600+seq;
        fakeScans.push_back(scan);
    }
    packets=pump(80);int batches=0;
    for(const auto &p:packets)if(p.type==DATA_DELTA){
        ++batches;assert(p.length==172);Reader r(p.payload,p.length);assert(r.u8()==12);
        r.u32();assert(r.u32()==1);assert(r.u64()==2000);assert(r.u16()==501);assert(r.u16()==601);
        for(int j=0;j<4;++j){assert(r.i32()==0);}r.u8();r.u16();
        for(uint32_t seq=2;seq<=12;++seq){
            assert(r.u16()==500+seq);assert(r.u16()==600+seq);
            for(int j=0;j<4;++j){assert(r.i8()==0);}assert(r.u8()==20);assert(r.u8()==0);assert(r.u16()==3);
        }
        assert(r.finished());
    }
    assert(batches==1);
    inject(request(ACQ_STOP,18));packets=pump(80);batches=0;
    expect(response(packets,18),ACK,ACQ_STOP,1);
    for(const auto &p:packets)if(p.type==DATA_DELTA){++batches;assert(p.length==40);Reader r(p.payload,p.length);assert(r.u8()==1);r.u32();assert(r.u32()==13);}
    assert(batches==1);

    // ADC safety/quality processing must not wait behind a blocked UART. This
    // previously left fresh scans queued until the controller saw a stale ADC.
    Serial.writeCapacity = 0;
    for (uint32_t seq=14; seq<=80; ++seq) {
        RawScan scan={};scan.sequence=seq;scan.timeUs=seq*2000;
        scan.raw[0]=500+seq;scan.raw[1]=600+seq;fakeScans.push_back(scan);
        pump(1);assert(fakeScans.empty());
    }
    uint8_t statusBytes[MAX_PAYLOAD_BYTES];Writer sw(statusBytes,sizeof(statusBytes));
    controllerCore.writeStatus(sw,80000);
    Reader raw(statusBytes+105,4);assert(raw.u16()==580 && raw.u16()==680);
    Serial.writeCapacity = 64;pump(200);

    std::cout << "Production UART fragmentation/framing, corruption recovery, duplicate IDs, sessions, and Stop All tests passed\n";
}
