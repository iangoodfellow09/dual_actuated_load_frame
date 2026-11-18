# Load Frame operator guide

## Open the application

Double-click **Load Frame** on the desktop. All routine controls, calibration,
recording, and export are inside this one LabVIEW window.

In **Machine Setup**, choose:

- **Simulation** to practice with virtual actuators and load cells. The yellow
  Simulation indicator stays visible. No physical device is opened.
- **Arduino Mega** and the frame's USB port for the commissioned real machine.

Press **Connect**. Connection never starts movement. Readiness messages explain
anything that must be corrected before starting a test. Machine Setup also shows
the individual emergency-stop and limit-switch contact states.

Real operation requires the installed switch/stop wiring and mechanical setup
described in [the wiring guide](HARDWARE_WIRING.md). The presently planned
normally-closed contacts appear tripped if they are absent or open.

## Position and zero

Open **Position Actuators**. Each actuator has its own speed and direction
controls:

1. Select a low appropriate jog speed in mm/s.
2. Hold **Extend** or **Retract** for that actuator; release to stop. Leaving the
   window or losing its focus also ends a jog renewal.
3. For small moves, choose an increment and press **Move +** or **Move −**.
4. While stopped, press **Zero distance** for one actuator or **Zero both**.

Zeroing changes only the displayed distance reference. It does not move the
mechanism or erase machine limits. An existing test center stays at its physical
location and its displayed offset updates. To oscillate around the new zero,
explicitly set that actuator's test center to 0 mm afterward.

**Tare force** is a separate control. It changes the displayed net-force offset
and is recorded; it does not change the load-cell calibration or hide the
untared force used for overload protection.

Distances are estimated from motor pulses. They are not independent measurements
of actuator or specimen displacement.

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

## Configure the motion

Open **Test Setup**. For each included actuator enter:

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

Enter the specimen/operator, duration, acquisition rate, and results folder.
Open **Force stop limits** to review the untared force thresholds. The v1 profile
is 100 Hz for each load cell; programmed durations range from 1 second to 24 hours.

## Start and stop

Press **Start Test** once. The application checks readiness, opens the recording,
applies the configuration, approaches the required initial positions if needed,
and starts the synchronized test. The state display identifies the current stage.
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

## Retrieve the data

Open **Results**, choose a saved test, and use **Open run folder** or **View run
details**. Each run has its own folder, CSV part files, calibration snapshots,
`events.csv`, and `metadata.json`. Large tests split into ordered CSV parts.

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
