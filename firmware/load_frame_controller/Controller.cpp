#include "Controller.h"
#include "MotorController.h"
#include "Safety.h"
namespace loadframe {
ControllerCore controllerCore;
void updateController() {
    controllerCore.service(deviceTimeUs(), readActiveInterlocks());
    updateMotorEnables();
}
}
