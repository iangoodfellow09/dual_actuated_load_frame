# Load Frame operator guide

## Open the application

Double-click **Load Frame** on the desktop. All routine controls, calibration,
recording, and export are inside this one LabVIEW window.

In **Machine Setup**, choose:

- **Simulation** to practice with virtual actuators and load cells. The yellow
  Simulation indicator stays visible. No physical device is opened.
- **Arduino Mega** and the frame's USB port for the commissioned real machine.

The port list puts identified Arduinos first and suggests the single detected
Arduino. USB ports are shown by default; select **Show other serial ports** for
an unrecognized adapter. Check the board name and port before connecting. While
**Connecting…** is shown, wait for the Mega to restart and respond; the connection
controls stay locked until that attempt finishes.

Press **Connect**. Connection never starts movement. Readiness messages explain
anything that must be corrected before starting a test. Machine Setup also shows
the individual emergency-stop and limit-switch contact states.

Real operation requires the installed switch/stop wiring and mechanical setup
described in [the wiring guide](HARDWARE_WIRING.md). The travel-limit switches are not installed yet. Firmware 0.5.1 uses NO
contacts on D23–D26 that close at the limits. The physical emergency stop cuts
actuator power directly; D22 is unused and its status is not monitored by
Arduino. GUI Stop All and watchdogs remain active. Use GUI Stop All before
restoring power after a physical stop, then verify the physical references.
The GUI reports the profile advertised by the connected firmware. The connected
application owns the serial port exclusively; disconnect before opening another
serial tool or uploading firmware.

## Load cell defaults and the 200 lbf warning

**Filtering is enabled.** The top **Live force view** control selects
**Filtered · 25 Hz**, **Raw · unfiltered**, or **Filtered + raw**. Position and
live-test force readouts default to the filtered signal. The live plot uses
solid filtered curves and dashed raw curves when both are selected. The raw
before-tare load strip and ±200 lbf warning remain unfiltered, as do the
controller's force-stop decisions.

The live filter is a causal second-order Butterworth low-pass at **25 Hz**,
with 100 samples/s per channel. At a 10 Hz sinusoid its amplitude gain is about
0.9945 and its phase shift is about −27.2° (7.55 ms equivalent delay). Treat
filtered timing and high-frequency harmonics accordingly. A startup flag marks
the first 0.2 s after connection, invalid input, or a missing/reversed scan.
Filtering does not reconstruct data lost to aliasing or increase ADC resolution.

Every new test saves **both signals in the same `samples_*.csv` files**, paired
by `sample_seq` and `device_time_us`. Choose **Results → Open run folder**, or
**Live test → Open run folder**. The exact folder appears in the GUI; the default
root is `~/Documents/LoadFrameRuns`.

| CSV fields (replace N with 1 or 2) | Meaning |
| --- | --- |
| `cellN_adc_raw`, `cellN_voltage_V` | Original ADC count and unfiltered voltage |
| `cellN_force_N`, `cellN_force_lbf` | Unfiltered force before tare |
| `cellN_net_force_N`, `cellN_net_force_lbf` | Unfiltered force after tare |
| `cellN_filtered_voltage_V` | Filtered voltage |
| `cellN_filtered_force_N`, `cellN_filtered_force_lbf` | Filtered force before tare |
| `cellN_filtered_net_force_N`, `cellN_filtered_net_force_lbf` | Filtered force after tare |
| `cellN_filter_settled` | 1 after the filter's startup window; 0 after reset |

`metadata.json` records filter type, cutoff, sample rate, phase note, startup
behavior, and the raw-column definitions. Full-resolution export defaults to all
raw and filtered channels. Force and single-cell exports include both; a
filtered-only export is also available. Averaged exports average both numeric
signals, retain any over-load warning, and mark a bucket settled only when all
its recorded startup flags are settled. Existing recordings are unchanged and
are displayed as raw when no recorded filtered signal exists. Results has an
explicit raw/filtered selector, and saved plot images retain that choice in
their provenance metadata.

