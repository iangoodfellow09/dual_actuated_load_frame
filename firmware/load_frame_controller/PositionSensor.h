#pragma once
#include <stdint.h>
namespace loadframe {
/** Read estimated displacement relative to operator zero, never an encoder value. */
float estimatedPositionMm(uint8_t axis);
}
