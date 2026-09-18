#pragma once

#include <Arduino.h>


/*
 * ============================================================
 * FORCE SENSOR INTERFACE - DISABLED IN V0.3
 * ============================================================
 *
 * Load-cell feedback is intentionally not part of this firmware
 * version. These functions remain only so the project structure
 * can accept force sensing later without changing the sketch API.
 */

void initializeForceSensors();

float readForceNewtons(
    uint8_t axis
);
