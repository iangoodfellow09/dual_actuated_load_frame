# Native LabVIEW operator application

`LoadFrame.vi` is a real LabVIEW 2026 Q3 VI. Its native Web Browser control hosts
the local operator interface implemented in `host/loadframe/static/`. The VI is
derived from NI's installed **Display a URL.vi** example, with an application-only
front panel, run-on-open, and a resizable 1260 × 850 viewport. It contains no
direct motor or serial operations.

Normal operation uses the desktop **Load Frame** launcher, installed by
`scripts/install_desktop.py`. The launcher starts the authenticated loopback
service, writes an owner-only bootstrap, opens the built LabVIEW executable, and
stops/saves the service when the native window closes. Operators do not start a
terminal, a separate script, or the LabVIEW development environment.

## Native files

- `LoadFrame.vi`: editable LabVIEW source.
- `LoadFrame.lvproj`: canonical Application Builder project.
- `LoadFrame.runtime.conf`: disables unused NI Web Server, VI Server, and Debug
  Server in the built executable. The separate Python API binds only to loopback.
- `deployment.json`: launcher paths and the verified runtime version.
- `build_native.py`: technician build utility; no third-party VI parser is needed
  to run or rebuild the application.

The installed executable is `build/labview/LoadFrame`, with its `.conf` and
`.aliases` files alongside it. Build outputs are local artifacts, not source.

## Rebuild

With LabVIEW 2026 Q3 and Application Builder installed, run:

```sh
python3 labview/build_native.py
```

This utility runs NI's `ExecuteBuildSpec` operation, requests an explicit output
directory, and installs the restricted runtime configuration afterward. If a
LabVIEW development instance is already running, its VI Server must allow the
local CLI connection on port 3363, or supply `--port` for its configured port.
Headless LabVIEW initialization failed on this installation, so the validated
build used an interactive development instance. This affects technician builds,
not the built operator application.

NI documents [ExecuteBuildSpec](https://www.ni.com/docs/sw-UG/bundle/labview/page/predefined-command-line-operations.html)
and [separate preference files](https://knowledge.ni.com/KnowledgeArticleDetails?id=kA03q000001Dw4GCAS&l=en-US)
for build automation. A temporary preference file can enable loopback VI Server
without changing a user's normal development preferences.

## Checkout location

The current VI's initial URL points to the generated bootstrap at:

```text
/home/ian-goodfellow/Projects/dual-actuator-load-frame/labview/bootstrap.html
```

The normal launcher regenerates that file each time with the current session URL;
tokens are never stored in source. If moving the checkout, update the hidden
**URL String** control's default in `LoadFrame.vi` to the new bootstrap file URL,
save the VI, and rebuild. The build utility resolves the source VI path for the
current checkout, but does not alter the VI's internal default URL. Deployment
and relocation are technician tasks; the operator workflow stays unchanged.

## Verified behavior

The built x86-64 application was launched on Ubuntu 24.04 using LabVIEW Runtime
2026 Q3. The actual native Connect button connected the simulator and opened
the motion setup view. A 12-second simulation remained running while the native
window was minimized for 7 seconds, then completed. Normal window closure exited
the executable and launcher, stopped the local service, and removed session
credential files. No physical serial port was opened during these checks.

See `docs/verification/native-ui.png` and `native-runtime.txt` for captured evidence.
