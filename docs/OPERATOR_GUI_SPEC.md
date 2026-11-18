# Load frame operator GUI specification

Updated 2026-11-18. Companion to the [system plan](LOAD_FRAME_LABVIEW_PLAN.md).
This describes the planned native LabVIEW interface; no GUI or motion-control
features are implemented by this document.

## Operator-facing layout

One desktop application contains Positioning, Test Setup, Calibration, Run, and
Results views. Connection/machine status, current forces, and **Stop All** remain
visible across views. Use clear units, physical direction labels, short help text,
and presets with editable numeric values. The operator never needs a terminal or
serial command console.

The main setup view places two matching actuator controls beside a compact
explanatory motion graphic. Test duration, acquisition rate, output location,
Start Test, and normal Stop Test are shared controls. Advanced diagnostics stay
outside the normal run workflow.

## Manual positioning and zeroing

| Control | Operator meaning and required behavior |
| --- | --- |
| Actuator 1 Extend / Retract | Hold to jog only actuator 1 at the selected speed. |
| Actuator 2 Extend / Retract | Hold to jog only actuator 2 at the selected speed. |
| Jog speed, mm/s | Bounded selection appropriate to the fixture; show the actual accepted value. |
| Increment, mm; Move + / Move − | One finite move of the selected distance on the selected actuator. |
| Distance, mm | Position relative to that actuator's selected display zero, labeled Estimated until independent position sensing exists. |
| Zero Distance 1 / 2 / Both | Set the selected current display position to zero while stationary. No movement occurs. |
| Electronic Stop All | Request the defined immediate stop for both axes, latch motion inhibited, and show acknowledgement/state. |

Verify Extend/Retract and positive directions against the actual fixture before
using those labels. Opposing actuators may have mirrored physical directions.
Direction mapping is a technician setting, saved with machine configuration.

Jogging uses a short device lease/deadman renewed only while the control is held
and the application is healthy. Release, pointer cancellation, loss of application
focus, or lease expiry stops the selected jog. Do not rely only on receipt of a
mouse-up event. Jogging is disabled during an automatic test or fault. Mode
transitions require confirmed stationary axes; they cannot interrupt one move
by silently replacing its target with another.

Distance zero is a display-coordinate transform, separate from physical homing,
machine travel limits, force tare, and load-cell calibration. Do not reset machine
travel protection when an operator zeroes the display. Show reference validity
and require the configured reference procedure after reset when necessary.
Changing the display zero preserves physical recipe centers; update their displayed
coordinates rather than silently relocating a saved test. Save zero transforms in
the run metadata.

Normal Stop Test uses the defined controlled-stop policy. Electronic Stop All
uses the defined immediate stop/brake/hold policy and requires explicit reset and
rearming. Driver behavior must match the fixture; disabling holding torque is
not automatically the right stop action. This GUI control does not replace the
independent physical emergency-stop path. Keep it available without navigating,
confirmation dialogs, or waiting for file saving; save recoverable data afterward.
Show Stop requested until device confirmation; if communication fails, show
Device state unknown rather than claiming a confirmed stop.

## Oscillation controls

Each actuator has:

- **Center / Offset (mm):** the center about which it oscillates, relative to the
  selected display zero. Show the resulting physical travel envelope.
- **Amplitude (mm from center):** the excursion to either side. Show the derived
  **peak-to-peak travel = 2 × amplitude** so the two cannot be confused.
- **Frequency (Hz):** cycles per second. Also show period in seconds per cycle.
- **Include actuator:** allow one-axis tests without configuring unintended motion
  on the other actuator; the inactive axis's hold behavior is explicitly defined.

Use one clear model in the preview and the device recipe:

```text
axis_position(t) = center + amplitude × sin(2π × frequency × t + phase)
minimum = center − amplitude
maximum = center + amplitude
```

For calculation, centers are explicit machine coordinates; the GUI converts
between them and the operator's displayed coordinates. Do not silently redefine
the oscillation center at each Start. The current firmware captures its relative
origin at START, so this requires a deliberate firmware change.

Editing settings updates the preview only. A stopped test is required before
applying a changed recipe in the first release. Before Start, validate full travel,
speed, acceleration, calibrated force/limit configuration, and the approach to the
first oscillation point. A nonzero phase/offset must not cause an abrupt unexpected
move. Show any required approach move as part of the confirmed start sequence.

## Synchronization controls

