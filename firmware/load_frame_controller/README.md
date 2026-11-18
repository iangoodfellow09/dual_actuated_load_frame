# Load frame firmware 0.4.0

Arduino Mega 2560 firmware for the LabVIEW operator application: independent
bounded jog/manual moves, explicit-center dual-axis sine trajectories, two-channel
100 Hz raw voltage acquisition, calibrated local force limits, physical contact
inputs, and device-owned timing/stopping. Position remains an emitted-step
estimate; this release does not implement closed-loop force regulation.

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
