#pragma once

#include <stdint.h>


enum class AxisId : uint8_t
{
    AXIS_1 = 1,
    AXIS_2 = 2
};


enum class MotorDirection : uint8_t
{
    STOPPED,
    FORWARD,
    REVERSE
};


struct AxisMotionState
{
    bool active;
    MotorDirection direction;

    // Open-loop position estimate based on emitted STEP pulses.
    int32_t positionSteps;

    // Absolute feed-forward target position in steps.
    int32_t targetPositionSteps;

    // Maximum allowed pulse rate for this axis.
    unsigned long stepsPerSecond;
    unsigned long stepIntervalUs;

    // Timing state for non-blocking pulse generation.
    unsigned long lastStepTimeUs;
    unsigned long lastDirectionChangeUs;
};


struct SineTrajectoryConfig
{
    bool configured;

    float amplitudeMm;
    float frequencyHz;
    float phaseDeg;
    float offsetMm;

    float requiredPeakSPS;
    unsigned long recommendedSPS;

    // Position captured when START is issued.
    int32_t startPositionSteps;

    // Latest desired absolute position from the trajectory.
    int32_t targetPositionSteps;
};
