#pragma once
#include "Types.h"
namespace loadframe {
/** Configure Timer5/ADC without starting capture. AVcc is the fixed ADC reference. */
void initializeAcquisition();
/** Apply requested start/stop, drain conversions, and seal final acquisition counts. */
void serviceAcquisition();
/** Pop a completed scan from the bounded ISR queue. */
bool popAcquisitionScan(RawScan &scan);
/** Indicate whether a completed scan is waiting without consuming it. */
bool acquisitionScanAvailable();
}
