#include <Arduino.h>

#include "MotorController.h"
#include "Config.h"


/*
 * ============================================================
 * INTERNAL MOTOR STATE
 * ============================================================
 */

static bool motorEnabledState = false;

static MotorDirection motorDirection =
    MotorDirection::STOPPED;


/*
 * ============================================================
 * AXIS STEP FREQUENCY STATE
 * ============================================================
 */

static unsigned long motor1StepSPS =
    DEFAULT_STEP_SPS;

static unsigned long motor2StepSPS =
    DEFAULT_STEP_SPS;


/*
 * ============================================================
 * NON-BLOCKING AXIS MOTION STATE
 * ============================================================
 */

static AxisMotionState axis1Motion;

static AxisMotionState axis2Motion;


/*
 * ============================================================
 * INTERNAL HELPERS
 * ============================================================
 */

static void resetAxisMotion(
    AxisMotionState &motion
)
{
    motion.active = false;

    motion.direction =
        MotorDirection::STOPPED;

    motion.targetSteps = 0;

    motion.completedSteps = 0;

    motion.stepsPerSecond =
        DEFAULT_STEP_SPS;

    motion.stepIntervalUs =
        1000000UL /
        DEFAULT_STEP_SPS;

    motion.lastStepTimeUs = 0;
}


/*
 * ============================================================
 * INITIALIZATION
 * ============================================================
 */

void initializeMotors()
{
    /*
     * Put enable outputs into their known disabled state
     * before configuring the pins as outputs.
     */

    digitalWrite(
        MOTOR1_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );

    digitalWrite(
        MOTOR2_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );


    /*
     * Configure driver pins.
     */

    pinMode(
        MOTOR1_EN_PIN,
        OUTPUT
    );

    pinMode(
        MOTOR1_STEP_PIN,
        OUTPUT
    );

    pinMode(
        MOTOR1_DIR_PIN,
        OUTPUT
    );


    pinMode(
        MOTOR2_EN_PIN,
        OUTPUT
    );

    pinMode(
        MOTOR2_STEP_PIN,
        OUTPUT
    );

    pinMode(
        MOTOR2_DIR_PIN,
        OUTPUT
    );


    /*
     * Safe STEP states.
     */

    digitalWrite(
        MOTOR1_STEP_PIN,
        LOW
    );

    digitalWrite(
        MOTOR2_STEP_PIN,
        LOW
    );


    /*
     * Known initial direction.
     */

    digitalWrite(
        MOTOR1_DIR_PIN,
        MOTOR_REVERSE_LEVEL
    );

    digitalWrite(
        MOTOR2_DIR_PIN,
        MOTOR_REVERSE_LEVEL
    );


    /*
     * Explicitly disable both drivers.
     */

    digitalWrite(
        MOTOR1_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );

    digitalWrite(
        MOTOR2_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );


    motorEnabledState = false;

    motorDirection =
        MotorDirection::STOPPED;


    /*
     * Restore default step frequencies.
     */

    motor1StepSPS =
        DEFAULT_STEP_SPS;

    motor2StepSPS =
        DEFAULT_STEP_SPS;


    /*
     * Reset axis motion states.
     */

    resetAxisMotion(
        axis1Motion
    );

    resetAxisMotion(
        axis2Motion
    );
}


/*
 * ============================================================
 * ENABLE MOTORS
 * ============================================================
 */

void enableMotors()
{
    digitalWrite(
        MOTOR1_EN_PIN,
        MOTOR_ENABLE_LEVEL
    );

    digitalWrite(
        MOTOR2_EN_PIN,
        MOTOR_ENABLE_LEVEL
    );

    motorEnabledState = true;
}


/*
 * ============================================================
 * DISABLE MOTORS
 * ============================================================
 */

void disableMotors()
{
    /*
     * Cancel active moves.
     */

    axis1Motion.active = false;

    axis2Motion.active = false;


    axis1Motion.direction =
        MotorDirection::STOPPED;

    axis2Motion.direction =
        MotorDirection::STOPPED;


    /*
     * Force STEP outputs LOW.
     */

    digitalWrite(
        MOTOR1_STEP_PIN,
        LOW
    );

    digitalWrite(
        MOTOR2_STEP_PIN,
        LOW
    );


    /*
     * Disable both drivers.
     */

    digitalWrite(
        MOTOR1_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );

    digitalWrite(
        MOTOR2_EN_PIN,
        MOTOR_DISABLE_LEVEL
    );


    motorEnabledState = false;

    motorDirection =
        MotorDirection::STOPPED;
}


