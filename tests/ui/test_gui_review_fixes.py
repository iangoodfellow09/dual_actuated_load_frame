"""Operator regressions for the reviewed manual/setup/calibration workflows."""

import time

import pytest
expect = pytest.importorskip('playwright.sync_api').expect
from test_operator_ui import operator, wait_phase


def settle(page, predicate, timeout=5):
    """Wait for device state while allowing browser polling to keep running."""
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline
        page.wait_for_timeout(40)


def test_visible_draft_validation_and_named_presets(operator):
    """Invalid visible values cannot show Ready or start; presets only edit a draft."""
    page, coordinator, _ = operator
    accepted = coordinator.recipe.to_dict()
    page.locator('#axis-1-amplitude').fill('30')
    expect(page.locator('#start-test')).to_be_disabled()
    expect(page.locator('#draft-errors')).to_contain_text('travel must stay')
    assert 'invalid' in page.locator('#axis-1-amplitude').get_attribute('class')
    assert coordinator.recipe.to_dict() == accepted
    page.locator('#axis-1-amplitude').fill('0.2')
    page.locator('#axis-2-amplitude').fill('0.2')
    page.locator('.preset-tools > summary').click()
    page.locator('#preset-name').fill('Small alternating movement')
    page.locator('#save-preset').click()
    settle(page, lambda: page.locator('#recipe-presets option').count() == 2)
    page.locator('#axis-1-amplitude').fill('0.3')
    page.locator('#recipe-presets').select_option('Small alternating movement')
    page.locator('#load-preset').click()
    expect(page.locator('#confirm-action-dialog')).to_be_visible()
    page.locator('#confirm-action-accept').click()
    expect(page.locator('#axis-1-amplitude')).to_have_value('0.2')
    assert coordinator.device.status['state'] == 'DISARMED'
    assert coordinator.recipe.to_dict() == accepted


def test_manual_stop_connection_guards_and_invalid_setup_are_clear(operator):
    """Manual Stop works without a fault, and invalid setup cannot drop holding torque."""
    page, coordinator, _ = operator
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#jog-speed-1').fill('0.05')
    page.locator('#increment-1').fill('1')
    page.locator('.step-axis[data-axis="1"][data-direction="1"]').click()
    settle(page, lambda: coordinator.device.status['state'] == 'MANUAL')
    expect(page.locator('#position-stop')).to_be_enabled()
    expect(page.locator('#connect-device')).to_be_disabled()
    expect(page.locator('#machine-state')).to_contain_text('Manual positioning')
    page.locator('#position-stop').click()
    settle(page, lambda: coordinator.device.status['state'] == 'IDLE')
    assert coordinator.device.status['fault_mask'] == 0
    assert coordinator.device.status['enabled']
    before = dict(coordinator.device.status)
    page.get_by_role('button', name='Settings', exact=True).click()
    page.locator('#machine-1-min').fill('10')
    page.locator('#machine-1-max').fill('0')
    page.locator('#save-mechanics').click()
    expect(page.locator('#notice')).to_contain_text('minimum travel must be below maximum')
    assert coordinator.device.status['enabled'] == before['enabled']
    assert coordinator.device.status['reference_mask'] == before['reference_mask']
    page.locator('#machine-1-min').fill('-20')
    page.locator('#machine-1-max').fill('20')
    page.locator('#save-mechanics').click()
    expect(page.locator('#confirm-action-dialog')).to_be_visible()
    page.locator('#confirm-action-cancel').click()
    assert coordinator.device.status['enabled']
    page.locator('#save-mechanics').click()
    page.locator('#confirm-action-accept').click()
    settle(page, lambda: coordinator.device.status['reference_mask'] == 0)
    assert coordinator.device.status['enabled']
    assert coordinator.device.status['reference_mask'] == 0


def test_disconnect_requires_visible_stop_and_save(operator):
    """A moving session cannot be swapped with Connect; deliberate Disconnect finalizes it."""
    page, coordinator, _ = operator
    page.locator('#duration-value').fill('10')
    page.locator('#axis-1-amplitude').fill('0.2')
    page.locator('#axis-2-amplitude').fill('0.2')
    page.locator('#start-test').click()
    wait_phase(page, coordinator, {'Running'})
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#frame-connection > summary').click()
    expect(page.locator('#connect-device')).to_be_disabled()
    expect(page.locator('#device-mode')).to_be_disabled()
    page.locator('#disconnect-device').click()
    expect(page.locator('#confirm-action-dialog')).to_be_visible()
    page.locator('#confirm-action-cancel').click()
    assert coordinator.device.status['state'] == 'RUNNING'
    page.locator('#disconnect-device').click()
    page.locator('#confirm-action-accept').click()
    settle(page, lambda: coordinator.device is None, timeout=7)
    assert coordinator.logger.finalized
    assert coordinator.logger.manifest['status'] == 'complete'
    expect(page.locator('#connection-label')).to_contain_text('disconnected')


def test_calibration_point_correction_and_cancel_keep_active(operator):
    """Edit or exclude a draft point then cancel without replacing the active conversion."""
    page, coordinator, _ = operator
    active_id = coordinator.calibrations[0].calibration_id
    page.get_by_role('button', name='Settings', exact=True).click(); page.locator('#load-cell-settings > summary').click()
    page.locator('#cal-begin').click()
    assert coordinator.calibrations[0].calibration_id == active_id
    page.locator('#cal-unit').select_option('N')
    page.locator('#cal-load').fill('0')
    page.locator('#cal-window').fill('0.5')
    page.locator('#cal-capture').click()
    settle(page, lambda: coordinator.capture['status'] == 'complete')
    page.get_by_role('button', name='Edit load', exact=True).first.click()
    page.locator('#cal-point-force').fill('0.1')
    page.locator('#cal-point-reason').fill('Corrected reference load entry')
    page.locator('#cal-point-accept').click()
    settle(page, lambda: coordinator.calibration_drafts[0].points[0].force_N == .1)
    page.get_by_role('button', name='Exclude', exact=True).first.click()
    page.locator('#cal-point-reason').fill('Repeat this capture after settling')
    page.locator('#cal-point-accept').click()
    settle(page, lambda: not coordinator.calibration_drafts[0].points[0].included)
    assert coordinator.calibrations[0].calibration_id == active_id
    page.locator('#cal-cancel-draft').click()
    page.locator('#confirm-action-accept').click()
    settle(page, lambda: coordinator.calibration_drafts[0] is None)
    assert coordinator.calibrations[0].calibration_id == active_id
