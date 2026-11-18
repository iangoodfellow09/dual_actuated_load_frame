"""Hardware-free fixtures for the complete operator workflow."""
from pathlib import Path
import time
import pytest
from loadframe.coordinator import Coordinator


def wait_for(predicate, timeout=5, interval=0.01):
    """Wait for an asynchronous state transition with a bounded diagnostic timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(interval)
    raise AssertionError("Expected asynchronous condition did not become true")


@pytest.fixture
def coordinator(tmp_path):
    """Provide an explicitly simulated controller with no physical serial ports opened."""
    value = Coordinator(tmp_path / "state", tmp_path / "runs", require_ui_health=False)
    value.command({"action": "connect", "mode": "simulation"})
    wait_for(lambda: value.latest is not None)
    yield value
    value.close()
