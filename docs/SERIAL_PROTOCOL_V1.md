# Load frame serial protocol v1

Implementation contract for firmware **0.5.1**, Arduino Mega 2560. This supersedes
the design draft. The operator uses the GUI; the protocol is a developer and
commissioning interface. Two-channel profiles are **100, 200, 250 and 500 Hz per channel**.
Higher profiles remain experimental pending physical qualification.
Physical sampling accuracy, pulse timing, maximum load, and 24-hour endurance
remain bench qualification tasks.

## Framing and transport

USB serial is **115200 baud, 8N1**, no flow control. Each packet is COBS encoded
and followed by `0x00`. There is no text/debug stream mixed into this transport.
Receivers must handle arbitrary partial/concatenated reads and resynchronize at
the next zero after a damaged or oversized packet.

The decoded frame is:

| Field | Format | Bytes |
| --- | --- | --- |
| Protocol version | unsigned 8-bit, value 1 | 1 |
| Message type | unsigned 8-bit | 1 |
| Payload length | unsigned 16-bit | 2 |
| Session ID | unsigned 32-bit | 4 |
| Message ID | unsigned 32-bit | 4 |
| Payload | typed bytes | 0–178 |
| CRC | unsigned 16-bit | 2 |

All multi-byte integers and IEEE-754 binary32 floats are little-endian. Header
format is `<BBHII` (Python `struct` notation). Maximum decoded size is 192 bytes;
maximum COBS wire size including delimiter is 194 bytes.

CRC-16/CCITT-FALSE covers the complete decoded header and payload: polynomial
`0x1021`, initial `0xFFFF`, no reflection, final XOR zero. Append the CRC
little-endian. Check vector `123456789` gives `0x29B1`.

Message types are COMMAND=1, ACK=2, ERROR=3, DATA=4, EVENT=5, STATUS=6, DATA_BATCH=7, DATA_DELTA=8. ACK/error
echo the request ID. Asynchronous message IDs are independent frame counters.

## Session and response rules

The host chooses a nonzero session ID and sends HELLO with a nonzero request ID.
Request IDs increase monotonically within a session. Establish a new session
before wrapping the request ID. A new session cannot take over active acquisition
or motion; an attempted takeover latches host-loss protection and returns BUSY.
Reset loses the session/configuration/reference and requires reconnection.

The last two request bodies/results are cached. A duplicate cached session/ID/body
returns its prior result. Reusing an ID with another body, or an older evicted ID,
returns ID_REUSE. Motion, enable, arm, configuration and reference requests are never replayed
automatically after a missing reply. Read-only queries, heartbeat renewals and
idempotent stop requests may recover with fresh IDs after a 100 ms reply timeout
(up to three attempts). Rejections are not retried. Repeated loss marks state
unknown and leaves the local watchdog responsible for motion inhibition.

STOP_ALL may be accepted from an unbound/new nonzero session so a newly opened
interface can request stopping without acquiring control. It does not bind the
new session or grant further command authority.

ACK and ERROR payloads begin with `<BBBH>`:

| Field | Meaning |
| --- | --- |
| opcode | Requested operation |
| result | ACK: 0 completed, 1 accepted asynchronous operation; ERROR: error code |
| state | Device state after handling the command |
| fault_mask | Current latched fault bits |

Successful HELLO/CAPS append capabilities; GET_STATE appends status. Other
successful commands append their accepted typed request body for readback.
An accepted ACK does not mean motion has completed; observe state/events.

Errors: BAD_LENGTH=1, BAD_VALUE=2, BAD_STATE=3, NOT_READY=4, LIMIT=5,
BAD_SESSION=6, UNSUPPORTED=7, ID_REUSE=8, BUSY=9.

## Command payloads

Every COMMAND payload starts with its one-byte opcode. Formats below describe
the remaining bytes. Axis/channel IDs are 1 or 2; zero means both only where
explicitly listed. Extra or missing bytes are rejected.

