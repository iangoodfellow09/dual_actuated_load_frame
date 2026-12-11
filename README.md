# Dual-actuator load frame

A single LabVIEW operator window for two Arduino Mega-controlled actuators and
two conditioned FUTEK 0–5 V load-cell channels. The application includes independent
jogging, distance zeroing, explicit-center sine motion, phase synchronization,
motion preview, weight-based calibration, automatic recording, and CSV export.

## Operator startup

Open **Load Frame** from the desktop or application menu. No terminal, Arduino
IDE, serial monitor, or separately launched service is needed for normal use.

**Installing from GitHub on Ubuntu?** Follow the
[Ubuntu download and installation guide](UBUNTU_INSTALL.md) beside this README.
It covers downloading the source ZIP, one-time setup, USB permissions, connecting
the Mega, and finding CSV results. The portable installation opens the same
controls, live plots and recording workflow without requiring LabVIEW. After
setup, use the **Load Frame** desktop icon. For a prepared package containing
saved settings for the same frame, see the
[Linux transfer instructions](docs/LINUX_TRANSFER.md).

Choose **Simulation** in Machine Setup to exercise the complete workflow without
hardware. Simulation is prominently labeled and cannot supply a real-machine
calibration. To use the actual frame, select its Arduino Mega serial port and
follow the commissioning procedure first.

- [Operator guide](docs/OPERATOR_GUIDE.md)
- [Arduino upload instructions and analog input pins](docs/ARDUINO_UPLOAD.md)
- [Mega wiring and commissioning](docs/HARDWARE_WIRING.md)
- [Implemented serial protocol](docs/SERIAL_PROTOCOL_V1.md)
- [GUI control specification](docs/OPERATOR_GUI_SPEC.md)

Firmware **0.5.1** supports **100, 200 and 250 Hz per load cell during motion**,
**500 Hz stationary live acquisition**, and **1-second to 24-hour test durations**.
Specimen-relative displacement cycles, one-time moves and bounded local force
cycles are implemented. Position is estimated from emitted motor steps;
independent measured-displacement feedback is not implemented. Default force
calibration is accepted with explicit nominal/unverified labeling.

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

The reviewed operator workflow now includes a normal Stop Motion for positioning,
live next-test validation, explicit setup/disconnect transitions, named test
presets, calibration drafts and correction/revert, native Browse dialogs,
human-readable fault recovery, and saved-run plots with selected-run PNG export.
Measured ADC reference changes are available in Machine Setup and explicitly
invalidate incompatible calibrations.

For one-time firmware installation, extract
`dist/firmware/load-frame-mega2560-v0.5.1.zip`, open its complete
`firmware/load_frame_controller/load_frame_controller.ino` sketch in Arduino IDE,
select Mega 2560/ATmega2560 and the board's port, then Verify and Upload. The
conditioned voltage inputs are **A0 (cell 1)** and **A1 (cell 2)**, with signal
return to **GND** according to the conditioner wiring. The linked upload guide
includes the full procedure and the implemented interlock pins.

## Native LabVIEW installation and developer validation

For portable Ubuntu installation, use [the guide above](UBUNTU_INSTALL.md).
The following are technician steps for native LabVIEW and developer validation,
not the routine operator workflow. This checkout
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
commissioning measurements. The validation commands above do not flash firmware
or move the actual load frame. A separately authorized upload of firmware 0.4.0
to the connected Mega passed flash read-back and a disarmed 100 Hz serial check;
see [the physical upload record](docs/verification/mega-upload-2026-11-18.txt).

The planning documents describe the design and staged objectives. This README,
the implemented protocol, and the operator/wiring guides describe the current
release. Earlier text-command firmware documentation is marked historical.

Current machine profile (2026-11-20): firmware **0.4.2** uses NO travel inputs and
an independent actuator-power E-stop with no D22 monitoring. The uploaded Mega
reports no active faults; physical scaling/references and load-cell calibration
remain pending. See [the verified update](docs/verification/mega-external-estop-2026-11-20.txt).


Manual positioning update (2026-11-30): the **Motor steps** view has a warning
before enable, independent Jog In / Jog Out buttons, variable full-step
increments, and Slow / Medium / Fast presets. The current drivers use 8×
microstepping. Calibrated distance controls remain in the **Distance · mm** view.
Firmware 0.4.4 fixes the pulse ISR's NO input interpretation and uses a 10 kHz
pulse tick so the Mega can service acquisition while moving. Physical holding
and the 40-full-step check were confirmed by the operator; force/distance
calibration and physical travel-limit installation remain unfinished.

The current manual benchmark profile also supports full-step DM542T operation
(SW5–SW8 all ON, physically confirmed by the operator), exposing up to 5,000 full
motor steps/s with the existing 5,000-pulse/s engine. Driver resolution and ramp
acceleration are adjustable before enable and must match the physical setup.
