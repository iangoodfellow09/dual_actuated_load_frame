## Operator and controller update — December 4, 2026

Firmware 0.5.1 preserves motor holding during stationary references, mechanics
changes and exit from step controls. Explicit Release holding remains available
with a gravity/support acknowledgement. ADC safety processing is independent of
UART capacity. All DAQ profiles use lossless batching; the transmitter fills its
bounded byte budget across packet boundaries. Test starts accept the nominal
default conversion and preserve its unverified provenance.

Moving tests are limited to 250 Hz per channel after actual-Mega combined-load
checks; 500 Hz remains a stationary live-acquisition profile.

Daily GUI destinations are Prepare frame, Test setup, Live test, and Results,
with commissioning and load-cell calibration collected under Settings. Force
tare is in Test setup; physical references and jogging are in Prepare frame.
The existing live charts and raw/filtered recording are retained.

# Load frame system and LabVIEW implementation plan

Prepared 2026-11-18. Reviewed firmware: `54d28f0`, version 0.3.0, on
`feature/step-position-tracking`. This is an implementation plan; firmware behavior
and LabVIEW functionality described as proposed below are not implemented yet.

## Implementation update — 2026-12-04

Firmware 0.5.0 and the GUI now implement independent observed direction/scale,
operator-confirmed fully retracted machine zeros, per-specimen contact zeros,
zero-to-endpoint cyclic displacement, smooth one-time displacement then hold,
and bounded local force cycling. References remain session observations;
automatic homing and encoder feedback are not implemented. Load control needs
physical polarity/gain/noise and coupled-specimen qualification. New acquisition
profiles are 100/200/250/500 Hz per channel with 115200-baud transport;
higher profiles are experimental pending actual-frame tests. See the current
[operator guide](OPERATOR_GUIDE.md) and [wire contract](SERIAL_PROTOCOL_V1.md).
The December 3 review below records the prior implementation and requirements.

## Startup and test strategy review — 2026-12-03

This review describes the current 0.4.4 controller and integrated GUI. The
November 18 implementation inventory below is a historical snapshot. The
reference workflow in this section is a requested design, not a claim that
automatic homing or load control has already been implemented or physically
verified.

### Findings in the running application

- The current `ZERO` command changes a display offset. It does not establish
  a fully retracted mechanical origin or confirm actual direction.
- `REFERENCE` can assign a known physical coordinate, but the GUI does not
  enforce retracted-zero and specimen-zero as two separate verified stages.
- `Coordinator._start_run` approaches `AxisRecipe.position(0)` before starting
  the waveform. That can differ from the specimen-contact position.
- The released controller generates position trajectories with emitted-step
  estimates and local force-stop limits. It has no encoder feedback, homing
  search routine, load-target ramp controller, or continuous load regulator.
- Driver polarity is configurable. A successful serial acknowledgment or
  increasing step counter does not establish physical extension/retraction.
- The last confirmed travel switches were not installed. Open NO inputs mean
  “not triggered”; they do not prove that switches exist.
- The physical E-stop cuts actuator power externally. Its operation is not
  reported to Arduino; the GUI cannot automatically detect every loss of
  actuator power or possible loss of position.
- Force visualization now uses a labeled 25 Hz filter, static calibration uses
  100 ms block averaging, and run files retain raw and filtered measurements.
  Direction verification and initial mechanical references are still separate
  work. Current saved steps/mm values are not evidence of measured travel.

### Coordinate definitions

| Coordinate or setting | Definition | Established by |
| --- | --- | --- |
| Actuator 1 machine zero | Actuator 1 physically fully retracted; machine coordinate 0 | Independent observed reference confirmation |
| Actuator 2 machine zero | Actuator 2 physically fully retracted; machine coordinate 0 | Independent observed reference confirmation |
| Positive machine direction | Physical extension from that actuator's retracted origin | Observed direction check; correct DIR inversion if necessary |
| Up/down | Vertical movement of that actuator's specimen attachment | Operator confirms installed orientation separately for each axis |
| Actuator 1 test zero | Its specimen attachment/contact position for this test | Operator confirms contact and sets test zero |
| Actuator 2 test zero | Its own specimen attachment/contact position for this test | Independent contact and test-zero confirmation |
| Force zero/tare | Measurement offset, separate from either distance origin | Explicit force-tare action; raw before-tare limits remain active |
| Signed force | Negative tension; positive compression | Independently verified signed load-cell calibration |

For each axis, estimated machine position is emitted steps divided by measured
STEP pulses/mm, relative to its retracted reference. Estimated test displacement
is machine position minus its own specimen-contact machine position. Both
positions, both zero events, calibration identities, and the orientation mapping
belong in run metadata and CSV. Test zero must never change machine travel
limits or make an unreferenced actuator appear referenced. Up/down must not be
used as a substitute for tension/compression.

### Required operator sequence

1. **Power on / connect:** drives remain disarmed and position starts unknown.
   Show the reference checklist. Do not start retracting on power application.
2. **Verify direction while unloaded and clear:** one axis at a time, use a
   small, slow, bounded pulse check with room in both directions. The operator
   reports actual in/out motion, then confirms whether extension moves its
   attachment up or down. Check the corrected mapping before accepting it.
   Record the observation; software counters alone cannot pass this check.
