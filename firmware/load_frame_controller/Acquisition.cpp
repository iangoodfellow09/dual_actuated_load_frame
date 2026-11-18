#include <Arduino.h>
#include <avr/interrupt.h>
#include <util/atomic.h>
#include "Acquisition.h"
#include "Config.h"
#include "Controller.h"
#include "MotorController.h"

namespace loadframe {
static RawScan scans[ADC_BUFFER_SCANS];
static RawScan inFlight;
static volatile uint8_t readIndex = 0, writeIndex = 0, queueCount = 0;
static volatile bool capturing = false, conversionBusy = false;
static volatile uint8_t conversionChannel = 0;
static volatile uint32_t scheduledCount = 0, acquiredCount = 0, overrunCount = 0;
static uint32_t reportedOverruns = 0;
static bool running = false;

void initializeAcquisition() {
    pinMode(A0, INPUT);
    pinMode(A1, INPUT);
    DIDR0 |= _BV(ADC0D) | _BV(ADC1D);
    ADMUX = _BV(REFS0);  // AVcc; SET_ACQUISITION records measured reference only.
    ADCSRB = 0;
    ADCSRA = _BV(ADEN) | _BV(ADIE) | _BV(ADPS2) | _BV(ADPS1) | _BV(ADPS0);
    TCCR5A = TCCR5B = TIMSK5 = 0;
}

void serviceAcquisition() {
    bool requested = controllerCore.acquisitionRequested();
    if (requested && !running) {
        ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
            readIndex = writeIndex = queueCount = 0;
            scheduledCount = acquiredCount = overrunCount = 0;
            conversionBusy = false;
            capturing = true;
            TCNT5 = 0;
            OCR5A = F_CPU / 64UL / SAMPLE_RATE_HZ - 1;
            TIFR5 = _BV(OCF5A);
            TCCR5B = _BV(WGM52) | _BV(CS51) | _BV(CS50);
            TIMSK5 = _BV(OCIE5A);
        }
        reportedOverruns = 0;
        running = true;
    }
    if (!requested && running) {
        ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
            capturing = false;
            TIMSK5 = 0;
            TCCR5B = 0;
        }
    }
    uint32_t overruns;
    bool finished;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        overruns = overrunCount;
        finished = !capturing && !conversionBusy && queueCount == 0;
    }
    if (overruns != reportedOverruns) {
        reportedOverruns = overruns;
        controllerCore.acquisitionOverrun(overruns, deviceTimeUs());
    }
    if (running && !controllerCore.acquisitionRequested() && finished) {
        uint32_t scheduled, acquired;
        ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { scheduled = scheduledCount; acquired = acquiredCount; }
        controllerCore.finishAcquisition(deviceTimeUs(), scheduled, scheduled, acquired, overruns);
        running = false;
    }
}

bool acquisitionScanAvailable() {
    bool available;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { available = queueCount != 0; }
    return available;
}

bool popAcquisitionScan(RawScan &scan) {
    uint8_t index;
    bool available;
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) { available = queueCount != 0; index = readIndex; }
    if (!available) return false;
    // Keep the slot reserved while copying, avoiding a long interrupt-disabled copy.
    scan = scans[index];
    ATOMIC_BLOCK(ATOMIC_RESTORESTATE) {
        readIndex = (readIndex + 1) % ADC_BUFFER_SCANS;
        --queueCount;
    }
    return true;
}

/** Begin the first conversion at each scheduled scan; never wait for the ADC. */
void acquisitionTimerInterrupt() {
    if (!capturing) return;
    ++scheduledCount;
    if (conversionBusy || queueCount == ADC_BUFFER_SCANS) {
        ++overrunCount;
        // Stop scheduling immediately on lost data; main thread latches the fault.
        capturing = false;
        TIMSK5 = 0;
        TCCR5B = 0;
        return;
    }
    inFlight.sequence = scheduledCount;
    inFlight.timeUs = deviceTimeUsFromISR();
    inFlight.runId = controllerCore.runId();
    inFlight.state = controllerCore.state();
    MotionSnapshot motion;
    controllerCore.snapshot(motion);
    for (uint8_t index = 0; index < 2; ++index) {
        inFlight.position[index] = motion.position[index];
        inFlight.target[index] = motion.target[index];
    }
    conversionChannel = 0;
    conversionBusy = true;
    ADMUX = _BV(REFS0) | LOAD_CELL_PINS[0];
    ADCSRA |= _BV(ADSC);
}

/** Complete A0 then start A1; publish only complete two-channel records. */
void acquisitionAdcInterrupt() {
    if (!conversionBusy) return;
    inFlight.raw[conversionChannel] = ADC;
    if (conversionChannel == 0) {
        conversionChannel = 1;
        ADMUX = _BV(REFS0) | LOAD_CELL_PINS[1];
        ADCSRA |= _BV(ADSC);
        return;
    }
    if (queueCount < ADC_BUFFER_SCANS) {
        scans[writeIndex] = inFlight;
        writeIndex = (writeIndex + 1) % ADC_BUFFER_SCANS;
        ++queueCount;
        ++acquiredCount;
    } else {
        ++overrunCount;
        capturing = false;
        TIMSK5 = 0;
        TCCR5B = 0;
    }
    conversionBusy = false;
}
}
ISR(TIMER5_COMPA_vect) { loadframe::acquisitionTimerInterrupt(); }
ISR(ADC_vect) { loadframe::acquisitionAdcInterrupt(); }
