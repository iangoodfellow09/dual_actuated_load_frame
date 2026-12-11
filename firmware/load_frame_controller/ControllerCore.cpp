#include "ControllerCore.h"

#include <limits.h>
#include <math.h>
#include <string.h>

#ifdef __AVR__
#include <util/atomic.h>
#define LF_ATOMIC ATOMIC_BLOCK(ATOMIC_RESTORESTATE)
#else
#define LF_ATOMIC for (bool lfOnce = true; lfOnce; lfOnce = false)
#endif

namespace loadframe {
namespace {
constexpr float PI2 = 6.2831853071795864769f;
constexpr float Q16 = 65536.0f;
constexpr double Q32 = 4294967296.0;
constexpr uint16_t OPERATOR_STOP_FAULT = 2048;
float limitFloat(float value, float minimum, float maximum) {
    return value < minimum ? minimum : (value > maximum ? maximum : value);
}
bool finiteRange(float value, float minimum, float maximum) {
    return isfinite(value) && value >= minimum && value <= maximum;
}
bool validAxis(uint8_t axis) { return axis == 1 || axis == 2; }
}

ControllerCore::ControllerCore() {
    memset(axes_, 0, sizeof(axes_));
    memset(calibration_, 0, sizeof(calibration_));
    memset(&recipe_, 0, sizeof(recipe_));
    memset(pulse_, 0, sizeof(pulse_));
    memset(velocity_, 0, sizeof(velocity_));
    memset(manualSpeed_, 0, sizeof(manualSpeed_));
    memset(trajectoryFeedForward_, 0, sizeof(trajectoryFeedForward_));
    memset(jogExpiry_, 0, sizeof(jogExpiry_));
    memset(jogging_, 0, sizeof(jogging_));
    memset(displayZero_, 0, sizeof(displayZero_));
    memset(latestRaw_, 0, sizeof(latestRaw_));
    memset(controlForce_, 0, sizeof(controlForce_));
    memset(forceStart_, 0, sizeof(forceStart_));
    memset(forceVelocity_, 0, sizeof(forceVelocity_));
    memset(trackingSince_, 0, sizeof(trackingSince_));
    lastForceControlUs_ = 0;
    referenceMask_ = 0;
    pendingPulseFaults_ = 0;
    pulseEnabled_ = false;
    plannerTicksRemaining_ = PLANNER_LEASE_TICKS;
    state_ = DISARMED;
    faults_ = 0;
    enabled_ = acquisitionRequested_ = acquisitionActive_ = false;
    interlocks_ = 0;
    sampleRate_ = SAMPLE_RATE_HZ;
    adcReferenceV_ = 5.0f;
    lastHeartbeatUs_ = lastSampleUs_ = lastVelocityUs_ = lastTrajectoryUs_ = runStartUs_ = 0;
    runId_ = sampleSequence_ = scheduled_ = acquired_ = overruns_ = rxErrors_ = txDrops_ = finalSequence_ = 0;
    finalAcquisitionUs_ = 0;
    qualityFlags_ = stoppingReason_ = 0;
    eventRead_ = eventWrite_ = eventCount_ = 0;
}

void ControllerCore::snapshot(MotionSnapshot &output) const {
    LF_ATOMIC {
        for (uint8_t index = 0; index < 2; ++index) {
            output.position[index] = pulse_[index].position;
            output.target[index] = pulse_[index].target;
            output.rateQ16[index] = pulse_[index].rateQ16;
        }
    }
}

void ControllerCore::snapshotScanMotion(RawScan &output) const {
    LF_ATOMIC {
        output.position[0] = pulse_[0].position; output.position[1] = pulse_[1].position;
        output.target[0] = pulse_[0].target; output.target[1] = pulse_[1].target;
    }
}

bool ControllerCore::allStationary() const {
    MotionSnapshot motion;
    snapshot(motion);
    return motion.position[0] == motion.target[0] && motion.position[1] == motion.target[1]
        && motion.rateQ16[0] == 0 && motion.rateQ16[1] == 0;
}

bool ControllerCore::canConfigure() const {
    return state_ != ARMED && state_ != RUNNING && state_ != STOPPING && state_ != MANUAL && allStationary();
}

bool ControllerCore::axisReady(uint8_t index) const {
    return axes_[index].configured && (referenceMask_ & (1U << index));
}

bool ControllerCore::towardLimit(uint8_t index, int8_t direction) const {
    uint8_t shift = index ? 3 : 1;
    return interlocks_ & (1U << (shift + (direction > 0 ? 1 : 0)));
}

bool ControllerCore::millimetersToSteps(uint8_t index, float mm, int32_t &steps) const {
    if (!axes_[index].configured || !isfinite(mm)) return false;
    double count = static_cast<double>(mm) * axes_[index].stepsPerMm;
    // Conservative range avoids the AVR float-rounded INT32_MAX boundary.
    if (count < -2147483000.0 || count > 2147483000.0) return false;
    steps = static_cast<int32_t>(lround(count));
    return true;
}

void ControllerCore::setTarget(uint8_t index, int32_t target) {
    LF_ATOMIC { pulse_[index].target = target; }
}

void ControllerCore::setVelocity(uint8_t index, float stepsPerSecond) {
    float bounded = limitFloat(stepsPerSecond, -static_cast<float>(MAX_STEP_SPS), static_cast<float>(MAX_STEP_SPS));
    int32_t rate = static_cast<int32_t>(bounded * Q16);
    LF_ATOMIC { pulse_[index].rateQ16 = rate; plannerTicksRemaining_ = PLANNER_LEASE_TICKS; }
}

void ControllerCore::haltAxis(uint8_t index) {
    LF_ATOMIC {
        pulse_[index].rateQ16 = 0;
        pulse_[index].target = pulse_[index].position;
        pulse_[index].accumulator = 0;
    }
    velocity_[index] = 0;
    jogging_[index] = false;
    jogExpiry_[index] = 0;
}

void ControllerCore::haltAll() {
    LF_ATOMIC { pulseEnabled_ = false; }
    haltAxis(0);
    haltAxis(1);
}

uint8_t ControllerCore::directionInvertMask() const {
    return (axes_[0].invertDirection ? 1 : 0) | (axes_[1].invertDirection ? 2 : 0);
}

void ControllerCore::emit(uint8_t code, uint64_t nowUs, uint16_t reason) {
    if (eventCount_ == 8) {
        // Keep the newest fault/end state visible; cumulative state remains queryable.
        eventRead_ = (eventRead_ + 1) % 8;
        --eventCount_;
        ++txDrops_;
    }
    DeviceEvent &event = events_[eventWrite_];
    event.code = code;
    event.timeUs = nowUs;
    event.runId = runId_;
    event.sequence = sampleSequence_;
    event.state = state_;
    event.reason = reason;
    event.scheduled = scheduled_;
    event.acquired = acquired_;
    event.overruns = overruns_;
    event.startForceN[0] = forceStart_[0]; event.startForceN[1] = forceStart_[1];
    eventWrite_ = (eventWrite_ + 1) % 8;
    ++eventCount_;
}

bool ControllerCore::popEvent(DeviceEvent &event) {
    if (!eventCount_) return false;
    event = events_[eventRead_];
    eventRead_ = (eventRead_ + 1) % 8;
    --eventCount_;
    return true;
}

void ControllerCore::latchFault(uint16_t reason, uint64_t nowUs) {
    haltAll();
    uint16_t added = reason & ~faults_;
    faults_ |= reason;
    state_ = FAULT;
    if (reason & FAULT_ESTOP) referenceMask_ = 0;
    if (reason & FAULT_HOST_TIMEOUT) {
        qualityFlags_ |= HOST_LOST;
        acquisitionRequested_ = false;
    }
    if (DISABLE_DRIVERS_ON_FAULT) {
        enabled_ = false;
        referenceMask_ = 0;
    }
    if (added) emit(FAULT_LATCHED, nowUs, faults_);
}

PulseOutput ControllerCore::pulseTick(uint8_t activeInterlocks) {
    PulseOutput output = {0, 0};
    if (activeInterlocks & 1) {
        pulseEnabled_ = false;
        pendingPulseFaults_ |= FAULT_ESTOP;
    }
    if (!pulseEnabled_) {
        for (uint8_t index = 0; index < 2; ++index)
            if (pulse_[index].direction > 0) output.direction |= 1U << index;
        return output;
    }
    const int32_t rates[2] = {pulse_[0].rateQ16, pulse_[1].rateQ16};
    if (!rates[0] && !rates[1]) {
        if (pulse_[0].direction > 0) output.direction |= 1;
        if (pulse_[1].direction > 0) output.direction |= 2;
        return output;
    }
    {
        if (!plannerTicksRemaining_ || --plannerTicksRemaining_ == 0) {
            pendingPulseFaults_ |= FAULT_INTERNAL;
            pulseEnabled_ = false;
            return output;
        }
    }
    // Read ISR-owned coordinates once. Repeated volatile 32-bit loads on the
    // 8-bit Mega were consuming acquisition/serial time at every 100 us tick.
    const int32_t positions[2] = {pulse_[0].position, pulse_[1].position};
    const int32_t targets[2] = {pulse_[0].target, pulse_[1].target};
    // Validate both axes before updating either emitted-step counter.
    for (uint8_t index = 0; index < 2; ++index) {
        PulseAxis &axis = pulse_[index];
        int8_t direction = rates[index] > 0 ? 1 : (rates[index] < 0 ? -1 : 0);
        if (!direction) continue;  // A holding-only axis cannot emit a bad step.
        const int32_t position = positions[index], target = targets[index];
        const int32_t minimum = axis.minimum, maximum = axis.maximum;
        uint8_t limitShift = index ? 3 : 1;
        uint8_t limitBit = 1U << (limitShift + (direction > 0 ? 1 : 0));
        uint16_t reason = 0;
        if (direction && (activeInterlocks & limitBit)) reason = limitBit;
        if (position < minimum || position > maximum) reason |= FAULT_CONFIGURATION;
        // Guard the next step as well as the current position. Floating-point
        // trajectory rounding must never permit even one pulse beyond travel.
        bool progressing = (direction > 0 && position < target)
            || (direction < 0 && position > target);
        if (progressing && ((direction > 0 && position >= maximum)
                         || (direction < 0 && position <= minimum)))
            reason |= FAULT_CONFIGURATION;
        if (reason) {
            pendingPulseFaults_ |= reason;
            pulseEnabled_ = false;
            return output;
        }
    }
    const uint32_t threshold = PULSE_TIMER_HZ * 65536UL;
    for (uint8_t index = 0; index < 2; ++index) {
        PulseAxis &axis = pulse_[index];
        int32_t rate = rates[index];
        int8_t direction = rate > 0 ? 1 : (rate < 0 ? -1 : 0);
        if (direction && axis.direction != direction) {
            axis.direction = direction;
            axis.directionWait = 1;
            axis.accumulator = 0;
        }
        if (axis.direction > 0) output.direction |= 1U << index;
        if (axis.directionWait) { --axis.directionWait; continue; }
        if (!direction || (direction > 0 && positions[index] >= targets[index])
                       || (direction < 0 && positions[index] <= targets[index])) {
            axis.accumulator = 0;
            continue;
        }
        uint32_t magnitude = static_cast<uint32_t>(rate < 0 ? -rate : rate);
        axis.accumulator += magnitude;
        if (axis.accumulator >= threshold) {
            int32_t next = positions[index] + direction;
            axis.accumulator -= threshold;
            axis.position = next;
            output.steps |= 1U << index;
        }
    }
    return output;
}

bool ControllerCore::validRecipe(const Recipe &recipe) const {
    if (!recipe.axisMask || recipe.axisMask > 3 || recipe.durationMs < 1000 || recipe.durationMs > MAX_DURATION_MS)
        return false;
    for (uint8_t index = 0; index < 2; ++index) {
        const AxisRecipe &axisRecipe = recipe.axes[index];
        const AxisConfiguration &configuration = axes_[index];
        if (recipe.mode) {
            if (recipe.mode > 3 || !isfinite(axisRecipe.centerMm)
                || !finiteRange(axisRecipe.frequencyHz, .001f, 10)
                || !finiteRange(axisRecipe.phaseDeg, 0, 360)
                || !finiteRange(axisRecipe.rampS, .1f, 86400)) return false;
            if (!(recipe.axisMask & (1U << index))) continue;
            if (!configuration.configured || axisRecipe.centerMm < configuration.minimumMm
                || axisRecipe.centerMm > configuration.maximumMm) return false;
            if (recipe.mode == 3) {
                const Calibration &cal = calibration_[index];
                if (!cal.configured || !cal.limitsConfigured
                    || !finiteRange(axisRecipe.forceLowN, -889.6444f, 889.6444f)
                    || !finiteRange(axisRecipe.forceHighN, -889.6444f, 889.6444f)
                    || axisRecipe.forceLowN >= axisRecipe.forceHighN
                    || !finiteRange(axisRecipe.gain, .000001f, 100)
                    || !finiteRange(axisRecipe.controlSpeed, .001f, configuration.maximumSpeedMmS)
                    || !finiteRange(axisRecipe.trackingToleranceN, .01f, 889.6444f)
                    || (axisRecipe.forcePolarity != -1 && axisRecipe.forcePolarity != 1)
                    || !isfinite(axisRecipe.controlMinMm) || !isfinite(axisRecipe.controlMaxMm)
                    || axisRecipe.controlMinMm < configuration.minimumMm
                    || axisRecipe.controlMinMm >= axisRecipe.centerMm
                    || axisRecipe.controlMaxMm <= axisRecipe.centerMm
                    || axisRecipe.controlMaxMm > configuration.maximumMm
                    || axisRecipe.forceLowN + cal.tareN <= cal.minimumForceN
                    || axisRecipe.forceHighN + cal.tareN >= cal.maximumForceN
                    || fabsf(axisRecipe.forceLowN + cal.tareN) > 889.6444f
                    || fabsf(axisRecipe.forceHighN + cal.tareN) > 889.6444f) return false;
            } else {
                float end = axisRecipe.centerMm + axisRecipe.targetMm;
                if (!isfinite(axisRecipe.targetMm) || end < configuration.minimumMm || end > configuration.maximumMm
                    || fabsf(axisRecipe.targetMm) * configuration.stepsPerMm < .5f) return false;
                float v = PI2 * .5f * axisRecipe.frequencyHz * fabsf(axisRecipe.targetMm);
                float a = PI2 * axisRecipe.frequencyHz * v;
                if (recipe.mode == 2) {
                    v = PI2 * .25f * fabsf(axisRecipe.targetMm) / axisRecipe.rampS;
                    a = PI2 * .5f * v / axisRecipe.rampS;
                    if (axisRecipe.rampS + axisRecipe.phaseDeg / (360 * axisRecipe.frequencyHz) > recipe.durationMs * .001f) return false;
                }
                if (v * TRAJECTORY_SPEED_MARGIN > configuration.maximumSpeedMmS
                    || a * TRAJECTORY_SPEED_MARGIN > configuration.accelerationMmS2) return false;
            }
            continue;
        }
        // Both wire records are converted to phase accumulators below, even
        // when an axis is disabled. Reject NaN/overflow inputs before any cast.
        if (!isfinite(axisRecipe.centerMm)
            || !finiteRange(axisRecipe.amplitudeMm, 0, 1000000)
            || !finiteRange(axisRecipe.frequencyHz, 0.000001f, MAX_SINE_FREQUENCY_HZ)
            || !isfinite(axisRecipe.phaseDeg)) return false;
        if (!(recipe.axisMask & (1U << index))) continue;
        if (!configuration.configured) return false;
        if (axisRecipe.centerMm - axisRecipe.amplitudeMm < configuration.minimumMm
            || axisRecipe.centerMm + axisRecipe.amplitudeMm > configuration.maximumMm) return false;
        float peakVelocity = PI2 * axisRecipe.frequencyHz * axisRecipe.amplitudeMm;
        float peakAcceleration = PI2 * axisRecipe.frequencyHz * peakVelocity;
        if (peakVelocity * TRAJECTORY_SPEED_MARGIN > configuration.maximumSpeedMmS
            || peakAcceleration * TRAJECTORY_SPEED_MARGIN > configuration.accelerationMmS2) return false;
    }
    return true;
}

float ControllerCore::phaseRadians(uint8_t index, uint64_t elapsedUs) const {
    const AxisRecipe &axisRecipe = recipe_.axes[index];
    // AVR 64-bit division in every target/velocity evaluation starves UART.
    // Split 2^32 us into 4294 seconds + 967296 us using bounded 32-bit
    // arithmetic for the entire 24 h run. Whole-second Q32 phase remains
    // exact modulo one turn; only the current sub-second phase uses float.
    // Recomputing from absolute time avoids cumulative integration drift.
    const uint32_t high = static_cast<uint32_t>(elapsedUs >> 32);
    const uint32_t low = static_cast<uint32_t>(elapsedUs);
    uint32_t seconds, fractionUs;
    if (high <= 20) {
        const uint32_t remainder = high * 967296UL + low % 1000000UL;
        seconds = high * 4294UL + low / 1000000UL + remainder / 1000000UL;
        fractionUs = remainder % 1000000UL;
    } else {
        seconds = static_cast<uint32_t>(elapsedUs / 1000000ULL);
        fractionUs = static_cast<uint32_t>(elapsedUs % 1000000ULL);
    }
    const uint32_t whole = seconds * static_cast<uint32_t>(axisRecipe.frequencyQ32) + axisRecipe.initialPhaseQ32;
    float turns = static_cast<float>(whole) * (1.0f / 4294967296.0f)
        + static_cast<float>(fractionUs) * .000001f * axisRecipe.frequencyHz;
    turns -= static_cast<uint8_t>(turns);  // bounded to < 11 turns, frequency <= 10 Hz
    return turns * PI2;
}

int32_t ControllerCore::trajectoryTarget(uint8_t index, uint64_t elapsedUs) const {
    const AxisRecipe &axisRecipe = recipe_.axes[index];
    float position;
    if (recipe_.mode) {
        uint64_t relativeUs = delayedTime(index, elapsedUs);
        float t = relativeUs * .000001f;
        float q = recipe_.mode == 2 ? .5f * (1 - cosf(PI2 * .5f * fminf(1, t / axisRecipe.rampS)))
                                   : .5f * (1 - cosf(phaseRadians(index, relativeUs)));
        position = axisRecipe.centerMm + (recipe_.mode == 3 ? 0 : axisRecipe.targetMm * q);
    } else position = axisRecipe.centerMm + axisRecipe.amplitudeMm * sinf(phaseRadians(index, elapsedUs));
    int32_t steps = 0;
    if (!millimetersToSteps(index, position, steps)) return 0;
    if (steps < axes_[index].minimumSteps) steps = axes_[index].minimumSteps;
    if (steps > axes_[index].maximumSteps) steps = axes_[index].maximumSteps;
    return steps;
}

float ControllerCore::trajectoryVelocity(uint8_t index, uint64_t elapsedUs) const {
    const AxisRecipe &axisRecipe = recipe_.axes[index];
    if (recipe_.mode == 3) return forceVelocity_[index];
    if (recipe_.mode) {
        uint64_t relativeUs = delayedTime(index, elapsedUs);
        float t = relativeUs * .000001f;
        if (t <= 0 || (recipe_.mode == 2 && t >= axisRecipe.rampS)) return 0;
        float omega = recipe_.mode == 2 ? PI2 * .5f / axisRecipe.rampS : PI2 * axisRecipe.frequencyHz;
        float phase = recipe_.mode == 2 ? omega * t : phaseRadians(index, relativeUs);
        return axisRecipe.targetMm * .5f * omega * sinf(phase) * axes_[index].stepsPerMm;
    }
    return PI2 * axisRecipe.frequencyHz * axisRecipe.amplitudeMm * cosf(phaseRadians(index, elapsedUs))
        * axes_[index].stepsPerMm;
}

uint64_t ControllerCore::delayedTime(uint8_t index, uint64_t elapsedUs, bool includeRamp) const {
    const AxisRecipe &a = recipe_.axes[index];
    uint64_t delay = a.startDelayUs;
    if (includeRamp) delay += static_cast<uint64_t>(static_cast<double>(a.rampS) * 1000000.0);
    return elapsedUs > delay ? elapsedUs - delay : 0;
}

float ControllerCore::forceTarget(uint8_t index, uint64_t elapsedUs) const {
    const AxisRecipe &a = recipe_.axes[index];
    float elapsedS = elapsedUs * .000001f;
    if (elapsedS < a.rampS) return forceStart_[index] + (a.forceLowN - forceStart_[index])
        * .5f * (1 - cosf(PI2 * .5f * elapsedS / a.rampS));
    float phase = phaseRadians(index, delayedTime(index, elapsedUs, true));
    return a.forceLowN + (a.forceHighN - a.forceLowN) * .5f * (1 - cosf(phase));
}

void ControllerCore::serviceForceControl(uint64_t nowUs) {
    // Fixed 100 Hz local feedback; DAQ rates do not change the controller tuning.
    if (nowUs - lastForceControlUs_ < 10000) return;
    lastForceControlUs_ = nowUs;
    MotionSnapshot motion; snapshot(motion);
    float elapsed = (nowUs - runStartUs_) * .000001f;
    for (uint8_t i = 0; i < 2; ++i) {
        if (!(recipe_.axisMask & (1U << i))) continue;
        const AxisRecipe &a = recipe_.axes[i];
        const Calibration &c = calibration_[i];
        float force = c.slope * (latestRaw_[i] * adcReferenceV_ / ADC_MAX_COUNT) + c.intercept - c.tareN;
        // One-pole 20 Hz low-pass at the fixed 100 Hz control update rate.
        controlForce_[i] += .71539046f * (force - controlForce_[i]);
        float error = forceTarget(i, nowUs - runStartUs_) - controlForce_[i];
        if (elapsed >= a.rampS && fabsf(error) > a.trackingToleranceN) {
            if (!trackingSince_[i]) trackingSince_[i] = nowUs;
            if (nowUs - trackingSince_[i] >= 2000000) { latchFault(FAULT_FORCE_TRACKING, nowUs); return; }
        } else trackingSince_[i] = 0;
        float speed = limitFloat(a.gain * error * a.forcePolarity, -a.controlSpeed, a.controlSpeed);
        int32_t lo = 0, hi = 0;
        if (!millimetersToSteps(i, a.controlMinMm, lo) || !millimetersToSteps(i, a.controlMaxMm, hi)) {
            latchFault(FAULT_CONFIGURATION, nowUs); return;
        }
        float stopSteps = velocity_[i] * velocity_[i] / (2 * axes_[i].accelerationMmS2 * axes_[i].stepsPerMm);
        if ((speed > 0 && motion.position[i] + stopSteps >= hi)
            || (speed < 0 && motion.position[i] - stopSteps <= lo)) {
            latchFault(FAULT_FORCE_TRAVEL, nowUs); return;
        }
        forceVelocity_[i] = speed * axes_[i].stepsPerMm;
        setTarget(i, speed > 0 ? hi : speed < 0 ? lo : motion.position[i]);
    }
}

void ControllerCore::controlledStop(uint64_t nowUs, uint16_t reason) {
    MotionSnapshot motion;
    snapshot(motion);
    for (uint8_t index = 0; index < 2; ++index) {
        jogging_[index] = false;
        float acceleration = axes_[index].accelerationMmS2 * axes_[index].stepsPerMm;
        float velocity = velocity_[index];
        float distance = acceleration > 0 ? velocity * fabsf(velocity) / (2.0f * acceleration) : 0;
        int64_t target = static_cast<int64_t>(motion.position[index]) + static_cast<int32_t>(distance);
        if (target < axes_[index].minimumSteps) target = axes_[index].minimumSteps;
        if (target > axes_[index].maximumSteps) target = axes_[index].maximumSteps;
        setTarget(index, static_cast<int32_t>(target));
        manualSpeed_[index] = fabsf(velocity);
    }
    stoppingReason_ = reason;
    state_ = STOPPING;
    if (allStationary()) {
        state_ = enabled_ ? IDLE : DISARMED;
        emit(MOTION_STOPPED, nowUs, reason);
    }
}

void ControllerCore::resetAcquisitionCounters() {
    sampleSequence_ = scheduled_ = acquired_ = overruns_ = finalSequence_ = 0;
    finalAcquisitionUs_ = lastSampleUs_ = 0;
    qualityFlags_ = 0;
}

ErrorCode ControllerCore::command(uint8_t opcode, Reader &body, Writer &reply, uint64_t nowUs) {
    if (opcode == HELLO || opcode == GET_CAPABILITIES || opcode == GET_STATE) {
        if (!body.finished()) return BAD_LENGTH;
        if (opcode == GET_STATE) writeStatus(reply, nowUs); else writeCapabilities(reply);
        if (opcode == HELLO) lastHeartbeatUs_ = nowUs;
        return NO_ERROR;
    }
    if (opcode == HEARTBEAT) {
        uint8_t healthy = body.u8();
        if (!body.finished()) return BAD_LENGTH;
        if (healthy > 1) return BAD_VALUE;
        if (healthy) lastHeartbeatUs_ = nowUs;
        else if (enabled_ || state_ == RUNNING || state_ == ARMED) latchFault(FAULT_HOST_TIMEOUT, nowUs);
        return NO_ERROR;
    }
    if (opcode == SET_AXIS) {
        uint8_t number = body.u8();
        AxisConfiguration configuration = {};
        configuration.stepsPerMm = body.f32();
        configuration.minimumMm = body.f32();
        configuration.maximumMm = body.f32();
        configuration.maximumSpeedMmS = body.f32();
        configuration.accelerationMmS2 = body.f32();
        uint8_t inverted = body.u8();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure() || faults_) return BAD_STATE;
        if (!validAxis(number) || inverted > 1
            || !finiteRange(configuration.stepsPerMm, 0.000001f, 1000000)
            || !finiteRange(configuration.minimumMm, -1000000, 1000000)
            || !finiteRange(configuration.maximumMm, -1000000, 1000000)
            || configuration.minimumMm >= configuration.maximumMm
            || !finiteRange(configuration.maximumSpeedMmS, 0.000001f, 1000000)
            || !finiteRange(configuration.accelerationMmS2, 0.000001f, 1000000)
            || configuration.maximumSpeedMmS * configuration.stepsPerMm > MAX_STEP_SPS)
            return BAD_VALUE;
        double minimum = static_cast<double>(configuration.minimumMm) * configuration.stepsPerMm;
        double maximum = static_cast<double>(configuration.maximumMm) * configuration.stepsPerMm;
        if (minimum < -2147483000.0 || maximum > 2147483000.0 || minimum >= maximum) return BAD_VALUE;
        configuration.minimumSteps = static_cast<int32_t>(ceil(minimum));
        configuration.maximumSteps = static_cast<int32_t>(floor(maximum));
        if (configuration.minimumSteps >= configuration.maximumSteps) return BAD_VALUE;
        configuration.configured = true;
        configuration.invertDirection = inverted;
        uint8_t index = number - 1;
        axes_[index] = configuration;
        referenceMask_ &= ~(1U << index);
        recipe_.configured = false;
        LF_ATOMIC {
            pulse_[index].minimum = configuration.minimumSteps;
            pulse_[index].maximum = configuration.maximumSteps;
        }
        return NO_ERROR;
    }
    if (opcode == CLEAR_REFERENCES) {
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure()) return BAD_STATE;
        haltAll();
        referenceMask_ = 0;
        recipe_.configured = false;
        return NO_ERROR;
    }
    if (opcode == REFERENCE) {
        uint8_t number = body.u8();
        float machineMm = body.f32();
        if (!body.finished()) return BAD_LENGTH;
        // Record coordinates while stationary without releasing a vertical load.
        if (!canConfigure() || faults_) return BAD_STATE;
        if (!validAxis(number)) return BAD_VALUE;
        uint8_t index = number - 1;
        int32_t steps;
        if (!millimetersToSteps(index, machineMm, steps)) return BAD_VALUE;
        if (steps < axes_[index].minimumSteps || steps > axes_[index].maximumSteps) return LIMIT;
        LF_ATOMIC { pulse_[index].position = pulse_[index].target = steps; }
        displayZero_[index] = steps;
        referenceMask_ |= 1U << index;
        emit(REFERENCE_SET, nowUs);
        return NO_ERROR;
    }
    if (opcode == ZERO) {
        uint8_t number = body.u8();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure()) return BAD_STATE;
        if (number > 2) return BAD_VALUE;
        MotionSnapshot motion;
        snapshot(motion);
        for (uint8_t index = 0; index < 2; ++index)
            if (!number || number == index + 1) displayZero_[index] = motion.position[index];
        return NO_ERROR;
    }
    if (opcode == SET_CALIBRATION) {
        uint8_t number = body.u8();
        Calibration calibration = {};
        calibration.id = body.u32();
        calibration.slope = body.f32();
        calibration.intercept = body.f32();
        calibration.minimumV = body.f32();
        calibration.maximumV = body.f32();
        calibration.tareN = body.f32();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure()) return BAD_STATE;
        if (!validAxis(number) || !calibration.id || !isfinite(calibration.slope) || calibration.slope == 0
            || !isfinite(calibration.intercept) || !isfinite(calibration.tareN)
            || !finiteRange(calibration.minimumV, 0, adcReferenceV_)
            || !finiteRange(calibration.maximumV, 0, adcReferenceV_)
            || calibration.maximumV <= calibration.minimumV) return BAD_VALUE;
        calibration.configured = true;
        calibration_[number - 1] = calibration;
        return NO_ERROR;
    }
    if (opcode == SET_FORCE_LIMIT) {
        uint8_t number = body.u8();
        float minimum = body.f32(), maximum = body.f32();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure()) return BAD_STATE;
        if (!validAxis(number) || !isfinite(minimum) || !isfinite(maximum) || minimum >= maximum) return BAD_VALUE;
        Calibration &calibration = calibration_[number - 1];
        if (!calibration.configured) return NOT_READY;
        calibration.minimumForceN = minimum;
        calibration.maximumForceN = maximum;
        calibration.limitsConfigured = true;
        return NO_ERROR;
    }
    if (opcode == SET_ACQUISITION) {
        uint16_t rate = body.u16();
        float reference = body.f32();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure() || acquisitionActive_) return BAD_STATE;
        if (!supportedSampleRate(rate)) return UNSUPPORTED;
        if (!finiteRange(reference, 0.1f, 5.5f)) return BAD_VALUE;
        // The reference is measured AVcc, not a command to change ADC hardware reference.
        if (reference != adcReferenceV_) {
            for (uint8_t index = 0; index < 2; ++index) calibration_[index].configured = false;
        }
        sampleRate_ = rate;
        adcReferenceV_ = reference;
        return NO_ERROR;
    }
    if (opcode == SET_RECIPE || opcode == SET_TEST) {
        Recipe recipe = {};
        recipe.durationMs = body.u32();
        recipe.axisMask = body.u8();
        if (opcode == SET_TEST) recipe.mode = body.u8();
        if (opcode == SET_TEST && (recipe.mode < 1 || recipe.mode > 3)) return BAD_VALUE;
        for (uint8_t index = 0; index < 2; ++index) {
            AxisRecipe &configuration = recipe.axes[index];
            configuration.centerMm = body.f32();
            if (recipe.mode) configuration.targetMm = body.f32();
            else configuration.amplitudeMm = body.f32();
            configuration.frequencyHz = body.f32();
            configuration.phaseDeg = body.f32();
            if (recipe.mode) {
                configuration.rampS = body.f32();
                configuration.forceLowN = body.f32(); configuration.forceHighN = body.f32();
                configuration.gain = body.f32(); configuration.controlSpeed = body.f32();
                configuration.controlMinMm = body.f32(); configuration.controlMaxMm = body.f32();
                configuration.trackingToleranceN = body.f32(); configuration.forcePolarity = body.i8();
            }
            if (isfinite(configuration.phaseDeg)) {
                configuration.phaseDeg = fmodf(configuration.phaseDeg, 360.0f);
                if (configuration.phaseDeg < 0) configuration.phaseDeg += 360;
            }
        }
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure()) return BAD_STATE;
        if (!validRecipe(recipe)) return BAD_VALUE;
        for (uint8_t index = 0; index < 2; ++index) {
            AxisRecipe &configuration = recipe.axes[index];
            configuration.frequencyQ32 = static_cast<uint64_t>(static_cast<double>(configuration.frequencyHz) * Q32 + 0.5);
            configuration.initialPhaseQ32 = recipe.mode ? 0 : static_cast<uint32_t>(static_cast<double>(configuration.phaseDeg) / 360.0 * Q32);
            configuration.startDelayUs = recipe.mode ? static_cast<uint64_t>(static_cast<double>(configuration.phaseDeg) * 1000000.0 / (360.0 * configuration.frequencyHz)) : 0;
        }
        recipe.configured = true;
        recipe_ = recipe;
        return NO_ERROR;
    }
    if (opcode == ENABLE) {
        if (!body.finished()) return BAD_LENGTH;
        if (faults_ || state_ != DISARMED || (interlocks_ & 1)) return BAD_STATE;
        if (!axes_[0].configured && !axes_[1].configured) return NOT_READY;
        enabled_ = true;
        pulseEnabled_ = true;
        state_ = IDLE;
        lastHeartbeatUs_ = nowUs;
        lastVelocityUs_ = nowUs;
        return NO_ERROR;
    }
    if (opcode == DISABLE) {
        if (!body.finished()) return BAD_LENGTH;
        haltAll();
        enabled_ = false;
        referenceMask_ = 0;
        if (!faults_) state_ = DISARMED;
        emit(MOTION_STOPPED, nowUs, 2);
        return NO_ERROR;
    }
    if (opcode == MOVE || opcode == JOG) {
        uint8_t number = body.u8();
        int8_t direction = 0;
        float distance = 0;
        float speed;
        uint16_t lease = 0;
        if (opcode == MOVE) { distance = body.f32(); speed = body.f32(); }
        else { direction = body.i8(); speed = body.f32(); lease = body.u16(); }
        if (!body.finished()) return BAD_LENGTH;
        if (!validAxis(number) || !isfinite(speed) || speed <= 0) return BAD_VALUE;
        uint8_t index = number - 1;
        if (!enabled_ || faults_ || (state_ != IDLE && state_ != MANUAL)) return BAD_STATE;
        if (sampleRate_ > MAX_MOTION_SAMPLE_RATE_HZ) return UNSUPPORTED;
        if (!axisReady(index)) return NOT_READY;
        if (speed > axes_[index].maximumSpeedMmS) return LIMIT;
        MotionSnapshot motion;
        snapshot(motion);
        if (opcode == MOVE) {
            if (!isfinite(distance) || distance == 0) return BAD_VALUE;
            if (motion.position[index] != motion.target[index] || motion.rateQ16[index]) return BUSY;
            int32_t relative;
            if (!millimetersToSteps(index, distance, relative) || !relative) return BAD_VALUE;
            int64_t target = static_cast<int64_t>(motion.position[index]) + relative;
            if (target < axes_[index].minimumSteps || target > axes_[index].maximumSteps) return LIMIT;
            direction = relative > 0 ? 1 : -1;
            if (towardLimit(index, direction)) return LIMIT;
            setTarget(index, static_cast<int32_t>(target));
            jogging_[index] = false;
        } else {
            if ((direction != -1 && direction != 1) || lease < MIN_JOG_LEASE_MS || lease > MAX_JOG_LEASE_MS) return BAD_VALUE;
            if (towardLimit(index, direction)) return LIMIT;
            if (!jogging_[index] && (motion.position[index] != motion.target[index] || motion.rateQ16[index])) return BUSY;
            if (jogging_[index] && ((motion.target[index] > motion.position[index] ? 1 : -1) != direction)) return BUSY;
            setTarget(index, direction > 0 ? axes_[index].maximumSteps : axes_[index].minimumSteps);
            jogging_[index] = true;
            jogExpiry_[index] = nowUs + static_cast<uint64_t>(lease) * 1000;
        }
        manualSpeed_[index] = speed * axes_[index].stepsPerMm;
        pulseEnabled_ = true;
        state_ = MANUAL;
        return NO_ERROR;
    }
    if (opcode == JOG_STOP) {
        uint8_t number = body.u8();
        if (!body.finished()) return BAD_LENGTH;
        if (number > 2) return BAD_VALUE;
        if (state_ != MANUAL && state_ != IDLE && state_ != FAULT && state_ != DISARMED) return BAD_STATE;
        for (uint8_t index = 0; index < 2; ++index)
            if (!number || number == index + 1) haltAxis(index);
        return NO_ERROR;
    }
    if (opcode == TARE) {
        uint8_t number = body.u8();
        if (!body.finished()) return BAD_LENGTH;
        if (!canConfigure() || !acquisitionActive_ || nowUs - lastSampleUs_ > SAMPLE_STALE_US) return BAD_STATE;
        if (number > 2) return BAD_VALUE;
        for (uint8_t index = 0; index < 2; ++index) {
            if (number && number != index + 1) continue;
            if (!calibration_[index].configured) return NOT_READY;
        }
        for (uint8_t index = 0; index < 2; ++index) {
            if (number && number != index + 1) continue;
            Calibration &calibration = calibration_[index];
            calibration.tareN = calibration.slope * (latestRaw_[index] * adcReferenceV_ / ADC_MAX_COUNT) + calibration.intercept;
        }
        return NO_ERROR;
    }
    if (opcode == ARM) {
        uint32_t run = body.u32();
        if (!body.finished()) return BAD_LENGTH;
        if (!run) return BAD_VALUE;
        if (!enabled_ || faults_ || state_ != IDLE || !allStationary()) return BAD_STATE;
        if (sampleRate_ > MAX_MOTION_SAMPLE_RATE_HZ) return UNSUPPORTED;
        if (!recipe_.configured || !validRecipe(recipe_) || !acquisitionRequested_
            || !lastSampleUs_ || nowUs - lastSampleUs_ > SAMPLE_STALE_US || interlocks_) return NOT_READY;
        for (uint8_t index = 0; index < 2; ++index) {
            if ((recipe_.axisMask & (1U << index)) && !axisReady(index)) return NOT_READY;
            if (!calibration_[index].configured || !calibration_[index].limitsConfigured) return NOT_READY;
        }
        if (qualityFlags_ & (CLIPPED_CELL1 | CLIPPED_CELL2 | CALIBRATION1_OUT_OF_RANGE | CALIBRATION2_OUT_OF_RANGE)) return NOT_READY;
        // The ADC trigger ISR snapshots this 32-bit value on an 8-bit MCU.
        LF_ATOMIC { runId_ = run; }
        state_ = ARMED;
        return NO_ERROR;
    }
    if (opcode == RUN_START) {
        if (!body.finished()) return BAD_LENGTH;
        if (state_ != ARMED || !enabled_ || faults_ || !allStationary()) return BAD_STATE;
        if (interlocks_ || !lastSampleUs_ || nowUs - lastSampleUs_ > SAMPLE_STALE_US) return NOT_READY;
        MotionSnapshot motion;
        snapshot(motion);
        for (uint8_t index = 0; index < 2; ++index) {
            if (!(recipe_.axisMask & (1U << index))) continue;
            int32_t initial = trajectoryTarget(index, 0);
            int64_t error = static_cast<int64_t>(initial) - motion.position[index];
            // Host must complete a visible, acceleration-limited approach before ARM.
            if (error < -1 || error > 1) return NOT_READY;
        }
        runStartUs_ = nowUs;
        lastForceControlUs_ = nowUs;
        for (uint8_t i = 0; i < 2; ++i) {
            forceStart_[i] = calibration_[i].slope * (latestRaw_[i] * adcReferenceV_ / ADC_MAX_COUNT)
                            + calibration_[i].intercept - calibration_[i].tareN;
            controlForce_[i] = forceStart_[i]; forceVelocity_[i] = 0; trackingSince_[i] = 0;
            trajectoryFeedForward_[i] = trajectoryVelocity(i, 0);
        }
        lastTrajectoryUs_ = nowUs;
        lastVelocityUs_ = nowUs;
        state_ = RUNNING;
        pulseEnabled_ = true;
        emit(RUN_STARTED, nowUs);
        return NO_ERROR;
    }
    if (opcode == RUN_STOP) {
        if (!body.finished()) return BAD_LENGTH;
        if (state_ == RUNNING || state_ == MANUAL || state_ == ARMED) controlledStop(nowUs, 2);
        else if (state_ != IDLE && state_ != DISARMED && state_ != FAULT) return BAD_STATE;
        return NO_ERROR;
    }
    if (opcode == STOP_ALL) {
        if (!body.finished()) return BAD_LENGTH;
        latchFault(OPERATOR_STOP_FAULT, nowUs);
        return NO_ERROR;
    }
    if (opcode == RESET_FAULT) {
        if (!body.finished()) return BAD_LENGTH;
        if (interlocks_ & 1) return NOT_READY;
        if (!allStationary()) return BAD_STATE;
        faults_ = 0;
        LF_ATOMIC { pendingPulseFaults_ = 0; }
        state_ = enabled_ ? IDLE : DISARMED;
        pulseEnabled_ = enabled_;
        lastHeartbeatUs_ = nowUs;
        lastVelocityUs_ = nowUs;
        return NO_ERROR;
    }
    if (opcode == ACQ_START) {
        if (!body.finished()) return BAD_LENGTH;
        if (acquisitionActive_) return BUSY;
        if (state_ == RUNNING || state_ == ARMED || state_ == STOPPING) return BAD_STATE;
        resetAcquisitionCounters();
        LF_ATOMIC { runId_ = 0; }
        acquisitionRequested_ = acquisitionActive_ = true;
        return NO_ERROR;
    }
    if (opcode == ACQ_STOP) {
        if (!body.finished()) return BAD_LENGTH;
        if (state_ == RUNNING || state_ == STOPPING || state_ == ARMED) return BAD_STATE;
        acquisitionRequested_ = false;
        return NO_ERROR;
    }
    return UNSUPPORTED;
}