**Static calibration uses a separate 100 ms block-averaging filter.** The
calibration readout shows the recent averaged voltage; its stability indicator
shows both averaged and raw standard deviation. Captures last 0.5–30 seconds
(default 2). The reference voltage is the mean of the complete accepted raw
window. The stability check uses the scatter of 100 ms block means and the
change between the first and last halves of that window. ADC clipping,
invalid scans, missing scans, and load drift remain reasons to reject a capture.

After each accepted capture, **Open calibration data folder** opens
`<results root>/CalibrationCaptures`. Each timestamped capture has a CSV with
raw counts, raw volts, and block-averaged volts, plus a JSON file retaining the
complete timestamps, samples, reference load, and processing statistics.
Block-average values repeat across their original raw rows; they are static
window averages, not extra independent measurements. Verified calibration
snapshots saved with tests retain this evidence as well. Filtering never marks
a nominal profile verified or supplies a known weight automatically.

Both real Arduino channels use the nominal FUTEK ±300 lbf profile when there is
no saved active calibration. Verified saved calibrations take priority.

| Conditioned input | Force | Meaning |
| --- | --- | --- |
| 0.0 V | −300 lbf (−1334.47 N) | Tension endpoint |
| 2.5 V | 0 lbf | Zero load |
| 5.0 V | +300 lbf (+1334.47 N) | Compression endpoint |

The conversion is **force (lbf) = 120 × (voltage − 2.5)**. Cell 1 uses **A0**;
cell 2 uses **A1**; both conditioner returns connect to Mega **GND**. The supplied
2 mV/V bridge specification (20 mV at 10 V excitation and 300 lbf) describes the
unconditioned sensor output. The Arduino requires the conditioned 0–5 V output.
The conditioner must physically produce 2.5 V at zero load; this software profile
does not change its hardware offset. Raw ADC readings at either rail are flagged
as saturated and do not claim a precise endpoint force.

The GUI shows signed lbf alongside N, with negative for tension and positive for
compression. The top strip shows force **before tare** on every tab. A warning
appears when either cell exceeds **200 lbf magnitude** (889.64 N), in either
direction. Tare cannot hide this warning. A stale, invalid, or saturated reading
shows monitoring unavailable rather than reporting a healthy load. This is a
visual warning, not a new automatic stop; the test's existing force stop limits
remain separate and unchanged.

Open **Settings → Calibrate load cells → View nominal voltage / force reference table** to
see the signed mapping. These reference rows are specifications, not captured
weight measurements. The preset is labeled **nominal / unverified** and is accepted for normal
distance motion and automatic tests. It does not claim independent measurement
verification. To verify the actual chain, capture signed reference
loads using **N force** or **lbf force**, fit, check with an independent load, then
save and activate each cell's calibration. Mass units retain their usual positive
weight convention; use signed force units when specifying tension.

CSV files retain raw counts, volts, force and net force in N and lbf, plus an
`over_200lbf` flag per cell calculated before tare. Unknown readings have blank
force/warning fields. Averaged exports retain a warning if any valid scan in the
bucket exceeded the threshold. The metadata and calibration snapshots identify
nominal versus verified conversions and preserve the reference specification.

## Position and zero

Open **Prepare frame** and choose **Motor steps** or **Distance · mm**.

**Motor steps** is the manual workflow for the current uncalibrated frame:

1. Open **Driver resolution and acceleration** before enabling. Select the
   resolution that matches BOTH physical drivers: Full-step uses SW5–SW8 all ON;
   8× uses OFF/OFF/ON/ON. Switch off driver power before changing physical DIP
   switches. Leave SW1–SW4 unchanged. Resolution and acceleration are locked
   while manual controls are enabled.
2. Press **Enable step controls**, read the warning, and confirm the physical
   driver setting. This requests holding without movement. Use only with the
   mechanism unloaded and clear and the physical E-stop available. Slow (5 full
   motor steps/s) is selected initially. In 8× mode, speeds run through 625; in
   full-step mode, additional choices are **1,000 / 2,000 / 3,500 / 5,000 full
   motor steps/s**. All choices obey the controller's 5,000 STEP-pulse/s ceiling.
   Acceleration controls how quickly the selected rate is reached: ramp time is
   speed / acceleration. The current full-step test profile uses 5,000 steps/s²,
   so a continuous jog reaches a selected 5,000 steps/s in about one second.
   Short increments may finish before reaching the selected rate. Higher speeds
   and acceleration are experimental, not mechanically qualified ratings.
