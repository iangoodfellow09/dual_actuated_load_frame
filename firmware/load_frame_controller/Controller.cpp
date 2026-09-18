#include "Controller.h"
#include "MotorController.h"
#include "Trajectory.h"


void initializeController()
{
    // No closed-loop state in the feed-forward firmware version.
}


void updateController()
{
    if (!trajectoryRunning())
    {
        return;
    }

    if (trajectoryAxisConfigured(1))
    {
        setAxisTargetPositionSteps(
            1,
            getTrajectoryTargetSteps(1)
        );
    }

    if (trajectoryAxisConfigured(2))
    {
        setAxisTargetPositionSteps(
            2,
            getTrajectoryTargetSteps(2)
        );
    }
}
