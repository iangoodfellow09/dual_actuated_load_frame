#pragma once
#include "ControllerCore.h"
namespace loadframe {
extern ControllerCore controllerCore;
/** Service local state and update driver output levels. */
void updateController();
}
