// Hardware-independent tests of the same controller and codec compiled for Mega.
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <iostream>
#include <limits>
#include <vector>

// Test-only observation of bounded-phase math; behavior is exercised through
// public commands and timer services everywhere else.
#define private public
#include "ControllerCore.h"
#undef private
#include "Safety.h"

using namespace loadframe;

struct Fixture {
    ControllerCore core;
    uint64_t now = 1000;
    uint32_t sequence = 0;
    uint8_t interlocks = 0;
    uint16_t raw[2] = {512, 512};

    ErrorCode command(uint8_t op, std::function<void(Writer &)> fill = nullptr) {
        uint8_t body[178] = {}, reply[178] = {};
        Writer writer(body, sizeof(body));
        if (fill) fill(writer);
        assert(writer.ok);
        Reader reader(body, writer.length);
        Writer output(reply, sizeof(reply));
        return core.command(op, reader, output, now);
    }
    void axes() {
        for (uint8_t axis = 1; axis <= 2; ++axis) {
            assert(command(SET_AXIS, [axis](Writer &w) {
                w.u8(axis); w.f32(400); w.f32(-10); w.f32(10); w.f32(5); w.f32(20); w.u8(0);
            }) == NO_ERROR);
            assert(command(REFERENCE, [axis](Writer &w) { w.u8(axis); w.f32(0); }) == NO_ERROR);
        }
    }
    void calibrate(float limit = 100) {
        for (uint8_t channel = 1; channel <= 2; ++channel) {
            assert(command(SET_CALIBRATION, [channel](Writer &w) {
                w.u8(channel); w.u32(channel); w.f32(100); w.f32(-250); w.f32(.1f); w.f32(4.9f); w.f32(0);
            }) == NO_ERROR);
            assert(command(SET_FORCE_LIMIT, [channel, limit](Writer &w) { w.u8(channel); w.f32(-limit); w.f32(limit); }) == NO_ERROR);
        }
    }
    uint16_t sample() {
        RawScan scan = {};
        scan.sequence = ++sequence; scan.timeUs = now; scan.runId = core.runId();
        scan.raw[0] = raw[0]; scan.raw[1] = raw[1]; scan.state = core.state();
        MotionSnapshot snapshot; core.snapshot(snapshot);
        for (uint8_t index = 0; index < 2; ++index) { scan.position[index] = snapshot.position[index]; scan.target[index] = snapshot.target[index]; }
        return core.acceptSample(scan);
    }
    void ready() {
        core.service(now, 0); axes(); calibrate();
        assert(command(ACQ_START) == NO_ERROR); sample();
        assert(command(ENABLE) == NO_ERROR);
    }
    void advance(uint64_t duration, bool heartbeat = true, bool samples = true, bool planner = true) {
        for (uint64_t elapsed = 0; elapsed < duration; elapsed += PULSE_TICK_US) {
            now += PULSE_TICK_US;
            core.pulseTick(interlocks);
            if (planner && now % 1000 == 0) core.service(now, interlocks);
            if (heartbeat && now % 100000 == 0) assert(command(HEARTBEAT, [](Writer &w) { w.u8(1); }) == NO_ERROR);
            if (samples && core.acquisitionRequested() && now % 10000 == 0) sample();
        }
    }
    MotionSnapshot motion() const { MotionSnapshot out; core.snapshot(out); return out; }
    ErrorCode recipe(uint32_t duration = 1000, float center = 0, float amplitude = .2f, float frequency = .5f, float phase = 180) {
        return command(SET_RECIPE, [=](Writer &w) {
            w.u32(duration); w.u8(3);
            w.f32(center); w.f32(amplitude); w.f32(frequency); w.f32(0);
            w.f32(center); w.f32(amplitude); w.f32(frequency); w.f32(phase);
        });
    }
};

