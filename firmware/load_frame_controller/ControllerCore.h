#pragma once

#include "Config.h"
#include "Types.h"

namespace loadframe {

/** Hardware-independent machine state, shared by firmware and native tests. */
class ControllerCore {
public:
    ControllerCore();
    /** Serialize state/capabilities according to the released wire contract. */
    void writeStatus(Writer &writer, uint64_t nowUs) const;
    void writeCapabilities(Writer &writer) const;
    /** Execute one validated command; session/deduplication are external. */
    ErrorCode command(uint8_t opcode, Reader &body, Writer &reply, uint64_t nowUs);
    /** Service watchdog, bounded-phase trajectory, and acceleration planning. */
    void service(uint64_t nowUs, uint8_t activeInterlocks);
    /** ISR pulse accumulator; no allocation, floating math, or serial I/O. */
    PulseOutput pulseTick(uint8_t activeInterlocks);
    /** Snapshot ISR-owned fields atomically. */
    void snapshot(MotionSnapshot &output) const;
    void snapshotScanMotion(RawScan &output) const;
    /** Process a completed scan and enforce local force limits. */
    uint16_t acceptSample(const RawScan &scan);
    /** Seal final counts after ADC and scan queues drain. */
    void finishAcquisition(uint64_t nowUs, uint32_t sequence, uint32_t scheduled,
                           uint32_t acquired, uint32_t overruns);
    void acquisitionOverrun(uint32_t overruns, uint64_t nowUs);
    void reportRxError() { ++rxErrors_; }
    void reportTxDrop(uint64_t nowUs);
    bool popEvent(DeviceEvent &event);
    /** Inhibit pulses immediately, then latch the fault and emit its event. */
    void latchFault(uint16_t reason, uint64_t nowUs);

    uint8_t state() const { return state_; }
    uint16_t faults() const { return faults_; }
    bool enabled() const { return enabled_; }
    bool acquisitionRequested() const { return acquisitionRequested_; }
    bool acquisitionActive() const { return acquisitionActive_; }
    uint32_t runId() const { return runId_; }
    uint16_t sampleRate() const { return sampleRate_; }
    float referenceVoltage() const { return adcReferenceV_; }
    uint8_t directionInvertMask() const;
    uint16_t qualityFlags() const { return qualityFlags_; }
    const AxisConfiguration &axis(uint8_t index) const { return axes_[index]; }
    const Calibration &calibration(uint8_t index) const { return calibration_[index]; }
    int32_t displayZero(uint8_t index) const { return displayZero_[index]; }
    uint32_t finalSequence() const { return finalSequence_; }

private:
    AxisConfiguration axes_[2];
    Calibration calibration_[2];
    Recipe recipe_;
    PulseAxis pulse_[2];
    float velocity_[2], manualSpeed_[2], trajectoryFeedForward_[2];
    uint64_t jogExpiry_[2];
    bool jogging_[2];
    int32_t displayZero_[2];
    uint8_t referenceMask_;
    volatile uint16_t pendingPulseFaults_;
    volatile bool pulseEnabled_;
    volatile uint16_t plannerTicksRemaining_;
    uint8_t state_;
    uint16_t faults_;
    bool enabled_, acquisitionRequested_, acquisitionActive_;
    uint8_t interlocks_;
    uint16_t sampleRate_;
    float adcReferenceV_;
    uint64_t lastHeartbeatUs_, lastSampleUs_, lastVelocityUs_, lastTrajectoryUs_, runStartUs_;
    uint32_t runId_, sampleSequence_, scheduled_, acquired_, overruns_, rxErrors_, txDrops_, finalSequence_;
    uint64_t finalAcquisitionUs_;
    uint16_t latestRaw_[2], qualityFlags_, stoppingReason_;
    DeviceEvent events_[8];
    uint8_t eventRead_, eventWrite_, eventCount_;
    float controlForce_[2], forceStart_[2], forceVelocity_[2];
    uint64_t trackingSince_[2], lastForceControlUs_;

    bool allStationary() const;
    bool canConfigure() const;
    bool axisReady(uint8_t index) const;
    bool towardLimit(uint8_t index, int8_t direction) const;
    bool millimetersToSteps(uint8_t index, float mm, int32_t &steps) const;
    bool validRecipe(const Recipe &recipe) const;
    int32_t trajectoryTarget(uint8_t index, uint64_t elapsedUs) const;
    float trajectoryVelocity(uint8_t index, uint64_t elapsedUs) const;
    float forceTarget(uint8_t index, uint64_t elapsedUs) const;
    uint64_t delayedTime(uint8_t index, uint64_t elapsedUs, bool includeRamp = false) const;
    void serviceForceControl(uint64_t nowUs);
    float phaseRadians(uint8_t index, uint64_t elapsedUs) const;
    void haltAxis(uint8_t index);
    void haltAll();
    void setTarget(uint8_t index, int32_t target);
    void setVelocity(uint8_t index, float stepsPerSecond);
    void controlledStop(uint64_t nowUs, uint16_t reason);
    void emit(uint8_t code, uint64_t nowUs, uint16_t reason = 0);
    void resetAcquisitionCounters();
};

}  // namespace loadframe