3. **Verify travel scale and stroke:** measure movement for a known pulse count
   at the actual driver resolution. Set each axis's pulses/mm and usable stroke.
   Treat 0.1 mm as a requested command increment until actual resolution,
   repeatability, backlash, and missed-step behavior have been measured.
4. **Establish retracted machine zeros:** with the specimen released, guide
   retraction and confirm each physical origin independently. Until working
   home/limit inputs are installed and their behavior verified, this is a
   manual positioning and confirmation process. Sending an assumed stroke's
   worth of steps is not a homing measurement. A later automatic routine must
   have a verified direction, bounded search distance/time, switch detection,
   back-off/re-approach behavior, and explicit failure handling.
5. **Set up the specimen:** move from the known origins to each attachment's
   contact position. Confirm test zero separately for both actuators. Do not
   automatically retract attached actuators at Start, Stop, or completion.
6. **Choose test criterion:** select displacement or load explicitly, along
   with included axes, direction, target, rate/frequency, synchronization,
   duration, travel bounds, and stop criteria. Show a physical preview and the
   expected start position before enabling motion.
7. **Review and start:** require direction, scale, machine references, specimen
   zeros, force calibration, acquisition, and output-file checks. Record any
   controlled approach separately from test data. A test defined to start at
   specimen zero must not silently approach a different waveform center.

After an external power stop, manual displacement, suspected stall, or uncertain
motion, require the operator to invalidate/re-establish the affected references.
With the current unmonitored power-stop wiring, the operator must report the
event. Homing removes initial-position uncertainty; it does not detect missed
steps, transmission backlash, or elastic movement during a test. Future direct
displacement measurement can verify actual actuator travel, and specimen strain
requires an appropriate specimen measurement rather than just motor rotation.

### Test criteria and outstanding choices

- **Displacement:** request up/down in 0.1 mm increments relative to each
  actuator's own test zero. Convert through its confirmed orientation mapping
  and measured pulse scale. Display the attainable pulse-rounded displacement
  and reject requests outside usable machine travel, speed, or acceleration.
  The operator must distinguish a one-way move from an oscillation about a
  center or a cycle between test zero and a signed displacement endpoint.
- **Load:** request tension/compression, with magnitude no greater than
  **200 lbf** for the initial operating range. The target must also lie inside
  independently configured force-stop limits; do not silently raise an existing
  stop limit to accept a larger target. A selectable upper bound does not prove
  zero overshoot or qualify a mechanical operating envelope.
- “Move until the selected load is reached, then stop” and “continuously hold
  or cycle the requested load” are different modes. The first needs measured
  force target detection and bounded approach/stop handling; the second needs
  device-side force feedback, tuning for specimen stiffness, rate/travel bounds,
  anti-windup, sensor-validity handling, and stability qualification. Neither
  should be presented as implemented by the current position-only recipe.
- The requested 10 Hz motion is not yet a qualified 10 Hz force-control
  capability. Evaluate acquisition/loop bandwidth, filtered-signal phase,
  actuator acceleration, pulse-rate limits, and specimen dynamics separately.

Before physical checks or dependent implementation, confirm the desired load
mode; whether displacement means a one-way move or cyclic displacement; each
axis's up/down orientation; measured travel scale and stroke; installed home
inputs; and unloaded clearance for the direction probe. No physical movement
was performed during this review. Keep ongoing weight-calibration work intact.

### Acceptance checks for the revised workflow

- An arbitrary power-on counter cannot pass homing or enable an automatic run.
- Confirming one actuator's origin never confirms the other actuator's origin.
- A specimen-zero action changes test displacement without moving the actuator,
  changing machine zero, or shifting physical travel bounds.
- Reversed wiring/orientation produces an explicit observation and correction,
  followed by a confirmation check; no software acknowledgment substitutes for
  observed travel.
- A 0.1 mm command is translated to a documented pulse count; absent travel
  calibration blocks mm-based tests instead of using a draft scale.
- Requested force above 200 lbf, missing independent force verification, stale
  or clipped data, and unavailable force-control capability prevent the
  corresponding load-based test from starting.
- Stop, failed approach, missing home switch, cancellation, and connection loss
  leave motion inhibited and report whether position references remain usable.
- Raw and filtered measurements, machine and test coordinates, criterion,
  target, direction mapping, references, and termination reason remain
  traceable for each recorded test.

