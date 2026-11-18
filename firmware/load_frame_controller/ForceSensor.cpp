#include <math.h>
#include "ForceSensor.h"
#include "Controller.h"
#include "Config.h"
namespace loadframe {
float forceFromRaw(uint8_t channel, uint16_t raw, bool tared) {
    if (channel > 1 || !controllerCore.calibration(channel).configured) return NAN;
    const Calibration &fit = controllerCore.calibration(channel);
    float force = fit.slope * (raw * controllerCore.referenceVoltage() / ADC_MAX_COUNT) + fit.intercept;
    return force - (tared ? fit.tareN : 0.0f);
}
}
