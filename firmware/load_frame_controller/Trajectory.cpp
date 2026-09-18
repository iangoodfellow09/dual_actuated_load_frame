#include <Arduino.h>
#include <math.h>
#include <limits.h>

#include "Trajectory.h"
#include "Config.h"
#include "MotorController.h"
#include "PositionSensor.h"


static constexpr float TWO_PI_F = 6.28318530717958647692f;
static constexpr float DEG_TO_RAD_F = 0.01745329251994329577f;

static SineTrajectoryConfig axis1Trajectory;
static SineTrajectoryConfig axis2Trajectory;

static bool running = false;
static unsigned long startTimeUs = 0;
static unsigned long lastUpdateUs = 0;


static SineTrajectoryConfig *getTrajectoryConfig(
    uint8_t axis
)
{
    if (axis == 1)
    {
        return &axis1Trajectory;
    }

    if (axis == 2)
    {
        return &axis2Trajectory;
    }

    return nullptr;
}


static void resetTrajectoryConfig(
    SineTrajectoryConfig &config
)
{
    config.configured = false;
    config.amplitudeMm = 0.0f;
    config.frequencyHz = 0.0f;
    config.phaseDeg = 0.0f;
    config.offsetMm = 0.0f;
    config.requiredPeakSPS = 0.0f;
    config.recommendedSPS = DEFAULT_STEP_SPS;
    config.startPositionSteps = 0;
    config.targetPositionSteps = 0;
}


static bool calculateTrajectorySpeed(
    uint8_t axis,
    float amplitudeMm,
    float frequencyHz,
    float &requiredPeakSPS,
    unsigned long &recommendedSPS
)
{
    float stepsPerMm = getPositionStepsPerMillimeter(axis);

    if (stepsPerMm <= 0.0f)
    {
        return false;
    }

    requiredPeakSPS =
        TWO_PI_F *
        frequencyHz *
        amplitudeMm *
        stepsPerMm;

    float requestedWithMargin =
        requiredPeakSPS * TRAJECTORY_SPEED_MARGIN;

    if (requestedWithMargin > static_cast<float>(MAX_STEP_SPS))
    {
        return false;
    }

    if (requestedWithMargin < static_cast<float>(MIN_STEP_SPS))
    {
        recommendedSPS = MIN_STEP_SPS;
    }
    else
    {
        recommendedSPS = static_cast<unsigned long>(ceilf(requestedWithMargin));
    }

    return true;
}


static bool validateAndRefreshConfig(
    uint8_t axis,
    SineTrajectoryConfig &config
)
{
    if (!config.configured)
    {
        return true;
    }

    if (!positionCalibrationValid(axis))
    {
        return false;
    }

    if (
        config.amplitudeMm < 0.0f ||
        config.frequencyHz <= 0.0f ||
        config.frequencyHz > MAX_SINE_FREQUENCY_HZ ||
        fabsf(config.offsetMm) + config.amplitudeMm > MAX_ABS_TRAJECTORY_MM
    )
    {
        return false;
    }

    return calculateTrajectorySpeed(
        axis,
        config.amplitudeMm,
        config.frequencyHz,
        config.requiredPeakSPS,
        config.recommendedSPS
    );
}


static bool updateAxisTrajectoryTarget(
    uint8_t axis,
    SineTrajectoryConfig &config,
    float elapsedSeconds
)
{
    if (!config.configured)
    {
        return true;
    }

    float phaseRad = config.phaseDeg * DEG_TO_RAD_F;

    float relativeMm =
        config.offsetMm +
        config.amplitudeMm *
        sinf(
            TWO_PI_F *
            config.frequencyHz *
            elapsedSeconds +
            phaseRad
        );

    int32_t relativeSteps = 0;

    if (!positionMillimetersToSteps(axis, relativeMm, relativeSteps))
    {
        return false;
    }

    int64_t target =
        static_cast<int64_t>(config.startPositionSteps) +
        static_cast<int64_t>(relativeSteps);

    if (
        target > INT32_MAX ||
        target < INT32_MIN
    )
    {
        return false;
    }

    config.targetPositionSteps = static_cast<int32_t>(target);
    return true;
}


void initializeTrajectory()
{
    resetTrajectoryConfig(axis1Trajectory);
    resetTrajectoryConfig(axis2Trajectory);

    running = false;
    startTimeUs = 0;
    lastUpdateUs = 0;
}


