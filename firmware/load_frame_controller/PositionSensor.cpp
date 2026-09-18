#include <Arduino.h>
#include <math.h>
#include <limits.h>

#include "PositionSensor.h"
#include "Config.h"
#include "MotorController.h"


static float axis1StepsPerMm = DEFAULT_AXIS1_STEPS_PER_MM;
static float axis2StepsPerMm = DEFAULT_AXIS2_STEPS_PER_MM;


static float *getCalibrationPointer(
    uint8_t axis
)
{
    if (axis == 1)
    {
        return &axis1StepsPerMm;
    }

    if (axis == 2)
    {
        return &axis2StepsPerMm;
    }

    return nullptr;
}


void initializePositionSensors()
{
    axis1StepsPerMm = DEFAULT_AXIS1_STEPS_PER_MM;
    axis2StepsPerMm = DEFAULT_AXIS2_STEPS_PER_MM;
}


bool setPositionStepsPerMillimeter(
    uint8_t axis,
    float stepsPerMillimeter
)
{
    if (
        !isfinite(stepsPerMillimeter) ||
        stepsPerMillimeter <= 0.0f ||
        stepsPerMillimeter > MAX_ALLOWED_STEPS_PER_MM
    )
    {
        return false;
    }

    float *calibration = getCalibrationPointer(axis);

    if (calibration == nullptr)
    {
        return false;
    }

    *calibration = stepsPerMillimeter;
    return true;
}


float getPositionStepsPerMillimeter(
    uint8_t axis
)
{
    float *calibration = getCalibrationPointer(axis);

    if (calibration == nullptr)
    {
        return 0.0f;
    }

    return *calibration;
}


bool positionCalibrationValid(
    uint8_t axis
)
{
    return getPositionStepsPerMillimeter(axis) > 0.0f;
}


float readPositionMillimeters(
    uint8_t axis
)
{
    float stepsPerMm = getPositionStepsPerMillimeter(axis);

    if (stepsPerMm <= 0.0f)
    {
        return NAN;
    }

    return
        static_cast<float>(getMotorPositionSteps(axis)) /
        stepsPerMm;
}


bool positionMillimetersToSteps(
    uint8_t axis,
    float millimeters,
    int32_t &stepsOut
)
{
    float stepsPerMm = getPositionStepsPerMillimeter(axis);

    if (
        stepsPerMm <= 0.0f ||
        !isfinite(millimeters)
    )
    {
        return false;
    }

    double steps =
        static_cast<double>(millimeters) *
        static_cast<double>(stepsPerMm);

    if (
        steps > static_cast<double>(INT32_MAX) ||
        steps < static_cast<double>(INT32_MIN)
    )
    {
        return false;
    }

    stepsOut = static_cast<int32_t>(lround(steps));
    return true;
}
