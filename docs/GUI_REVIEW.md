# GUI review and resolutions

## Current commissioning profile — 2026-11-20

The user reports a physical E-stop wired directly to actuator PSU power. Firmware
0.4.2 leaves D22 unused and advertises this explicitly; the GUI shows a neutral
**external power cutoff / not monitored** status. NO travel-limit inputs on
D23–D26 close to ground when triggered. They are not installed yet; an inactive
NO input cannot prove installation. GUI Stop All and watchdogs remain active.
The physical power-stop action is not automatically observed by software; use
GUI Stop All before restoring actuator power and verify position references.

The verified live controller now reports fault mask 0, input mask 0, drivers
disabled, and 100 Hz acquisition. The 1000-step full-stroke / 500-step midpoint
model is retained as a draft only; it supplies no physical mm scale and does not
configure or reference the mechanism. Real load-cell calibration is also pending.

Unreferenced distance readouts now show an em dash and raw step counter; logged
physical distances remain blank until referenced. An application-link loss
disables positioning and hides stale readouts. A monitored, open stop input still
cannot be cleared by Reset on legacy/monitored profiles. Existing firmware
contact profiles remain decoded correctly.

Validation: **123 host, integration, and browser tests**, sanitized native
controller/UART/GPIO tests, Mega compile, and physical flash read-back passed.
See [the current machine verification record](verification/mega-external-estop-2026-11-20.txt).
No actuator motion was commanded.

## Resolution status — 2026-11-18

All six workflow findings below and the smaller GUI improvements have been
implemented. The original review is preserved afterward as the record of the
reproduced problems; its line numbers and present-tense descriptions refer to
the earlier implementation.

| Review finding | Implemented behavior | Regression coverage |
| --- | --- | --- |
| 1. Setup validation | Validate both mechanical configurations and reference bounds before device changes; explicitly confirm setup changes that disable enabled drives. Unrepresentable controller step bounds are rejected too. | `tests/host/test_gui_fixes.py`; manual/setup browser regression |
| 2. Manual normal stop | Position Actuators has Stop Motion; normal stop accepts manual and automatic motion without deliberately latching Stop All. | Manual-stop browser regression; host workflow tests |
| 3. Visible draft | Validate next-test travel, speed, acceleration, numeric fields, duration, rate, and force limits while editing; highlight errors and disable Start; show active and next-test summaries separately. | Draft-validation and named-presets browser regression |
| 4. Saved-run plots | Load bounded recorded data; review force/time or force/estimated-position with interval selection and zoom; export PNG plus selected-run provenance with identity checks. | `tests/host/test_history.py`; `tests/ui/test_historical_results.py` |
| 5. Connection guards | Lock device selection/Connect while connected; deliberate active Disconnect asks for Stop and Save and finalizes the run before disconnecting. | Connection/manual-stop and disconnect browser regressions; host guards |
| 6. Calibration recovery | Keep edits in a separate draft; cancel/use active, copy active, load a compatible verified calibration, edit/exclude/include/delete/recapture points with a reason, and display stability and residuals. | Calibration browser regression; host draft/audit/compatibility tests |
| Smaller improvements | Named test presets; native output/CSV Browse; readable fault causes and recovery; measured ADC reference with explicit calibration invalidation; compact pre-start summary. | Preset browser regression; host preset/reference/dialog/fault tests |

The browser workflow regressions are in `tests/ui/test_gui_review_fixes.py`.
Final validation passed **90 host, integration, and browser tests**, the native
firmware sanitizer suite, and a Mega compile. The actual LabVIEW window was also
checked for Connect, Browse/cancel, and a finite manual move followed by normal
Stop Motion. See [the verification record](verification/gui-review-fixes.txt).
Tests use isolated simulation and virtual serial endpoints. They do not verify
real voltage accuracy, physical stop/limit behavior, a higher acquisition rate,
or physical 24-hour endurance. Current acquisition remains the implemented
100 Hz-per-channel profile. Position is estimated from commanded motor steps;
the GUI labels this and does not claim an independent displacement measurement.

Changing the measured ADC reference clears incompatible active/draft force
calibrations and tares. It does not remove physical position references or disable
the drives. Installing the planned physical protection circuits, qualifying the
complete FUTEK measurement chains, and commissioning the mechanism remain
hardware work.

## Original review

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


## Manual control revision — 2026-11-30

The Position page now uses one pair of actuator cards with a Motor steps /
Distance view switch. Motor-step control requires an explicit warning before
holding is enabled. Jog In / Out renews a 200 ms firmware lease while held and
stops on release, focus loss, or leaving the tab. Step In / Out accepts a whole
1–1,000 full-step increment and returns immediately so Stop Motion remains
responsive. Slow/Medium/Fast select 5/25/100 full motor steps/s independently.
The current driver profile converts each full step into eight STEP pulses.

Session IDs, a stop epoch, and cancelled jog identifiers reject delayed movement
requests after a release, Stop, or reconnect. Numeric bounds are not presented
as physical travel protection. Force and distance calibration remain separate;
manual enable does not manufacture either. Stop Motion retains holding, while
Disable manual control releases it. All mode-entry changes clear the physical
references and require normal mechanical setup before calibrated operation.


Speed-range extension: both actuator cards now offer 5/25/50/100/250/375/500/625
full motor steps/s in two compact rows. Slow (5) remains the default. Manual
controller configuration uses the same 5,000 STEP-pulse/s ceiling advertised by
the Mega, with the existing acceleration and jog lease unchanged. Higher speed
selection changes the next operator-requested movement; it never starts motion.


Full-step test profile: the operator confirmed SW5–SW8 all ON on both DM542Ts.
The GUI can now match Full-step (one pulse/full step, ceiling 5,000 full steps/s)
or 8× (eight pulses/full step, ceiling 625). Changing resolution requires physical
switch confirmation, clears physical references, and preserves normal test guards.
Driver resolution and acceleration are saved after an acknowledged successful
enable. Acceleration is adjustable from 10 to 100,000 full steps/s² before enable;
the current full-step benchmark profile is 5,000 steps/s². The original 10 kHz
pulse engine, 100 Hz acquisition, raw pulse ceiling, and local watchdogs remain.
