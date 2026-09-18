#include "Communication.h"
#include "MotorController.h"
#include "ForceSensor.h"
#include "PositionSensor.h"
#include "Controller.h"
#include "Trajectory.h"
#include "Safety.h"


void setup()
{
    // Motor hardware first so both DM542T drivers begin disabled.
    initializeMotors();

    // Position is step-based in this firmware version.
    initializePositionSensors();

    // Load-cell feedback is intentionally disabled for now.
    initializeForceSensors();

    initializeTrajectory();
    initializeController();
    initializeSafety();

    initializeCommunication();
}


void loop()
{
    // Keep serial responsive.
    processSerialCommunication();

    // Service pulses before doing trajectory math.
    updateMotion();

    // Compute the latest feed-forward sine position targets.
    updateTrajectory();

    // Forward trajectory targets to the motor position follower.
    updateController();

    // Service pulses again to minimize timing latency.
    updateMotion();
}
