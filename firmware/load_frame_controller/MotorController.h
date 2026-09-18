#pragma once

#include <Arduino.h>
#include <stdint.h>

#include "Types.h"


void initializeMotors();

void enableMotors();
void disableMotors();
bool motorsEnabled();

bool jogMotorForward();
bool jogMotorReverse();

void stopMotor();
MotorDirection getMotorDirection();

bool setMotorStepFrequency(
    uint8_t axis,
    unsigned long stepsPerSecond
);

unsigned long getMotorStepFrequency(
    uint8_t axis
);

bool startMotion(
    uint8_t axis,
    unsigned long steps,
    bool forward
);

bool setAxisTargetPositionSteps(
    uint8_t axis,
    int32_t targetPositionSteps
);

int32_t getMotorPositionSteps(
    uint8_t axis
);

int32_t getMotorTargetPositionSteps(
    uint8_t axis
);

bool zeroMotorPosition(
    uint8_t axis
);

bool axisMotionActive(
    uint8_t axis
);

void updateMotion();
