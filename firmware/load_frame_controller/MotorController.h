#pragma once

#include <Arduino.h>

#include "Types.h"


/*
 * ============================================================
 * MOTOR CONTROLLER INTERFACE
 * ============================================================
 */


/*
 * INITIALIZATION
 */

void initializeMotors();


/*
 * ENABLE / DISABLE
 */

void enableMotors();

void disableMotors();

bool motorsEnabled();


/*
 * DIRECTION TESTS
 */

bool jogMotorForward();

bool jogMotorReverse();

void stopMotor();

MotorDirection getMotorDirection();


/*
 * STEP FREQUENCY
 */

bool setMotorStepFrequency(
    uint8_t axis,
    unsigned long stepsPerSecond
);

unsigned long getMotorStepFrequency(
    uint8_t axis
);


/*
 * NON-BLOCKING MOTION
 */

bool startMotion(
    uint8_t axis,
    unsigned long steps,
    bool forward
);

bool axisMotionActive(
    uint8_t axis
);

void updateMotion();