bool configureSineTrajectory(
    uint8_t axis,
    float amplitudeMm,
    float frequencyHz,
    float phaseDeg,
    float offsetMm
)
{
    if (running)
    {
        return false;
    }

    SineTrajectoryConfig *config = getTrajectoryConfig(axis);

    if (config == nullptr)
    {
        return false;
    }

    if (
        !isfinite(amplitudeMm) ||
        !isfinite(frequencyHz) ||
        !isfinite(phaseDeg) ||
        !isfinite(offsetMm) ||
        amplitudeMm < 0.0f ||
        frequencyHz <= 0.0f ||
        frequencyHz > MAX_SINE_FREQUENCY_HZ ||
        fabsf(offsetMm) + amplitudeMm > MAX_ABS_TRAJECTORY_MM ||
        !positionCalibrationValid(axis)
    )
    {
        return false;
    }

    float requiredPeakSPS = 0.0f;
    unsigned long recommendedSPS = 0;

    if (!calculateTrajectorySpeed(
            axis,
            amplitudeMm,
            frequencyHz,
            requiredPeakSPS,
            recommendedSPS
        ))
    {
        return false;
    }

    config->configured = true;
    config->amplitudeMm = amplitudeMm;
    config->frequencyHz = frequencyHz;
    config->phaseDeg = phaseDeg;
    config->offsetMm = offsetMm;
    config->requiredPeakSPS = requiredPeakSPS;
    config->recommendedSPS = recommendedSPS;
    config->startPositionSteps = getMotorPositionSteps(axis);
    config->targetPositionSteps = config->startPositionSteps;

    return true;
}


bool disableTrajectoryAxis(
    uint8_t axis
)
{
    if (running)
    {
        return false;
    }

    SineTrajectoryConfig *config = getTrajectoryConfig(axis);

    if (config == nullptr)
    {
        return false;
    }

    resetTrajectoryConfig(*config);
    return true;
}


bool trajectoryAxisConfigured(
    uint8_t axis
)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);

    if (config == nullptr)
    {
        return false;
    }

    return config->configured;
}


bool startTrajectory()
{
    if (running || !motorsEnabled())
    {
        return false;
    }

    if (
        !axis1Trajectory.configured &&
        !axis2Trajectory.configured
    )
    {
        return false;
    }

    if (
        !validateAndRefreshConfig(1, axis1Trajectory) ||
        !validateAndRefreshConfig(2, axis2Trajectory)
    )
    {
        return false;
    }

    if (axis1Trajectory.configured)
    {
        if (!setMotorStepFrequency(1, axis1Trajectory.recommendedSPS))
        {
            return false;
        }

        axis1Trajectory.startPositionSteps = getMotorPositionSteps(1);
    }

    if (axis2Trajectory.configured)
    {
        if (!setMotorStepFrequency(2, axis2Trajectory.recommendedSPS))
        {
            return false;
        }

        axis2Trajectory.startPositionSteps = getMotorPositionSteps(2);
    }

    startTimeUs = micros();
    lastUpdateUs = 0;
    running = true;

    // Establish the t = 0 targets immediately.
    if (!updateAxisTrajectoryTarget(1, axis1Trajectory, 0.0f))
    {
        running = false;
        return false;
    }

    if (!updateAxisTrajectoryTarget(2, axis2Trajectory, 0.0f))
    {
        running = false;
        return false;
    }

    return true;
}


void stopTrajectory()
{
    running = false;
}


bool trajectoryRunning()
{
    return running;
}


void updateTrajectory()
{
    if (!running)
    {
        return;
    }

    unsigned long now = micros();

    if (
        lastUpdateUs != 0 &&
        static_cast<unsigned long>(now - lastUpdateUs) < TRAJECTORY_UPDATE_US
    )
    {
        return;
    }

    lastUpdateUs = now;

    unsigned long elapsedUs =
        static_cast<unsigned long>(now - startTimeUs);

    float elapsedSeconds =
        static_cast<float>(elapsedUs) * 0.000001f;

    if (!updateAxisTrajectoryTarget(
            1,
            axis1Trajectory,
            elapsedSeconds
        ))
    {
        running = false;
        return;
    }

    if (!updateAxisTrajectoryTarget(
            2,
            axis2Trajectory,
            elapsedSeconds
        ))
    {
        running = false;
    }
}


int32_t getTrajectoryTargetSteps(
    uint8_t axis
)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);

    if (config == nullptr)
    {
        return 0;
    }

    return config->targetPositionSteps;
}


float getTrajectoryAmplitudeMm(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0.0f : config->amplitudeMm;
}


float getTrajectoryFrequencyHz(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0.0f : config->frequencyHz;
}


float getTrajectoryPhaseDeg(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0.0f : config->phaseDeg;
}


float getTrajectoryOffsetMm(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0.0f : config->offsetMm;
}


float getTrajectoryRequiredPeakSPS(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0.0f : config->requiredPeakSPS;
}


unsigned long getTrajectoryRecommendedSPS(uint8_t axis)
{
    SineTrajectoryConfig *config = getTrajectoryConfig(axis);
    return config == nullptr ? 0 : config->recommendedSPS;
}


float getTrajectoryElapsedSeconds()
{
    if (!running)
    {
        return 0.0f;
    }

    unsigned long elapsedUs =
        static_cast<unsigned long>(micros() - startTimeUs);

    return static_cast<float>(elapsedUs) * 0.000001f;
}
