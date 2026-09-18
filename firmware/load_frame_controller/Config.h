#pragma once

#include <Arduino.h>


/*
 * ============================================================
 * FIRMWARE
 * ============================================================
 */

constexpr char FIRMWARE_NAME[] = "DUAL_ACTUATOR_LOAD_FRAME";
constexpr char FIRMWARE_VERSION[] = "0.3.0";


/*
 * ============================================================
 * SERIAL
 * ============================================================
 */

constexpr unsigned long SERIAL_BAUD_RATE = 115200;
constexpr unsigned long SERIAL_TIMEOUT_MS = 25;


/*
 * ============================================================
 * AXIS 1 - DM542T
 * ============================================================
 */

constexpr uint8_t MOTOR1_STEP_PIN = 8;
constexpr uint8_t MOTOR1_DIR_PIN  = 9;
constexpr uint8_t MOTOR1_EN_PIN   = 10;


/*
 * ============================================================
 * AXIS 2 - DM542T
 * ============================================================
 */

constexpr uint8_t MOTOR2_STEP_PIN = 11;
constexpr uint8_t MOTOR2_DIR_PIN  = 12;
constexpr uint8_t MOTOR2_EN_PIN   = 13;


/*
 * ============================================================
 * DM542T LOGIC
 * ============================================================
 *
 * Known-good common-anode wiring:
 * ENABLE LOW  = enabled
 * ENABLE HIGH = disabled
 */

constexpr uint8_t MOTOR_ENABLE_LEVEL  = LOW;
constexpr uint8_t MOTOR_DISABLE_LEVEL = HIGH;
constexpr uint8_t MOTOR_FORWARD_LEVEL = HIGH;
constexpr uint8_t MOTOR_REVERSE_LEVEL = LOW;


/*
 * ============================================================
 * STEP TIMING
 * ============================================================
 */

constexpr unsigned long DIR_SETUP_US = 10;
constexpr unsigned long STEP_HIGH_US = 5;

constexpr unsigned long DEFAULT_STEP_SPS = 1000;
constexpr unsigned long MIN_STEP_SPS = 50;
constexpr unsigned long MAX_STEP_SPS = 5000;

constexpr unsigned long MAX_MANUAL_STEPS = 20000;


/*
 * ============================================================
 * STEP-BASED POSITION CALIBRATION
 * ============================================================
 *
 * Leave these at 0 until you know the actual mechanical
 * calibration. Use CAL,<axis>,<steps_per_mm> at runtime.
 */

constexpr float DEFAULT_AXIS1_STEPS_PER_MM = 0.0f;
constexpr float DEFAULT_AXIS2_STEPS_PER_MM = 0.0f;
constexpr float MAX_ALLOWED_STEPS_PER_MM = 1000000.0f;


/*
 * ============================================================
 * FEED-FORWARD SINE TRAJECTORY
 * ============================================================
 */

// Two sine evaluations every 2 ms is conservative for an AVR Mega.
constexpr unsigned long TRAJECTORY_UPDATE_US = 2000;

// Mathematical configuration limit. Actual usable frequency also
// depends on amplitude and steps/mm through the peak SPS check.
constexpr float MAX_SINE_FREQUENCY_HZ = 10.0f;

// IMPORTANT: Set this to a value that is safe for the actual fixture.
constexpr float MAX_ABS_TRAJECTORY_MM = 25.0f;

// Extra pulse-rate headroom used when converting sine velocity to SPS.
constexpr float TRAJECTORY_SPEED_MARGIN = 1.20f;
