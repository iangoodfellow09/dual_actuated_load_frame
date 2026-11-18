# GUI review and remaining work

Reviewed 2026-11-18 on `feature/labview-load-frame`. Review only: the application
and the running operator window were not modified. Reproductions used temporary,
isolated simulations, with no physical serial ports or motors.

The existing layout covers the principal requested controls: individual jog and
zero, electronic Stop All, oscillation settings, synchronization preview,
calibration, live measurements, and CSV export. Keep that structure and prioritize
the following workflow corrections.

## 1. Validate setup before changing motor state — high priority

`host/loadframe/coordinator.py:536` handles mechanical configuration by issuing
DISABLE before validating the proposed axis bounds. The reference action at line
550 similarly disables before validating the requested reference position.

Confirmed reproduction: with drivers enabled and both reference bits set, submit
invalid mechanical minimum/maximum values. The request reports an error, but the
drivers have already become disabled and the reference mask changes from 3 to 0.

Validate the entire request before any device mutation. Make the setup transition
explicit to the operator, including its effect on holding torque and reference
validity. A rejected input must leave the previous device/configuration state
unchanged.

## 2. Provide normal Stop for manual moves — high priority

`host/loadframe/static/app.js:298` excludes MANUAL when enabling normal Stop
buttons. Position Actuators has no normal-stop button of its own.

Confirmed reproduction: during a finite simulated incremental move, both normal
Stop buttons are disabled. Stop All can interrupt it, but latches a fault and
requires a reset. A slow finite move may last much longer than the operator
expects.

Add Stop Motion in Positioning, and enable a normal stop for MANUAL as well as
automatic motion. Keep manual-motion state separate from the state that locks
automatic recipe editing. Verify normal stop during an increment and either
independent jog, without a fault reset afterward.

## 3. Validate the visible draft and identify the active recipe

`app.js:294` displays readiness from the backend's last accepted recipe, while
`updatePreview()` at line 121 edits only the local draft. The actual configure
request is sent when Start is pressed, at line 425.

Confirmed reproduction: enter 30 mm amplitude against a 25 mm machine bound.
The GUI still says the motion envelope is within limits and enables Start. The
backend correctly rejects the start, leaving the device disarmed.

Validate the currently visible draft against travel/speed/acceleration limits as
it changes. Mark invalid fields and preview excursions, disable Start with the
specific reason, and distinguish Draft/Next Test from the acknowledged Active
Test while running. Preserve the backend validation as the authoritative check.

## 4. Complete saved-run plotting and plot export

`app.js:470` selects a saved run by populating its summary and export folder; it
does not load its recorded samples. At line 511, Save Live Plot Image exports the
latest live canvas even when a different historical run is selected.

Add bounded historical data loading, force/time and force/estimated-distance
plots, zoom/time selection, and export of the selected run's plotted interval.
Label position estimates accurately. Replace raw manifest JSON as the primary
run-detail view with an operator-readable summary, retaining JSON diagnostics as
an advanced option. Ensure a plot exported for run A cannot contain run B's data.

## 5. Protect connection changes while moving

The Connect controls remain enabled during motion. `coordinator.py:494` begins a
new connection by disconnecting the current device unconditionally. Reconnecting
can therefore end an active test or switch sessions through an ordinary Connect
click.

Disable ordinary connection/device changes while a test or manual move is active.
If an operator intentionally requests disconnect, present and execute a clear
stop-and-save transition before changing the session. Keep emergency stop
available. A connection selection alone must never silently replace an active
test session.

## 6. Add calibration correction and recovery

`coordinator.py:621` replaces the active in-memory calibration when Begin New
Calibration is used. The old saved file remains, but the GUI has no Cancel/Revert
or saved-calibration selector, and no point edit/exclude/delete controls.

Confirmed reproduction: Begin changes the active simulated calibration ID to
None; no Cancel or Revert control is available. A wrong weight entry currently
requires restarting the point table.

Use a separate draft calibration. Add recapture/edit/exclude with a recorded
reason, cancel/revert, and selection of a previously verified calibration for the
same sensor/channel. Show stability before capture and point residuals after
fitting. Keep saved versions and independent-check requirements.

## Smaller improvements after these corrections

- Named Save/Load Test presets, alongside the existing last-recipe restoration.
- Folder/file Browse buttons, so routine output selection does not require
  typing paths.
- Human-readable fault names and specific recovery steps instead of numeric
  fault masks alone.
- A commissioning field for the measured ADC reference voltage; currently the
  backend sends the device's existing/default reference in SET_ACQ, with no GUI
  control to enter a measured value. Changing it must invalidate incompatible
  calibrations explicitly.
- A compact pre-start summary of duration, both motion envelopes, rate, force
  limits, calibration identities, and destination.

## Verification and next implementation batch

The existing host and virtual-serial integration suites pass: 44 tests in this
review. The findings above identify journeys those tests do not currently cover.
Passing existing tests does not resolve the reproduced workflow defects.

First batch: validate-before-mutation, manual normal stop, connection guards, and
live draft validation. Second batch: historical review/export and calibration
draft/recovery. Then add presets, file selection, and readable diagnostics.

Real voltage accuracy, physical stop/limit behavior, maximum reliable rate above
the implemented 100 Hz profile, and a full physical 24-hour run remain separate
commissioning work.
