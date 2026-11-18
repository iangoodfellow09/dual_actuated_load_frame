#include <Arduino.h>
#include <avr/wdt.h>
#include "Communication.h"
#include "MotorController.h"
#include "Acquisition.h"
#include "Controller.h"
#include "Safety.h"

/** Clear a prior watchdog reset before C++ initialization to avoid reset loops. */
void disableWatchdogAtBoot() __attribute__((naked, section(".init3"), used));
void disableWatchdogAtBoot() {
    MCUSR = 0;
    wdt_disable();
}

void setup() {
    loadframe::initializeSafety();
    loadframe::initializeMotors();
    loadframe::initializeAcquisition();
    loadframe::initializeCommunication();
    // The ISR planner lease inhibits pulses at 50 ms of planner starvation;
    // hardware watchdog resets a stalled main thread as a second local layer.
    wdt_enable(WDTO_250MS);
}

void loop() {
    loadframe::updateController();
    loadframe::serviceAcquisition();
    loadframe::processSerialCommunication();
    loadframe::updateController();
    loadframe::serviceAcquisition();
    wdt_reset();
}
