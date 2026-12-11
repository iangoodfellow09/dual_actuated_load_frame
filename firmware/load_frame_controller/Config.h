#pragma once
#include <stdint.h>
namespace loadframe {
constexpr char FIRMWARE_NAME[] = "DUAL_ACTUATOR_LOAD_FRAME";
constexpr char FIRMWARE_VERSION[] = "0.5.1";
constexpr uint32_t SERIAL_BAUD_RATE = 115200;
// Implemented profile, awaiting physical timing/accuracy qualification.
constexpr uint16_t SAMPLE_RATE_HZ = 100;
constexpr uint16_t MAX_SAMPLE_RATE_HZ = 500;
// Combined two-axis motion/recording qualified at 250 Hz on the real Mega.
// 500 Hz remains available for stationary monitoring; reject motion before
// starting rather than knowingly overloading the acquisition/transmit path.
constexpr uint16_t MAX_MOTION_SAMPLE_RATE_HZ = 250;
inline bool supportedSampleRate(uint16_t rate) {
    return rate == 100 || rate == 200 || rate == 250 || rate == 500;
}
constexpr uint32_t MAX_STEP_SPS = 5000;
// Leave main-loop/ADC service time on the 16 MHz AVR while both axes are moving.
constexpr uint32_t PULSE_TIMER_HZ = 5000;
constexpr uint32_t PULSE_TICK_US = 1000000UL / PULSE_TIMER_HZ;
constexpr uint8_t STEP_HIGH_US = 5;  // DM542T minimum high time is 2.5 us.
constexpr uint16_t PLANNER_LEASE_TICKS = 50000UL / PULSE_TICK_US;
static_assert(MAX_STEP_SPS <= PULSE_TIMER_HZ, "At most one STEP edge per timer tick");
static_assert(STEP_HIGH_US < PULSE_TICK_US / 2, "Retain a long low interval between pulses");
constexpr uint32_t VELOCITY_UPDATE_US = 4000;
constexpr uint32_t TRAJECTORY_UPDATE_US = 4000;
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
// Optional E-stop auxiliary: NC to ground; open is tripped when monitored.
// Travel limits: the planned NO contacts close to ground at the end of travel.
// An open NO input means "not triggered"; it cannot establish switch presence.
constexpr uint8_t ESTOP_PIN = 22;
constexpr uint8_t AXIS1_MIN_PIN = 23;
constexpr uint8_t AXIS1_MAX_PIN = 24;
constexpr uint8_t AXIS2_MIN_PIN = 25;
constexpr uint8_t AXIS2_MAX_PIN = 26;
constexpr bool LIMIT_SWITCHES_NORMALLY_CLOSED = false;
// Physical E-stop cuts actuator PSU power directly; D22 has no auxiliary input.
constexpr bool MONITOR_ESTOP_AUXILIARY = false;
constexpr uint8_t INTERLOCK_NC_MASK = 0x01 | (LIMIT_SWITCHES_NORMALLY_CLOSED ? 0x1e : 0x00);
constexpr uint8_t INTERLOCK_ENABLED_MASK = 0x1e | (MONITOR_ESTOP_AUXILIARY ? 0x01 : 0x00);
constexpr bool INTERLOCK_PROFILE_CONFIGURED = true;
// Electronic stop holds torque; independent hardware controls brake/power policy.
constexpr bool DISABLE_DRIVERS_ON_FAULT = false;
constexpr uint8_t ADC_BITS = 10;
constexpr uint16_t ADC_MAX_COUNT = (1U << ADC_BITS) - 1;
constexpr uint8_t ADC_BUFFER_SCANS = 8;
}  // namespace loadframe