void ControllerCore::service(uint64_t nowUs, uint8_t activeInterlocks) {
    interlocks_ = activeInterlocks & 31;
    uint16_t pending;
    LF_ATOMIC { pending = pendingPulseFaults_; pendingPulseFaults_ = 0; }
    if (interlocks_ & 1) pending |= FAULT_ESTOP;
    if (state_ == RUNNING && (interlocks_ & 30)) pending |= interlocks_ & 30;
    if (pending) latchFault(pending, nowUs);
    if ((enabled_ || acquisitionRequested_) && nowUs - lastHeartbeatUs_ > HEARTBEAT_TIMEOUT_US) latchFault(FAULT_HOST_TIMEOUT, nowUs);
    if ((state_ == RUNNING || state_ == ARMED || state_ == MANUAL)
        && (!lastSampleUs_ || nowUs - lastSampleUs_ > SAMPLE_STALE_US))
        latchFault(FAULT_SENSOR, nowUs);
    if (faults_) return;
    if (state_ == RUNNING && nowUs - runStartUs_ >= static_cast<uint64_t>(recipe_.durationMs) * 1000)
        controlledStop(nowUs, 1);
    if (state_ == RUNNING && recipe_.mode == 3) serviceForceControl(nowUs);
    if (state_ == RUNNING && nowUs - lastTrajectoryUs_ >= TRAJECTORY_UPDATE_US) {
        lastTrajectoryUs_ = nowUs;
        uint64_t elapsed = nowUs - runStartUs_;
        for (uint8_t index = 0; index < 2; ++index)
            if (recipe_.mode != 3 && (recipe_.axisMask & (1U << index))) {
                setTarget(index, trajectoryTarget(index, elapsed));
                trajectoryFeedForward_[index] = trajectoryVelocity(index, elapsed);
            }
    }
    if (nowUs - lastVelocityUs_ < VELOCITY_UPDATE_US) return;
    uint64_t elapsedUs = nowUs - lastVelocityUs_;
    lastVelocityUs_ = nowUs;
    // A large service stall is a fault, not permission for an arbitrary velocity jump.
    if (enabled_ && elapsedUs > SAMPLE_STALE_US) { latchFault(FAULT_INTERNAL, nowUs); return; }
    float dt = static_cast<float>(elapsedUs) * 0.000001f;
    MotionSnapshot motion;
    snapshot(motion);
    for (uint8_t index = 0; index < 2; ++index) {
        if (jogging_[index] && nowUs >= jogExpiry_[index]) {
            haltAxis(index);
            motion.position[index] = motion.target[index] = pulse_[index].position;
            motion.rateQ16[index] = 0;
        }
        float desired = 0;
        int64_t error = static_cast<int64_t>(motion.target[index]) - motion.position[index];
        float acceleration = axes_[index].accelerationMmS2 * axes_[index].stepsPerMm;
        float maximum = axes_[index].maximumSpeedMmS * axes_[index].stepsPerMm;
        if (enabled_ && axes_[index].configured && error) {
            if (state_ == RUNNING && (recipe_.axisMask & (1U << index))) {
                float feedForward = recipe_.mode == 3 ? forceVelocity_[index] : trajectoryFeedForward_[index];
                desired = limitFloat(feedForward + (recipe_.mode == 3 ? 0 : static_cast<float>(error) * 100.0f), -maximum, maximum);
            } else {
                maximum = fminf(maximum, manualSpeed_[index]);
                float braking = sqrtf(2.0f * acceleration * static_cast<float>(error < 0 ? -error : error));
                desired = fminf(maximum, braking) * (error > 0 ? 1 : -1);
            }
        }
        float delta = acceleration * dt;
        velocity_[index] += limitFloat(desired - velocity_[index], -delta, delta);
        if (fabsf(velocity_[index]) < 0.01f) velocity_[index] = 0;
        setVelocity(index, velocity_[index]);
    }
    if ((state_ == MANUAL || state_ == STOPPING) && allStationary()) {
        uint8_t prior = state_;
        state_ = enabled_ ? IDLE : DISARMED;
        emit(prior == MANUAL ? MANUAL_COMPLETED : MOTION_STOPPED, nowUs, stoppingReason_);
    }
}

