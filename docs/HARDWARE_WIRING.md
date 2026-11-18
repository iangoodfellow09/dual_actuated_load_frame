# Mega 2560 wiring and commissioning profile

This documents the implemented pin assignment for firmware 0.4.0. The user has
confirmed a Mega and two conditioned FUTEK **0–5 V** channels. Limit switches and
the physical emergency-stop circuit are planned; they have not been installed or
verified by this software work. No firmware was flashed and no hardware moved.

## Inputs and motor outputs

| Function | Mega pin | Behavior |
| --- | --- | --- |
| Actuator 1 STEP | D8 | Nominal 50 µs high pulse; ≤5,000 pulses/s |
| Actuator 1 DIR | D9 | Coordinate-positive output, reversed by configured direction mapping |
| Actuator 1 ENABLE | D10 | LOW enabled, HIGH disabled |
| Actuator 2 STEP | D11 | Same timing profile |
| Actuator 2 DIR | D12 | Coordinate-positive output, configurable inversion |
| Actuator 2 ENABLE | D13 | LOW enabled, HIGH disabled |
| FUTEK conditioner 1 output | A0 | 0–5 V conditioned measurement |
| FUTEK conditioner 2 output | A1 | 0–5 V conditioned measurement |
| Emergency-stop auxiliary contact | D22 | Normally closed to ground when healthy |
| Axis 1 minimum limit | D23 | Normally closed to ground when healthy |
| Axis 1 maximum limit | D24 | Normally closed to ground when healthy |
| Axis 2 minimum limit | D25 | Normally closed to ground when healthy |
| Axis 2 maximum limit | D26 | Normally closed to ground when healthy |

The motor pin mapping preserves the existing DM542T common-anode baseline. Verify
the exact driver wiring, voltage/logic requirements, and enable behavior against
the installed drivers before connecting the mechanism. The software electronic
stop inhibits STEP pulses and retains holding torque by default; it does not
establish a physical power/brake stop circuit.

All five interlock inputs use `INPUT_PULLUP`: closed NC contact to Mega ground is
LOW/healthy; open contact or missing connection is HIGH/tripped. Unwired inputs
will therefore block real automatic tests. Simulation supplies virtual contacts
and remains visibly labeled Simulation. Never bridge inputs just to bypass a
missing physical protection system during loaded testing.

The physical emergency-stop path must operate independently of application/USB
software according to the fixture's required brake/power behavior; D22 monitors
an auxiliary contact. A GUI Stop All or a Mega input alone is not that independent
circuit. Verify the actual stop action and stopping distance on the fixture.

## Analog measurement

Connect the already conditioned analog outputs, not a bare millivolt bridge, to
A0/A1 using the conditioner manufacturer's signal-ground and shielding guidance.
Verify actual conditioner model, supply, output range, zero offset, bandwidth,
ground compatibility, and input protection. Do not apply ±10 V or another
out-of-range signal to a Mega analog input.

The implemented ADC is the Mega's 10-bit ADC with AVcc reference. A0 is converted
first, A1 second. The recorded reference voltage is a measured commissioning
value; changing it in SET_ACQ invalidates both force calibrations. Supply/reference
drift, electrical noise, quantization, conditioner filtering, and channel skew
belong in the measured system accuracy budget. A plausible in-range voltage is
not proof against all disconnected-sensor failures.

## Resource allocation

- Timer 3: 20 kHz pulse/clock service; direct register access for the fixed STEP/DIR
  map. STEP highs nominally last one 50 µs tick; direction changes get at least
  one tick before a rising STEP.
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

1. Verify wiring with motor power isolated. Verify all five input states in the
   application by opening each contact individually; match minimum/maximum labels
   to physical positive coordinate direction.
2. Confirm the independent physical stop/brake/power behavior and the software
   Stop All action before loading a specimen.
3. Enter actual steps/mm, travel bounds, speed/acceleration, and direction mapping
   in Machine Setup. Example GUI values are not a mechanical calibration.
4. Establish the known physical reference for each axis while disabled. Removing
   drive enable invalidates references; distance zero is a separate display
   operation and never erases machine travel limits.
5. Verify each low-speed jog and incremental move unloaded, including release,
   focus loss, jog lease expiry, limit trip, host loss, and reset/reconnect.
6. Measure ADC reference and known input voltages, then calibrate each complete
   FUTEK chain with known applied loads and a separate check load. Set untared
   force limits from the actual cell/fixture ratings.
7. Measure STEP/DIR timing, scan rate, interchannel skew, noise with motors on,
   sequence continuity, and buffer use at maximum intended simultaneous motion.
   Qualify 100 Hz and full-duration operation before declaring them commissioned.

The software supports 1-second to 24-hour durations. Timestamp/phase arithmetic
has native rollover/24-hour mathematical tests; an actual 24-hour physical
endurance run has not been performed.