3. Hold **Jog Out** to extend or **Jog In** to retract. Release to stop.
   Leaving the Position tab, losing window focus, or losing the jog lease also
   stops jogging. Check direction with a small step before continuing.
4. Enter a whole **Step amount** from 1 to 1,000 full motor steps, then click
   **Step Out** or **Step In** once. Long steps run without blocking the GUI.
5. **Stop Motion** stops both axes and retains holding torque. **Disable manual
   control** stops movement and preserves motor holding.

The operator confirmed both drivers were changed to **full-step** on 2026-11-30:
one full motor step is one Arduino STEP pulse. The alternative 8× profile uses
eight pulses per full step. The software setting must match the physical DIP
switches; the GUI cannot change the physical switches. The entered amount and speed use full motor steps; a small
note shows the corresponding pulse count. The displayed position is relative
commanded motor rotation, not measured actuator travel. The numeric controller
bounds do not establish physical travel limits. Calibrated force protection and
physical travel limits are not verified in this mode, and automatic tests stay
locked. Normal setup, physical references, and force calibration must be applied
again before calibrated operation; saved calibration files are retained.

**Distance · mm** retains the calibrated positioning workflow. Apply verified
mechanical settings, establish both physical references, and save compatible
load-cell calibrations first. Select a low jog speed in mm/s, then hold **Extend**
or **Retract**. For an incremental move, enter the distance and use **Move +** or
**Move −**. **Zero distance** and **Zero both** are available while stopped.

A triggered travel input blocks movement farther toward that limit. Clear any
latched fault before moving away. The UI explains unavailable calibrated
controls; Connect and Reset never start motion.

Zeroing changes only the displayed distance reference. It does not move the
mechanism or erase machine limits. An existing test center stays at its physical
location and its displayed offset updates. To oscillate around the new zero,
explicitly set that actuator's test center to 0 mm afterward.

**Tare force** is a separate control. It changes the displayed net-force offset
and is recorded; it does not change the load-cell calibration or hide the
untared force used for overload protection.

Distances are estimated from motor pulses. They are not independent measurements
of actuator or specimen displacement.

Before a physical reference exists, distance is shown as **—**, with the raw
controller step counter underneath. Resetting a controller counter does not
locate the actuator physically. A provisional 0–1000-step stroke and 500-step
midpoint can be saved as a draft; this does not establish a millimeter scale or
apply a reference. Application-link loss also hides live readings and disables
positioning until fresh state is available; Stop All remains accessible.

## Calibrate both load cells

Use **Calibrate Load Cells** with movement stopped. Calibrate each load cell and
its complete conditioner/Arduino measurement chain independently.

1. Select load cell 1 or 2, enter its sensor and conditioner identities, and press
   **Begin new calibration**.
2. Remove the applied load and enter 0. Select kg, g, or N as appropriate. Wait
   for the voltage to settle, then press **Capture stable reading**.
3. Apply several known weights spanning the intended working range. Enter each
   actual load and capture it after settling. At least three distinct levels are
   required for a fit; more loading/unloading points are useful for checking
   repeatability. Do not exceed the actual fixture or sensor ratings.
4. Review the table and press **Calculate calibration**. The error tolerance is
   in newtons; select it from the measurement accuracy requirement.
5. Apply a different check weight not used in the fit, enter it, and press
   **Check with this weight**. After the independent check passes, press
   **Save & activate**.
6. Repeat for the other load cell.

Mass entries use the recorded nominal conversion 9.80665 m/s² unless the
measurement setup specifies a different gravity value. A shared weight does not
automatically apply its full force to each of two cells; the applied force on
each cell must be known.

In Simulation, **Apply this weight in simulation** changes the selected virtual
load before capture. This button is unavailable for real hardware. Simulation
calibrations are kept separate from real sensor calibrations.

