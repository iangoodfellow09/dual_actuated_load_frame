# Mega 2560 wiring and commissioning profile

This documents the implemented pin assignment for firmware 0.4.4. The user has
confirmed a Mega and two conditioned FUTEK **0–5 V** channels. Limit switches and
the Arduino travel inputs are planned and not installed. The user reports an
independent physical emergency stop wired directly to actuator power; its
operation has not been tested by this software work. Firmware 0.4.0 was uploaded to the connected Mega
with flash read-back verification on 2026-11-18; a brief 100 Hz raw acquisition
check passed with drivers disabled. All five protection inputs read open. No
motor motion was commanded. See [the upload record](verification/mega-upload-2026-11-18.txt).

## Inputs and motor outputs

| Function | Mega pin | Behavior |
| --- | --- | --- |
| Actuator 1 STEP | D8 | Nominal 5 µs high pulse; ≤5,000 pulses/s |
| Actuator 1 DIR | D9 | Coordinate-positive output, reversed by configured direction mapping |
| Actuator 1 ENABLE | D10 | LOW enabled, HIGH disabled |
| Actuator 2 STEP | D11 | Same timing profile |
| Actuator 2 DIR | D12 | Coordinate-positive output, configurable inversion |
| Actuator 2 ENABLE | D13 | LOW enabled, HIGH disabled |
| FUTEK conditioner 1 output | A0 | 0–5 V conditioned measurement |
| FUTEK conditioner 2 output | A1 | 0–5 V conditioned measurement |
| Emergency-stop auxiliary contact | D22 | Unused in the external power-stop profile |
| Axis 1 minimum limit | D23 | Normally open; closes to ground at minimum |
| Axis 1 maximum limit | D24 | Normally open; closes to ground at maximum |
| Axis 2 minimum limit | D25 | Normally open; closes to ground at minimum |
| Axis 2 maximum limit | D26 | Normally open; closes to ground at maximum |

The host's default for both conditioned inputs is **0 V = −300 lbf tension,
2.5 V = zero, and 5 V = +300 lbf compression**. Set the physical conditioner
offset to 2.5 V unloaded; the software cannot set that hardware output. The raw
bridge specification is 2 mV/V at 300 lbf, or 20 mV at 10 V excitation, and
requires conditioning to the intended 0–5 V range before the Mega input. Join
the conditioner signal returns to Mega GND. Do not connect the 10 V excitation
to an analog input. The GUI labels this conversion nominal until the actual
measurement chain is calibrated and independently verified. It warns above
±200 lbf before tare; configured force stop limits are separate.

The user confirmed DM542T drivers with **common-cathode** signal wiring on
2026-11-30: PUL−, DIR−, and ENA− share the signal return with Mega GND. Connect
the table's STEP, DIR, and ENABLE outputs to PUL+, DIR+, and ENA+ respectively.
LOW enables holding on the current wiring; both motors' holding torque was
physically confirmed. The original DIP positions (SW1–SW6 OFF, SW7–SW8 ON)
selected 8× microstepping. Later on 2026-11-30, the operator confirmed both
drivers were changed, with driver power off, to SW5–SW8 all ON for full-step
operation. SW1–SW4 were to remain unchanged. The GUI stores the matching
resolution separately from verified physical distance calibration. Confirm the installed driver version
and its logic-voltage selector against its own manual when changing wiring.

The electronic stop inhibits STEP pulses and retains holding torque by default.
It does not establish a physical power/brake stop circuit. The software's
relative counter and numeric bounds do not locate the mechanism or establish
its physical end-of-travel positions.

The four travel inputs use `INPUT_PULLUP` and **NO** contacts: open is not
triggered, closing to GND is a reached limit. An absent NO switch reads the same
as an untriggered one, so this does not verify installation or wire continuity.
Test the installed switches individually before relying on them.

Firmware 0.4.4 does not initialize or monitor D22: `MONITOR_ESTOP_AUXILIARY=false`.
The installed physical stop cuts actuator power directly and independently of USB
and software. The GUI reports **external power cutoff, not monitored**, never a
healthy/read-back state. GUI Stop All, watchdogs, force limits, and travel-limit
processing remain active. Without an auxiliary feedback contact, the controller
cannot detect a physical power stop and may continue planning/counting steps
while motor power is absent. Use GUI Stop All **before restoring actuator power**,
then verify or re-establish physical references before any new motion.

