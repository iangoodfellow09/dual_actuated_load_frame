# Dual-Actuator Load Frame — Open-Loop Sine Firmware v0.3.0

**Historical documentation.** Current firmware 0.4.0 uses binary protocol v1;
the text commands below are no longer accepted. See [the current README](README.md).

This version intentionally uses **feed-forward step counts only**.

- No load-cell feedback
- No external position sensor
- Position is estimated from emitted STEP pulses
- Independent dual-axis sine amplitude, frequency, phase, and offset
- 0° phase = in phase when frequencies match
- 180° phase = out of phase when frequencies match
- Different frequencies are supported, but relative phase will drift over time

## Required calibration

Before using millimeter-based sine commands, set steps/mm for each axis:

```text
CAL,1,<steps_per_mm>
CAL,2,<steps_per_mm>
```

Example only:

```text
CAL,1,400
CAL,2,400
```

Do not use the example value unless it matches the actual mechanics.

Zero the current physical reference position:

```text
ZERO,ALL
```

## Sine command

```text
SINE,<axis>,<amplitude_mm>,<frequency_hz>,<phase_deg>[,<offset_mm>]
```

Examples:

In phase at equal frequency:

```text
SINE,1,5.0,0.5,0
SINE,2,5.0,0.5,0
```

180° out of phase at equal frequency:

```text
SINE,1,5.0,0.5,0
SINE,2,5.0,0.5,180
```

Different amplitudes:

```text
SINE,1,3.0,0.5,0
SINE,2,8.0,0.5,180
```

Different frequencies:

```text
SINE,1,5.0,0.25,0
SINE,2,5.0,0.75,0
```

Optional offset:

```text
SINE,1,4.0,0.5,0,2.0
```

## Run sequence

```text
CAL,1,<actual_steps_per_mm>
CAL,2,<actual_steps_per_mm>
ZERO,ALL
ENABLE
SINE,1,5.0,0.5,0
SINE,2,5.0,0.5,180
STATUS
START
```

Stop without clearing the step-position estimate:

```text
STOP
```

Disable drivers:

```text
DISABLE
```

## Manual commands retained

```text
STEP,<axis>,<steps>,FWD|REV
SPEED,<axis>,<steps_per_second>
```

Manual STEP commands are rejected while a sine trajectory is running.

## Peak step-rate check

For a sine wave:

```text
peak_SPS = 2*pi*frequency_hz*amplitude_mm*steps_per_mm
```

The firmware adds `TRAJECTORY_SPEED_MARGIN` and rejects a trajectory if the required rate exceeds `MAX_STEP_SPS`.

## Important configuration

Review `Config.h` before loading the mechanism:

- `MAX_STEP_SPS`
- `MAX_MANUAL_STEPS`
- `MAX_ABS_TRAJECTORY_MM`
- `TRAJECTORY_SPEED_MARGIN`
- motor pin assignments and logic levels

`MAX_ABS_TRAJECTORY_MM` must be changed to a travel value known to be safe for the actual fixture.

## Open-loop limitation

`positionSteps` is the number of STEP pulses emitted by the firmware. It is not an independent measurement of actuator displacement. Missed motor steps, backlash, coupling slip, or fixture compliance will not be detected.

Use a physical emergency stop and hardware travel protection for real loading tests.