/*
 * ============================================================
 * MOTOR ENABLE STATUS
 * ============================================================
 */

bool motorsEnabled()
{
    return motorEnabledState;
}


/*
 * ============================================================
 * JOG FORWARD DIRECTION TEST
 * ============================================================
 *
 * This only changes direction.
 * It does not generate STEP pulses.
 */

bool jogMotorForward()
{
    if (!motorEnabledState)
    {
        return false;
    }


    digitalWrite(
        MOTOR1_DIR_PIN,
        MOTOR_FORWARD_LEVEL
    );

    digitalWrite(
        MOTOR2_DIR_PIN,
        MOTOR_FORWARD_LEVEL
    );


    motorDirection =
        MotorDirection::FORWARD;


    return true;
}


/*
 * ============================================================
 * JOG REVERSE DIRECTION TEST
 * ============================================================
 *
 * This only changes direction.
 * It does not generate STEP pulses.
 */

bool jogMotorReverse()
{
    if (!motorEnabledState)
    {
        return false;
    }


    digitalWrite(
        MOTOR1_DIR_PIN,
        MOTOR_REVERSE_LEVEL
    );

    digitalWrite(
        MOTOR2_DIR_PIN,
        MOTOR_REVERSE_LEVEL
    );


    motorDirection =
        MotorDirection::REVERSE;


    return true;
}


/*
 * ============================================================
 * STOP MOTION
 * ============================================================
 *
 * Cancels motion on both axes immediately and forces the STEP
 * outputs LOW.
 */

void stopMotor()
{
    axis1Motion.active = false;

    axis2Motion.active = false;


    axis1Motion.direction =
        MotorDirection::STOPPED;

    axis2Motion.direction =
        MotorDirection::STOPPED;


    digitalWrite(
        MOTOR1_STEP_PIN,
        LOW
    );

    digitalWrite(
        MOTOR2_STEP_PIN,
        LOW
    );


    motorDirection =
        MotorDirection::STOPPED;
}


/*
 * ============================================================
 * OVERALL DIRECTION STATUS
 * ============================================================
 */

MotorDirection getMotorDirection()
{
    return motorDirection;
}


/*
 * ============================================================
 * SET AXIS STEP FREQUENCY
 * ============================================================
 */

bool setMotorStepFrequency(
    uint8_t axis,
    unsigned long stepsPerSecond
)
{
    /*
     * Validate configured range.
     */

    if (
        stepsPerSecond < MIN_STEP_SPS ||
        stepsPerSecond > MAX_STEP_SPS
    )
    {
        return false;
    }


    if (axis == 1)
    {
        motor1StepSPS =
            stepsPerSecond;

        axis1Motion.stepsPerSecond =
            stepsPerSecond;

        axis1Motion.stepIntervalUs =
            1000000UL /
            stepsPerSecond;

        return true;
    }


    if (axis == 2)
    {
        motor2StepSPS =
            stepsPerSecond;

        axis2Motion.stepsPerSecond =
            stepsPerSecond;

        axis2Motion.stepIntervalUs =
            1000000UL /
            stepsPerSecond;

        return true;
    }


    return false;
}


/*
 * ============================================================
 * GET AXIS STEP FREQUENCY
 * ============================================================
 */

unsigned long getMotorStepFrequency(
    uint8_t axis
)
{
    if (axis == 1)
    {
        return motor1StepSPS;
    }


    if (axis == 2)
    {
        return motor2StepSPS;
    }


    return 0;
}


/*
 * ============================================================
 * START NON-BLOCKING MOTION
 * ============================================================
 *
 * This schedules a movement and immediately returns.
 *
 * updateMotion() performs the actual STEP generation.
 */