| Opcode | Name | Body format and fields |
| --- | --- | --- |
| 1 | HELLO | empty |
| 2 | CAPS | empty |
| 3 | GET_STATE | empty |
| 4 | HEARTBEAT | `<B>` healthy: 0 or 1 |
| 10 | SET_AXIS | `<BfffffB>` axis, steps/mm, minimum machine mm, maximum machine mm, maximum mm/s, acceleration mm/s², invert direction 0/1 |
| 11 | REFERENCE | `<Bf>` axis, known physical machine coordinate mm |
| 12 | ZERO | `<B>` axis or 0 for both; changes display zero only |
| 13 | SET_CAL | `<BIfffff>` channel, nonzero calibration ID, slope N/V, intercept N, minimum valid V, maximum valid V, tare N |
| 14 | SET_FORCE_LIMIT | `<Bff>` channel, minimum untared calibrated force N, maximum untared calibrated force N |
| 15 | SET_ACQ | `<Hf>` rate Hz, measured ADC reference V |
| 16 | SET_RECIPE | `<IBffffffff>` duration ms, axis-enable bitmask, then axis 1 center mm/amplitude mm/frequency Hz/phase degrees, then the same four axis 2 values |
| 17 | SET_TEST | `<IBB` + two `ffffffffffffb` records; duration ms, axis mask, mode (1 displacement cycle, 2 one-time move, 3 force cycle), then axis records described below |
| 20 | ENABLE | empty |
| 21 | DISABLE | empty; disables drivers and invalidates physical reference |
| 22 | MOVE | `<Bff>` axis, relative distance mm, positive speed mm/s |
| 23 | JOG | `<BbfH>` axis, direction −1/+1, positive speed mm/s, lease ms (50–250) |
| 24 | JOG_STOP | `<B>` axis or 0 for both |
| 25 | TARE | `<B>` channel or 0 for both |
| 30 | ARM | `<I>` nonzero session-local run ID |
| 31 | RUN_START | empty |
| 32 | RUN_STOP | empty; controlled stop |
| 33 | STOP_ALL | empty; immediate pulse inhibition and latched electronic stop |
| 34 | RESET_FAULT | empty; does not start/resume motion |
| 35 | ACQ_START | empty |
| 36 | ACQ_STOP | empty; final barrier arrives after pending scans drain |

SET_AXIS and REFERENCE require disabled, stationary axes. SET_AXIS invalidates
the selected reference and current recipe. DISABLE invalidates both references
because an unpowered mechanism may move. ZERO changes neither machine position
nor travel limits. Calibration/tare/recipe changes require stationary motion.

SET_ACQ supports 100, 200, 250 and 500 Hz. Its reference value records measured AVcc used by
the ADC conversion; it does not switch the hardware reference. Changing it
invalidates both force calibrations. The Mega ADC reads A0 then A1 sequentially.

Sine centers are explicit **machine coordinates**, not positions recaptured at
each Start. Amplitude is excursion either side of center. Both axes share a
device start epoch. Equal frequencies retain their relative phase; independent
frequencies change their relative phase over time. The recipe validates full
travel and peak velocity/acceleration with a 1.2 margin.

### Specimen-relative test recipe

Each SET_TEST axis record contains 12 binary32 values and one signed byte:
`origin machine mm, signed displacement endpoint mm relative to origin,
frequency Hz, start delay degrees, initial ramp/move seconds, lower net force N,
upper net force N, force velocity gain mm/s/N, maximum control speed mm/s,
control minimum machine mm, control maximum machine mm, tracking tolerance N,
force response polarity (-1/+1)`.

Displacement cycling uses `origin + endpoint*(1-cos(2*pi*f*t))/2` after its
phase delay. One-time motion uses a half-cosine over the move time and holds.
Force cycling ramps from the actual measured initial net force to the lower
load, then cycles between lower and upper loads after the phase delay.
Both modes start at the recorded specimen position; RUN_START rejects a
position mismatch. The host separately attests machine origin, specimen contact,
measured pulse scale and observed direction. Those attestations do not substitute
for installed switches or measured displacement feedback.

Force control updates at 100 Hz locally with a 20 Hz one-pole feedback filter,
proportional velocity, explicit speed/acceleration and machine travel bounds.
Raw before-tare force limits are checked at the DAQ scan rate. Target plus tare
must remain within ±200 lbf and strictly inside the independent force-stop
limits. Force tracking outside the chosen tolerance for 2 seconds after the
initial ramp faults; bounded travel exhaustion faults. No integral controller,
automatic homing search, or encoder feedback is implemented.

## Capabilities and status

HELLO/CAPS append 28 bytes, format `<BBBBHHHfIIIBB>`:

```text
board_code, adc_bits, channel_count, interlock_profile_configured,
minimum_rate_hz, maximum_rate_hz, current_rate_hz, adc_reference_V,
max_step_sps, maximum_duration_ms, feature_flags,
axis_config_mask, calibration_mask
```

