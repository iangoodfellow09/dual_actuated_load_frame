#pragma once

#include <stdint.h>


/*
 * ============================================================
 * AXIS IDENTIFICATION
 * ============================================================
 */

enum class AxisId : uint8_t
{
    AXIS_1 = 1,
    AXIS_2 = 2
};


/*
 * ============================================================
 * MOTOR DIRECTION
 * ============================================================
 */

enum class MotorDirection : uint8_t
{
    STOPPED,
    FORWARD,
    REVERSE
};


/*
 * ============================================================
 * AXIS MOTION STATE
 * ============================================================
 *
 * This structure stores everything needed to track one
 * actuator while it is moving.
 *
 * Nothing here generates motion yet.
 */

struct AxisMotionState
{
    /*
     * True while this axis has an active move.
     */

    bool active;


    /*
     * Direction for the current move.
     */

    MotorDirection direction;


    /*
     * Total number of steps requested.
     */

    unsigned long targetSteps;


    /*
     * Number of steps already completed.
     */

    unsigned long completedSteps;


    /*
     * Commanded step frequency.
     *
     * Units:
     * steps per second
     */

    unsigned long stepsPerSecond;


    /*
     * Calculated time between steps.
     *
     * Units:
     * microseconds
     */

    unsigned long stepIntervalUs;


    /*
     * Time of the previous step.
     *
     * Used with micros() later.
     */

    unsigned long lastStepTimeUs;
};