| Mode / control | Meaning shown to the operator |
| --- | --- |
| In phase, 0° | Both commanded waveforms have the same cycle timing and share one frequency. |
| Opposite phase, 180° | One commanded waveform is half a cycle ahead of the other, at one shared frequency. |
| Custom phase | Shared frequency with an editable actuator-2 phase relative to actuator 1, normalized to 0–360°. |
| Independent frequencies | Each actuator has its own frequency; relative phase changes over time. No fixed synchronization claim. |

Use a shared frequency field in synchronized modes, with a Link Frequencies
control if editing per-axis values. Changing the shared frequency updates both
axes. All modes use one device start epoch; sending two host commands in quick
succession is not the synchronization mechanism. Amplitudes and centers can still
differ in synchronized modes.

For the equation above, positive actuator-2 phase means its commanded waveform
leads actuator 1. Display phase in degrees with the equivalent time shift at the
current shared frequency. For example, 180° at 1 Hz is half a cycle or 0.5 seconds.
Do not call a percentage slider “how synchronized”; fixed phase, independent
frequencies, and actual tracking error are different quantities.

The sign and mounting map determines whether in-phase actuator coordinates make
the actual grips move together, apart, or in the same laboratory direction. Use
verified physical arrows/labels and show the fixture orientation before making
those claims. The preview describes commanded motion. A difference between target
and emitted steps is not measured mechanical synchronization or proof against
missed motor steps.

## Small explanatory motion graphic

Use a native LabVIEW drawing/graph area with two linked views:

1. **Fixture sketch:** two labeled actuators/grips, physical direction arrows,
   center markers, and the selected excursion on each side. The installed fixture
   geometry must determine the sketch; do not invent a physical arrangement.
2. **Position versus time:** two distinguishable traces on the same time axis,
   center lines, minimum/maximum travel, and a shared cursor. Mark amplitude and
   phase offset directly. Labels and line styles supplement color.

When a setting changes, redraw the proposed curves and a short explanation, such
as “Each actuator moves 2 mm either side of its center, once per second; actuator
2 is half a cycle ahead.” Independent-frequency mode explains that the cycle
relationship drifts. Include one deliberate Preview Motion / Play control and a
scrubbable time cursor. Preview is prominently labeled **Preview — no motion
commanded**. It never sends motion commands, arms the frame, or fabricates sensor
measurements. Keep preview time/speed separate from actual frequency settings.

During a run, show the acknowledged active recipe and actual device elapsed time.
Keep any edited future settings distinct from active settings. Overlay target and
estimated position where useful, with measured force plotted separately. Do not
animate a moving grip from the requested target as though it were a measured
physical position.

## Data and results controls

Saving is automatic from acquisition start. The operator selects a specimen/test
name and output folder before Start; all calibration and recipe information is
included automatically. The Results view provides:

- Open Run Folder and an immediate link to the automatically saved CSV parts.
- View the full run or select a time interval and channels.
- Export CSV at full acquired resolution by default. If resampling/averaging is
  requested, show the chosen rate/method and write a new derived file; retain the
  full-resolution source and record transformations.
- Export a plot image with labeled axes and units, and a concise run summary.
- Inspect stop reason, gaps/quality flags, raw ADC/voltage, calibrated and tared
  force, target/estimated distance, recipe, and calibration tables/revisions.

Keep both load-cell channels distinct. Derived combined force or specimen
displacement requires a documented fixture-specific definition and should not be
invented by averaging/summing channels indiscriminately. Retain unfiltered data
when display smoothing is enabled, and identify filtered/derived exports clearly.
Review/export long runs in bounded chunks rather than loading the entire dataset
into memory. CSV export never requires a separately launched tool.

## Operator acceptance checks

- A new operator can independently position either actuator, zero distance,
  configure an oscillation, explain its amplitude/frequency/phase using the
  graphic, run it, stop it, and retrieve CSV without coding or terminal use.
- Jog stops after release, focus loss, cancellation, or lease expiry; neither
  axis moves unexpectedly when selecting a control, zeroing, or editing settings.
- Changing display zero does not move the fixture, relocate the physical test
  center, erase calibration, or bypass machine travel limits.
- Preview matches the device-acknowledged recipe: amplitude versus peak-to-peak,
  center limits, physical direction map, equal-frequency phase, and independent
  frequency drift. Preview controls cannot move hardware.
- Stop All remains accessible in manual, approach, and automatic motion states;
  reset/rearm is explicit, and neither reconnect nor reset restarts a test.
- All saved/exported results retain units, time, channel identities, quality flags,
  calibration references, and transformations. Full-resolution data remain available.