uint16_t ControllerCore::acceptSample(const RawScan &scan) {
    latestRaw_[0] = scan.raw[0];
    latestRaw_[1] = scan.raw[1];
    lastSampleUs_ = scan.timeUs;
    sampleSequence_ = scan.sequence;
    scheduled_ = scan.sequence;
    ++acquired_;
    uint16_t quality = VALID_CELL1 | VALID_CELL2;
    if (referenceMask_ & 1) quality |= REFERENCE1_VALID;
    if (referenceMask_ & 2) quality |= REFERENCE2_VALID;
    if (overruns_) quality |= ACQUISITION_OVERRUN;
    if (faults_ & FAULT_HOST_TIMEOUT) quality |= HOST_LOST;
    for (uint8_t index = 0; index < 2; ++index) {
        if (scan.raw[index] == 0 || scan.raw[index] >= ADC_MAX_COUNT)
            quality |= index ? CLIPPED_CELL2 : CLIPPED_CELL1;
        const Calibration &calibration = calibration_[index];
        if (!calibration.configured) continue;
        quality |= index ? CALIBRATION2_VALID : CALIBRATION1_VALID;
        float volts = scan.raw[index] * adcReferenceV_ / ADC_MAX_COUNT;
        bool range = volts < calibration.minimumV || volts > calibration.maximumV;
        if (range) quality |= index ? CALIBRATION2_OUT_OF_RANGE : CALIBRATION1_OUT_OF_RANGE;
        if (state_ == RUNNING || state_ == ARMED || state_ == MANUAL) {
            float absoluteForce = calibration.slope * volts + calibration.intercept;
            if (!isfinite(absoluteForce) || range) latchFault(FAULT_SENSOR, scan.timeUs);
            else if (calibration.limitsConfigured && (absoluteForce < calibration.minimumForceN || absoluteForce > calibration.maximumForceN))
                latchFault(FAULT_OVERFORCE, scan.timeUs);
        }
    }
    qualityFlags_ = quality;
    return quality;
}

