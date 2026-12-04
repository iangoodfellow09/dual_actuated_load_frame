# Load frame firmware 0.5.0

Arduino Mega 2560 firmware for the LabVIEW operator application: independent
bounded jog/manual moves, explicit-center dual-axis sine trajectories, two-channel
100–500 Hz raw voltage acquisition, calibrated local force limits, physical contact
inputs, and device-owned timing/stopping. Position remains an emitted-step
estimate. Firmware 0.5.0 adds specimen-zero displacement cycles, smooth one-time
moves, and bounded proportional-velocity force cycling. Local feedback is 100 Hz
with a 20 Hz one-pole filter, independent of DAQ rate. Force stops check raw
before-tare loads. Force polarity, measured mechanics, both coordinate origins,
travel windows and gains need commissioning before physical tests. A 2-second
tracking-error timeout and bounded travel prevent indefinite target chasing.

Serial transport is 115200 baud. Rate profiles are 100, 200, 250 and
500 scans/s per channel; the higher profiles are experimental until tested on
the actual frame with motion and full CSV recording. ADC remains 10-bit with
A0/A1 converted sequentially. There is no automatic homing search or encoder
feedback. Native tests and a successful Mega build do not qualify physical
force tracking, travel accuracy, higher DAQ rates or endurance.

- [Serial protocol contract](../../docs/SERIAL_PROTOCOL_V1.md)
- [Pin map and commissioning](../../docs/HARDWARE_WIRING.md)
- [Operator GUI specification](../../docs/OPERATOR_GUI_SPEC.md)

The legacy newline commands are replaced by binary protocol v1. Use the operator
application rather than typing commands in a terminal. `README_OPEN_LOOP_SINE.md`
is historical documentation for firmware 0.3.0.

Developer validation (does not flash hardware):

```sh
arduino-cli compile --fqbn arduino:avr:mega firmware/load_frame_controller
bash tests/firmware/run_native_tests.sh
```

Run both commands from the repository root. The native tests exercise production
Core and Protocol code under address/undefined-behavior sanitizers. Actual voltage
accuracy, pulse timing, protection latency, and 24-hour endurance require the
documented fixture commissioning tests.
