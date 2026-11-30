#include <Arduino.h>
#include "Safety.h"
#include "Config.h"
namespace loadframe {
void initializeSafety() {
    if (MONITOR_ESTOP_AUXILIARY) pinMode(ESTOP_PIN, INPUT_PULLUP);
    pinMode(AXIS1_MIN_PIN, INPUT_PULLUP);
    pinMode(AXIS1_MAX_PIN, INPUT_PULLUP);
    pinMode(AXIS2_MIN_PIN, INPUT_PULLUP);
    pinMode(AXIS2_MAX_PIN, INPUT_PULLUP);
}
uint8_t readActiveInterlocks() { return interlocksFromPinLevels(PINA, INTERLOCK_NC_MASK) & INTERLOCK_ENABLED_MASK; }
}