Capability bit 7 identifies NO travel limits; bit 8 identifies an external
physical stop with no auxiliary monitoring. Earlier profiles remain decoded by
the host. `LIMIT_SWITCHES_NORMALLY_CLOSED` and `MONITOR_ESTOP_AUXILIARY` select the
compiled wiring profile; changing them requires rebuilding and checking wiring.

The physical emergency-stop path must operate independently of application/USB
software according to the fixture's required brake/power behavior; the current D22 input is unused. A GUI Stop All or a Mega input alone is not that independent
circuit. Verify the actual stop action and stopping distance on the fixture.

## Analog measurement

Connect the already conditioned analog outputs, not a bare millivolt bridge, to
A0/A1 using the conditioner manufacturer's signal-ground and shielding guidance.
Verify actual conditioner model, supply, output range, zero offset, bandwidth,
ground compatibility, and input protection. Do not apply ±10 V or another
out-of-range signal to a Mega analog input.

The usable working span must have headroom inside the measured ADC rails. Raw
counts of **0 or 1023** are treated as clipped and cannot be accepted for a
calibration capture or valid force measurement. A conditioner that sits at exactly
0 V with no load, or reaches the ADC reference at the largest intended load,
therefore needs a model-appropriate output offset/span before calibration. Verify
the actual FUTEK conditioner settings and the expected load range; do not assume
that a nominal “0–5 V” specification guarantees this headroom.

The implemented ADC is the Mega's 10-bit ADC with AVcc reference. A0 is converted
first, A1 second. The recorded reference voltage is a measured commissioning
value; changing it through the GUI invalidates both force calibrations and clears
their tare values, but does not disable the drives or clear physical references.
Supply/reference drift, electrical noise, quantization, conditioner filtering, and channel skew
belong in the measured system accuracy budget. A plausible in-range voltage is
not proof against all disconnected-sensor failures.

## Resource allocation

- Timer 3: 5 kHz pulse/clock service; direct register access for the fixed STEP/DIR
  map. Firmware 0.5.1 uses 5 µs STEP highs completed inside the 5 kHz ISR;
  direction changes get at least one 200 µs tick before a rising STEP. This
  retains the 5,000 STEP/s ceiling while allowing ADC/serial service time.
  Timing requirements: [DM542T manufacturer manual, section 10](https://www.omc-stepperonline.com/download/DM542T_V4.0.pdf#page=10).
- Timer 5: 100 Hz scan trigger; ADC-complete ISR converts A0 then A1.
- Timer 0: retained for the Arduino core; the load-frame timeline uses an extended
  64-bit timer-3 tick counter instead of wrapping 32-bit `micros()`.
- AVR hardware watchdog: 250 ms; startup clears prior watchdog state. An ISR
  planner lease inhibits pulses if main-thread planning is absent for 50 ms.
- UART0/USB: binary protocol at 115200 baud. No Serial Monitor may share the port
  while the application owns it.

Do not change timers, motor pins, or board targets without updating the direct
register map and requalifying timing. Current `arduino-cli` compilation uses about
31 KB flash and 3.7 KB global RAM; runtime stack margin and actual ISR duty/jitter
still need measurement.

## Commissioning sequence

1. Verify wiring with motor power isolated. Verify the four travel input states in the
   application by opening each contact individually; match minimum/maximum labels
   to physical positive coordinate direction.
2. Confirm the independent physical stop/brake/power behavior and the software
   Stop All action before loading a specimen.
3. Enter actual steps/mm, travel bounds, speed/acceleration, and direction mapping
   in Machine Setup. Example GUI values are not a mechanical calibration.
4. Establish the known physical reference for each axis while disabled. Removing
   drive enable invalidates references; distance zero is a separate display
   operation and never erases machine travel limits.
5. Measure ADC reference and known input voltages, then calibrate each complete
   FUTEK chain with known applied loads and a separate check load. Set untared
   force limits from the actual cell/fixture ratings. Save and verify both
   calibrations before requesting real manual motion; jog and incremental moves
   require these conversions so force limits can be applied.
6. Verify each low-speed jog and incremental move unloaded, including release,
   focus loss, jog lease expiry, limit trip, host loss, and reset/reconnect.
7. Measure STEP/DIR timing, scan rate, interchannel skew, noise with motors on,
   sequence continuity, and buffer use at maximum intended simultaneous motion.
   Qualify 100 Hz and full-duration operation before declaring them commissioned.

The software supports 1-second to 24-hour durations. Timestamp/phase arithmetic
has native rollover/24-hour mathematical tests; an actual 24-hour physical
endurance run has not been performed.