void codec_tests() {
    const char *check = "123456789";
    assert(crc16(reinterpret_cast<const uint8_t *>(check), 9) == 0x29b1);
    // Independent bitwise reference guards the faster production update.
    uint32_t random = 7;
    for (size_t count = 0; count <= MAX_PACKET_BYTES; ++count) {
        std::vector<uint8_t> input(count); uint16_t expected = 0xffff;
        for (auto &byte : input) {
            random = random * 1664525UL + 1013904223UL; byte = random >> 24;
            expected ^= static_cast<uint16_t>(byte) << 8;
            for (uint8_t bit=0; bit<8; ++bit) expected = expected & 0x8000
                ? static_cast<uint16_t>((expected << 1) ^ 0x1021) : static_cast<uint16_t>(expected << 1);
        }
        assert(crc16(input.data(), input.size()) == expected);
    }
    for (size_t size = 1; size <= MAX_PACKET_BYTES; ++size) {
        std::vector<uint8_t> raw(size), encoded(size + 4), decoded(size);
        for (size_t i = 0; i < size; ++i) raw[i] = static_cast<uint8_t>(i * 17 + size);
        size_t count = cobsEncode(raw.data(), size, encoded.data(), encoded.size());
        assert(count && cobsDecode(encoded.data(), count, decoded.data(), decoded.size()) == size);
        assert(decoded == raw);
    }
    Packet packet = {}; packet.type = DATA; packet.session = 0x12345678; packet.id = 42; packet.length = 39;
    for (size_t i = 0; i < packet.length; ++i) packet.payload[i] = static_cast<uint8_t>(i * 31);
    uint8_t wire[MAX_WIRE_BYTES], decoded[MAX_PACKET_BYTES];
    size_t count = encodePacket(packet, wire, sizeof(wire));
    assert(count == 55 && wire[count - 1] == 0);
    size_t size = cobsDecode(wire, count - 1, decoded, sizeof(decoded));
    Packet restored; assert(decodePacket(decoded, size, restored));
    assert(restored.type == DATA && restored.session == packet.session && restored.id == 42 && restored.length == 39);
    assert(!std::memcmp(restored.payload, packet.payload, packet.length));
    decoded[12] ^= 1; assert(!decodePacket(decoded, size, restored));
    assert(!cobsDecode(reinterpret_cast<const uint8_t *>("\3\1"), 2, decoded, sizeof(decoded)));
    uint8_t tiny[1]; Writer overflow(tiny, sizeof(tiny)); overflow.u32(123); assert(!overflow.ok && overflow.length == 1);
    Reader empty(nullptr, 0); empty.u32(); assert(!empty.ok);
    // Compression retains all raw fields. Large jumps/state changes force a
    // fresh complete record rather than truncating or inventing a difference.
    DeltaBatch batch;
    auto sample=[](uint32_t seq,uint64_t us,int32_t position,uint8_t state=0){
        std::array<uint8_t,39> bytes{};Writer w(bytes.data(),bytes.size());
        w.u32(7);w.u32(seq);w.u64(us);w.u16(501);w.u16(702);
        w.i32(position);w.i32(-position);w.i32(position+10);w.i32(-position-10);w.u8(state);w.u16(3);return bytes;
    };
    auto a=sample(0xffffffff,86400000000ULL,1000), b=sample(0,86400002000ULL,1007);
    assert(batch.append(a.data(),a.size())&&batch.append(b.data(),b.size()));
    assert(batch.count()==2&&batch.packet.length==52);
    Reader dr(batch.packet.payload+40,12);assert(dr.u16()==501&&dr.u16()==702);
    assert(dr.i8()==7&&dr.i8()==-7&&dr.i8()==7&&dr.i8()==-7&&dr.u8()==20&&dr.u8()==0&&dr.u16()==3&&dr.finished());
    auto jump=sample(1,86400004000ULL,9000);assert(!batch.append(jump.data(),jump.size()));
    assert(batch.count()==2);batch.clear();assert(batch.append(jump.data(),jump.size()));
    auto changed=sample(2,86400006000ULL,9001,3);assert(batch.append(changed.data(),changed.size()));
}

