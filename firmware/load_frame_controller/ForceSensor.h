#pragma once
#include <stdint.h>
namespace loadframe {
/** Convert one raw channel using the measured reference and active affine fit. */
float forceFromRaw(uint8_t channel, uint16_t raw, bool tared);
}
