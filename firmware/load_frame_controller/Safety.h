#pragma once
#include <stdint.h>
namespace loadframe {
/** Configure fail-open normally-closed interlock inputs on Mega D22..D26. */
void initializeSafety();
/** Bit0 emergency stop, bits1..4 axis1min/max, axis2min/max; high is active. */
uint8_t readActiveInterlocks();
}
