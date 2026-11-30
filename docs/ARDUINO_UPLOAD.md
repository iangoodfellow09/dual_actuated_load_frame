# Upload the load-frame firmware to the Arduino Mega

Firmware installation is a setup/update task. After installation, the operator
uses the **Load Frame** desktop application for calibration, motion, start/stop,
and recording; no terminal or Arduino IDE is needed during normal tests.

The supplied package is `load-frame-mega2560-v0.4.4.zip`, built for an **Arduino
Mega 2560 with an ATmega2560**. It includes the complete sketch, a normal compiled
HEX image, the pin map, and checksum/build information. The package builder
compiles and verifies files; it does not upload or open a board.

## Load-cell voltage pins

| Connection | Mega pin |
| --- | --- |
| FUTEK load cell 1 conditioner **voltage output** | **A0** |
| FUTEK load cell 2 conditioner **voltage output** | **A1** |
| Conditioner signal return / signal ground | **GND**, following the conditioner wiring instructions |

Use the analog pins labeled **A0 and A1**, not digital D0/D1. D0/D1 are associated
with the serial interface. The firmware expects already conditioned **0–5 V**
signals; connect neither a bare millivolt load-cell bridge nor a ±10 V output to
these inputs. Supply each conditioner according to its own model's instructions;
the analog inputs are measurement inputs, not power outputs.

The implemented ADC uses the Mega's AVcc reference. Confirm the actual signal
range, signal-ground compatibility, reference voltage, and conditioner output
before commissioning. A0 and A1 are sampled sequentially at the implemented
100 Hz-per-channel profile. See [the full wiring guide](HARDWARE_WIRING.md).

Keep the working signal span inside the measured ADC rails: raw counts **0 and
1023** are reported as clipped and rejected for calibration/valid force readings.
If the conditioner outputs exactly 0 V unloaded, or reaches the ADC reference at
the largest intended load, set an appropriate output offset/span according to
that conditioner model before calibrating. A nominal 0–5 V output specification
alone does not establish usable headroom.

## Upload using Arduino IDE — no terminal needed

If Arduino IDE is not installed, obtain it from the official
[Arduino software page](https://www.arduino.cc/en/software).

1. **Stop the frame and close Load Frame.** Close any Arduino Serial Monitor or
   other application using the Mega's USB port. Keep motor power isolated while
   installing/commissioning firmware.
2. **Extract the ZIP completely.** Keep the extracted folders and files together;
   do not open the sketch from inside the ZIP.
3. In Arduino IDE, choose **File → Open** and open:

   ```text
   load-frame-mega2560-v0.4.4/
     firmware/load_frame_controller/load_frame_controller.ino
   ```

   The `.ino`, `.cpp`, and `.h` files belong to the same sketch folder. Opening the
   `.ino` is sufficient; do not copy only that one file to a new sketch.
4. Connect the Mega to the computer with a **USB data cable**. In Boards Manager,
   install **Arduino AVR Boards** if it is not already installed. This project
   uses the AVR package, not the separately named megaAVR package.
5. Select **Arduino Mega or Mega 2560** in the board selector or **Tools → Board**.
   If a processor choice is shown, select **ATmega2560 (Mega 2560)**. Select the
   Mega's actual port under **Tools → Port** or the board selector. The port is
   usually `COM…` on Windows or `/dev/ttyACM…` / `/dev/ttyUSB…` on Linux.
6. Press **Verify** (check mark), then **Upload** (right arrow). Wait for the
   successful upload message before disconnecting the cable. Normal **Upload**
   uses the existing bootloader; no **Burn Bootloader** or **Upload Using
   Programmer** step is needed for this package.
7. Close Arduino IDE/Serial Monitor, reopen **Load Frame**, and select **Arduino
   Mega · USB serial** and its port in **Machine Setup**, then **Connect**. The
   application sets the binary serial connection to **115200 baud** automatically.

These steps follow Arduino's [IDE upload guide](https://support.arduino.cc/hc/en-us/articles/4733418441116-Upload-a-sketch-in-Arduino-IDE)
and [board/port selection guidance](https://support.arduino.cc/hc/en-us/articles/4406856349970-Select-board-and-port-in-Arduino-IDE).
The ordinary Serial Monitor is not the control interface for this binary
firmware and does not need to be opened.

## What to expect after upload

The motors initialize disabled. Enter the actual mechanical settings, establish
the physical references, and select/calibrate the correct load-cell measurement
chains through the GUI before running the fixture.

The planned protection inputs are:

| Input | Pin | Contact behavior |
| --- | --- | --- |
| Physical emergency stop | Direct actuator power circuit | Independent of Arduino; D22 unused |
| Actuator 1 minimum / maximum limit | D23 / D24 | Normally open; close to GND at the limit |
| Actuator 2 minimum / maximum limit | D25 / D26 | Normally open; close to GND at the limit |

The planned NO travel switches use pull-ups and close to GND at the limits.
An open NO input means not triggered and cannot establish switch installation.
Firmware 0.4.4 leaves D22 unused because the physical stop is wired directly to
actuator power. The GUI cannot sense its state. GUI Stop All and watchdogs remain
active. Use GUI Stop All before restoring power after a physical stop, then
verify the position references before any new motion. Simulation remains
available for virtual workflow checks.

Use [the commissioning sequence](HARDWARE_WIRING.md#commissioning-sequence) before
operating with a specimen. Uploading successfully is different from verifying
real voltage accuracy, switch/stop behavior, and mechanical calibration.

## If upload fails

- Recheck the Mega/ATmega2560 board selection and the actual USB port.
- Close Load Frame and any Serial Monitor so only the uploader owns the port.
- Use a data-capable USB cable. If the port is absent, try another cable/USB port.
- For a Linux permissions or blocked-port error, use Arduino's
  [upload troubleshooting guide](https://support.arduino.cc/hc/en-us/articles/4403365313810-If-your-sketch-doesn-t-upload).

## Optional technician command-line method

From the extracted package's top folder, first identify the correct port:

```sh
arduino-cli board list
```

Build and upload the complete source, replacing `/dev/ttyACM0` with the actual
port shown by that command (or `COM3`, for example, on Windows):

```sh
arduino-cli compile --fqbn arduino:avr:mega:cpu=atmega2560 --output-dir compiled firmware/load_frame_controller
arduino-cli upload --fqbn arduino:avr:mega:cpu=atmega2560 --port /dev/ttyACM0 --input-dir compiled firmware/load_frame_controller
```

Alternatively, upload the supplied normal sketch HEX without compiling:

```sh
arduino-cli upload --fqbn arduino:avr:mega:cpu=atmega2560 --port /dev/ttyACM0 --input-file compiled/load_frame_controller.ino.hex
```

Arduino documents that [upload does not compile](https://docs.arduino.cc/arduino-cli/commands-reference/arduino-cli_upload/),
and documents `--output-dir` in the [compile command](https://docs.arduino.cc/arduino-cli/commands-reference/arduino-cli_compile/).
This package intentionally excludes a `with_bootloader.hex` image; use its normal
sketch HEX for ordinary USB uploading.

To rebuild the ZIP from the source repository:

```sh
python3 scripts/package_firmware.py
python3 scripts/package_firmware.py --verify dist/firmware/load-frame-mega2560-v0.4.4.zip
```

The ZIP contains `manifest.json`, `SHA256SUMS.txt`, and `BUILD_REPORT.txt`. An
additional `.zip.sha256` file beside it checks the whole archive. The manifest
identifies the source snapshot, board target, normal HEX image, pin assignment,
and compile result.