Board code 1 means Mega 2560; maximum duration is 86,400,000 ms. Feature flags
are `0x7FF` in the NO-limit/external-power-stop profile: bits 0–6 retain raw acquisition, manual
motion, sine trajectories, interlocks, 64-bit time, calibration, and reference
handling. Bit 7 means NO travel-limit contacts; when absent (legacy `0x7F`), the
travel-limit contacts are NC. Bit 8 means the physical E-stop cuts external power and no auxiliary input is
monitored. When bit 8 is absent, the emergency-stop auxiliary contact is NC.
The GPIO layer masks D22 out only in the external-power-stop profile. The interlock-profile flag
describes the compiled pin map; it is not evidence that contacts are connected or
healthy. Actual contact bits are in status.

GET_STATE appends, or STATUS directly contains, 109 bytes with format:

```text
<QBHBBBBBBBBIIHfiiiiiiffIIIIIIIIQHH

device_time_us, state, fault_mask, enabled, acq_active, axis_config_mask,
reference_mask, calibration_mask, force_limit_mask, interlock_profile_configured,
interlock_active_mask, run_id, sample_seq, rate_hz, adc_reference_V,
position1_steps, position2_steps, target1_steps, target2_steps,
display_zero1_steps, display_zero2_steps, steps_per_mm1, steps_per_mm2,
calibration_id1, calibration_id2, scheduled_scans, acquired_scans,
overrun_count, rx_error_count, tx_drop_count, final_sample_seq,
final_acquisition_time_us, raw1, raw2
```

Device states: DISARMED=0, IDLE=1, ARMED=2, RUNNING=3, STOPPING=4, FAULT=5,
MANUAL=6. Position values count emitted STEP pulses; they are not independently
measured displacement.

Feature bit 9 (`0x200`) advertises SET_TEST; bit 10 (`0x400`) advertises the four discrete rate profiles.

## DATA and EVENT records

DATA is 39 bytes, format `<IIQHHiiiiBH>`:

```text
run_id, sample_seq, acquisition_time_us, cell1_raw, cell2_raw,
axis1_position_steps, axis2_position_steps, axis1_target_steps,
axis2_target_steps, state_at_trigger, quality_flags
```

This becomes 55 wire bytes including COBS and delimiter, or 5,500 B/s at 100 Hz before compression. Higher rate profiles use the lossless DATA_DELTA format below; 500 Hz fits the existing 115200-baud transport.
Acquisition time is a 64-bit device microsecond timeline with 200 µs timer
resolution. The record snapshots motion at the A0 trigger; A1 follows the first
conversion. Interchannel skew and real-clock accuracy must be measured on the
fixture. Do not describe the channels as simultaneous.

Quality bits: valid cell 1/2 = `0x0001/0x0002`; clipped cell 1/2 =
`0x0004/0x0008`; reference valid 1/2 = `0x0010/0x0020`; calibration present
1/2 = `0x0040/0x0080`; acquisition overrun=`0x0100`; host lost=`0x0200`;
outside calibration range 1/2=`0x0400/0x0800`. Host simulation additionally uses
`0x8000`; physical firmware never sets that bit.

EVENT base format is `<BQIIBH>` (20 bytes): event code, device time µs, run ID,
sample sequence, state, reason. Codes: RUN_STARTED=1, MOTION_STOPPED=2,
ACQ_ENDED=3, FAULT=4, REFERENCE_SET=5, MANUAL_COMPLETED=6.
ACQ_ENDED appends `<III>`: immutable scheduled, acquired, and overrun counts.

Fault bits: emergency-stop input `1`; axis 1 minimum/maximum `2/4`; axis 2
minimum/maximum `8/16`; overforce `32`; invalid/stale sensor `64`; host timeout
`128`; acquisition overrun `256`; internal/planner fault `512`; inconsistent
machine bounds `1024`; operator electronic Stop All `2048`.

## Start, stop, and data integrity

Configure mechanics and establish physical references while stationary. Firmware 0.5.1 preserves existing driver holding during these commands. Start
monitor acquisition to obtain real sensor readings. Upload both force
calibrations and untared limits. Validate/configure the recipe. ENABLE if not
already enabled; complete a visible bounded MOVE approach to each enabled
axis's initial sine position. RUN_START rejects an initial mismatch exceeding
one emitted step instead of jumping to a new offset.

For a recorded acquisition generation: stop/drain any earlier monitor generation,
open run files, ACQ_START, obtain fresh scans, ARM with the run ID, then RUN_START.
ACQ_START resets acquisition counters and run ID to zero; subsequent ARM supplies
the run ID without resetting counters. The host must retain preroll samples with
run ID zero under the recording's full host UUID and reconcile them in final
counts. The 1–86,400 s programmed duration begins at RUN_STARTED and triggers a
controlled stop on the device, followed by actual MOTION_STOPPED.