New work is a **draft**: the active calibration continues to supply live force
and test conversions until **Save & activate** succeeds. Use **Correct a copy of
active calibration** to adjust an existing table, or **Cancel draft / use active**
to discard unfinished changes. Each draft point has Edit load, Recapture,
Exclude/Include, and Remove controls; enter a reason so the original observation
and correction can be traced. Recalculate and independently check after changes.
The stability indicator shows recent voltage variability before capture.

Under **Use a previous verified calibration**, refresh the list and select the
correct sensor/channel measurement chain. The application offers compatible
verified calibrations for the current device mode and ADC reference.

## Prepare a specimen-relative test (firmware 0.5.1)

Complete the reference steps beside the jog controls in **Prepare frame**:

1. In **Settings → Verify each actuator**, observe small unloaded moves.
   Positive movement must physically extend the actuator. Correct DIR inversion
   and repeat if necessary. Measure actual STEP pulses/mm and usable stroke at
   the physical driver resolution; apply minimum travel **0 mm** and the measured
   usable maximum. Confirm whether extension moves each attachment up or down.
   Force cycling additionally needs an observed signed force response to extension.
2. Position **both** actuators fully retracted with the specimen released, then
   exit step controls (holding remains on). Confirm **fully retracted zero**
   separately for each axis. This records a physical observation and sends no
   movement. There is no automatic homing search while home switches are absent.
   Exiting step controls restores the saved normal mechanical settings.
3. Position each attachment at the specimen using calibrated distance controls.
   Set each **specimen contact zero** independently while stationary. This changes
   neither machine zero, travel limits, nor force tare. Keep motor holding enabled
   after establishing the machine references; disabling it invalidates references.

A display-distance zero cannot complete these steps. Machine and specimen
references are session observations, not restored power-on positions. Use
**Power interrupted / position uncertain** after an external E-stop, driver-power
loss, suspected stall or manual displacement. It inhibits motion, preserves existing holding, and clears
both reference stages. Connection never retracts an attached specimen.

Choose **Test behavior**:

- **Displacement cycle:** select up/down and a target in 0.1 mm increments for
  each attachment. The smooth cycle runs from its own specimen zero to that
  endpoint and back. The review shows pulse count, attainable pulse-rounded
  displacement and machine-coordinate endpoints. Command resolution does not
  establish measured accuracy, backlash or repeatability.
- **Displacement once:** select the same signed endpoint and a smooth move time.
  It moves once, then holds until recording duration expires. Recording duration
  must include the move and any actuator-2 delay. No automatic return occurs.
- **Load cycle:** enter lower and upper signed targets in **lbf after tare**;
  negative is tension, positive compression. Target magnitudes and target plus
  tare must stay within ±200 lbf and strictly inside the separate untared force
  stop limits. Calibration must cover the requested load range. Start ramps
  from each measured initial load to its lower target, then cycles.

For the new modes, phase is an actuator-2 **start delay**, rather than a phase
lead: both start from their own specimen zeros. Linked force cycles use a shared initial ramp time. One-time moves use an
explicit actuator-2 start delay in seconds. Independent frequencies
change the relationship over time. Start requires included axes to be at their
specimen zeros within one pulse and never adds an approach move. A final review
summarizes the actual test before Start & record.

Load feedback runs locally on the Mega at **100 Hz**, independent of DAQ rate.
It uses a 20 Hz one-pole feedback filter and proportional velocity gain, with
configured speed and acceleration bounds, a bounded machine travel window, and
no integral term. Default gain and speed are initial tuning values, not qualified
settings. A travel-window exhaustion faults the run; error above the configured
tracking tolerance for 2 seconds after the initial ramp faults it as well. Raw
before-tare force stops remain active on every acquired scan. Coupled specimen
behavior, force polarity, gains, noise and achievable frequency need physical
qualification; selecting 10 Hz does not establish 10 Hz tracking. Reducing the
requested frequency and amplitude is the first response to a tracking fault.

