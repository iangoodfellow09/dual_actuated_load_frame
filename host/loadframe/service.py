"""Authenticated local-only application service launched by the LabVIEW desktop app."""

from __future__ import annotations

import argparse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import secrets
import signal
import threading
import time
from urllib.parse import unquote, urlsplit

from .calibration import atomic_json
from .coordinator import Coordinator
from .errors import LoadFrameError

STATIC = Path(__file__).parent / "static"


class ApplicationServer(ThreadingHTTPServer):
    """Loopback-only service with bounded requests and one coordinator instance."""

    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, coordinator: Coordinator, token: str, port: int = 0, static_dir: Path = STATIC) -> None:
        """Bind only IPv4 loopback and retain the unguessable per-launch bearer token."""
        if len(token) < 24:
            raise ValueError("Application token must contain at least 24 characters")
        self.coordinator = coordinator
        self.token = token
        self.static_dir = static_dir.resolve()
        super().__init__(("127.0.0.1", port), ApplicationHandler)


class ApplicationHandler(BaseHTTPRequestHandler):
    """HTTP bridge for native LabVIEW/embedded controls; never invokes a shell."""

    server: ApplicationServer
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        """Limit incomplete local requests rather than keeping worker threads indefinitely."""
        super().setup()
        self.connection.settimeout(5)

    def log_message(self, format: str, *args) -> None:
        """Suppress access logs so bootstrap query tokens cannot appear in terminal output."""
        return

    def _headers(self, status: int, length: int, content_type: str) -> None:
        """Set explicit framing and conservative browser security/cache headers."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'")
        self.end_headers()

    def _json(self, status: int, data: dict) -> None:
        """Serialize finite JSON with an explicit length for keep-alive clients."""
        body = json.dumps(data, allow_nan=False, separators=(",", ":")).encode()
        self._headers(status, len(body), "application/json; charset=utf-8")
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _state_snapshot(self) -> dict:
        """Avoid repeatedly serializing unused raw history for the operator UI."""
        mode = self.headers.get("X-LoadFrame-Plot", "full")
        state = self.server.coordinator.state(include_plot=mode != "none", display_plot=mode == "display")
        if mode == "display":
            fields = ("sample_seq", "device_time_us", "elapsed_s", "quality_flags",
                      "cell1_net_force_N", "cell2_net_force_N",
                      "cell1_filtered_net_force_N", "cell2_filtered_net_force_N",
                      "axis1_position_est_mm", "axis2_position_est_mm",
                      "axis1_target_mm", "axis2_target_mm", "cell1_target_net_force_N", "cell2_target_net_force_N")
            state["plot"] = [{key: point.get(key) for key in fields} for point in state["plot"]]
        return state

    def _authorized(self) -> bool:
        """Require a per-launch bearer token on all state-changing and data APIs."""
        supplied = self.headers.get("Authorization", "")
        return secrets.compare_digest(supplied.encode("utf-8"), ("Bearer " + self.server.token).encode("utf-8"))

    def do_GET(self) -> None:
        """Serve same-origin operator assets or a bounded authenticated state snapshot."""
        path = unquote(urlsplit(self.path).path)
        if path.startswith("/api/"):
            if not self._authorized():
                self._json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Application session expired; reopen Load Frame"})
                return
            if path not in {"/api/v1/state", "/api/state"}:
                self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown application endpoint"})
                return
            self.server.coordinator.touch_ui()
            self._json(HTTPStatus.OK, {"ok": True, "state": self._state_snapshot()})
            return
        relative = "index.html" if path == "/" else path.lstrip("/")
        candidate = (self.server.static_dir / relative).resolve()
        if not candidate.is_relative_to(self.server.static_dir) or not candidate.is_file():
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Application resource not found"})
            return
        body = candidate.read_bytes()
        mime = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
        self._headers(HTTPStatus.OK, len(body), mime + ("; charset=utf-8" if mime.startswith("text/") or mime.endswith("javascript") else ""))
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self) -> None:
        """Validate a bounded JSON operator request and return actionable errors."""
        if not self._authorized():
            self._json(HTTPStatus.UNAUTHORIZED, {"ok": False, "error": "Application session expired; reopen Load Frame"})
            self.close_connection = True
            return
        if urlsplit(self.path).path not in {"/api/v1/command", "/api/command"}:
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Unknown application endpoint"})
            self.close_connection = True
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 1 <= length <= 6 * 1024 * 1024:
                raise ValueError("Application request is empty or too large")
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                raise ValueError("Application requests must use JSON")
            request = json.loads(self.rfile.read(length), parse_constant=lambda value: (_ for _ in ()).throw(ValueError("Nonfinite JSON value")))
            if not isinstance(request, dict):
                raise ValueError("Application request must be an object")
            if length > 65536 and request.get("action") != "save_plot":
                raise ValueError("Application request is too large")
            result = self.server.coordinator.command(request)
            self._json(HTTPStatus.OK, {"ok": True, "result": result, "state": self._state_snapshot()})
            if request.get("action") == "shutdown":
                threading.Thread(target=self.server.shutdown, daemon=True).start()
        except (LoadFrameError, ValueError, TypeError, KeyError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc), "state": self._state_snapshot()})
        except Exception as exc:
            # Surface diagnostics inside the GUI; do not expose tokens, tracebacks, or terminal requirements.
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "error": f"Application operation failed: {exc}"})


def main(argv: list[str] | None = None) -> int:
    """Run a localhost service whose launch metadata is written privately for the GUI launcher."""
    parser = argparse.ArgumentParser(description="Load Frame internal application service")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--ready-file", type=Path)
    parser.add_argument("--token-file", type=Path)
    parser.add_argument("--data-dir", "--state-dir", dest="state_dir", type=Path,
                        default=Path.home() / ".local" / "share" / "loadframe")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--parent-pid", type=int)
    args = parser.parse_args(argv)
    token = os.environ.get("LOADFRAME_TOKEN")
    if not token and args.token_file and args.token_file.exists():
        token = args.token_file.read_text().strip()
    token = token or secrets.token_urlsafe(32)
    if args.token_file:
        args.token_file.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(args.token_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            stream.write(token + "\n")
    coordinator = Coordinator(args.state_dir, args.output_dir)
    server = ApplicationServer(coordinator, token, args.port)
    port = server.server_address[1]
    if args.ready_file:
        atomic_json(args.ready_file, {"port": port, "url": f"http://127.0.0.1:{port}/", "pid": os.getpid()})
        args.ready_file.chmod(0o600)

    def stop(signum=None, frame=None) -> None:
        """Request shutdown outside the serving thread to avoid signal-handler deadlock."""
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    if args.parent_pid:
        def watch_parent() -> None:
            """Close the service if its owning native application launcher disappears."""
            while not coordinator._stop.wait(0.5):
                try:
                    os.kill(args.parent_pid, 0)
                except ProcessLookupError:
                    stop()
                    return
                except PermissionError:
                    pass
        threading.Thread(target=watch_parent, name="loadframe-parent", daemon=True).start()
    try:
        server.serve_forever(poll_interval=0.1)
    finally:
        coordinator.close()
        server.server_close()
        if args.ready_file:
            args.ready_file.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
