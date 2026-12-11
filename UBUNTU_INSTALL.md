# Download and run Load Frame on Ubuntu

This guide installs the **Load Frame** desktop application from this GitHub
repository. After the one-time setup, the operator opens one icon to connect,
position the actuators, configure tests, view live plots, and save data.

The portable Linux installation opens the operator interface in a dedicated
Chrome/Chromium window or a separate Firefox window. It uses the same controls,
plots, and acquisition service as the native LabVIEW interface. **LabVIEW,
NI-VISA, and an NI DAQ device are not required for this installation.**

## What you need

- An Ubuntu desktop with a graphical session. The portable application was
  tested on Ubuntu 24.04; other Ubuntu/Debian installations need Python 3.10 or
  newer and the dependencies below, and have not all been independently tested.
- Google Chrome, Chromium, or Firefox already installed.
- Internet access for system packages and the first installation from GitHub.
- For real hardware: an Arduino Mega 2560, a USB **data** cable, and compatible
  load-frame firmware. Simulation does not require an Arduino.

Run the application as your normal desktop user. Use `sudo` only for the system
package and USB-permission commands shown below.

## 1. Download the project from GitHub

1. Open [the project repository](https://github.com/iangoodfellow09/dual_actuated_load_frame).
2. Select the green **Code** button, then **Download ZIP**.
3. Open your Downloads folder and extract the ZIP completely.
4. Move the extracted project folder somewhere permanent, such as an
   `Applications` folder inside your home folder. Keep the complete project
   together; do not copy just the launcher or a single Arduino sketch file.
5. Open that extracted folder. You should see `README.md`, this guide,
   `install_linux.sh`, `host/`, `scripts/`, and `firmware/`.

The extracted folder name depends on the downloaded branch. Use the folder
that contains `install_linux.sh`; do not run the installer inside the ZIP.

**If you received a prepared Linux transfer ZIP instead:** extract
`load-frame-linux-YYYY-MM-DD.zip` and follow the same installation steps below.
That package includes the Python serial dependency in `wheels/`, so the
installer can install it without contacting PyPI. A GitHub **Code → Download
ZIP** source download normally fetches that dependency online. Generated
`dist/` archives are not included in a normal source download.

## 2. Install the Ubuntu prerequisites

Open **Terminal** and run:

```bash
sudo apt update
sudo apt install python3 python3-venv zenity xdg-utils
```

Check the Python version:

```bash
python3 --version
```

It must be **3.10 or newer**. Also make sure Chrome, Chromium, or Firefox is
installed; the installer checks for one before proceeding. `zenity` supplies
the application's native file/folder selection dialogs.

## 3. Install the application and desktop icon

In the file manager, open the extracted project folder, right-click its
background, and choose **Open in Terminal**. Run:

```bash
bash install_linux.sh
```

Do **not** put `sudo` before this command. The installer creates a private
`.venv/` Python environment inside the project, installs `pyserial`, and adds
**Load Frame** to the application menu and desktop. It does not connect to the
Arduino, upload firmware, or start actuator motion.

When it reports **Ready**, open **Load Frame** from the application menu. If the
desktop shortcut is shown as an untrusted file, right-click it and choose
**Allow Launching**. On desktops that hide desktop icons, use the application
menu instead.

Keep the extracted project folder in place: the shortcut points to it. If you
move it, rerun `bash install_linux.sh` from its new location. Do not copy a
`.venv/` folder from another computer; run the installer on each computer.

## 4. Try the interface in Simulation

1. Open **Load Frame**.
2. In **Prepare frame**, expand **Connect the load frame** if needed.
3. Select **Simulation · virtual load frame**, then **Connect**.
4. Explore **Prepare frame**, **Test setup**, **Live test**, and **Results**.
   Follow the on-screen start checks to record a short simulated test.
5. Open its run folder from **Results** to confirm the CSV files were saved.

Simulation uses virtual inputs and motors. It does not move physical hardware
or establish calibration for a real frame.

## 5. Connect the real Arduino Mega

**Support vertical actuators before connecting or reconnecting USB.** A Mega
reset can briefly release motor holding. Complete the
[wiring and commissioning procedure](docs/HARDWARE_WIRING.md#commissioning-sequence)
before operating real hardware.

1. Close Arduino Serial Monitor and any other application using the Mega's port.
2. Connect the Mega using a USB data cable.
3. Open **Load Frame → Prepare frame** and expand the connection section.
4. Disconnect Simulation if it is connected. Select **Arduino Mega · USB serial**,
   choose the Mega's port, then press **Connect**. Linux ports usually look like
   `/dev/ttyACM0` or `/dev/ttyUSB0`; select the actual device shown.
5. Follow the displayed checks. Confirm the actual mechanical settings and
   direction of motion, each retracted machine zero, then each specimen zero.
   Force tare belongs in **Test setup**; load-cell calibration is in **Settings**.

The application configures serial communication automatically. You do not need
to start a separate server, open a terminal, or keep Arduino IDE running during
normal operation.

### If Linux reports permission denied on the serial port

Add your desktop user to the serial-access group:

```bash
sudo usermod -aG dialout "$USER"
```

**Log out of the desktop and log back in**, then reopen Load Frame. A new
terminal alone does not update the group membership of an existing desktop
session. Do not run the GUI with `sudo` or change the serial device to
world-writable permissions.

### Does the Arduino need to be uploaded again?

An already-programmed Mega does not need reflashing just because you moved to
another computer. A new board or a controller update needs the compatible
firmware from this checkout:

```text
firmware/load_frame_controller/load_frame_controller.ino
```

Use the complete sketch folder, including its `.cpp` and `.h` files. Follow the
[Arduino upload procedure and pin map](docs/ARDUINO_UPLOAD.md), using this source
folder when installing from GitHub. Stop the GUI and support the actuators
before uploading; the upload resets the Mega.

The conditioned load-cell voltage inputs are **A0 for cell 1** and **A1 for
cell 2**, with the signal return connected according to the wiring guide.
Inputs must be conditioned **0–5 V** signals; a bare load-cell bridge or a
±10 V output cannot connect directly to these inputs.

## 6. Daily use and recorded data

Open the **Load Frame** icon. Connect the device, prepare the frame, configure
the test, and start it from the GUI. Use **Live test** for plots and recording
status, and **Results** for saved tests and exports. Closing the operator window
invokes the application's stop/save cleanup and shuts down its local service.

Unless you choose another output folder, results are saved in:

```text
~/Documents/LoadFrameRuns/
```

Each test has its own folder. `samples_*.csv` files contain the raw ADC counts,
unfiltered voltages/forces, and clearly named filtered voltage/force columns.
`metadata.json` records the filter settings. **Both raw and filtered data are
saved regardless of which live view you select.** Use **Results → Open run
folder** to find original files, or **Export CSV** for a selected export.

Moving tests support **100, 200, or 250 Hz per load cell**. **500 Hz** is available
for stationary acquisition. Select a supported motion rate before jogging or
starting a moving test.

## Moving settings or updating the application

Application settings normally live in `~/.local/state/loadframe/`, separately
from the downloaded project. If `XDG_STATE_HOME` is set, the application uses
`$XDG_STATE_HOME/loadframe/` instead. Recorded tests live in the selected results
folder, also separately from the project.

A public source download starts with the application's defaults. It does not
contain another computer's live references, tares, or recorded tests. Nominal
load-cell defaults are labeled **unverified**; verify the real measurement chain
and the measured ADC reference on the new computer. Confirm physical zeros and
tare before operating the frame.

If a supplied transfer package includes `frame-settings/`, it is a snapshot for
that **same physical frame**. The installer imports it only if there are no
existing frame settings. For a different frame or a fresh setup, install with:

```bash
bash install_linux.sh --no-frame-settings
```

To update, stop the test and close Load Frame. Back up your settings and results,
download and extract the updated project into its permanent location, then run
`bash install_linux.sh` there. This points the shortcut at the updated copy and
retains existing settings. Do not replace files while the application is
running. Application updates and Arduino firmware uploads are separate actions.

Copy `Documents/LoadFrameRuns/` separately if you want earlier recordings on a
new computer. See the [same-frame transfer guide](docs/LINUX_TRANSFER.md) for
more detail.

## Troubleshooting

| What you see | What to do |
| --- | --- |
| `install_linux.sh` not found | Fully extract the ZIP and open a terminal in the folder containing `README.md` and `install_linux.sh`. |
| Missing `venv` or `ensurepip` | Install `python3-venv` using the prerequisite command, then rerun the installer. |
| Installer asks for a browser | Install Chrome, Chromium, or Firefox, then rerun the installer. |
| Dependency download fails | Check internet access. A source download needs access to PyPI; the prepared transfer ZIP bundles the serial dependency. |
| No desktop icon | Search for **Load Frame** in the application menu. If the folder was moved, rerun the installer there. |
| No Arduino port appears | Check that the cable supports data and the board is powered. Reconnect it with the actuators supported, reopen the app, and check the port list. |
| Port is busy | Close Arduino Serial Monitor and other programs using the board, including another Load Frame instance. |
| Port permission denied | Follow the `dialout` instructions above and log out/back in. |
| The GUI opens but motion is blocked | Review the displayed machine checks and fault details. Software installation does not establish physical references or mechanical calibration. |
| Window fails to open or closes unexpectedly | Check `startup.log` in the settings folder. Confirm the browser is installed and rerun the installer if the project moved. |

For technician startup diagnostics, open a terminal in the project folder and
run:

```bash
.venv/bin/python scripts/launch_load_frame.py --browser
```

This launches the same application as the desktop icon. It is not needed for
normal use. Follow the [operator guide](docs/OPERATOR_GUIDE.md) for test operation.

## Optional: download with Git

Instead of downloading the source ZIP, you can clone the public repository:

```bash
sudo apt install git
mkdir -p "$HOME/Applications"
git clone https://github.com/iangoodfellow09/dual_actuated_load_frame.git "$HOME/Applications/dual_actuated_load_frame"
cd "$HOME/Applications/dual_actuated_load_frame"
bash install_linux.sh
```

Install the prerequisites from step 2 first. For later updates, close Load Frame,
run `git pull --ff-only` inside that project folder, then rerun the installer.
If Git reports local changes or a conflict, preserve those changes before
updating.
