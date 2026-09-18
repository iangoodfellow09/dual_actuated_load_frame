#include <Arduino.h>
#include <limits.h>

#include "MotorController.h"
#include "Config.h"


static bool motorEnabledState = false;
static MotorDirection motorDirection = MotorDirection::STOPPED;

static AxisMotionState axis1Motion;
static AxisMotionState axis2Motion;


static AxisMotionState *getAxisState(uint8_t axis)
{
    if (axis == 1)
    {
        return &axis1Motion;
    }

    if (axis == 2)
    {
        return &axis2Motion;
    }

    return nullptr;
}


static void resetAxisMotion(
    AxisMotionState &motion
)
{
    motion.active = false;
    motion.direction = MotorDirection::STOPPED;
    motion.positionSteps = 0;
    motion.targetPositionSteps = 0;
    motion.stepsPerSecond = DEFAULT_STEP_SPS;
    motion.stepIntervalUs = 1000000UL / DEFAULT_STEP_SPS;
    motion.lastStepTimeUs = 0;
    motion.lastDirectionChangeUs = 0;
}


void initializeMotors()
{
    digitalWrite(MOTOR1_EN_PIN, MOTOR_DISABLE_LEVEL);
    digitalWrite(MOTOR2_EN_PIN, MOTOR_DISABLE_LEVEL);

    pinMode(MOTOR1_EN_PIN, OUTPUT);
    pinMode(MOTOR1_STEP_PIN, OUTPUT);
    pinMode(MOTOR1_DIR_PIN, OUTPUT);

    pinMode(MOTOR2_EN_PIN, OUTPUT);
    pinMode(MOTOR2_STEP_PIN, OUTPUT);
    pinMode(MOTOR2_DIR_PIN, OUTPUT);

    digitalWrite(MOTOR1_STEP_PIN, LOW);
    digitalWrite(MOTOR2_STEP_PIN, LOW);

    digitalWrite(MOTOR1_DIR_PIN, MOTOR_REVERSE_LEVEL);
    digitalWrite(MOTOR2_DIR_PIN, MOTOR_REVERSE_LEVEL);

    digitalWrite(MOTOR1_EN_PIN, MOTOR_DISABLE_LEVEL);
    digitalWrite(MOTOR2_EN_PIN, MOTOR_DISABLE_LEVEL);

    motorEnabledState = false;
    motorDirection = MotorDirection::STOPPED;

    resetAxisMotion(axis1Motion);
    resetAxisMotion(axis2Motion);
}


void enableMotors()
{
    digitalWrite(MOTOR1_EN_PIN, MOTOR_ENABLE_LEVEL);
    digitalWrite(MOTOR2_EN_PIN, MOTOR_ENABLE_LEVEL);
    motorEnabledState = true;
}


void disableMotors()
{
    stopMotor();

    digitalWrite(MOTOR1_EN_PIN, MOTOR_DISABLE_LEVEL);
    digitalWrite(MOTOR2_EN_PIN, MOTOR_DISABLE_LEVEL);

    motorEnabledState = false;
}


bool motorsEnabled()
{
    return motorEnabledState;
}


bool jogMotorForward()
{
    if (!motorEnabledState)
    {
        return false;
    }

    digitalWrite(MOTOR1_DIR_PIN, MOTOR_FORWARD_LEVEL);
    digitalWrite(MOTOR2_DIR_PIN, MOTOR_FORWARD_LEVEL);

    axis1Motion.direction = MotorDirection::FORWARD;
    axis2Motion.direction = MotorDirection::FORWARD;
    motorDirection = MotorDirection::FORWARD;

    unsigned long now = micros();
    axis1Motion.lastDirectionChangeUs = now;
    axis2Motion.lastDirectionChangeUs = now;

    return true;
}


bool jogMotorReverse()
{
    if (!motorEnabledState)
    {
        return false;
    }

    digitalWrite(MOTOR1_DIR_PIN, MOTOR_REVERSE_LEVEL);
    digitalWrite(MOTOR2_DIR_PIN, MOTOR_REVERSE_LEVEL);

    axis1Motion.direction = MotorDirection::REVERSE;
    axis2Motion.direction = MotorDirection::REVERSE;
    motorDirection = MotorDirection::REVERSE;

    unsigned long now = micros();
    axis1Motion.lastDirectionChangeUs = now;
    axis2Motion.lastDirectionChangeUs = now;

    return true;
}


void stopMotor()
{
    axis1Motion.targetPositionSteps = axis1Motion.positionSteps;
    axis2Motion.targetPositionSteps = axis2Motion.positionSteps;

    axis1Motion.active = false;
    axis2Motion.active = false;

    axis1Motion.direction = MotorDirection::STOPPED;
    axis2Motion.direction = MotorDirection::STOPPED;

    digitalWrite(MOTOR1_STEP_PIN, LOW);
    digitalWrite(MOTOR2_STEP_PIN, LOW);

    motorDirection = MotorDirection::STOPPED;
}


