# Run Load Frame on another Linux computer

Use the supplied `load-frame-linux-YYYY-MM-DD.zip`. It contains the current
working application, installer, firmware source and an offline copy of its
Python serial dependency. This package opens the same operator controls and
live plots in a dedicated Chrome/Chromium window, or a separate Firefox window.
It does not require LabVIEW, NI-VISA, Arduino IDE or an NI DAQ device for normal use.

The existing compiled LabVIEW window has a machine-specific bootstrap path;
copying that executable alone is not a portable installation. Its native
deployment remains a separate technician task requiring the matching runtime.
The portable launcher leaves the native launcher on the original computer alone.

## One-time setup on the recipient computer

Use a graphical Linux desktop, Python 3.10 or newer, and Google Chrome, Chromium
or Firefox. Ubuntu 24.04 is the tested distribution; Debian installations must
meet the same requirements. Use a normal desktop account, not root.

1. Copy the ZIP by USB drive or another file transfer, and extract it somewhere
   permanent, for example `~/Applications/`. Do not run directly inside the ZIP.
2. Install the system dependencies once:

   ```sh
   sudo apt update
   sudo apt install python3 python3-venv zenity xdg-utils
   ```

   Install Chrome, Chromium or Firefox if none is already installed.
3. In the extracted application folder, run:

   ```sh
   bash install_linux.sh
   ```

   This creates a private Python environment and installs **Load Frame** in the
   application menu and on the desktop. It uses the bundled pyserial wheel,
   so this installation step does not need PyPI access. If the desktop asks,
   right-click the icon and choose **Allow Launching**. Keep the extracted folder;
   the shortcut points to it. If you move the folder, rerun the installer.
4. Grant USB serial permission once if your user lacks access:

   ```sh
   sudo usermod -aG dialout "$USER"
   ```

   Log out and back in after changing group membership. Run the application
   as your normal user; running it with sudo is not necessary.

## Normal operation

Open **Load Frame** from the desktop or application menu. The launcher starts
the local service and opens one operator window. Closing that window invokes
the existing stop/save cleanup. Normal operation needs no terminal or separately
started background service. The browser uses an isolated temporary profile,
leaving your usual browser windows and history alone.

Try **Simulation** first. For the actual frame, connect the Mega by USB, then
choose **Arduino Mega** and its port under **Prepare frame**. Close Arduino Serial
Monitor or another application using that port. An already-programmed Mega does
not need reflashing merely because you changed computers.

## Machine settings and existing results

If `frame-settings/` is included, it is a snapshot for the **same physical frame**.
The installer imports it only when no existing frame setup is present. Existing
recipient settings are retained. Use `bash install_linux.sh --no-frame-settings`
for a fresh setup or a different frame.

The snapshot includes saved mechanical settings, direction observations, driver
resolution, test recipes, ADC-reference records and saved calibrations. It
excludes live positions, machine/specimen references, tares, session tokens,
startup logs and recorded tests. Confirm physical references and force tare
on the recipient computer. Verify the measured Mega AVcc/ADC reference and
load readings after changing USB power/computers; an earlier reference value
may no longer match the new supply.

New results go to `~/Documents/LoadFrameRuns/`. Copy the original computer's
`Documents/LoadFrameRuns/` separately if you also want its earlier CSV recordings
and saved-run history. The app folder is not the results folder.

Moving tests currently support 100, 200 and 250 Hz per load cell. 500 Hz is for
stationary live acquisition. Nominal defaults remain labeled unverified; active
force-stop limits are separate from the 200 lbf warning.

## Technician details

Settings: `${XDG_STATE_HOME:-~/.local/state}/loadframe/`.
Startup diagnostics: `startup.log` in that settings folder.
The generated desktop shortcut calls the private environment's Python and
`scripts/launch_load_frame.py --browser`. Google Chrome/Chromium is preferred;
Firefox is supported as a dedicated process/profile. No firewall exception or
LAN server is needed: the service binds to localhost with a private session token.

The supplied `manifest.json` records file hashes, the source revision and whether
local fixes are included. The adjacent `.sha256` file checks the complete ZIP.
The installer never connects to a serial port, starts motion or flashes firmware.
