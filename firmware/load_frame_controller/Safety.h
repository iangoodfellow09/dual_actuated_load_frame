#pragma once
#include <stdint.h>
namespace loadframe {
/** Configure pull-ups for enabled auxiliary inputs and NO/NC travel contacts. */
void initializeSafety();
/** Normalize electrical pin levels into active faults, independent of polarity. */
constexpr uint8_t interlocksFromPinLevels(uint8_t highLevels, uint8_t normallyClosedMask) {
    return (highLevels ^ static_cast<uint8_t>(~normallyClosedMask)) & 0x1f;
}
/** Bit0 emergency stop, bits1..4 axis1min/max, axis2min/max; set means active. */
uint8_t readActiveInterlocks();
}