Engineering references: [AutomationDirect stepper/homing overview](https://library.automationdirect.com/eemsushe/2021/02/Stepper-Motors-white-paper.pdf),
[Instron load-control gain guidance](https://www.instron.com/wp-content/uploads/2024/07/setting-proportional-gain-for-load-control.pdf).

## 1. Confirmed requirements and design direction

- Two independent FUTEK load-cell measurement channels, with conditioned **0–5 V**
  outputs read by the Arduino. Arduino is the DAQ; no NI DAQ is planned.
- A native LabVIEW application for setup, calibration, test execution, live plots,
  diagnostics, run review, and CSV output.
- **One GUI is the entire routine operator interface.** Deliver a desktop-launched
  application for a person with minimal coding experience. No terminals, command
  entry, separately launched scripts, Arduino IDE, LabVIEW project editing, or
  manual configuration-file editing are required to operate the load frame.
- LabVIEW initiates test Start and Stop and orchestrates connection, acquisition,
  motion, and saving. Device-side duration stops and protective stops remain
  active independently. Internal configure/enable/arm steps are handled by the
  application behind the operator's Start Test action.
- The GUI includes independent jog controls for each actuator, an always-visible
  electronic Stop All action, per-axis distance zeroing, oscillation center/offset,
  amplitude and frequency, and synchronization/phase controls. A live explanatory
  motion graphic shows what those settings mean before motion is commanded.
  See the [operator GUI specification](OPERATOR_GUI_SPEC.md) for control semantics.
- A separate calibration wizard for each load cell: ask for applied reference
  weights, capture the corresponding voltages, retain the complete table, and
  derive a documented voltage-to-force conversion.
- Test duration from **1 second through 24 hours** (1–86,400 s).
- **100 scans/s** is the first required acquisition target, with both channels
  acquired on every scan. Higher rates will be exposed only after qualification
  with both motors, acquisition, communication, and logging active together.
- Arduino retains motion timing, acquisition timing, and local protection. Any
  future fast feedback controller belongs on the device. LabVIEW manages recipes,
  operator workflow, visualization, and files.

Recommendation: retain this split for the first release. Making a desktop GUI
responsible for individual ADC reads, motor pulses, or fast feedback adds host/USB
latency to the control path. Reconsider the controller hardware if measured timing
or accuracy cannot meet requirements; offloading fast control to desktop LabVIEW
is not the default solution.

The first integrated release will provide open-loop motion plus measured
voltage/force recording. Force-regulated motion is a separate milestone after
measurement, timing, and protection are validated.

## 2. What exists today

All current code is under `firmware/load_frame_controller/`:

| Files | Implemented behavior / current limitation |
| --- | --- |
| `load_frame_controller.ino` | Initializes modules and services serial, motion, and trajectory logic in one main loop. |
| `Config.h`, `Types.h` | Pin mappings, 115200 baud, motor limits, trajectory settings, and motion structures. |
| `MotorController.cpp/.h` | Dual STEP/DIR/ENABLE control, finite manual moves, pulse-count positions. Drivers start disabled. |
| `Trajectory.cpp/.h` | Independent sine amplitude, frequency, phase, and offset for each axis, using a shared start clock. |
| `Controller.cpp/.h` | Forwards trajectory targets; no sensor feedback control. |
| `PositionSensor.cpp/.h` | Converts emitted step counts into estimated millimeters. No independent displacement measurement. |
| `Communication.cpp/.h` | Newline commands, mixed-format replies, and multiline status. No acquisition stream. |
| `ForceSensor.cpp/.h` | Placeholder: force reads return a constant zero. |
| `Safety.cpp/.h` | Placeholder: fault status always returns false; no external inputs are serviced. |
| `README_OPEN_LOOP_SINE.md` | Current command examples and open-loop assumptions. |

There is no existing LabVIEW project or host acquisition application in the
reachable local Git history. At review time, `docs/`, `config/`, `calibration/`,
`hardware/`, `tests/`, and `python/` were empty scaffolding.

Both external backups are represented exactly in Git:

| Location relative to `~/Projects/` | Matching commit |
| --- | --- |
| `load_frame_controller_RECOVERY_BACKUP/` | `552c211` |
| `load-frame-backups/load_frame_controller_before_sine_20260918_092901/` | `7b9f7f8` |

Continue from `54d28f0`; local `main` is an older serial prototype. Keep the backup
directories intact.

Local installation inspection found LabVIEW 2026 Community, 64-bit, at
`/usr/local/natinst/LabVIEW-2026-64`, package version `26.3.1.49165-0+f13`, the
LabVIEW CLI, and NI-VISA 26.5 including serial support. `arduino-cli` and Arduino
AVR core 1.8.8 are also installed. This confirms installed files/packages only;
LabVIEW startup, VISA operation, and the actual Arduino model remain unverified.

## 3. Firmware issues to resolve before integration

References below refer to the reviewed commit, not future line numbers.

| Finding | Evidence | Planned correction |
| --- | --- | --- |
| Serial input can block motor service. | `Communication.cpp:550` uses `readStringUntil`; timeout is 25 ms. Motion pulses depend on main-loop service. | Bounded incremental receive parser, bounded transmit work, and board-appropriate deterministic pulse generation. |
| Large replies can delay motion. | `Communication.cpp:634` prints a long `STATUS`; `HELP` also prints synchronously. | Compact framed telemetry, prioritized control/fault traffic, no free-form printing during streaming. |
| Acquisition does not exist. | No ADC scheduler, voltage samples, or timestamped sample stream. | Add an acquisition module with two channels, device timestamps, sequence numbers, quality flags, and bounded buffers. |
| Force zero currently means a stub, not a measurement. | `ForceSensor.cpp:10`. | Explicit unavailable/invalid state until a real reading and calibration exist. |
| Safety module has no operational effect. | `Safety.cpp:10`; sketch loop never polls safety. | Implement and service local interlocks, watchdogs, fault latching, and guarded transitions. |
| Travel check is relative to each START position. | `Trajectory.cpp:117,163,320`; manual moves have no absolute travel checks. | Define machine coordinates, reference validity, absolute boundaries, and bounds for every motion mode. |
| START can overlap manual motion. | `Trajectory.cpp:290` lacks an all-axes-idle guard. | Central state machine rejects conflicting operations. |
| Existing JOG commands do not generate continuous motion. | `MotorController.cpp:101,123` only change direction. | Implement bounded hold-to-jog with timeout/deadman behavior, or remove unsupported commands. |
| Startup/reversals lack acceleration planning. | `Trajectory.cpp:337` can request an immediate phase/offset jump. | Add controlled approach, acceleration limits, and defined stopping behavior. |
| Internal trajectory failure leaves old motor targets active. | `Trajectory.cpp:391–408`. | Route calculation failures through a centralized stop/fault handler. |
| Current timing cannot support a continuous 24-hour run correctly. | `Trajectory.cpp:385,476` uses 32-bit elapsed microseconds on an AVR target. | Extended 64-bit time, bounded per-axis phase calculation, and duration-based local stopping. |
| Numeric input is permissive. | CSV parsing uses `toInt()`/`toFloat()`. | Strict lengths, counts, numeric ranges, complete-token parsing, and rejection of overflow/nonfinite values. |

For a 32-bit microsecond counter, a full period is about 71.6 minutes. Also avoid
forming a large sine argument from single-precision elapsed seconds over 24 hours.
Use an accurate scheduled timebase with bounded phase arithmetic, tested across
multiple counter wraps. Keep timer interrupt work short and make shared state
access atomic on the selected MCU.

## 4. System architecture

```mermaid
flowchart LR
    F1[FUTEK channel 1: conditioned 0–5 V] --> ADC[Arduino acquisition scheduler]
    F2[FUTEK channel 2: conditioned 0–5 V] --> ADC
    ADC --> BUF[Timestamped raw scans and quality flags]
    SAFE[Physical interlocks and local protection] --> MCU[Arduino state and motion control]
    ADC --> SAFE
    MCU --> DRV[Two stepper drivers]
    MCU --> BUF
    BUF --> LINK[Versioned USB serial protocol]
    LINK <--> VISA[LabVIEW communication service]
    UI[Operator interface] <--> TEST[Test coordinator]
    TEST <--> VISA
    VISA --> PROC[Calibration and data processing]
    PROC --> LOG[CSV logger and run metadata]
    PROC --> PLOT[Bounded live plots]
    LOG --> TEST
```

There are separate rates for ADC scans, motion/feedback updates, serial transport,
and screen refresh. Logging retains every accepted scan; only display data may be
decimated. Start the display at roughly 10–20 updates/s and adjust based on UI
performance, independently of acquisition.

The two ADC channels may be sampled sequentially. Record the channel order and
measured interchannel skew; the GUI must not describe them as simultaneous unless
the actual ADC supports it. Align the motion snapshot and scan timestamps on the
same device clock. Host receive timestamps are transport diagnostics, not sample
times.

## 5. Voltage acquisition and rate qualification

Confirm the actual board before assigning analog pins, timers, or ADC settings.
`Config.h` mentions an AVR Mega, but this is not proof of the attached hardware.
If it is a Mega 2560, input resolution and reference stability must be included in
the force accuracy budget. Calibration cannot recover information lost to ADC
quantization, electrical noise, clipping, or inadequate amplifier bandwidth.

Verify the FUTEK conditioner models and wiring, including signal ground, output
range, zero offset, filtering/bandwidth, and input protection. A 0–5 V signal needs
an ADC input/reference arrangement that accepts its full range; do not assume all
Arduino models have 5 V inputs. ADC reference choice affects the conversion to
voltage ([Arduino AREF guidance](https://support.arduino.cc/hc/en-us/articles/360018922239-About-the-AREF-pin)).

Select analog filtering for the measured signal bandwidth and chosen sampling
rate; display smoothing cannot remove acquisition aliasing. Treat 0 V/5 V and
clipping according to the actual conditioner: neither endpoint alone proves a
disconnected sensor, and a disconnected channel may remain plausibly in range.
Document which faults can be detected from ADC data and which require a
conditioner fault output or additional hardware diagnostics.

Use device-scheduled scans and a small fixed-size buffer. Capture raw ADC counts
and timestamps before serial formatting or host conversion. Keep motor pulses,
ADC service, and protection independent of UI polling. Track missed deadlines,
ADC overruns, transmit overruns, and high-water buffer usage explicitly.

At the current 115200 baud, assuming 8N1, the calculated UART ceiling is
`115200 / 10 = 11,520 bytes/s` in each direction. The proposed two-channel binary
sample frame in the [protocol draft](SERIAL_PROTOCOL_V1_DRAFT.md) is 55 wire bytes:

| Scan rate | Sample traffic | Share of theoretical device-to-host UART capacity |
| --- | --- | --- |
| 100 Hz | 5,500 B/s | 47.7% |
| 200 Hz | 11,000 B/s | 95.5% |
| 500 Hz | 27,500 B/s | Exceeds current baud |
| 1,000 Hz | 55,000 B/s | Exceeds current baud |

These are calculations, not measured capability. Begin qualification at 100 Hz.
Bench higher-rate candidates such as 200, 250, 500, and 1,000 Hz only with a
transport configuration that fits the bandwidth budget. A provisional maximum
70% sample-traffic budget leaves room for other traffic, but does not establish
that a rate is safe. ADC service, pulse jitter, fault latency, noise, buffering,
and long-duration reliability must also pass. Do not automatically increase baud
or rates during a run.

The GUI shows requested, accepted, and measured scan rate, plus missed scans and
transport gaps. It lists only qualified rate/baud profiles. For two channels,
100 scans/s means 100 samples/s/channel and 200 channel samples/s total.

## 6. Per-load-cell calibration wizard

Calibration is an acquisition-only workflow with motor movement inhibited.

1. Select load cell 1 or 2; enter sensor/conditioner model, serial number, rated
   capacity, signal channel, load direction/sign convention, and reference-weight
   identification. Confirm mounting, load path, conditioner warmup, and ADC setup.
2. Capture an unloaded baseline after the fixture is stable. Do not assume the
   unloaded output is 0 V; the conditioner may have an offset.
3. Ask the operator to apply a known mass, enter its value and units (g or kg),
   and confirm the fixture is ready. Alternatively accept an explicitly known
   reference force in N. For mass references, use `force_N = mass_kg * g`, recording
   the chosen gravity value; default `g = 9.80665 m/s²` is a nominal conversion,
   not a measurement of local gravity. Higher-accuracy calibration needs the
   appropriate gravity value and reference uncertainty. Account for fixture mass,
   load sharing, or lever ratios where applicable. Each sensor must receive a
   known force; a weight shared between two cells is not automatically a known
   load on each.
4. Display live voltage, variability, and a configurable stability indication.
   Once stable, capture a window of raw samples; store sample count, mean voltage,
   standard deviation, min/max, device time span, mass, and resulting force.
5. Repeat at several points spanning the intended working range. An initial
   recipe is zero plus at least five nonzero loads, selected within the actual
   sensor/fixture rating. Include unloading points and a repeated zero to check
   hysteresis and drift. Calibrate both directions if both will be used.
6. Show the full **applied mass / force / measured voltage** table and plot. Fit
   `force_N = slope_N_per_V * voltage_V + intercept_N` as the initial model.
   Show point residuals, maximum error, repeatability, and loading/unloading
   differences. An operator-defined error tolerance must pass; a good R² alone is
   insufficient. Do not hide a wiring or fixture problem with a high-order fit.
7. Validate using an independent check weight that was not used for fitting.
   Reject clipped, unstable, insufficient-span, or inconsistent data and clearly
   identify the failed check. Check monotonic response across distinct applied
   loads, allowing either sensor polarity and the agreed noise tolerance. The
   chronological loading/unloading sequence is intentionally nonmonotonic;
   repeated equal-load readings may differ due to noise or hysteresis. Saturation
   thresholds must reflect actual hardware.
8. Save a versioned calibration file containing every point and its statistics,
   coefficients, valid force/voltage range, units/sign, reference voltage and ADC
   settings, capture rate, sensor identity, timestamp, and calibration ID/hash.
   Preserve previous versions. Copy the chosen calibration into every run folder.
9. Repeat independently for the other load cell. Confirm readback of both active
   calibration IDs before arming a test.

Keep the point table even when using a linear fit. Add a monotonic piecewise-linear
table mode only if validation justifies it; retain the selected method in metadata.
Flag readings outside the calibrated range instead of silently extrapolating.

Tare is separate from calibration: preserve the conversion and record the
pretest force offset independently. Store both untared calibrated force and net
force. Mechanical position zero is another separate operation. None of these
operations should silently alter the sensor calibration.

LabVIEW performs the wizard and fit. The Arduino receives a bounded calibration
representation and limit settings if it uses force for local overload detection
or future feedback. Both sides must use the same revision, coefficients, units,
and tare policy; host edits during a run are prohibited. Keep overload thresholds
independent of operator tare so taring a loaded fixture cannot conceal total load.

This is a repeatable system calibration workflow. It does not establish a claimed
accuracy until reference weights, the mechanical load path, ADC, conditioner, and
repeatability have been evaluated. FUTEK describes checking offset and linearity
against reference forces in its [force measurement guidance](https://www.futek.com/force-sensor).

## 7. LabVIEW project and operator workflow

### Single application delivery and guided operation

The operator launches a built LabVIEW application from one desktop icon. The
development project, firmware build/upload tools, and any test scripts are
technician tools, not prerequisites to launch alongside the GUI. Package the
application and arrange its runtime/NI-VISA dependencies during workstation
installation; verify the executable and launcher on the intended operator
workstation. The operator should not need the LabVIEW development environment
open to perform a test.

The routine workflow is:

1. **Open Load Frame.** The application discovers compatible devices and performs
   its handshake. If several are present, offer a clear device selection. Display
   connection and readiness in plain language. Connecting never starts motion.
2. **Select a saved test or enter settings.** Restore saved channel identities and
   calibration references, then verify them against the connected device. Offer
   guided calibration when required. All supported settings and output-folder
   selection are available in the GUI, with defaults and units.
3. **Press Start Test.** The application checks readiness, creates run files,
   snapshots calibration, configures and reads back the device, starts acquisition,
   confirms logging, arms, and commands motion start. These are internal steps;
   the operator does not type commands or separately press Enable/ARM/ACQ_START.
   A failed step prevents motion start and leaves a clear recovery action. Enable
   Start only when ready, with a specific explanation for any blocked condition.
4. **Monitor or press Stop Test.** Show live measurements, elapsed/remaining time,
   progress, and logging status. Keep Stop Test and software Abort visible on all
   run screens. Show Stopping, then Saving Results, then Complete after device
   confirmation and acquisition/file finalization. A scheduled completion follows
   the same saving workflow. Faulted or incomplete runs are labeled accordingly.
5. **Open Results.** Provide Open Run Folder, View Results, and CSV access directly
   from the GUI. Saving begins automatically with the run; it does not depend on
   a later export or Save click. Starting another run does not overwrite results.

Closing the application during a run invokes the same stop/finalization workflow
before normal exit. If device confirmation is unavailable, show that the device
state is unknown and apply the defined communication-loss behavior; do not report
a successful stop or complete run without evidence. Forced process termination
still relies on the device watchdog and incomplete-run recovery design.

Use plain-language errors with the problem and next action, such as reconnecting
the device or selecting a valid output folder. Offer diagnostic details within
the GUI for a technician. Keep advanced settings separate from the daily run
screen, and provide a short illustrated operator guide. Fault recovery, connection
retry, and calibration selection must be possible without leaving the GUI.

### Internal application architecture

Use a typed Queued Message Handler with parallel tasks. NI documents this pattern
for concurrent acquisition, logging, and user-event work
([NI QMH guidance](https://www.ni.com/en/support/documentation/supplemental/21/using-a-queued-message-handler-in-labview.html)).

| Component | Responsibility |
| --- | --- |
| UI event loop | Capture operator intent and display status; no serial/file operations inside event handlers. |
| Test coordinator | Validate recipes, manage state transitions, preflight, arming, start/stop, and completion. |
| Communication service | Own the single VISA session; bounded receive/parser and prioritized transmit path; session recovery and heartbeat. |
| Acquisition processor | Check sequence/time/quality, apply calibration, compute derived values, route sample batches. |
| Logger | Open files, batch writes, flush, rotate files, report queue/disk health, and finalize runs. |
| Plot/review service | Bounded plot buffers, decimation, reopening saved runs, and exports. |
| Simulation transport | Generate/replay the same typed messages and inject faults without connected hardware. |

Use native typedefs for DeviceCapabilities, ChannelConfig, Calibration, Recipe,
MachineState, SampleBatch, Fault, and RunManifest. Proposed project layout:

```text
labview/LoadFrame.lvproj
labview/Main.vi
labview/UI/                 labview/Control/
labview/Device/             labview/Protocol/
labview/Acquisition/        labview/Calibration/
labview/Logging/            labview/Simulation/
labview/Types/              labview/Tests/
config/                    calibration/
```

The project and VIs are future deliverables, not files created by this plan.
Keep the first version dependent on base LabVIEW and NI-VISA where possible.
Verify the installed environment before selecting additional toolkits.

Front panel:

- Persistent status bar: connection, device state, run ID, interlock status,
  logging health, and a prominent electronic Stop All control. Keep normal Stop
  Test separate from the latched electronic stop action.
- Positioning: independent actuator Extend/Retract hold-to-jog buttons, bounded
  incremental moves, speed selection, distance readouts, and Zero Distance for
  either axis or both. Use fixture-verified direction labels and keep distance
  zero separate from force tare and machine-reference validity.
- Setup: port/device selection, two channel identities, voltage range/reference,
  qualified sample rate, limits, and diagnostics.
- Calibration: the weight/voltage wizard, point table, fit/check results, and
  active calibration identity for each cell.
- Test recipe: each axis's amplitude/frequency/phase/offset, duration or explicit
  cycle definition, force/travel limits, specimen/operator, and output location.
  For axes with different frequencies, define which axis controls a cycle-count
  stop; duration is the simpler v1 rule.
- Motion explanation: paired actuator sketches plus colored position-versus-time
  curves, center and excursion markers, a common time cursor, and a plain-language
  explanation of the selected synchronization. Preview is clearly separate from
  commanded movement; editing settings never moves hardware.
- Run: two force/voltage traces, target and **estimated** position, elapsed and
  remaining time, progress, rates, gaps, and fault messages.
- Review: reopen run metadata, browse long records in chunks, inspect events,
  select intervals/channels and full-resolution or explicitly resampled CSV,
  and export plots. Keep full raw run data available. Force versus estimated crosshead travel
  must be labeled accordingly. Specimen strain/stress requires additional valid
  geometry and displacement information.

Suggested lifecycle:

```text
Disconnected -> Connected/Disarmed -> Configured -> Armed -> Running
Running -> Stopping -> Completed
Any connected state -> Fault -> explicit reset -> Disarmed
```

Before ARM: validate calibration, force/travel limits, reference validity, channel
health, recipe envelope/rate, and local interlocks; create writable run files and
check free space. Start acquisition and establish healthy logging before starting
motion. Arduino acknowledges the common run start time. LabVIEW updates state
from confirmed device transitions, not from a button press alone.

For v1, programmed duration refers to the device-timed test interval; acquisition
preroll and postroll are separate settings. Record the scheduled stop trigger and
actual motion-stopped time separately, with the stop-ramp policy in the recipe.
Establish a physical-clock duration-accuracy tolerance, including for a 24-hour
test; regular device timestamps alone do not prove accuracy against real time.

Normal stop, software abort, driver disable, and physical emergency stop have
distinct semantics. Define hold/brake/disable behavior from the mechanism,
especially if loss of holding torque could move an axis. A GUI Abort is not the
physical emergency stop. A device heartbeat timeout must invoke the agreed local
stop policy. Heartbeats must depend on coordinator/logger health, not merely a
still-running serial worker. Reconnect/reset requires state reconciliation and
explicit rearming; it never resumes motion automatically.

## 8. CSV, metadata, and 24-hour operation

Create one folder per run, with a unique run UUID:

```text
2026-11-18_<specimen>_<run_uuid>/
  metadata.json
  samples_0001.csv
  samples_0002.csv           # created only if needed
  events.csv
  calibration_cell1.json
  calibration_cell2.json
```

One row per scan, with a schema fixed for the entire run. Proposed columns:

```text
run_id,session_id,sample_seq,device_time_us,elapsed_s,host_rx_utc,
cell1_adc_raw,cell2_adc_raw,cell1_voltage_V,cell2_voltage_V,
cell1_force_N,cell2_force_N,cell1_net_force_N,cell2_net_force_N,
axis1_position_est_steps,axis2_position_est_steps,
axis1_position_est_mm,axis2_position_est_mm,
axis1_target_steps,axis2_target_steps,machine_state,quality_flags
```

Invalid or unavailable engineering values are empty with explicit quality flags;
they are not replaced by zero. Use locale-independent decimal points, documented
CSV quoting, and adequate numeric precision. Preserve raw ADC counts so later
analysis can reproduce the conversion. Host receive times do not replace device
times, and UTC clock adjustments must not alter elapsed test time.

Metadata records application/firmware/protocol/schema versions, board identity,
sensor/conditioner identities, ADC reference/resolution/conversion, channel skew,
calibration IDs and coefficients, tare values, recipe and limits, requested and
accepted rates, measured rate statistics, UTC start, device start epoch, file
parts/counts, data gaps, terminal state, and termination reason. An event log
records relevant commands/results, transitions, faults, resets, gaps, and file
errors with device and/or host time as available.

At 100 Hz for 24 hours there are **8,640,000 scans** and **17,280,000 channel
samples**. Provisional 300–400-byte CSV rows produce about **2.592–3.456 GB/day**;
at 1,000 Hz that would be **25.92–34.56 GB/day**. The repeated UUID, UTC timestamp,
and engineering values contribute to row size. Actual row sizes must be measured.
Estimate space from worst-case row size, selected rate/duration, and a reserve.

Keep files open and write batches. Use bounded queues and bounded plot history;
never accumulate a whole day in memory. Rotate CSV parts at a configurable size
or row threshold (initial candidate: 1,000,000 rows), recording ordering and
counts in the manifest. Define a periodic flush policy and its maximum unflushed
loss window. Mark runs incomplete until normal finalization; preserve complete
rows and report a truncated final row after abnormal exit. Finalize after stopping
acquisition, receiving the immutable final acquisition sequence/count barrier,
accounting for all preceding DATA frames, and draining host queues. A prioritized
motion-complete event may arrive before earlier DATA and does not by itself close
the logger. Logger failure or sustained queue pressure must stop the test
according to a defined policy and mark it incomplete.

CSV is a required output. Optional TDMS can be benchmarked later if it materially
improves logging/recovery; it must not remove the automatic CSV deliverable.

## 9. Implementation sequence and completion gates

| Stage | Deliverables | Completion gate |
| --- | --- | --- |
| 0. Hardware and contract | Board/pin/timer map; FUTEK models/wiring; accuracy/skew/stop-latency targets; protocol and file schemas. | Requirements and resource budget are explicit; select the first 100 Hz profile. |
| 1. Firmware foundation | Guarded machine states; real stop/fault paths; absolute limits/reference validity; corrected jog/start; bounded serial work; long-run clock/phase; finite duration; deterministic pulse design. | Unloaded motion and fault tests pass under adversarial serial traffic; measure actual pulse timing. |
| 2. Arduino DAQ | Two scheduled ADC channels; raw scans, timestamps, snapshots, quality/overrun metrics; binary protocol and capability discovery. | Two-channel 100 Hz passes alongside maximum validated dual-axis motion; verify voltage accuracy, timing, skew, and bandwidth. |
| 3. LabVIEW acquisition and calibration | Native project, simulation/VISA adapters, acquisition-only views, two calibration wizards, CSV/metadata/event logging. | Known voltage and independent check weights pass; reproduce force from saved raw data and coefficients. |
| 4. Integrated test execution | One-click Start/Stop orchestration, recipes/preflight, plots/progress, duration enforcement on device, logging/protection integration, desktop executable/launcher, and operator guide. | Unloaded and then controlled loaded test matrix passes; no unexpected motion after reset/reconnect; routine operation needs only the GUI. |
| 5. Rate and endurance qualification | Benchmark candidate rates/bauds, publish qualified profiles, memory/file rotation/recovery, 24-hour end-to-end tests. | Full 24-hour test at 100 Hz and every advertised higher profile within the declared motion envelope passes agreed criteria. |
| 6. Optional feedback modes | Explicit force/position-control requirements, measured sensor latency/noise, device controller and stability/tuning plan. | Qualify the new mode separately; measured force display alone does not enable closed-loop operation. |

Develop the LabVIEW simulation and protocol tests in parallel with firmware work
once the contract is stable. Do not flash firmware or move the mechanism as part
of the planning phase. The next implementation slice is stages 0–2, followed by
an acquisition/calibration/logger prototype in LabVIEW.

## 10. Acceptance tests

- Operator workflow: from a fresh workstation session, a person unfamiliar with
  the code launches the desktop application, connects, calibrates both cells,
  selects a recipe/rate/duration, starts/stops a test, and locates its CSV files
  using only the GUI and short guide. No terminals, scripts, IDE, or project
  editing. Verify blocked-Start explanations, scheduled completion, Stop/Abort,
  application-close behavior, and GUI-only fault/reconnect recovery. Start must
  not indicate Running until confirmed; Complete requires motion-stop and data
  finalization evidence.
- Motion controls: verify each axis jogs independently in the labeled direction;
  release/focus loss/lease expiry stops jogging; zeroing changes only the selected
  display coordinate while stationary. Verify the electronic Stop All action in
  every moving state and require explicit reset/rearming afterward. Preview must
  match acknowledged amplitude/offset/frequency/phase and machine travel limits;
  equal-frequency sync stays fixed, while independent-frequency drift is shown.
- Parser: partial, concatenated, corrupt, oversized, and malformed frames; numeric
  bounds; delayed/duplicate replies; reset banners and version mismatches.
- Motion: simultaneous axes at the maximum validated pulse rate, direction
  changes, serial load, START while busy, repeated starts near travel limits,
  startup offsets, software abort, and calculation-failure paths.
- Acquisition: reference voltages across range, noise with motors on/off,
  channel order/skew, accepted versus measured rate, sample-time jitter, quality
  flags, sequence gaps, and buffer high-water marks.
- Calibration: separate known weights on each cell, repeat zero, ascending and
  descending loads, sign/units, independent check weight, rejected instability
  or clipping, revision readback, and tare without hiding overload.
- Protection: physical interlocks/emergency stop, overforce, sensor fault/stale
  data, cable removal, host stall/crash, local watchdog, and reconnect/reset.
  Measure response time and stopping distance against fixture-specific limits.
- Files: rows/counts match acquired scans, conversions reproduce logged force,
  file rotation, disk full/slow writes, incomplete-run recovery, and no full-run
  accumulation in memory. Data gaps and stop reasons must remain inspectable.
- Duration: 1-second tests, repeated runs, timestamp-wrap simulation, and actual
  24-hour end-to-end runs. Check for drift, phase discontinuity, memory growth,
  missed samples, logging backlog, and device/host state disagreement.

Numerical tolerances for voltage/force accuracy, skew/jitter, pulse timing, and
stop response must be established in stage 0. A successful build is insufficient
evidence for advertising a sampling rate or feedback mode.

## 11. Remaining hardware decisions

The signal range, two load cells, Arduino DAQ, duration range, and 100 Hz starting
target are confirmed. Remaining decisions are:

- Exact Arduino model, ADC reference/accuracy, and analog pin assignments.
- FUTEK sensor and conditioner models, capacities, serial numbers, output offset,
  bandwidth/filter configuration, and sign conventions.
- Required force accuracy/noise and allowable channel skew.
- Mechanics, steps/mm, absolute travel, acceleration/velocity limits, and how a
  valid physical reference is established.
- Existing limit switches, emergency-stop/brake/enable wiring, and acceptable
  behavior under communication loss or sensor failure.
- Whether future feedback means force regulation, motor encoder feedback, or
  displacement regulation; current position remains an emitted-step estimate.

## References

The architectural choices and acceptance gates above are project recommendations.
Vendor documentation supports the underlying interfaces and sensor principles:

- [NI: Using a Queued Message Handler in LabVIEW](https://www.ni.com/en/support/documentation/supplemental/21/using-a-queued-message-handler-in-labview.html).
- [NI: VISA Configure Serial Port](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/vi-lib/instr/visa-llb/visa-configure-serial-port-instr-vi.html).
- [Arduino: Mega 2560 hardware](https://docs.arduino.cc/hardware/mega-2560/) (candidate board only).
- [Arduino: AREF behavior](https://support.arduino.cc/hc/en-us/articles/360018922239-About-the-AREF-pin).
- [FUTEK: Force sensor measurement and calibration principles](https://www.futek.com/force-sensor).
