#pragma once

#include <Arduino.h>
#include <stdint.h>

#include "Types.h"


void initializeTrajectory();

bool configureSineTrajectory(
    uint8_t axis,
    float amplitudeMm,
    float frequencyHz,
    float phaseDeg,
    float offsetMm
);

bool disableTrajectoryAxis(
    uint8_t axis
);

bool trajectoryAxisConfigured(
    uint8_t axis
);

bool startTrajectory();
void stopTrajectory();
bool trajectoryRunning();

void updateTrajectory();

int32_t getTrajectoryTargetSteps(
    uint8_t axis
);

float getTrajectoryAmplitudeMm(
    uint8_t axis
);

float getTrajectoryFrequencyHz(
    uint8_t axis
);

float getTrajectoryPhaseDeg(
    uint8_t axis
);

float getTrajectoryOffsetMm(
    uint8_t axis
);

float getTrajectoryRequiredPeakSPS(
    uint8_t axis
);

unsigned long getTrajectoryRecommendedSPS(
    uint8_t axis
);

float getTrajectoryElapsedSeconds();
