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
        playwright.expect(page.locator('#filter-info')).to_be_visible()
        playwright.expect(page.locator('#load-monitor-summary')).to_be_visible()
        playwright.expect(page.locator('#load-warning')).to_be_hidden()
        # Legacy waveform regressions choose their mode explicitly; new workflow
        # tests below select the specimen-relative behavior they exercise.
        page.get_by_role('button', name='2. Test setup', exact=True).click()
        page.locator('#test-control-mode').select_option('position_sine')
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


def capture_virtual_window(page, coordinator, button_id):
    """Retry only rejected read-only windows when the virtual clock misses a scan."""
    for attempt in range(3):
        previous = coordinator.capture
        page.locator(button_id).click()
        deadline = time.monotonic() + 5
        while coordinator.capture is previous or coordinator.capture.get('active') or coordinator.capture.get('status') == 'idle':
            assert time.monotonic() < deadline, coordinator.capture
            page.wait_for_timeout(50)
        if coordinator.capture.get('status') == 'complete':
            return
        gap = 'scan gap' in coordinator.capture.get('error', '')
        assert coordinator.device.simulated and gap and attempt < 2, coordinator.capture
        # This repeats an acquisition window at a fixed virtual load, never motion.
        page.wait_for_timeout(100)


def test_guided_displacement_and_separate_reference_cards(operator):
    page,c,_=operator
    page.get_by_role('button',name='2. Test setup',exact=True).click()
    page.locator('#test-control-mode').select_option('displacement_once')
    page.locator('#one-time-delay').fill('0')
    page.locator('#test-distance-1').fill('0.2')
    page.locator('#test-direction-2').select_option('down')
    page.locator('#test-distance-2').fill('0.2')
    page.locator('#test-ramp-1').fill('1')
    page.locator('#test-ramp-2').fill('1')
    page.locator('#duration-value').fill('2')
    playwright.expect(page.locator('#test-reference-cards')).to_contain_text('Specimen zero')
    playwright.expect(page.locator('#start-summary')).to_contain_text('attainable 0.2 mm')
    playwright.expect(page.locator('#start-test')).to_be_enabled()
    page.locator('#start-test').click()
    playwright.expect(page.locator('#confirm-action-title')).to_contain_text('Review and start')
    page.locator('#confirm-action-accept').click()
    wait_phase(page,c,{'Complete','Incomplete','Fault'},timeout=10)
    assert c.phase=='Complete',c.error
    assert c.logger.manifest['recipe']['control_mode']=='displacement_once'
    assert c.logger.manifest['test_setup']['axes'][0]['specimen_zero']['simulated']
    page.get_by_role('button',name='2. Test setup',exact=True).click()
    playwright.expect(page.locator('#readiness')).to_contain_text('return to specimen zero')
    playwright.expect(page.locator('#start-test')).to_be_disabled()


def test_load_cycle_targets_and_high_daq_profiles_are_explicit(operator):
    page,c,_=operator
    page.get_by_role('button',name='2. Test setup',exact=True).click()
    page.locator('#test-control-mode').select_option('force_cycle')
    playwright.expect(page.locator('#test-criterion-note')).to_contain_text('feedback runs on the Mega')
    page.locator('#test-force-low-1').fill('-10')
    page.locator('#test-force-high-1').fill('201')
    playwright.expect(page.locator('#draft-errors')).to_contain_text('between -200 and 200')
    page.locator('#test-force-high-1').fill('10')
    page.locator('#sample-rate').select_option('500')
    playwright.expect(page.locator('#acquisition-profile-note')).to_contain_text('500 scans/s per channel')
    playwright.expect(page.locator('#acquisition-profile-note')).to_contain_text('Experimental')
    assert page.locator('#sample-rate option').count()==4
    page.locator('#apply-acquisition-rate').click()
    playwright.expect(page.locator('#current-acquisition-rate')).to_contain_text('Live acquisition: 500 Hz')
    assert c.device.status['rate_hz']==500
    page.screenshot(path='/tmp/loadframe-guided-setup.png',full_page=True)


def test_nominal_defaults_signed_readings_and_global_untared_warning(operator):
    """Nominal loads warn in either direction even after tare and on other tabs."""
    from loadframe.loadcell_defaults import nominal_calibration
    page, c, _ = operator
    c.calibrations = [nominal_calibration(1), nominal_calibration(2)]
    c.device.set_load(1, 210)
    c.device.set_load(2, -210)
    playwright.expect(page.locator('#load-warning')).to_contain_text('OVER 200 lbf')
    playwright.expect(page.locator('#load-warning')).to_contain_text('tension')
    page.get_by_role('button', name='2. Test setup', exact=True).click()
    playwright.expect(page.locator('#position-force-lbf-1')).to_contain_text('compression · nominal')
    page.locator('.tare-cell[data-channel="1"]').click()
    playwright.expect(page.locator('#position-force-lbf-1')).to_contain_text('0.00 lbf')
    playwright.expect(page.locator('#load-warning')).to_contain_text('Load cell 1')
    page.get_by_role('button', name='Settings', exact=True).click(); page.locator('#load-cell-settings > summary').click()
    playwright.expect(page.locator('#cal-active')).to_contain_text('not independently verified')
    page.get_by_text('View nominal voltage / force reference table', exact=True).click()
    assert page.locator('#nominal-reference-rows tr').count() == 21
    playwright.expect(page.locator('#nominal-reference-rows tr').first).to_contain_text('−300'.replace('−', '-'))
    assert page.locator('#cal-save').is_disabled()
    page.locator('#cal-unit').select_option('lbf')
    page.locator('#cal-load').fill('-30')
    assert page.evaluate('referenceLoad().force_N') == pytest.approx(-133.446648457815)
    c.device.set_load(1, 0); c.device.set_load(2, 0)
    playwright.expect(page.locator('#load-warning')).to_be_hidden()