void state_and_input_tests() {
    Fixture f;
    assert(f.command(ENABLE) == NOT_READY);
    f.axes();
    assert(f.command(MOVE, [](Writer &w) { w.u8(1); w.f32(1); w.f32(1); }) == BAD_STATE);
    assert(f.command(SET_ACQUISITION, [](Writer &w) { w.u16(400); w.f32(5); }) == UNSUPPORTED);
    assert(f.command(SET_AXIS, [](Writer &w) { w.u8(1); w.f32(std::numeric_limits<float>::quiet_NaN()); }) == BAD_LENGTH);
    assert(f.command(SET_AXIS, [](Writer &w) {
        w.u8(1); w.f32(std::numeric_limits<float>::quiet_NaN());
        w.f32(-10); w.f32(10); w.f32(5); w.f32(20); w.u8(0);
    }) == BAD_VALUE);
    assert(f.command(SET_RECIPE, [](Writer &w) {
        w.u32(1000); w.u8(1);
        w.f32(0); w.f32(.2f); w.f32(.5f); w.f32(0);
        w.f32(0); w.f32(.2f); w.f32(std::numeric_limits<float>::quiet_NaN()); w.f32(0);
    }) == BAD_VALUE);
    assert(f.command(SET_RECIPE, [](Writer &w) { w.u32(999); w.u8(3); for (int i = 0; i < 8; ++i) w.f32(.1f); }) == BAD_VALUE);
    assert(f.recipe(86400001) == BAD_VALUE);
    assert(f.recipe(1000, 9.9f, 1) == BAD_VALUE);
    assert(f.recipe(1000, 0, 1, 5) == BAD_VALUE);
    assert(f.recipe(86400000, 0, .2f, .5f) == NO_ERROR);
    f.calibrate(); assert(f.command(ENABLE) == NO_ERROR);
    assert(f.command(ARM, [](Writer &w) { w.u32(1); }) == NOT_READY);
    assert(f.command(ACQ_START) == NO_ERROR); f.sample();
    assert(f.command(ARM, [](Writer &w) { w.u32(1); }) == NO_ERROR);
    assert(f.command(ACQ_START) == BUSY);
    assert(f.command(ZERO, [](Writer &w) { w.u8(0); }) == BAD_STATE);
    assert(f.command(RUN_START) == NO_ERROR);
    f.advance(150000);
    assert(f.core.state() == RUNNING && !f.core.faults());
    assert(f.command(SET_RECIPE, [](Writer &w) { w.u32(1000); }) == BAD_LENGTH);
    assert(f.command(RUN_STOP) == NO_ERROR); f.advance(1000000);
    assert(f.core.state() == IDLE && !f.core.faults());
    assert(f.command(STOP_ALL) == NO_ERROR && f.core.state() == FAULT);
    auto before = f.motion(); f.advance(100000); auto after = f.motion();
    assert(before.position[0] == after.position[0] && before.position[1] == after.position[1]);
    assert(f.command(RUN_START) == BAD_STATE);
    assert(f.command(RESET_FAULT) == NO_ERROR && f.core.state() == IDLE);
    assert(f.command(DISABLE) == NO_ERROR);
    uint8_t state[178]; Writer status(state, sizeof(state)); f.core.writeStatus(status, f.now);
    assert(state[14] == 0); // removing holding torque invalidates physical reference
    assert(f.command(ENABLE) == NO_ERROR);
    assert(f.command(MOVE, [](Writer &w) { w.u8(1); w.f32(.1f); w.f32(1); }) == NOT_READY);
}

void jog_zero_and_protection_tests() {
    Fixture f; f.ready();
    assert(f.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(1); w.u16(100); }) == NO_ERROR);
    f.advance(80000); auto moving = f.motion();
    assert(moving.position[0] > 0 && moving.position[1] == 0);
    assert(f.command(ZERO, [](Writer &w) { w.u8(1); }) == BAD_STATE);
    f.advance(100000); auto stopped = f.motion(); f.advance(100000);
    assert(f.motion().position[0] == stopped.position[0] && f.core.state() == IDLE);
    assert(f.command(ZERO, [](Writer &w) { w.u8(1); }) == NO_ERROR);
    assert(f.core.displayZero(0) == stopped.position[0] && f.motion().position[0] == stopped.position[0]);
    assert(f.command(MOVE, [](Writer &w) { w.u8(1); w.f32(20); w.f32(1); }) == LIMIT);
    assert(f.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(2); w.u16(250); }) == NO_ERROR);
    f.advance(20000); f.interlocks = FAULT_AXIS1_MAX;
    auto at_limit = f.motion(); f.core.pulseTick(f.interlocks); f.core.service(f.now, f.interlocks);
    assert(f.core.faults() & FAULT_AXIS1_MAX);
    assert(f.motion().position[0] == at_limit.position[0]);
    f.interlocks = FAULT_ESTOP; f.core.service(f.now, f.interlocks);
    assert(f.command(RESET_FAULT) == NOT_READY);
    f.interlocks = 0; f.core.service(f.now, 0); assert(f.command(RESET_FAULT) == NO_ERROR);
    assert(f.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(1); w.u16(100); }) == NOT_READY);
}

