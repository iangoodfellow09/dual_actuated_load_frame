# Load frame serial protocol v1 — design draft

Prepared 2026-11-18. Companion to [the system plan](LOAD_FRAME_LABVIEW_PLAN.md).
This protocol is proposed; the existing firmware still uses newline commands at
115200 baud. Message opcodes, payload layouts beyond the candidate sample frame,
timing tolerances, and resource limits must be finalized after confirming the
Arduino board. Do not send these proposed messages to the current firmware.

## Goals and transport choice

Support two FUTEK 0–5 V inputs, at least a qualified 100 scans/s profile, two motor
axes, 1-second to 24-hour tests, calibration/limits, and explicit fault handling.
Use one bounded framed protocol for commands, replies, samples, and events.

LabVIEW is the sole routine operator interface and initiates test Start/Stop.
Its Start Test action orchestrates configuration/readback, file readiness,
acquisition start, ARM, and RUN_START internally. Stop Test orchestrates device
stopping, acquisition completion, and file finalization. Operators never type
protocol commands or launch a separate serial client. Independent device duration
and protective stops remain mandatory even though LabVIEW initiates normal runs.

Proposed production transport: compact binary packets, COBS-encoded and terminated
by byte `0x00`, with CRC-16. This keeps acquisition traffic within a practical
115200-baud budget at 100 Hz and makes framing independent of arbitrary payload
bytes. Start at 115200, 8 data bits, no parity, 1 stop bit. Higher baud profiles
require independent qualification; do not switch baud during an active run.