void ControllerCore::finishAcquisition(uint64_t nowUs, uint32_t sequence, uint32_t scheduled,
                                        uint32_t acquired, uint32_t overruns) {
    acquisitionRequested_ = acquisitionActive_ = false;
    sampleSequence_ = finalSequence_ = sequence;
    scheduled_ = scheduled;
    acquired_ = acquired;
    overruns_ = overruns;
    finalAcquisitionUs_ = nowUs;
    emit(ACQUISITION_ENDED, nowUs);
}

void ControllerCore::acquisitionOverrun(uint32_t overruns, uint64_t nowUs) {
    overruns_ = overruns;
    qualityFlags_ |= ACQUISITION_OVERRUN;
    acquisitionRequested_ = false;
    latchFault(FAULT_ACQ_OVERRUN, nowUs);
}

void ControllerCore::reportTxDrop(uint64_t nowUs) {
    ++txDrops_;
    if (state_ == RUNNING || state_ == ARMED || state_ == MANUAL) latchFault(FAULT_INTERNAL, nowUs);
}

void ControllerCore::writeCapabilities(Writer &writer) const {
    writer.u8(1);  // Board profile: Arduino Mega 2560.
    writer.u8(ADC_BITS);
    writer.u8(2);
    writer.u8(INTERLOCK_PROFILE_CONFIGURED ? 1 : 0);
    writer.u16(SAMPLE_RATE_HZ);
    writer.u16(MAX_SAMPLE_RATE_HZ);
    writer.u16(sampleRate_);
    writer.f32(adcReferenceV_);
    writer.u32(MAX_STEP_SPS);
    writer.u32(MAX_DURATION_MS);
    // Bits 0..6: DAQ, manual, sine, interlocks, clock, calibration, reference.
    // Bit 7: travel contacts are NO; a monitored stop auxiliary is always NC.
    // Bit 8: physical E-stop is external; no auxiliary input is monitored.
    // Bit 11: stationary mechanics/reference changes preserve driver holding.
    // Bit 12: moving tests/jogs require <=250 Hz; 500 Hz is stationary only.
    writer.u32(0x7f | 0x1e00 | (LIMIT_SWITCHES_NORMALLY_CLOSED ? 0x00 : 0x80)
                   | (MONITOR_ESTOP_AUXILIARY ? 0x00 : 0x100));
    writer.u8((axes_[0].configured ? 1 : 0) | (axes_[1].configured ? 2 : 0));
    writer.u8((calibration_[0].configured ? 1 : 0) | (calibration_[1].configured ? 2 : 0));
}