void watchdog_and_force_tests() {
    Fixture f; f.ready();
    assert(f.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(1); w.u16(250); }) == NO_ERROR);
    f.advance(30000);
    f.advance(60000, false, false, false);
    auto inhibited = f.motion(); f.advance(10000, false, false, false);
    assert(f.motion().position[0] == inhibited.position[0]);
    f.core.service(f.now, 0); assert(f.core.faults() & FAULT_INTERNAL);

    Fixture stale; stale.ready();
    assert(stale.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(1); w.u16(250); }) == NO_ERROR);
    stale.advance(60000, true, false);
    assert(stale.core.faults() & FAULT_SENSOR);

    Fixture force; force.ready();
    assert(force.command(SET_FORCE_LIMIT, [](Writer &w) { w.u8(1); w.f32(-10); w.f32(10); }) == NO_ERROR);
    force.raw[0] = 525; force.sample();
    assert(force.command(TARE, [](Writer &w) { w.u8(1); }) == NO_ERROR);
    assert(force.command(JOG, [](Writer &w) { w.u8(1); w.u8(1); w.f32(1); w.u16(250); }) == NO_ERROR);
    force.raw[0] = 540; force.sample();
    assert(force.core.faults() & FAULT_OVERFORCE); // untared force exceeds 10 N

    Fixture overflow; overflow.ready(); overflow.core.acquisitionOverrun(1, overflow.now);
    assert(overflow.core.faults() & FAULT_ACQ_OVERRUN);
    assert(!overflow.core.acquisitionRequested());
}

void pulse_spacing_and_rounding_tests() {
    Fixture f; f.ready();
    f.core.setTarget(0, 1000); f.core.setVelocity(0, 5000);
    int last = -1, pulses = 0;
    const int ticks = PULSE_TIMER_HZ * 45 / 1000; // Stay inside the 50 ms planner lease.
    for (int tick = 0; tick < ticks; ++tick) {
        PulseOutput output = f.core.pulseTick(0);
        assert(!(output.steps & 2));
        if (output.steps & 1) {
            if (last >= 0) assert(tick - last >= static_cast<int>(PULSE_TIMER_HZ / MAX_STEP_SPS));
            last = tick; ++pulses;
        }
    }
    int expected = ticks * MAX_STEP_SPS / PULSE_TIMER_HZ;
    assert(pulses >= expected - 5 && pulses <= expected && f.motion().position[0] == pulses);
    f.core.setTarget(0, -1000); f.core.setVelocity(0, -5000);
    auto direction_change = f.core.pulseTick(0);
    assert(!(direction_change.steps & 1) && !(direction_change.direction & 1));

    Fixture fractional;
    assert(fractional.command(SET_AXIS, [](Writer &w) {
        w.u8(1); w.f32(400); w.f32(-.999f); w.f32(.999f); w.f32(5); w.f32(20); w.u8(0);
    }) == NO_ERROR);
    assert(fractional.command(REFERENCE, [](Writer &w) { w.u8(1); w.f32(0); }) == NO_ERROR);
    assert(fractional.command(SET_RECIPE, [](Writer &w) {
        w.u32(1000); w.u8(1);
        w.f32(0); w.f32(.999f); w.f32(.1f); w.f32(90);
        w.f32(0); w.f32(0); w.f32(.1f); w.f32(0);
    }) == NO_ERROR);
    assert(fractional.core.trajectoryTarget(0, 0) == 399);
    assert(fractional.core.trajectoryTarget(0, 5000000) == -399);
    assert(fractional.command(ENABLE) == NO_ERROR);
    // Even a corrupted out-of-bounds target is blocked before the first bad pulse.
    fractional.core.pulse_[0].position = 399;
    fractional.core.setTarget(0, 400); fractional.core.setVelocity(0, 5000);
    auto blocked = fractional.core.pulseTick(0);
    assert(!blocked.steps && fractional.motion().position[0] == 399);
    fractional.core.service(fractional.now, 0);
    assert(fractional.core.faults() & FAULT_CONFIGURATION);
}

