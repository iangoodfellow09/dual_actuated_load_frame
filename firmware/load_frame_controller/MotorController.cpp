#include <Arduino.h>
#include <avr/interrupt.h>
#include <util/atomic.h>
#include "MotorController.h"
#include "Controller.h"
#include "Config.h"
#include "Safety.h"

#if !defined(__AVR_ATmega2560__)
#error "This firmware profile targets Arduino Mega 2560; validate pins/timers before porting."
#endif

namespace loadframe {
static volatile uint32_t clockLow = 0;
static volatile uint32_t clockHigh = 0;

uint64_t deviceTimeUsFromISR() {
    return (static_cast<uint64_t>(clockHigh) << 32) | clockLow;
}

uint64_t deviceTimeUs() {
    uint64_t time;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { time = deviceTimeUsFromISR(); }
    return time;
}

void initializeMotors() {
    for (uint8_t index = 0; index < 2; ++index) {
        // Establish inactive enable before changing the pin to OUTPUT.
        digitalWrite(MOTOR_ENABLE_PINS[index], HIGH);
        pinMode(MOTOR_ENABLE_PINS[index], OUTPUT);
        digitalWrite(MOTOR_STEP_PINS[index], LOW);
        pinMode(MOTOR_STEP_PINS[index], OUTPUT);
        digitalWrite(MOTOR_DIR_PINS[index], LOW);
        pinMode(MOTOR_DIR_PINS[index], OUTPUT);
    }
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        TCCR3A = 0;
        TCCR3B = 0;
        TCNT3 = 0;
        OCR3A = F_CPU / 8UL / PULSE_TIMER_HZ - 1;
        TIFR3 = _BV(OCF3A);
        TCCR3B = _BV(WGM32) | _BV(CS31);
        TIMSK3 = _BV(OCIE3A);
    }
}

void updateMotorEnables() {
    uint8_t level = controllerCore.enabled() ? LOW : HIGH;
    digitalWrite(MOTOR_ENABLE_PINS[0], level);
    digitalWrite(MOTOR_ENABLE_PINS[1], level);
}

/** Fixed service tick: all pin operations are direct, bounded register writes. */
void servicePulseInterrupt() {
    // Each STEP pulse is completed inside this bounded ISR. A 5 kHz service
    // can therefore emit 5,000 pulses/s without spending 10 kHz ISR overhead
    // on alternate falling edges, leaving CPU time for 500 Hz ADC/UART work.
    PORTH &= ~_BV(PH5);  // Mega D8.
    PORTB &= ~_BV(PB5);  // Mega D11.
    const uint32_t previous = clockLow;
    clockLow = previous + PULSE_TICK_US;
    if (clockLow < previous) ++clockHigh;
    // The ISR and main loop must use the same NO/NC and enabled-input profile.
    uint8_t contacts = readActiveInterlocks();
    PulseOutput pulse = controllerCore.pulseTick(contacts);
    uint8_t directions = pulse.direction ^ controllerCore.directionInvertMask();
    if (directions & 1) PORTH |= _BV(PH6); else PORTH &= ~_BV(PH6);  // D9.
    if (directions & 2) PORTB |= _BV(PB6); else PORTB &= ~_BV(PB6);  // D12.
    if (pulse.steps & 1) PORTH |= _BV(PH5);
    if (pulse.steps & 2) PORTB |= _BV(PB5);
    if (pulse.steps) {
#if defined(__AVR__)
        __builtin_avr_delay_cycles(F_CPU / 1000000UL * STEP_HIGH_US);
#else
        delayMicroseconds(STEP_HIGH_US); // native GPIO timing observation
#endif
        PORTH &= ~_BV(PH5);
        PORTB &= ~_BV(PB5);
    }
}
}

ISR(TIMER3_COMPA_vect) { loadframe::servicePulseInterrupt(); }