void ControllerCore::writeStatus(Writer &writer, uint64_t nowUs) const {
    MotionSnapshot motion;
    snapshot(motion);
    writer.u64(nowUs);
    writer.u8(state_);
    writer.u16(faults_);
    writer.u8(enabled_);
    writer.u8(acquisitionActive_);
    writer.u8((axes_[0].configured ? 1 : 0) | (axes_[1].configured ? 2 : 0));
    writer.u8(referenceMask_);
    writer.u8((calibration_[0].configured ? 1 : 0) | (calibration_[1].configured ? 2 : 0));
    writer.u8((calibration_[0].limitsConfigured ? 1 : 0) | (calibration_[1].limitsConfigured ? 2 : 0));
    writer.u8(INTERLOCK_PROFILE_CONFIGURED ? 1 : 0);
    writer.u8(interlocks_);
    writer.u32(runId_);
    writer.u32(sampleSequence_);
    writer.u16(sampleRate_);
    writer.f32(adcReferenceV_);
    for (uint8_t index = 0; index < 2; ++index) writer.i32(motion.position[index]);
    for (uint8_t index = 0; index < 2; ++index) writer.i32(motion.target[index]);
    for (uint8_t index = 0; index < 2; ++index) writer.i32(displayZero_[index]);
    for (uint8_t index = 0; index < 2; ++index) writer.f32(axes_[index].stepsPerMm);
    for (uint8_t index = 0; index < 2; ++index) writer.u32(calibration_[index].id);
    writer.u32(scheduled_);
    writer.u32(acquired_);
    writer.u32(overruns_);
    writer.u32(rxErrors_);
    writer.u32(txDrops_);
    writer.u32(finalSequence_);
    writer.u64(finalAcquisitionUs_);
    writer.u16(latestRaw_[0]);
    writer.u16(latestRaw_[1]);
}

}  // namespace loadframe
