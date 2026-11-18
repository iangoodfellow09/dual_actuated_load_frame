"""Selected historical runs own their plots, intervals, and derived images."""

import csv
import json
import os
from pathlib import Path
import shutil
import threading
import time

import pytest

playwright = pytest.importorskip("playwright.sync_api")
from loadframe.coordinator import Coordinator
from loadframe.service import ApplicationServer
from loadframe.recording import COLUMNS


def write_run(root, identity, count):
    """Make a closed recorded-run fixture, never a physical controller connection."""
    directory = root / identity
    directory.mkdir(parents=True)
    manifest = {"run_uuid": identity, "specimen": f"Saved {identity}", "created_utc": "2026-11-18T15:00:00Z",
                "sample_count": count, "status": "complete", "simulated": True,
                "termination_reason": "Programmed duration completed", "recipe": {"rate_hz": 100, "duration_s": count / 100},
                "parts": [{"file": "samples_0001.csv", "rows": count}]}
    (directory / "metadata.json").write_text(json.dumps(manifest))
    with (directory / "samples_0001.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, COLUMNS)
        writer.writeheader()
        for index in range(count):
            writer.writerow({"run_id": identity, "sample_seq": index + 1, "elapsed_s": index / 100,
                             "device_time_us": index * 10000, "quality_flags": 243,
                             "cell1_force_N": index % 30, "cell2_force_N": -(index % 25),
                             "cell1_net_force_N": index % 30, "cell2_net_force_N": -(index % 25),
                             "axis1_position_est_mm": index / 1000, "axis2_position_est_mm": -index / 1000})
    return directory


@pytest.fixture
def historical_ui(tmp_path):
    """Serve the actual frontend with two known historical sources and no device."""
    root = tmp_path / "runs"
    first, second = write_run(root, "run-a", 2000), write_run(root, "run-b", 600)
    coordinator = Coordinator(tmp_path / "state", root)
    token = "history-browser-only-test-session-token"
    server = ApplicationServer(coordinator, token)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    with playwright.sync_playwright() as runtime:
        executable = os.environ.get("LOADFRAME_CHROME") or shutil.which("google-chrome")
        if not executable:
            coordinator.close(); server.shutdown(); server.server_close()
            pytest.skip("An installed Chromium browser is required")
        browser = runtime.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1366, "height": 1000})
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(f"http://127.0.0.1:{server.server_address[1]}/?token=" + token)
        page.get_by_role("button", name="Results", exact=True).click()
        playwright.expect(page.locator(".run-entry")).to_have_count(2)
        try:
            yield page, coordinator, first, second
            assert not errors, errors
        finally:
            browser.close(); server.shutdown(); server.server_close(); coordinator.close()
            thread.join(timeout=2)


def test_historical_interval_distance_plot_and_selected_source_export(historical_ui):
    """Saved A supplies its plotted/exported interval even after live data changes."""
    page, coordinator, first, second = historical_ui
    page.get_by_role("button", name="Saved run-a", exact=False).click()
    playwright.expect(page.locator("#history-caption")).to_contain_text("2,000 selected scans")
    page.locator("#history-start").fill("1")
    page.locator("#history-end").fill("2")
    page.locator("#history-apply").click()
    playwright.expect(page.locator("#history-caption")).to_contain_text("101 selected scans")
    assert page.locator("#export-start").input_value() == "1"
    assert page.locator("#export-end").input_value() == "2"
    page.locator("#history-mode").select_option("force_distance")
    page.locator("#export-plot").click()
    playwright.expect(page.locator("#history-message")).to_contain_text("Selected-run plot saved")
    image = next(first.glob("plot_force_distance_*.png"))
    metadata = json.loads(image.with_suffix(".png.metadata.json").read_text())
    assert metadata["run_uuid"] == "run-a"
    assert metadata["start_s"] == 1 and metadata["end_s"] == 2
    assert not list(second.glob("*.png"))
    assert not coordinator.state()["connection"]["connected"]
    for width in (768, 390):
        page.set_viewport_size({"width": width, "height": 1000})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_late_old_plot_job_cannot_replace_the_new_selection(historical_ui, monkeypatch):
    """Consume stale results but bind current curves/export exclusively to selected B."""
    import loadframe.history as history
    original = history.read_run_data
    def delayed(directory, *args, **kwargs):
        if Path(directory).name == "run-a":
            time.sleep(.4)
        return original(directory, *args, **kwargs)
    monkeypatch.setattr(history, "read_run_data", delayed)
    page, _, first, second = historical_ui
    page.get_by_role("button", name="Saved run-a", exact=False).click()
    page.get_by_role("button", name="Saved run-b", exact=False).click()
    playwright.expect(page.locator("#history-caption")).to_contain_text("600 selected scans")
    page.wait_for_timeout(650)
    assert page.evaluate("window.LoadFrameHistory.getResult().run_uuid") == "run-b"
    page.locator("#export-plot").click()
    playwright.expect(page.locator("#history-message")).to_contain_text("Selected-run plot saved")
    assert not list(first.glob("*.png"))
    assert len(list(second.glob("*.png"))) == 1
