#pragma once
#include <stdint.h>
namespace loadframe {
constexpr char FIRMWARE_NAME[] = "DUAL_ACTUATOR_LOAD_FRAME";
constexpr char FIRMWARE_VERSION[] = "0.4.0";
constexpr uint32_t SERIAL_BAUD_RATE = 115200;
// Implemented profile, awaiting physical timing/accuracy qualification.
constexpr uint16_t SAMPLE_RATE_HZ = 100;
constexpr uint32_t MAX_STEP_SPS = 5000;
constexpr uint32_t PULSE_TIMER_HZ = 20000;
constexpr uint32_t PULSE_TICK_US = 1000000UL / PULSE_TIMER_HZ;
constexpr uint32_t VELOCITY_UPDATE_US = 1000;
constexpr uint32_t TRAJECTORY_UPDATE_US = 2000;
constexpr uint32_t HEARTBEAT_TIMEOUT_US = 500000;
constexpr uint32_t SAMPLE_STALE_US = 50000;
constexpr uint16_t MAX_JOG_LEASE_MS = 250;
constexpr uint16_t MIN_JOG_LEASE_MS = 50;
constexpr uint32_t MAX_DURATION_MS = 86400000UL;
constexpr float MAX_SINE_FREQUENCY_HZ = 10.0f;
constexpr float TRAJECTORY_SPEED_MARGIN = 1.20f;
constexpr uint8_t MOTOR_STEP_PINS[2] = {8, 11};
constexpr uint8_t MOTOR_DIR_PINS[2] = {9, 12};
constexpr uint8_t MOTOR_ENABLE_PINS[2] = {10, 13};
constexpr uint8_t LOAD_CELL_PINS[2] = {0, 1};  // A0/A1 ADC channel numbers.
// NC contacts to ground; INPUT_PULLUP means open wiring is tripped.
constexpr uint8_t ESTOP_PIN = 22;
constexpr uint8_t AXIS1_MIN_PIN = 23;
constexpr uint8_t AXIS1_MAX_PIN = 24;
constexpr uint8_t AXIS2_MIN_PIN = 25;
constexpr uint8_t AXIS2_MAX_PIN = 26;
constexpr bool INTERLOCK_PROFILE_CONFIGURED = true;
// Electronic stop holds torque; independent hardware controls brake/power policy.
constexpr bool DISABLE_DRIVERS_ON_FAULT = false;
constexpr uint8_t ADC_BITS = 10;
constexpr uint16_t ADC_MAX_COUNT = (1U << ADC_BITS) - 1;
constexpr uint8_t ADC_BUFFER_SCANS = 8;
}  // namespace loadframe
