#pragma once


/*
 * ============================================================
 * FEED-FORWARD POSITION COMMAND LAYER
 * ============================================================
 *
 * No load-cell or external position feedback is used.
 * The controller forwards trajectory step targets to the motor
 * pulse generator.
 */

void initializeController();
void updateController();