bool startMotion(
    uint8_t axis,
    unsigned long steps,
    bool forward
)
{
    /*
     * Drivers must already be enabled.
     */

    if (!motorEnabledState)
    {
        return false;
    }


    /*
     * Reject empty moves.
     */

    if (steps == 0)
    {
        return false;
    }


    AxisMotionState *motion = nullptr;

    uint8_t dirPin = 0;


    /*
     * Select actuator.
     */

    if (axis == 1)
    {
        motion =
            &axis1Motion;

        dirPin =
            MOTOR1_DIR_PIN;
    }

    else if (axis == 2)
    {
        motion =
            &axis2Motion;

        dirPin =
            MOTOR2_DIR_PIN;
    }

    else
    {
        return false;
    }


    /*
     * Do not overwrite a move already running.
     */

    if (motion->active)
    {
        return false;
    }


    /*
     * Get currently configured speed.
     */

    unsigned long stepsPerSecond =
        getMotorStepFrequency(
            axis
        );


    if (stepsPerSecond == 0)
    {
        return false;
    }


    /*
     * Set physical direction output.
     */

    digitalWrite(
        dirPin,
        forward
            ? MOTOR_FORWARD_LEVEL
            : MOTOR_REVERSE_LEVEL
    );


    /*
     * Load the motion state.
     */

    motion->direction =
        forward
            ? MotorDirection::FORWARD
            : MotorDirection::REVERSE;


    motion->targetSteps =
        steps;


    motion->completedSteps =
        0;


    motion->stepsPerSecond =
        stepsPerSecond;


    motion->stepIntervalUs =
        1000000UL /
        stepsPerSecond;


    /*
     * Record the current time.
     *
     * Because the first pulse waits for stepIntervalUs,
     * this also provides more than enough DIR setup time
     * at the presently configured SPS limits.
     */

    motion->lastStepTimeUs =
        micros();


    /*
     * Activate this axis.
     */

    motion->active = true;


    return true;
}


/*
 * ============================================================
 * AXIS MOTION STATUS
 * ============================================================
 */

bool axisMotionActive(
    uint8_t axis
)
{
    if (axis == 1)
    {
        return axis1Motion.active;
    }


    if (axis == 2)
    {
        return axis2Motion.active;
    }


    return false;
}


/*
 * ============================================================
 * UPDATE ONE AXIS
 * ============================================================
 *
 * This function performs at most one STEP pulse each time it
 * is called.
 */

static void updateAxisMotion(
    AxisMotionState &motion,
    uint8_t stepPin
)
{
    if (!motion.active)
    {
        return;
    }


    unsigned long now =
        micros();


    /*
     * Wait until this axis is due for its next step.
     *
     * Unsigned subtraction remains safe across micros()
     * rollover.
     */

    if (
        static_cast<unsigned long>(
            now -
            motion.lastStepTimeUs
        )
        <
        motion.stepIntervalUs
    )
    {
        return;
    }


    /*
     * Use the actual current time as the new reference.
     *
     * This prevents a delayed loop from generating a large
     * burst of catch-up steps.
     */

    motion.lastStepTimeUs =
        now;


    /*
     * Generate one STEP pulse.
     */

    digitalWrite(
        stepPin,
        HIGH
    );


    delayMicroseconds(
        STEP_HIGH_US
    );


    digitalWrite(
        stepPin,
        LOW
    );


    /*
     * Record the completed step.
     */

    motion.completedSteps++;


    /*
     * Finish move when target count is reached.
     */

    if (
        motion.completedSteps >=
        motion.targetSteps
    )
    {
        motion.active = false;

        motion.direction =
            MotorDirection::STOPPED;
    }
}


/*
 * ============================================================
 * UPDATE NON-BLOCKING MOTION
 * ============================================================
 *
 * This must be called continuously from loop().
 */

void updateMotion()
{
    /*
     * Never generate STEP pulses while drivers are disabled.
     */

    if (!motorEnabledState)
    {
        return;
    }


    /*
     * Service both axes independently.
     */

    updateAxisMotion(
        axis1Motion,
        MOTOR1_STEP_PIN
    );


    updateAxisMotion(
        axis2Motion,
        MOTOR2_STEP_PIN
    );


    /*
     * Update the legacy overall direction indicator.
     *
     * If both axes are moving in opposite directions there is
     * no single direction that represents the entire system,
     * so MOTOR=STOPPED is used for the overall state while the
     * AXIS_ACTIVE fields still show that motion is occurring.
     */

    if (
        axis1Motion.active &&
        axis2Motion.active
    )
    {
        if (
            axis1Motion.direction ==
            axis2Motion.direction
        )
        {
            motorDirection =
                axis1Motion.direction;
        }
        else
        {
            motorDirection =
                MotorDirection::STOPPED;
        }
    }

    else if (
        axis1Motion.active
    )
    {
        motorDirection =
            axis1Motion.direction;
    }

    else if (
        axis2Motion.active
    )
    {
        motorDirection =
            axis2Motion.direction;
    }

    else
    {
        motorDirection =
            MotorDirection::STOPPED;
    }
}