void long_run_and_schema_tests() {
    Fixture f; f.ready(); assert(f.recipe(86400000, 1, .2f, .1234567f, 270) == NO_ERROR);
    for (uint64_t time : {0ULL, 4294967295ULL, 4294967296ULL, 86399999000ULL, 86400000000ULL}) {
        for (uint8_t index = 0; index < 2; ++index) {
            double frequency = static_cast<double>(f.core.recipe_.axes[index].frequencyHz);
            double phase = index ? .75 : 0;
            double angle = std::fmod(time / 1e6 * frequency + phase, 1.0) * 2 * std::acos(-1.0);
            int32_t expected = static_cast<int32_t>(std::lround((1 + .2 * std::sin(angle)) * 400));
            assert(std::abs(f.core.trajectoryTarget(index, time) - expected) <= 1);
        }
    }
    uint8_t bytes[178]; Writer status(bytes, sizeof(bytes));
    f.core.writeStatus(status, 86400000000ULL); assert(status.ok && status.length == 109);
    Reader read(bytes, status.length); assert(read.u64() == 86400000000ULL);
    Writer caps(bytes, sizeof(bytes)); f.core.writeCapabilities(caps); assert(caps.ok && caps.length == 28);
    assert(f.core.referenceVoltage() == 5 && f.core.sampleRate() == 100);
    f.core.finishAcquisition(86400000000ULL, 8640000, 8640000, 8640000, 0);
    DeviceEvent event; bool final = false;
    while (f.core.popEvent(event)) if (event.code == ACQUISITION_ENDED) {
        assert(event.sequence == 8640000 && event.acquired == 8640000 && event.timeUs == 86400000000ULL); final = true;
    }
    assert(final);
}

void physical_contact_polarity_tests() {
    // Released stop: LOW. Untriggered NO travel switches: HIGH.
    assert(INTERLOCK_NC_MASK == 0x01);
    assert(interlocksFromPinLevels(0x1e, INTERLOCK_NC_MASK) == 0);
    // Missing/open stop remains a real fault even with inactive NO limits.
    assert(interlocksFromPinLevels(0x1f, INTERLOCK_NC_MASK) == 1);
    for (uint8_t bit = 1; bit <= 4; ++bit) {
        uint8_t closedLimit = 0x1e & ~(1U << bit);
        assert(interlocksFromPinLevels(closedLimit, INTERLOCK_NC_MASK) == (1U << bit));
    }
    // The same normalizer also supports the earlier all-NC wiring profile.
    assert(interlocksFromPinLevels(0, 0x1f) == 0);
    assert(interlocksFromPinLevels(0x1f, 0x1f) == 0x1f);
}

ErrorCode guidedRecipe(Fixture &f, uint8_t mode, float target=.5f, float high=10,
                       float gain=.01f, float speed=.1f, float tolerance=10,
                       int8_t polarity=1, float bound=1) {
    return f.command(SET_TEST, [=](Writer &w) {
        w.u32(5000); w.u8(3); w.u8(mode);
        for (uint8_t i=0;i<2;++i) {
            w.f32(0); w.f32(target); w.f32(.2f); w.f32(i?180:0);
            w.f32(.5f); w.f32(0); w.f32(high); w.f32(gain); w.f32(speed);
            w.f32(-bound); w.f32(bound); w.f32(tolerance); w.u8(static_cast<uint8_t>(polarity));
        }
    });
}