After confirmed motion stop, ACQ_STOP drains the ADC/scan queue and emits
ACQ_ENDED. Priority events may overtake queued DATA; close files only after the
final sequence/count barrier and all earlier data are received or explicitly
marked missing. Never use an old acquisition generation's terminal event to
finalize a new recording. Missing barrier, sequence gaps, or count disagreement
must leave the run incomplete.

Local protection includes 500 ms healthy-host deadline while enabled, 50 ms
fresh-sample deadline during manual/armed/running motion, jog lease expiry,
50 ms planner lease in the pulse ISR, and a 250 ms hardware watchdog. Timer 3
services pulses at nominal 5 kHz; Timer 5 triggers acquisition at the selected scan rate.
Contact/pulse/timing latencies require physical measurement before loaded use.

## Verification

`bash tests/firmware/run_native_tests.sh` runs the hardware-independent production
Core/Protocol under address and undefined-behavior sanitizers. Compile the actual
firmware with `arduino-cli compile --fqbn arduino:avr:mega firmware/load_frame_controller`.
These checks do not flash firmware, move hardware, or establish physical timing
accuracy or 24-hour endurance.

Firmware 0.5.0 RUN_STARTED appends `<ff>`: the two actual initial net forces N used by the force ramps. Legacy events omit these. New force faults are tracking error `4096` and bounded force travel `8192`.

DATA_BATCH (7) remains decodable as 1–4 concatenated unchanged 39-byte records.
Production firmware 0.5.1 uses DATA_DELTA (8) at every acquisition rate:

- One unsigned count byte (1–12), followed by one full 39-byte DATA record.
- Each subsequent record is `<HHbbbbBBH>`: both original raw ADC counts, signed
  differences in axis-1/2 position and axis-1/2 target steps, then timestamp
  difference in units of 100 microseconds, then the original state byte and quality flags.
  Sequence increments by one (32-bit wrap); run ID is unchanged within a batch.
- If the run ID changes, a sequence/timestamp is discontinuous, a position
  difference exceeds signed 8-bit range, or a timestamp cannot be represented
  exactly, flush the existing batch and begin a new full record. No acquired
  field is rounded, dropped, averaged or interpolated.
- Firmware groups up to two scans at 100 Hz, four at 200/250 Hz, or twelve at 500 Hz. A full
  eight-scan packet uses 124 payload bytes (about 140 wire bytes): approximately
  7.84 kB/s at 500 Hz, with capacity left for commands/status. Final partial
  batches flush on acquisition stop. Raw per-scan force protection is evaluated
  before packet grouping, with no batching delay in the local protection path.

The receiver validates lengths/time advance and reconstructs the exact original
sample schema before calibration, filtering and CSV recording. Capture timestamps
retain the original 100 microsecond device clock resolution. Higher rates remain
subject to actual-frame timing and data-quality qualification.

### Stationary holding support (0.5.1)

Capability flag `0x800` indicates that SET_AXIS and REFERENCE accept stationary,
fault-free operation with drivers energized. SET_AXIS still clears the affected
reference and invalidates the recipe. REFERENCE changes only its counter/reference,
without emitting STEP pulses or changing the driver-enable state.

`CLEAR_REFERENCES` opcode **18**, empty body, is accepted only while stationary
and outside MANUAL/ARMED/RUNNING/STOPPING. It invalidates both references and the
recipe, inhibits pulses, and preserves driver holding. It is also accepted in
a stationary latched-fault state. RESET_FAULT never restores references or motion.
DISABLE remains an explicit torque-release command that clears both references.

Trajectory and velocity planning run at 250 Hz; STEP service is 5 kHz with completed 5 µs pulses and a 5,000 pulse/s ceiling and
force feedback remains 100 Hz. The trajectory feed-forward velocity is refreshed
with its position target. Sub-second phase arithmetic uses bounded floats with
absolute whole-second Q32 phase, avoiding accumulated phase integration error
and expensive 64-bit divisions in the normal 24-hour path.

Capability flag `0x1000` limits MOVE, JOG and ARM to acquisition rates at or
below 250 Hz. The 500 Hz profile remains available for stationary acquisition.
The real Mega completed two-axis 100/250 Hz trajectory checks with no gaps or
overruns; 500 Hz combined motion/DAQ produced transmit overflow and is blocked
before motion rather than treated as a working test profile.
