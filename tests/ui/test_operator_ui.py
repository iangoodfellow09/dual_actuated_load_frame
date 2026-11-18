"""Browser integration of the same local UI embedded by the LabVIEW front panel."""

from pathlib import Path
import csv
import json
import os
import shutil
import threading
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")
from loadframe.coordinator import Coordinator
from loadframe.service import ApplicationServer


@pytest.fixture
def operator(tmp_path):
    """Run a private authenticated local service with no physical device selection."""
    coordinator = Coordinator(tmp_path / "state", tmp_path / "runs")
    token = "ui-test-session-token-only-virtual-inputs"
    server = ApplicationServer(coordinator, token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    with playwright.sync_playwright() as runtime:
        executable = os.environ.get("LOADFRAME_CHROME") or shutil.which("google-chrome")
        if not executable:
            coordinator.close()
            server.shutdown()
            server.server_close()
            pytest.skip("Set LOADFRAME_CHROME to an installed Chromium browser")
        browser = runtime.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1366, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        url = f"http://127.0.0.1:{server.server_address[1]}/"
        page.goto(url + "?token=" + token)
        page.locator("#connect-device").click()
        playwright.expect(page.locator("#connection-label")).to_contain_text("SIMULATION")
        try:
            yield page, coordinator, tmp_path
            assert not errors, errors
        finally:
            browser.close()
            server.shutdown()
            server.server_close()
            coordinator.close()
            thread.join(timeout=2)


def wait_phase(page, coordinator, phases, timeout=8):
    """Wait without blocking browser UI polling/health-lease updates."""
    deadline = time.monotonic() + timeout
    while coordinator.phase not in phases:
        assert time.monotonic() < deadline, coordinator.state(False)
        page.wait_for_timeout(50)


def test_preview_positioning_zero_and_electronic_stop(operator):
    """Preview edits never move; independent jog/zero/Stop All remain in one GUI."""
    page, coordinator, _ = operator
    page.locator("#sync-mode").select_option("in_phase")
    assert page.locator("#relative-phase").input_value() == "0"
    page.locator("#sync-mode").select_option("independent")
    assert page.locator("#axis-2-frequency").is_enabled()
    page.locator("#axis-1-center").fill("0.3")
    page.get_by_role("button", name="Position actuators", exact=True).click()
    button = page.locator('.jog[data-axis="1"][data-direction="1"]')
    button.dispatch_event("pointerdown", {"pointerId": 1, "button": 0})
    page.wait_for_timeout(450)
    button.dispatch_event("pointerup", {"pointerId": 1, "button": 0})
    page.wait_for_timeout(350)
    assert coordinator.device.status["position1_steps"] > 0
    assert coordinator.device.status["position2_steps"] == 0
    physical_center = .3
    page.locator('.zero-axis[data-axis="1"]').click()
    page.wait_for_timeout(200)
    displayed_center = float(page.locator("#axis-1-center").input_value())
    assert abs(displayed_center + coordinator.zeros_steps[0] / coordinator.configs[0].steps_per_mm - physical_center) < 1e-7
    page.locator("#stop-all").click()
    playwright.expect(page.locator("#stop-dialog")).to_be_visible()
    assert coordinator.device.status["state"] == "FAULT"
    page.locator("#close-stop-dialog").click()
    page.get_by_role("button", name="Machine setup", exact=True).click()
    page.locator("#reset-fault").click()
    page.wait_for_timeout(200)
    assert coordinator.device.status["state"] in {"IDLE", "DISARMED"}


def test_both_calibration_wizards_run_csv_and_export(operator):
    """Calibrate both cells by applied weights, run, and export entirely via controls."""
    page, coordinator, _ = operator
    page.get_by_role("button", name="Calibrate load cells", exact=True).click()
    for channel in (1, 2):
        page.locator("#cal-channel").select_option(str(channel))
        page.locator("#cal-sensor").fill(f"SIMULATED FUTEK {channel}")
        page.locator("#cal-begin").click()
        page.locator("#cal-unit").select_option("N")
        page.locator("#cal-window").fill("0.5")
        for load in (0, 50, 100):
            page.locator("#cal-load").fill(str(load))
            page.locator("#sim-apply-load").click()
            page.wait_for_timeout(150)
            page.locator("#cal-capture").click()
            page.wait_for_timeout(700)
            assert coordinator.capture["status"] == "complete", coordinator.capture
        page.locator("#cal-fit").click()
        page.wait_for_timeout(150)
        page.locator("#cal-load").fill("75")
        page.locator("#sim-apply-load").click()
        page.wait_for_timeout(150)
        page.locator("#cal-verify").click()
        page.wait_for_timeout(700)
        assert coordinator.capture["status"] == "complete", coordinator.capture
        page.locator("#cal-save").click()
        page.wait_for_timeout(150)
        assert coordinator.calibrations[channel - 1].calibration_id
    page.get_by_role("button", name="Test setup", exact=True).click()
    page.locator("#specimen").fill("GUI calibration and CSV acceptance")
    page.locator("#duration-value").fill("2")
    page.locator("#axis-1-amplitude").fill("0.2")
    page.locator("#axis-2-amplitude").fill("0.2")
    page.locator("#start-test").click()
    wait_phase(page, coordinator, {"Running"})
    wait_phase(page, coordinator, {"Complete", "Incomplete", "Fault"})
    assert coordinator.phase == "Complete", coordinator.state(False)
    directory = coordinator.logger.directory
    manifest = json.loads((directory / "metadata.json").read_text())
    assert manifest["status"] == "complete"
    assert coordinator.logger.rows >= 200
    page.get_by_role("button", name="Results", exact=True).click()
    page.locator(".run-entry").first.click()
    page.locator("#export-csv").click()
    playwright.expect(page.locator("#export-status")).to_contain_text("CSV export saved", timeout=5000)
    assert list(directory.glob("export_*.csv"))
    originals = set(directory.glob("export_*.csv"))
    page.locator("#export-channels").select_option("raw")
    page.locator("#export-start").fill("0.2")
    page.locator("#export-end").fill("1.5")
    page.locator("#export-resolution").select_option("10")
    page.locator("#export-csv").click()
    deadline = time.monotonic() + 5
    while not (set(directory.glob("export_*.csv")) - originals):
        assert time.monotonic() < deadline
        page.wait_for_timeout(50)
    playwright.expect(page.locator("#export-status")).to_contain_text("CSV export saved", timeout=5000)
    derived = next(iter(set(directory.glob("export_*.csv")) - originals))
    with derived.open(newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        assert "cell1_adc_raw" in reader.fieldnames
        assert "cell1_force_N" not in reader.fieldnames
    assert 1 <= len(rows) <= 15
    assert all(.2 <= float(row["elapsed_s"]) <= 1.5 for row in rows)
    assert coordinator.logger.rows >= 200


@pytest.mark.parametrize("width", [1366, 768, 390])
def test_layout_has_no_horizontal_overflow(operator, width):
    """All primary operator views remain reachable at narrow and desktop widths."""
    page, _, _ = operator
    page.set_viewport_size({"width": width, "height": 1000})
    for label in ("Test setup", "Position actuators", "Calibrate load cells", "Live test", "Results", "Machine setup"):
        page.get_by_role("button", name=label, exact=True).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, label)
