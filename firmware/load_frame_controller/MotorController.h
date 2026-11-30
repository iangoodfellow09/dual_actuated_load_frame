#pragma once
#include <stdint.h>
namespace loadframe {
/** Initialize fixed Mega pin map and 10 kHz Timer3 pulse service, drivers disabled. */
void initializeMotors();
/** Reflect the core's driver-enable/hold policy; never starts motion. */
void updateMotorEnables();
/** Extended hardware time in microseconds, quantized at the 100 us pulse tick. */
uint64_t deviceTimeUs();
/** Same clock from an ISR, where interrupts are already disabled. */
uint64_t deviceTimeUsFromISR();
}