MotorDirection getMotorDirection()
{
    return motorDirection;
}


bool setMotorStepFrequency(
    uint8_t axis,
    unsigned long stepsPerSecond
)
{
    if (
        stepsPerSecond < MIN_STEP_SPS ||
        stepsPerSecond > MAX_STEP_SPS
    )
    {
        return false;
    }

    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return false;
    }

    motion->stepsPerSecond = stepsPerSecond;
    motion->stepIntervalUs = 1000000UL / stepsPerSecond;

    return true;
}


unsigned long getMotorStepFrequency(
    uint8_t axis
)
{
    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return 0;
    }

    return motion->stepsPerSecond;
}


bool setAxisTargetPositionSteps(
    uint8_t axis,
    int32_t targetPositionSteps
)
{
    if (!motorEnabledState)
    {
        return false;
    }

    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return false;
    }

    motion->targetPositionSteps = targetPositionSteps;
    motion->active = (motion->positionSteps != motion->targetPositionSteps);

    return true;
}


bool startMotion(
    uint8_t axis,
    unsigned long steps,
    bool forward
)
{
    if (!motorEnabledState || steps == 0)
    {
        return false;
    }

    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr || motion->active)
    {
        return false;
    }

    int64_t signedSteps = forward
        ? static_cast<int64_t>(steps)
        : -static_cast<int64_t>(steps);

    int64_t requestedTarget =
        static_cast<int64_t>(motion->positionSteps) + signedSteps;

    if (
        requestedTarget > INT32_MAX ||
        requestedTarget < INT32_MIN
    )
    {
        return false;
    }

    return setAxisTargetPositionSteps(
        axis,
        static_cast<int32_t>(requestedTarget)
    );
}


int32_t getMotorPositionSteps(
    uint8_t axis
)
{
    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return 0;
    }

    return motion->positionSteps;
}


int32_t getMotorTargetPositionSteps(
    uint8_t axis
)
{
    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return 0;
    }

    return motion->targetPositionSteps;
}


bool zeroMotorPosition(
    uint8_t axis
)
{
    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr || motion->active)
    {
        return false;
    }

    motion->positionSteps = 0;
    motion->targetPositionSteps = 0;
    motion->direction = MotorDirection::STOPPED;

    return true;
}


bool axisMotionActive(
    uint8_t axis
)
{
    AxisMotionState *motion = getAxisState(axis);

    if (motion == nullptr)
    {
        return false;
    }

    return motion->active;
}


static void updateAxisMotion(
    AxisMotionState &motion,
    uint8_t stepPin,
    uint8_t dirPin
)
{
    if (!motion.active)
    {
        return;
    }

    if (motion.positionSteps == motion.targetPositionSteps)
    {
        motion.active = false;
        motion.direction = MotorDirection::STOPPED;
        return;
    }

    MotorDirection desiredDirection =
        motion.targetPositionSteps > motion.positionSteps
            ? MotorDirection::FORWARD
            : MotorDirection::REVERSE;

    unsigned long now = micros();

    if (motion.direction != desiredDirection)
    {
        digitalWrite(
            dirPin,
            desiredDirection == MotorDirection::FORWARD
                ? MOTOR_FORWARD_LEVEL
                : MOTOR_REVERSE_LEVEL
        );

        motion.direction = desiredDirection;
        motion.lastDirectionChangeUs = now;
        return;
    }

    if (
        static_cast<unsigned long>(now - motion.lastDirectionChangeUs) <
        DIR_SETUP_US
    )
    {
        return;
    }

    if (
        static_cast<unsigned long>(now - motion.lastStepTimeUs) <
        motion.stepIntervalUs
    )
    {
        return;
    }

    digitalWrite(stepPin, HIGH);
    delayMicroseconds(STEP_HIGH_US);
    digitalWrite(stepPin, LOW);

    motion.lastStepTimeUs = now;

    if (desiredDirection == MotorDirection::FORWARD)
    {
        motion.positionSteps++;
    }
    else
    {
        motion.positionSteps--;
    }

    motion.active = (motion.positionSteps != motion.targetPositionSteps);

    if (!motion.active)
    {
        motion.direction = MotorDirection::STOPPED;
    }
}


void updateMotion()
{
    if (!motorEnabledState)
    {
        return;
    }

    updateAxisMotion(
        axis1Motion,
        MOTOR1_STEP_PIN,
        MOTOR1_DIR_PIN
    );

    updateAxisMotion(
        axis2Motion,
        MOTOR2_STEP_PIN,
        MOTOR2_DIR_PIN
    );

    if (axis1Motion.active && axis2Motion.active)
    {
        motorDirection =
            axis1Motion.direction == axis2Motion.direction
                ? axis1Motion.direction
                : MotorDirection::STOPPED;
    }
    else if (axis1Motion.active)
    {
        motorDirection = axis1Motion.direction;
    }
    else if (axis2Motion.active)
    {
        motorDirection = axis2Motion.direction;
    }
    else
    {
        motorDirection = MotorDirection::STOPPED;
    }
}