The LabVIEW codec must treat reads as byte chunks: a read may contain a partial
packet, multiple packets, or noise. Preserve partial data, split at delimiters,
decode and verify length/CRC, then dispatch. Bound parser memory and resynchronize
at the next delimiter after a bad/oversized frame. Disable VISA character
termination for this binary design; use bounded byte reads and the application
framer. Explicit serial/termination settings are available through
[VISA Configure Serial Port](https://www.ni.com/docs/en-US/bundle/labview-api-ref/page/vi-lib/instr/visa-llb/visa-configure-serial-port-instr-vi.html).

No free-form status/help/debug text may be interleaved after binary negotiation.
Any legacy text diagnostic mode must be explicitly separate, disarmed, and
incompatible with acquisition/motion streaming. The host must tolerate board
reset/startup bytes before the framed handshake.

## Candidate common packet

Fields before COBS encoding, using unsigned little-endian integers unless stated:

| Field | Bytes | Meaning |
| --- | --- | --- |
| protocol_version | 1 | Major wire version; initially 1. |
| message_type | 1 | Command, ACK, error, data, event, or status. Numeric codes TBD. |
| payload_length | 2 | Number of payload bytes. |
| session_id | 4 | Host-chosen nonzero token bound during handshake. |
| message_id | 4 | Request ID for commands/replies; frame counter for asynchronous packets. |
| payload | variable | Typed message body. |
| crc16 | 2 | CRC-16/CCITT-FALSE over the header and payload; append little-endian. |

CRC parameters: polynomial `0x1021`, initial value `0xFFFF`, no reflection, final
XOR `0x0000`; ASCII `123456789` has check value `0x29B1`. Add shared golden vectors
for both the Arduino and LabVIEW codecs before implementation integration.

Candidate maximum decoded packet: 192 bytes including header and CRC, leaving
178 bytes for payload. Under COBS this is at most 193 bytes plus the delimiter.
Use fixed-size buffers on the device and bounded queues on both sides. Size RAM,
cache entries, and queue depths against the actual MCU before freezing this cap.

## Session and command rules

- Handshake establishes protocol version, session token, firmware/build, device
  capabilities, and actual machine state while disarmed. Define any stable device
  ID from the real hardware; do not invent a factory identity the MCU lacks.
- Reset invalidates the previous session and run. The device starts with motion
  inhibited. A fresh handshake and explicit rearming are required.
- A new host must not silently take over a running session. Define recovery and
  local stopping behavior, then reconcile state before establishing a new one.
- Every request has an ID; responses echo it. ACK distinguishes accepted from
  completed. Long operations emit a completion/fault event tied to the operation.
- Unknown IDs after a timeout imply uncertain execution. Do not blindly retry
  START, STEP, JOG, ZERO, or other state-changing commands. Query/reconcile state.
- Specify bounded duplicate-ID caching: same session/ID/body returns the known
  result without executing twice; same ID with a different body is an error.
  Cache lifetime/capacity and allowed retry windows must be part of capabilities.
- Configuration changes are allowed only in the relevant idle/disarmed states.
  Firmware validates state, full payload length, finite/ranged values, and complete
  recipe/limit/calibration consistency before applying changes atomically.
- STOP/ABORT requests receive priority in bounded queues, but serial priority
  does not make USB an emergency-stop circuit. Local interlocks remain independent.
- Heartbeats include session and coordinator health. Choose their deadline from
  fixture stopping requirements and measured communication behavior. Acquisition
  backpressure, host failure, and stale sensor data have explicit device responses.

## Proposed logical command set

Names below describe operations, not finalized wire strings/opcodes.

| Group | Operations and semantics |
| --- | --- |
| Session | HELLO, GET_CAPABILITIES, GET_STATE, HEARTBEAT. Capabilities include board/ADC/channel map, qualified rate/baud profiles, buffer limits, features, and calibration IDs. Large replies use bounded pages. |
| Configuration | SET_ACQUISITION (two channels, rate/profile), SET_CALIBRATION, SET_LIMITS, SET_RECIPE; each ACK echoes accepted values/revision. |
| Acquisition | ACQ_START, ACQ_STOP; acquisition-only monitoring/calibration is available with motors inhibited. |
| Manual motion | ENABLE, DISABLE, axis-specific guarded finite MOVE, bounded JOG with explicit axis/direction/speed and renewal/deadman, STOP. Jogging one axis does not implicitly jog the other. No calibration/test configuration changes while moving. |
| Reference | SET_DISPLAY_ZERO for either axis/both while stationary; preserve machine coordinates and travel limits. HOME only if physically supported, TARE_FORCE separately. Keep reference validity explicit. |
| Test | ARM (run ID and validated configuration), RUN_START, RUN_STOP, ABORT. Device enforces 1–86,400 s duration and confirms start/end epochs. |
| Fault | STOP_ALL requests the defined immediate device stop action for both axes and latches motion inhibited; GET_FAULT, RESET_FAULT only after the cause has cleared. A reset does not arm or resume a run. |

Stage/validate a complete recipe before ARM; avoid separately applying half of a
two-axis configuration. Set calibration revision and raw/untared overload policy
before arming. Future closed-loop commands are unavailable unless the firmware
advertises a separately validated control mode.

The GUI's electronic Stop All is a high-priority STOP_ALL operation; respond with
the actual stopped/inhibited state and device time. Serial loss leaves the host
state unknown until reconciled; the local watchdog and physical stop circuit
remain independent. Never present a sent request as confirmed stopped motion.

Define oscillation centers explicitly in the machine coordinate frame, with a
separate operator display-zero transform. Current legacy SINE offset is relative
to the position recaptured at START; the new recipe must not silently inherit
that behavior. Use one device start epoch for both axes. Equal-frequency phase
presets use a shared frequency and a defined relative phase; independent-frequency
mode reports that relative phase varies over time. Validate full motion envelopes
and coordinate transforms on the device before ARM.

## Candidate two-channel DATA payload

This fixed layout assumes two ADC values fit in unsigned 16-bit counts. Change
the schema/version if the actual ADC requires a different representation.

| Field | Bytes | Meaning |
| --- | --- | --- |
| run_id | 4 | Session-local run token; 0 for monitoring. Host metadata maps it to a full run UUID. |
| sample_seq | 4 | Increments at each scheduled scan, including scans that cannot be delivered. |
| device_time_us | 8 | Extended monotonic acquisition time, not host receipt time. |
| cell1_adc_raw, cell2_adc_raw | 4 | Two unsigned 16-bit raw ADC results. |
| axis1_position_est_steps, axis2_position_est_steps | 8 | Two signed 32-bit emitted-step counts. |
| axis1_target_steps, axis2_target_steps | 8 | Two signed 32-bit motion targets. |
| machine_state | 1 | Sampled device state; enum TBD. |
| quality_flags | 2 | Validity, clipping, reference, and acquisition-quality flags; bit assignments TBD. |

Payload is 39 bytes; header is 12; CRC is 2: 53 decoded bytes. COBS plus delimiter
makes **55 wire bytes per scan**. At 100 Hz that is 5,500 B/s, about 47.7% of the
11,520 B/s theoretical 115200-baud 8N1 capacity. At 200 Hz it is about 95.5%, so
200 Hz is not an acceptable default at this baud without revising the budget.
Periodic status/events add traffic. Faster rates may need a qualified higher baud,
batched records, or a revised compact telemetry profile.

Define acquisition timestamp precisely: initial proposal is channel 1's effective
acquisition instant, with channel 2's offset/skew recorded in configuration and
qualification results. Capture the motion snapshot consistently relative to that
instant. If skew varies beyond tolerance, use per-channel timestamps or revise
the acquisition scheme. Do not silently treat channels as simultaneous.

Transmit raw counts; compute volts/force in LabVIEW using the locked conversion
and calibration revision. The device applies the matching conversion when force
limits or feedback need it. Avoid sending duplicate floating-point force values
on every scan unless a later measured budget justifies them.

## Events, status, and time

Events include run started/stopped/completed, fault latched/cleared, limit state
changes, acquisition gaps/overruns, calibration accepted, and operation completed.
Include device timestamp, run/operation identity, and reason. A RUN_STARTED event
anchors motion to the acquisition clock; sample collection may begin beforehand.

Status reports measured acquisition rate/jitter statistics, total scheduled and
acquired scans, queue high-water levels, overruns, active configuration/calibration
revision, local interlocks, pulse timing diagnostics, and machine/run state.
Use cumulative counters so a lost status frame cannot hide earlier overruns.

Maintain a real 64-bit timeline across repeated 32-bit hardware-timer wraps.
24 hours is 86,400,000,000 microseconds. Prevent unsafe torn reads on an 8-bit MCU.
Use bounded sine phase arithmetic; a larger timestamp alone does not repair
single-precision trajectory phase loss. Report host UTC and host receipt time
separately in files; they do not replace device chronology.

## Flow control and end-of-run

Acquisition does not wait for LabVIEW polling. Device sampling and UART transfer
have separate bounded buffers, with explicit overflow accounting. A full queue
must never silently change the sample period or hide missing data. Define whether
an overrun stops the test immediately; the initial recorded-test policy should
stop and mark the run incomplete.

The logger receives every valid scan before display decimation. Logging errors or
queue saturation trigger coordinator stop/abort and inhibit healthy heartbeats
if normal stop communication fails. The device also enforces the local duration,
protection, and heartbeat policy independently.

Normal end sequence: device stops motion using the defined stop policy, emits a
motion-complete event, and completes the configured acquisition tail. Only after
the last tail scan does it emit ACQ_ENDED with immutable scheduled/acquired/overrun
counts and the final sample sequence. This is the acquisition completion barrier;
motion-complete and acquisition-complete are distinct states/events.

Priority event frames can overtake queued DATA. The host therefore waits for the
final barrier and for all preceding sample frames to arrive or be explicitly
accounted for as gaps; it then drains host queues, compares counts, flushes/closes
files, and finalizes the manifest. Define a bounded final-drain timeout: missing
data or terminal information leaves the run incomplete. Do not close the logger
merely on receipt of a motion-complete event.

## Protocol acceptance gates

Before freezing v1, both implementations must pass identical golden vectors and
fragmentation/concatenation/corruption tests, oversized-frame recovery, duplicate
request handling, reset/session changes, and out-of-state command rejection.
Measure maximum command/fault response latency while both motors run and sample
traffic is at the advertised maximum. Qualify 100 Hz and every additional rate
with full logging, including an actual 24-hour run. Record exact packet sizes,
baud profiles, buffer budgets, and measured limits in the released contract.
