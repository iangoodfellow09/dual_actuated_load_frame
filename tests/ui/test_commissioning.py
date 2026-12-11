"""Commissioning shows missing references/protection without misleading live values."""

import pytest
expect = pytest.importorskip('playwright.sync_api').expect
from test_operator_ui import operator
from loadframe.protocol import MachineState
from loadframe.device import SimulatedDevice


def test_manual_step_controls_require_warning_and_exit_preserves_holding(operator):
    page, coordinator, _ = operator
    coordinator.calibrations = [None, None]
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#position-mode-steps').click()
    page.locator('#manual-enable').click()
    expect(page.locator('#confirm-action-message')).to_contain_text('damage the actuators')
    assert not coordinator.device.status['enabled']
    page.locator('#confirm-action-accept').click()
    expect(page.locator('#unloaded-banner')).to_be_visible()
    expect(page.locator('.jog').first).to_be_disabled()
    page.locator('#manual-amount-1').fill('2')
    plus = page.locator('.manual-step[data-axis="1"][data-direction="1"]')
    expect(plus).to_have_text('Step Out')
    plus.click()
    expect(page.locator('#manual-position-1')).to_have_text('2.00', timeout=10000)
    expect(plus).to_be_enabled()
    expect(page.locator('#position-1')).to_have_text('—')
    assert coordinator.calibrations == [None, None]
    page.locator('#manual-enable').click()
    expect(page.locator('#unloaded-banner')).to_be_hidden()
    assert coordinator.device.status['enabled']
    assert coordinator.device.status['reference_mask'] == 0


def test_hardware_mode_is_shown_when_connection_is_established_outside_the_page(operator, monkeypatch):
    page, coordinator, _ = operator
    coordinator.command({'action': 'disconnect'})
    def virtual_hardware(port, callback):
        device = SimulatedDevice(callback)
        device.simulated = False
        device.port = port
        return device
    monkeypatch.setattr('loadframe.coordinator.SerialDevice', virtual_hardware)
    monkeypatch.setattr('loadframe.coordinator.serial_ports', lambda: [{'port': 'VIRTUAL_REVIEW_ONLY', 'usb': True}])
    coordinator.command({'action': 'connect', 'mode': 'serial', 'port': 'VIRTUAL_REVIEW_ONLY'})
    expect(page.locator('#connection-label')).to_contain_text('VIRTUAL_REVIEW_ONLY')
    expect(page.locator('#device-mode')).to_have_value('serial')
    assert not coordinator.device.status['enabled']


def test_unreferenced_controller_counter_is_not_a_physical_zero(operator):
    page, coordinator, _ = operator
    with coordinator.device._lock:
        coordinator.device._reference_mask = 0
        coordinator.device._update_status()
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    expect(page.locator('#position-1')).to_have_text('—')
    expect(page.locator('#position-reference-1')).to_contain_text('Not referenced')
    expect(page.locator('#position-reference-1')).to_contain_text('counter 0 steps')
    expect(page.locator('.step-axis').first).to_be_disabled()
    assert coordinator.device.status['position1_steps'] == 0


def test_no_limit_contacts_and_open_nc_stop_are_explained(operator, monkeypatch):
    page, coordinator, _ = operator
    device = coordinator.device
    original_status = device._update_status
    def status():
        original_status()
        device.status['interlock_active_mask'] = 1
    with device._lock:
        device._fault = 1
        device._state = MachineState.FAULT
        monkeypatch.setattr(device, '_update_status', status)
        status()
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.evaluate("document.getElementById('frame-connection').open = true")
    expect(page.locator('#interlocks')).to_contain_text('D22 · NC: open / tripped')
    expect(page.locator('#interlocks')).to_contain_text('D23 · NO: open / not triggered')
    expect(page.locator('#reset-fault')).to_be_disabled()
    expect(page.locator('#reset-fault')).to_have_attribute('title', 'D22 is still open. Install/check the normally closed emergency-stop circuit before Reset.')
    assert not device.status['enabled']


def test_external_power_stop_is_neutral_and_gui_stop_all_remains_effective(operator):
    page, coordinator, _ = operator
    coordinator.device.capabilities.update(emergency_stop_monitored=False, emergency_stop_contact_type='external_power_cutoff')
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.evaluate("document.getElementById('frame-connection').open = true")
    expect(page.locator('#interlocks .neutral')).to_contain_text('not monitored by Arduino')
    expect(page.locator('#interlocks')).not_to_contain_text('D22 · NC: closed / healthy')
    page.locator('#stop-all').click()
    expect(page.locator('#stop-dialog')).to_be_visible()
    assert coordinator.device.status['fault_mask'] & 2048
    assert not coordinator.device.status['enabled']


def test_lost_application_link_disables_motion_and_recovers(operator):
    page, coordinator, _ = operator
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    expect(page.locator('.jog').first).to_be_enabled()
    page.route('**/api/v1/state', lambda route: route.abort())
    expect(page.locator('#connection-label')).to_contain_text('Application connection lost')
    expect(page.locator('.jog').first).to_be_disabled()
    expect(page.locator('.step-axis').first).to_be_disabled()
    expect(page.locator('#zero-both')).to_be_disabled()
    expect(page.locator('#position-1')).to_have_text('—')
    expect(page.locator('#position-readiness')).to_contain_text('Application connection lost')
    expect(page.locator('#stop-all')).to_be_enabled()
    assert not coordinator.device.status['enabled']
    page.unroute('**/api/v1/state')
    expect(page.locator('#connection-label')).to_contain_text('SIMULATION')
    expect(page.locator('.jog').first).to_be_enabled()