def test_filter_labels_raw_switch_and_calibration_evidence(operator):
    """Operators can identify filtered readings and locate original measurements."""
    page, c, tmp_path = operator
    playwright.expect(page.locator('#filter-label')).to_contain_text('FILTERED')
    playwright.expect(page.locator('#filter-description')).to_contain_text('samples_*.csv')
    page.locator('#force-signal-view').select_option('raw')
    playwright.expect(page.locator('#filter-label')).to_contain_text('RAW')
    page.locator('#force-signal-view').select_option('both')
    playwright.expect(page.locator('#force-view-explanation')).to_contain_text('dashed: raw')
    page.get_by_role('button', name='Settings', exact=True).click(); page.locator('#load-cell-settings > summary').click()
    page.locator('#cal-begin').click()
    page.locator('#cal-window').fill('0.5')
    page.locator('#cal-unit').select_option('N')
    page.locator('#cal-capture').click()
    deadline = time.monotonic() + 5
    while c.capture.get('status') not in {'complete', 'error'}:
        assert time.monotonic() < deadline, (c.capture, page.locator('#notice-message').inner_text())
        page.wait_for_timeout(50)
    assert c.capture['status'] == 'complete', c.capture
    path = Path(c.capture['data_path'])
    assert path.is_file() and path.with_suffix('.json').is_file()
    rows = list(csv.DictReader(path.open()))
    assert rows and all('raw_voltage_V' in row and 'averaged_voltage_V' in row for row in rows)
    playwright.expect(page.locator('#cal-data-path')).to_contain_text(str(path))
    playwright.expect(page.locator('#cal-stability')).to_contain_text('raw σ')
    assert c.calibration_drafts[0].points[0].filtering['raw_sample_times_us']


def test_clear_tares_and_restore_defaults_have_visible_state_and_backup(operator):
    page, c, _ = operator
    c.tares_N = [4, -5]
    page.get_by_role('button', name='Settings', exact=True).click(); page.locator('#load-cell-settings > summary').click()
    page.locator('#cal-clear-tares').click()
    playwright.expect(page.locator('#cal-conversion-summary')).to_contain_text('tare 0.000 lbf')
    assert c.tares_N == [0, 0]
    page.locator('#cal-reset-defaults').click()
    playwright.expect(page.locator('#confirm-action-dialog')).to_be_visible()
    page.locator('#confirm-action-accept').click()
    playwright.expect(page.locator('#cal-reset-backup')).to_contain_text('backed up')
    assert Path(c._last_calibration_reset_backup).is_file()
    assert not c.device.status['enabled'] and c.tares_N == [0, 0]
    assert page.locator('#force-signal-view').input_value() == 'filtered'


def test_preview_positioning_zero_and_electronic_stop(operator):
    """Preview edits never move; independent jog/zero/Stop All remain in one GUI."""
    page, coordinator, _ = operator
    page.locator("#sync-mode").select_option("in_phase")
    assert page.locator("#relative-phase").input_value() == "0"
    page.locator("#sync-mode").select_option("independent")
    assert page.locator("#axis-2-frequency").is_enabled()
    page.locator("#axis-1-center").fill("0.3")
    page.get_by_role("button", name="1. Prepare frame", exact=True).click()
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
    page.get_by_role("button", name="1. Prepare frame", exact=True).click()
    page.locator("#reset-fault").click()
    page.wait_for_timeout(200)
    assert coordinator.device.status["state"] in {"IDLE", "DISARMED"}


def test_both_calibration_wizards_run_csv_and_export(operator):
    """Calibrate both cells by applied weights, run, and export entirely via controls."""
    page, coordinator, _ = operator
    page.get_by_role("button", name="Settings", exact=True).click(); page.locator("#load-cell-settings > summary").click()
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
            capture_virtual_window(page, coordinator, '#cal-capture')
            assert coordinator.capture["status"] == "complete", coordinator.capture
        page.locator("#cal-fit").click()
        page.wait_for_timeout(150)
        page.locator("#cal-load").fill("75")
        page.locator("#sim-apply-load").click()
        page.wait_for_timeout(150)
        capture_virtual_window(page, coordinator, '#cal-verify')
        assert coordinator.capture["status"] == "complete", coordinator.capture
        page.locator("#cal-save").click()
        page.wait_for_timeout(150)
        assert coordinator.calibrations[channel - 1].calibration_id
    page.get_by_role("button", name="2. Test setup", exact=True).click()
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
    for label in ("2. Test setup", "1. Prepare frame", "Live test", "Results", "Settings"):
        page.get_by_role("button", name=label, exact=True).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (width, label)
