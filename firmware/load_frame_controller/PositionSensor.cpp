#include <math.h>
#include "PositionSensor.h"
#include "Controller.h"
namespace loadframe {
float estimatedPositionMm(uint8_t axis) {
    if (axis > 1 || !controllerCore.axis(axis).configured) return NAN;
    MotionSnapshot motion;
    controllerCore.snapshot(motion);
    return static_cast<float>(static_cast<int64_t>(motion.position[axis]) - controllerCore.displayZero(axis))
        / controllerCore.axis(axis).stepsPerMm;
}
}
