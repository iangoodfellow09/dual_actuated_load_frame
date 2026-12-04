"""Loopback API tests never connect to physical serial hardware."""
import json
import threading
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import pytest
from loadframe.coordinator import Coordinator
from loadframe.service import ApplicationServer


@pytest.fixture
def api(tmp_path):
    coordinator = Coordinator(tmp_path / "state", tmp_path / "runs", require_ui_health=False)
    token = "test-session-token-long-enough-for-local-auth"
    server = ApplicationServer(coordinator, token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", token
    server.shutdown()
    server.server_close()
    coordinator.close()
    thread.join(timeout=2)


def call(api, path, payload=None, authorized=True, plot_mode=None):
    base, token = api
    headers = {"Content-Type": "application/json"}
    if authorized:
        headers["Authorization"] = "Bearer " + token
    if plot_mode:
        headers["X-LoadFrame-Plot"] = plot_mode
    request = Request(base + path, json.dumps(payload).encode() if payload is not None else None, headers)
    with urlopen(request, timeout=5) as response:
        return json.load(response)


def test_ui_can_omit_unused_plot_history_without_losing_latest_raw_data(api):
    import time
    call(api, '/api/v1/command', {'action': 'connect', 'mode': 'simulation'})
    deadline = time.monotonic() + 3
    while True:
        full = call(api, '/api/v1/state')['state']
        if full.get('plot'):
            break
        assert time.monotonic() < deadline
        time.sleep(.01)
    omitted = call(api, '/api/v1/state', plot_mode='none')['state']
    assert omitted['plot'] == [] and 'cell1_adc_raw' in omitted['latest']
    display = call(api, '/api/v1/state', plot_mode='display')['state']
    assert 'cell1_filtered_net_force_N' in display['plot'][0]
    assert 'cell1_adc_raw' not in display['plot'][0]
    assert 'cell1_adc_raw' in display['latest'] and 'cell1_adc_raw' in full['plot'][0]


def test_api_auth_and_static_traversal(api):
    with pytest.raises(HTTPError) as error:
        call(api, "/api/v1/state", authorized=False)
    assert error.value.code == 401
    with pytest.raises(HTTPError) as error:
        call(api, "/api/v1/command", {"action": "connect", "mode": "simulation"}, authorized=False)
    assert error.value.code == 401
    assert call(api, "/api/v1/state")["state"]["connection"]["connected"] is False
    with pytest.raises(HTTPError) as error:
        call(api, "/%2e%2e/pyproject.toml")
    assert error.value.code == 404


def test_api_state_controls_and_nonfinite_rejection(api):
    result = call(api, "/api/v1/command", {"action": "connect", "mode": "simulation"})
    assert result["state"]["connection"]["simulated"]
    assert result["state"]["capabilities"]["board"].startswith("SIMULATED")
    with pytest.raises(HTTPError) as error:
        call(api, "/api/v1/command", {"action": "reference", "axis": 1, "position_mm": float("nan")})
    assert error.value.code == 400
    with pytest.raises(HTTPError) as error:
        call(api, "/api/v1/command", {"action": "connect", "mode": "arbitrary"})
    assert error.value.code == 400
