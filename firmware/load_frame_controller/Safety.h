#pragma once


/*
 * ============================================================
 * SOFTWARE SAFETY STATUS
 * ============================================================
 *
 * The sine generator enforces configured displacement and pulse-
 * rate limits. This module remains a placeholder for future hard
 * limit switches, watchdogs, and sensor fault handling.
 *
 * A physical emergency stop and hardware travel protection should
 * not be replaced by this software layer.
 */

void initializeSafety();
bool safetyFaultActive();