New run CSVs include `axisN_machine_est_mm`, `axisN_test_est_mm` (positive
extension), `axisN_test_up_mm` (positive physical up), and
`cellN_target_net_force_N`. Targets are reconstructed from the device-reported
starting forces, start timestamp and accepted controller parameters. The
requested recipe is retained separately from the controller’s binary32 values
to keep long-run target reconstruction consistent with the command sent. The Live test graph overlays
load targets with dash-dot lines. The displayed/saved 25 Hz measurement filter
is separate from the controller's 20 Hz feedback filter. All raw counts, raw
voltages/forces and filtered measurements remain saved together. `metadata.json`
records both reference observations, mounting direction, control settings and
termination reason. Position remains an emitted-step estimate.

## Acquisition rate

Firmware 0.5.1 offers **100, 200, 250 and 500 scans/s per load cell** over
115200-baud serial. A 500 Hz scan contains two sequential voltage conversions,
for 1,000 readings/s total; the channels are not simultaneous. Lossless transport compression preserves each original count, timestamp, state,
position and target before CSV conversion. ADC resolution remains 10 bits. Higher rates do not remove electrical noise or improve voltage
resolution. Rates above 100 Hz are labeled experimental until qualified on the
actual frame under motion and full CSV recording. Overruns, stale data and lost
scans stop or invalidate affected recordings. Old firmware advertises only its
supported 100 Hz profile; the application supports its 115200-baud handshake.

Use **Apply rate to live readings** to change acquisition while stationary,
including before force calibration. The live rate and next-test rate are shown
separately. A rate change never starts movement.

The Live chart reduces its display to at most 600 points across the latest
12 seconds; CSV data retain every received scan. The measurement filter remains
25 Hz at all rates. Run metadata records the requested rate, filtering, ADC
resolution, channel timing and scan counts. Allow approximately 43 GB plus margin
for the conservative preflight estimate for a 24-hour 500 Hz test.

## Advanced centered oscillation

Choose **Advanced · centered displacement oscillation**. For each included actuator enter:

- **Center / offset:** center of the oscillation, in mm from its display zero.
- **Amplitude:** mm to either side of the center. Peak-to-peak travel is twice
  this value; minimum and maximum travel are shown.
- **Frequency:** cycles per second, in Hz. The period is also shown.

Choose a synchronization mode:

- **In phase:** one shared frequency and the same commanded cycle timing.
- **Opposite phase:** one shared frequency, half a cycle apart.
- **Custom phase:** a shared frequency with an adjustable actuator-2 phase lead.
- **Independent frequencies:** separate rates; relative phase changes over time.

The small actuator schematic and waveform graphic update as settings change.
**Play preview** and the time slider explain the proposed motion without moving
hardware. The sketch uses actuator coordinates; physical grip directions depend
on the commissioned direction mapping.

The highlighted next-test fields and readiness messages validate the values
currently visible, including travel, peak speed, acceleration, and force limits.
Start stays disabled for an invalid draft. While running, the active test is
summarized separately; editing or loading a preset does not alter its motion.
Use the Saved test selector and named Save/Load controls to repeat test settings.

Enter the specimen/operator, duration, acquisition rate, and results folder.
Open **Force stop limits** to review the untared force thresholds. The connected controller advertises the available rate profiles; recording
durations range from 1 second to 24 hours.
Use **Browse** to choose a results folder rather than typing its path.

## Start and stop

Press **Start Test** once. The application checks readiness, opens the recording,
applies the configuration and starts the test from the confirmed specimen zeros.
Only the advanced centered-oscillation mode performs a visible approach to its
initial waveform position. The state display identifies the current stage.
Preview edits alone never start a move.

In **Live Test**, watch force, voltage, estimated distance, elapsed/remaining time,
recorded scan count, and data-quality messages. Recording retains the full
acquisition rate even though plots refresh less frequently.

- **Stop Test** requests a normal controlled stop and then saves the run.
- **STOP ALL** is always visible and requests the electronic stop of both axes.
  Motion remains inhibited until the cause is cleared and **Reset electronic
  stop / fault** is used in Machine Setup. Reset never restarts a test.
- The independent physical emergency-stop circuit remains available according
  to the fixture's operating procedure.

Wait for **Stopping → Saving Results → Complete** before treating a run as fully
saved. Faults, missing data, or an unconfirmed stop leave an explicit incomplete
or unknown state. Closing the application invokes the same stop/save cleanup;
reconnecting never resumes a test automatically.

