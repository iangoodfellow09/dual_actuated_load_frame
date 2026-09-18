#pragma once

#include <Arduino.h>
#include <stdint.h>


/*
 * ============================================================
 * STEP-BASED POSITION ESTIMATE
 * ============================================================
 *
 * No external position sensor is used in this firmware version.
 * Position is estimated from emitted motor STEP pulses.
 */

void initializePositionSensors();

bool setPositionStepsPerMillimeter(
    uint8_t axis,
    float stepsPerMillimeter
);

float getPositionStepsPerMillimeter(
    uint8_t axis
);

bool positionCalibrationValid(
    uint8_t axis
);

float readPositionMillimeters(
    uint8_t axis
);

bool positionMillimetersToSteps(
    uint8_t axis,
    float millimeters,
    int32_t &stepsOut
);
