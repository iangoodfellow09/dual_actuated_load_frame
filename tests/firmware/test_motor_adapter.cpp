// Exercise the production STEP ISR and GPIO adapter, not just ControllerCore.
#include <Arduino.h>
#include <cassert>
#include <array>
#include <iostream>
#include "Controller.h"
#include "MotorController.h"
#include "Safety.h"
#include "Config.h"

volatile uint8_t PINA = 0xff, PORTH = 0, PORTB = 0, TCCR3A = 0, TCCR3B = 0, TIFR3 = 0, TIMSK3 = 0;
volatile uint16_t TCNT3 = 0, OCR3A = 0;
std::array<uint8_t, 70> pinModes, pinLevels;
uint32_t emitted[2] = {};
void pinMode(uint8_t pin, uint8_t mode) { pinModes.at(pin) = mode; }
void digitalWrite(uint8_t pin, uint8_t level) { pinLevels.at(pin) = level; }
void delayMicroseconds(unsigned int microseconds) {
    assert(microseconds == loadframe::STEP_HIGH_US);
    if (PORTH & _BV(PH5)) ++emitted[0];
    if (PORTB & _BV(PB5)) ++emitted[1];
}
namespace loadframe {
ControllerCore controllerCore;
void servicePulseInterrupt();
}
using namespace loadframe;

static ErrorCode command(uint8_t opcode, uint8_t axis = 0, float distance = 0) {
    uint8_t data[64] = {}, result[178] = {};
    Writer body(data, sizeof(data)), reply(result, sizeof(result));
    if (opcode == SET_AXIS) {
        body.u8(axis); body.f32(1); body.f32(-25); body.f32(25);
        body.f32(5); body.f32(10); body.u8(0);
    } else if (opcode == REFERENCE) { body.u8(axis); body.f32(0); }
    else if (opcode == MOVE) { body.u8(axis); body.f32(distance); body.f32(5); }
    else if (opcode == HEARTBEAT) body.u8(1);
    Reader reader(data, body.length);
    return controllerCore.command(opcode, reader, reply, deviceTimeUs());
}

static void sample() {
    RawScan scan = {}; scan.timeUs = deviceTimeUs(); scan.raw[0] = scan.raw[1] = 512;
    controllerCore.acceptSample(scan);
}

static void advance(uint32_t ticks) {
    for (uint32_t i = 0; i < ticks; ++i) {
        servicePulseInterrupt();
        assert(!(PORTH & _BV(PH5)) && !(PORTB & _BV(PB5))); // pulse completed, pins low
        uint64_t now = deviceTimeUs();
        if (now % 1000 == 0) controllerCore.service(now, readActiveInterlocks());
        if (now % 10000 == 0) sample();
        if (now % 100000 == 0) assert(command(HEARTBEAT) == NO_ERROR);
    }
}

int main() {
    initializeSafety(); initializeMotors(); advance(20);
    for (uint8_t pin : {8, 9, 10, 11, 12, 13}) assert(pinModes[pin] == OUTPUT);
    assert(pinLevels[10] == HIGH && pinLevels[13] == HIGH);
    for (uint8_t axis = 1; axis <= 2; ++axis) {
        assert(command(SET_AXIS, axis) == NO_ERROR);
        assert(command(REFERENCE, axis) == NO_ERROR);
    }
    assert(command(ACQ_START) == NO_ERROR); sample();
    assert(command(ENABLE) == NO_ERROR);
    updateMotorEnables(); assert(pinLevels[10] == LOW && pinLevels[13] == LOW);
    for (uint8_t axis = 1; axis <= 2; ++axis) {
        assert(command(MOVE, axis, 20) == NO_ERROR);
        advance(120000);
        MotionSnapshot motion; controllerCore.snapshot(motion);
        assert(!controllerCore.faults() && controllerCore.state() == IDLE);
        assert(motion.position[axis - 1] == 20);
        assert(emitted[axis - 1] == 20);
    }
    // An unmonitored D22 must also stay ignored in the pulse ISR.
    PINA = 0xfe;
    assert(command(MOVE, 1, -20) == NO_ERROR); advance(120000);
    assert(!controllerCore.faults());
    // A real NO maximum contact closure must inhibit the next pulse.
    assert(command(MOVE, 1, 20) == NO_ERROR); advance(2000);
    MotionSnapshot before, after; controllerCore.snapshot(before);
    PINA &= ~_BV(2); advance(20); controllerCore.snapshot(after);
    assert(controllerCore.faults() & FAULT_AXIS1_MAX);
    assert(before.position[0] == after.position[0]);
    assert(command(DISABLE) == NO_ERROR);
    updateMotorEnables(); assert(pinLevels[10] == HIGH && pinLevels[13] == HIGH);
    // Re-coordinate a stationary vertical machine while ENA remains active.
    PINA = 0xff; advance(20);
    assert(command(RESET_FAULT) == NO_ERROR);
    assert(command(ENABLE) == NO_ERROR);
    assert(command(REFERENCE, 1, 0) == NO_ERROR);
    updateMotorEnables(); assert(pinLevels[10] == LOW && pinLevels[13] == LOW);
    assert(command(CLEAR_REFERENCES) == NO_ERROR);
    updateMotorEnables(); assert(pinLevels[10] == LOW && pinLevels[13] == LOW);
    assert(command(DISABLE) == NO_ERROR);
    // Exercise the actual extended clock through a low-word microsecond wrap.
    const uint64_t clockStart = deviceTimeUs();
    const uint64_t boundary = (clockStart | 0xffffffffULL) + 1;
    const uint32_t ticks = static_cast<uint32_t>((boundary - clockStart + PULSE_TICK_US - 1) / PULSE_TICK_US) + 1;
    for (uint32_t i=0; i<ticks; ++i) servicePulseInterrupt();
    assert(deviceTimeUs() == clockStart + static_cast<uint64_t>(ticks) * PULSE_TICK_US);
    std::cout << "Production motor ISR: open NO contacts permit exact 20-step moves; D22 ignored; closed limit stops pulses\n";
}