Connect and device selection are locked while connected/moving. To disconnect
an active operation, choose **Disconnect** and explicitly confirm **Stop, save &
disconnect**. Setup changes explain when drivers/references will be affected;
invalid entries leave the machine state unchanged. Fault messages name the cause
and give its recovery steps instead of displaying only a numeric code.

## Retrieve the data

Open **Results**, choose a saved test, and use **Open run folder** or **View run
details**. Each run has its own folder, CSV part files, calibration snapshots,
`events.csv`, and `metadata.json`. Large tests split into ordered CSV parts.

Selecting a saved test now loads its own recorded curves and an operator-readable
summary. Review force versus time or force versus estimated actuator distance,
choose an interval, drag on the time plot to zoom, or return to Full run. Missing
and invalid data remain visible as plot breaks. **Save selected plot image**
writes a PNG and source/interval metadata into that selected run's folder; it
does not export another run's live graph.

For another CSV, optionally select a time interval and channel group, then press
**Export CSV**. Full acquired resolution is the default. Averaging is explicitly
selected and creates a new derived file with export metadata; it never replaces
the original full-resolution records.

Units appear in column names. Device sample time, sequence, raw ADC values,
voltage, force, motion estimates, and quality flags are available in full exports.
Unavailable force readings are empty with quality flags, rather than substituted
with zero. Review the run's completion/quality information alongside the data.

## If a control is blocked

Read the message in the application. Common causes are an open stop/limit input,
missing physical reference, an unfinished calibration/check, motion still active,
an invalid travel/speed envelope, or a results folder that cannot be written.
Correct the indicated condition, then retry the relevant action. Do not repeatedly
press a motion command after an uncertain connection error; reconnect and inspect
the actual machine state first. Technician diagnostics are kept in the
application state/log files; normal operation does not require a terminal.

## Holding and workspace layout (0.5.1)

Prepare frame contains connection, driver holding, jog/step controls, machine
zeros, and specimen zeros. Test setup contains force readings/tare, test targets,
timing, data acquisition and recording. Live test keeps the existing plots and
recording view. Results contains saved tests and CSV export. Settings contains
mechanics, direction observations and the expandable load-cell calibration tools.

Force tare changes the displayed/net test load. Specimen zero changes the test
position origin. Machine zero records full retraction. These are separate actions.

Stationary reference and mechanical-setting commands now preserve holding.
Exiting step controls restores the mechanical settings and clears references,
without releasing either motor. Stop Test and electronic Stop All retain
holding. **Release holding…** explicitly warns about gravity and requires the
operator to support both actuators; it clears physical references.
Controller reset, firmware upload and actuator-power loss can still release
holding: mechanically support the axes before these operations. The existing
physical E-stop cuts actuator power and is not a mechanical brake.

The nominal default calibration is accepted for tests and remains labeled
nominal/unverified in the GUI and run files. It does not remove raw force stops,
voltage validity checks, reference requirements, or motion-envelope limits.

The 0.5.1 transmitter batches two full-resolution scans at 100 Hz, four at
200/250 Hz, and twelve at 500 Hz. ADC safety processing drains the bounded scan
ring independently of available serial-output slots. Output overflow is counted
and stops active motion rather than delaying ADC processing until a misleading
stale-sensor fault. The 50 ms stale-input threshold remains unchanged.

The 0.5.1 STEP ISR runs at 5 kHz and finishes each 5 µs high pulse in the
same interrupt. Direction changes wait a full 200 µs tick before a STEP edge.
The command ceiling remains 5,000 STEP pulses/s per axis; device timestamps
are quantized at 200 µs. This frees ADC/UART processing time during motion.

**Acquisition during motion:** choose 100, 200 or 250 Hz per channel. 500 Hz is
currently available for stationary live readings only. The GUI explains this
before Start and the controller independently rejects MOVE/JOG/ARM at 500 Hz.
The real-board combined-motion check at 500 Hz exceeded its processing/serial
budget. This restriction does not change the local raw-force stop checks.
