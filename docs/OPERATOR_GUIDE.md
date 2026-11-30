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
described in [the wiring guide](HARDWARE_WIRING.md). The travel-limit switches are not installed yet. Firmware 0.4.4 uses NO
contacts on D23–D26 that close at the limits. The physical emergency stop cuts
actuator power directly; D22 is unused and its status is not monitored by
Arduino. GUI Stop All and watchdogs remain active. Use GUI Stop All before
restoring power after a physical stop, then verify the physical references.
The GUI reports the profile advertised by the connected firmware.

## Position and zero

Open **Position Actuators** and choose **Motor steps** or **Distance · mm**.

**Motor steps** is the manual workflow for the current uncalibrated frame:

1. Open **Driver resolution and acceleration** before enabling. Select the
   resolution that matches BOTH physical drivers: Full-step uses SW5–SW8 all ON;
   8× uses OFF/OFF/ON/ON. Switch off driver power before changing physical DIP
   switches. Leave SW1–SW4 unchanged. Resolution and acceleration are locked
   while manual controls are enabled.
2. Press **Enable manual control**, read the warning, and confirm the physical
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
   control** stops movement and releases motor holding.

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

The highlighted next-test fields and readiness messages validate the values
currently visible, including travel, peak speed, acceleration, and force limits.
Start stays disabled for an invalid draft. While running, the active test is
summarized separately; editing or loading a preset does not alter its motion.
Use the Saved test selector and named Save/Load controls to repeat test settings.

Enter the specimen/operator, duration, acquisition rate, and results folder.
Open **Force stop limits** to review the untared force thresholds. The v1 profile
is 100 Hz for each load cell; programmed durations range from 1 second to 24 hours.
Use **Browse** to choose a results folder rather than typing its path.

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
