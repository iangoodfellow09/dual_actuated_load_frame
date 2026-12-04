#pragma once
#include <stdint.h>
#include "Protocol.h"
namespace loadframe {
struct AxisConfiguration {
    bool configured;
    float stepsPerMm, minimumMm, maximumMm, maximumSpeedMmS, accelerationMmS2;
    bool invertDirection;
    int32_t minimumSteps, maximumSteps;
};
struct Calibration {
    bool configured;
    uint32_t id;
    float slope, intercept, minimumV, maximumV, tareN;
    bool limitsConfigured;
    float minimumForceN, maximumForceN;
};
struct AxisRecipe {
    float centerMm, amplitudeMm, frequencyHz, phaseDeg;
    uint64_t frequencyQ32;
    uint32_t initialPhaseQ32;
    uint64_t startDelayUs;
    float targetMm, rampS, forceLowN, forceHighN, gain, controlSpeed;
    float controlMinMm, controlMaxMm, trackingToleranceN;
    int8_t forcePolarity;
};
struct Recipe {
    bool configured;
    uint32_t durationMs;
    uint8_t axisMask;
    uint8_t mode; // 0 legacy sine, 1 displacement cycle, 2 one-time move, 3 force cycle.
    AxisRecipe axes[2];
};
/** ISR-facing motion state; main-thread access must be atomic. */
struct PulseAxis {
    volatile int32_t position, target, rateQ16, minimum, maximum;
    uint32_t accumulator;
    int8_t direction;
    uint8_t directionWait;
};
struct MotionSnapshot { int32_t position[2], target[2], rateQ16[2]; };
struct PulseOutput { uint8_t steps, direction; };
struct DeviceEvent {
    uint8_t code;
    uint64_t timeUs;
    uint32_t runId, sequence;
    uint8_t state;
    uint16_t reason;
    uint32_t scheduled, acquired, overruns;
    float startForceN[2];
};
/** One two-channel scan with motion snapshot captured at scan trigger. */
struct RawScan {
    uint32_t sequence;
    uint64_t timeUs;
    uint32_t runId;
    uint16_t raw[2];
    int32_t position[2], target[2];
    uint8_t state;
};
}  // namespace loadframe
