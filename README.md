# Dual-actuator load frame

A single LabVIEW operator window for two Arduino Mega-controlled actuators and
two conditioned FUTEK 0–5 V load-cell channels. The application includes independent
jogging, distance zeroing, explicit-center sine motion, phase synchronization,
motion preview, weight-based calibration, automatic recording, and CSV export.

## Operator startup

Open **Load Frame** from the desktop or application menu. No terminal, Arduino
IDE, serial monitor, or separately launched service is needed for normal use.

Choose **Simulation** in Machine Setup to exercise the complete workflow without
hardware. Simulation is prominently labeled and cannot supply a real-machine
calibration. To use the actual frame, select its Arduino Mega serial port and
follow the commissioning procedure first.

- [Operator guide](docs/OPERATOR_GUIDE.md)
- [Mega wiring and commissioning](docs/HARDWARE_WIRING.md)
- [Implemented serial protocol](docs/SERIAL_PROTOCOL_V1.md)
- [GUI control specification](docs/OPERATOR_GUI_SPEC.md)

The current release implements a **100 Hz per-channel acquisition profile** and
**1-second to 24-hour programmed test durations**. Higher acquisition rates are
not advertised until physical timing/noise/throughput testing establishes them.
Position is estimated from emitted motor steps. Force regulation and independent
measured-displacement feedback are not implemented in this release.

## Implementation

- `firmware/load_frame_controller/`: Mega 2560 firmware, timer-driven STEP/DIR,
  sequential A0/A1 acquisition, device-owned protection and duration timing,
  bounded binary serial transport, and calibrated untared force limits.
- `labview/`: genuine native LabVIEW VI/project. Its embedded browser control
  hosts the local operator interface inside the LabVIEW front panel.
- `host/loadframe/`: automatically launched local acquisition/calibration/logger
  service and interface assets. One owner handles the serial port using pyserial;
  no NI DAQ hardware is required. LabVIEW provides the operator window; the host
  service runs behind it and is stopped when the application closes.
- `scripts/launch_load_frame.py`: single-instance launcher, private per-session
  local connection, native application startup, and stop/save cleanup.
- `tests/`: host unit/workflow tests, actual firmware Core/Communication tests,
  virtual-serial conformance tests, and browser operator-workflow tests.

CSV parts, calibration snapshots, events, and a run manifest are written
automatically. The source data retain raw counts, voltage, calibrated/net force,
device timestamps, estimated/target positions, and quality flags. Plotting does
not reduce recorded resolution. Derived exports never overwrite original data.

## Installation and developer validation

These are technician steps, not the routine operator workflow. This checkout
uses Python 3.10+, pyserial, and the installed LabVIEW 2026 Linux runtime/development
environment. A standalone native build is preferred; the launcher can open the
run-on-open VI in the development environment as a fallback.

```sh
python3 -m pip install -e '.[test]'
python3 scripts/install_desktop.py
```

Validation without flashing or touching physical hardware:

```sh
pytest -q tests/host tests/integration
bash tests/firmware/run_native_tests.sh
arduino-cli compile --fqbn arduino:avr:mega firmware/load_frame_controller
```

Optional browser checks use an installed Chromium browser:

```sh
python3 -m pip install -e '.[ui-test]'
pytest -q tests/ui
```

The hardware-independent tests include 24-hour timestamp/phase mathematics;
they do not substitute for a full 24-hour physical endurance run. Voltage
accuracy, real interchannel skew, ISR/pulse timing, and stop behavior remain
commissioning measurements. This implementation work does not flash firmware or
move the actual load frame.

The planning documents describe the design and staged objectives. This README,
the implemented protocol, and the operator/wiring guides describe the current
release. Earlier text-command firmware documentation is marked historical.
