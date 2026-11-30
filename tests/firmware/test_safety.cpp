#include <Arduino.h>
#include <array>
#include <cassert>
#include <iostream>
#include "Config.h"
#include "Safety.h"

volatile uint8_t PINA = 0xff;
std::array<uint8_t, 70> pinModes;
void pinMode(uint8_t pin, uint8_t mode) { pinModes.at(pin) = mode; }

int main() {
    using namespace loadframe;
    pinModes.fill(0xff);
    initializeSafety();
    assert(!MONITOR_ESTOP_AUXILIARY);
    assert(pinModes[ESTOP_PIN] == 0xff);
    for (uint8_t pin : {AXIS1_MIN_PIN, AXIS1_MAX_PIN, AXIS2_MIN_PIN, AXIS2_MAX_PIN})
        assert(pinModes[pin] == INPUT_PULLUP);
    // D22 can be HIGH or LOW; neither claims a state for the external power stop.
    PINA = 0xff; assert(readActiveInterlocks() == 0);
    PINA = 0xfe; assert(readActiveInterlocks() == 0);
    // Each installed NO travel contact closes to ground to trip its own input.
    for (uint8_t bit = 1; bit <= 4; ++bit) {
        PINA = 0xff & ~(1U << bit);
        assert(readActiveInterlocks() == (1U << bit));
        PINA = 0xff; assert(readActiveInterlocks() == 0);
    }
    std::cout << "Production GPIO: external power stop unmonitored, all four NO travel inputs verified\n";
}