void guided_test_and_force_feedback_tests() {
    for (uint16_t rate : {100,200,250,500}) {
        Fixture f;
        assert(f.command(SET_ACQUISITION,[=](Writer &w){w.u16(rate);w.f32(5);})==NO_ERROR);
        assert(f.core.sampleRate()==rate);
    }
    for (uint8_t mode : {1,2}) {
        Fixture f;f.ready();
        assert(guidedRecipe(f,mode,.1f)==NO_ERROR);
        assert(f.core.trajectoryTarget(0,0)==0 && f.core.trajectoryTarget(1,0)==0);
        assert(f.core.trajectoryVelocity(0,0)==0);
        assert(f.core.trajectoryTarget(1,1000000)==0); // axis 2 waits 2.5 seconds
        if(mode==2) assert(f.core.trajectoryTarget(0,500000)==40);
        else assert(f.core.trajectoryTarget(0,2500000)==40);
    }
    // No wrap or loss of millisecond phase resolution at 24 hours.
    { Fixture f;f.ready();assert(guidedRecipe(f,1)==NO_ERROR);
      for(uint64_t us : {4294967296ULL,86399997000ULL,86400000000ULL}) {
        double angle=2*std::acos(-1.0)*std::fmod(us*1e-6*static_cast<double>(f.core.recipe_.axes[0].frequencyHz),1.0);
        assert(std::abs(f.core.trajectoryTarget(0,us)-std::lround(200*.5*(1-std::cos(angle))))<=1);
      }
    }
    for(int8_t polarity : {-1,1}) {
        Fixture f;f.ready();assert(guidedRecipe(f,3,.5f,10,.1f,.1f,20,polarity)==NO_ERROR);
        assert(f.command(ARM,[](Writer &w){w.u32(91);})==NO_ERROR);
        assert(f.command(RUN_START)==NO_ERROR);
        f.advance(1200000);
        assert(!f.core.faults());
        assert(f.motion().position[0]*polarity>0); // local measured error drives the observed polarity
        assert(f.core.forceTarget(1,1200000)==0); // delayed second cycle holds the lower load target
        f.raw[0]=1000;f.sample();assert(f.core.faults()&FAULT_OVERFORCE); // raw protection bypasses smoothing
    }
    { Fixture f;f.ready();assert(guidedRecipe(f,3,.5f,50,.1f,.05f,.01f)==NO_ERROR);
      assert(f.command(ARM,[](Writer &w){w.u32(92);})==NO_ERROR);assert(f.command(RUN_START)==NO_ERROR);
      f.advance(3500000);assert(f.core.faults()&FAULT_FORCE_TRACKING);
    }
    { Fixture f;f.ready();assert(guidedRecipe(f,3,.5f,50,1,.5f,100,1,.01f)==NO_ERROR);
      assert(f.command(ARM,[](Writer &w){w.u32(93);})==NO_ERROR);assert(f.command(RUN_START)==NO_ERROR);
      f.advance(1500000);assert(f.core.faults()&FAULT_FORCE_TRAVEL);
    }
    { Fixture f;f.ready();assert(guidedRecipe(f,3,.5f,100)==BAD_VALUE); // independent stop limit is 100 N
      assert(guidedRecipe(f,3,.5f,10,.1f,.1f,10,0)==BAD_VALUE);
      assert(guidedRecipe(f,3,.5f,10,.1f,.1f,10,1,20)==BAD_VALUE);
    }
}

void bounded_phase_precision_tests() {
    Fixture f; f.ready(); assert(f.recipe(86400000, 0, .001f, .1f) == NO_ERROR);
    uint64_t stamp = 0;
    for (float frequency : {.001f, .1234567f, .5f, 3.1415927f, 10.0f}) {
        auto &a = f.core.recipe_.axes[0]; a.frequencyHz = frequency;
        a.frequencyQ32 = static_cast<uint64_t>(std::llround(static_cast<double>(frequency) * 4294967296.0));
        a.initialPhaseQ32 = 0xc0000000;
        for (int n = 0; n < 2000; ++n) {
            stamp = (stamp * 1664525ULL + 1013904223ULL) % 86400000001ULL;
            // Compare against the original exact Q32 arithmetic, including
            // its frequency quantization, rather than an unquantized sine.
            const uint32_t q32 = static_cast<uint32_t>((stamp / 1000000ULL) * a.frequencyQ32)
                + static_cast<uint32_t>(((stamp % 1000000ULL) * a.frequencyQ32) / 1000000ULL)
                + a.initialPhaseQ32;
            const double expected = q32 / 4294967296.0 * 2 * std::acos(-1.0);
            const double actual = f.core.phaseRadians(0, stamp);
            assert(std::abs(std::sin(actual) - std::sin(expected)) < .00002);
            assert(std::abs(std::cos(actual) - std::cos(expected)) < .00002);
        }
    }
}

int main() {
    { Fixture f; f.ready();
      assert(f.command(ACQ_STOP) == NO_ERROR);
      f.core.finishAcquisition(f.now,0,0,0,0);
      assert(f.command(SET_ACQUISITION,[](Writer &w){w.u16(500);w.f32(5);}) == NO_ERROR);
      assert(f.recipe() == NO_ERROR);assert(f.command(ACQ_START)==NO_ERROR);f.sample();
      assert(f.command(ARM,[](Writer &w){w.u32(1);}) == UNSUPPORTED);
      assert(f.command(MOVE,[](Writer &w){w.u8(1);w.f32(.1f);w.f32(1);}) == UNSUPPORTED);
      assert(f.core.enabled() && !f.core.faults());
    }
    bounded_phase_precision_tests();
    guided_test_and_force_feedback_tests();
    physical_contact_polarity_tests();
    codec_tests(); state_and_input_tests(); jog_zero_and_protection_tests();
    watchdog_and_force_tests(); pulse_spacing_and_rounding_tests(); long_run_and_schema_tests();
    std::cout << "Firmware codec, state, jog/zero, interlock, watchdog, force, and 24-hour phase/schema tests passed\n";
}
