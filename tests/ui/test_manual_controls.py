"""Warning, hold-to-jog, variable steps, and focus/stop behavior in the operator GUI."""
import time
import pytest
expect = pytest.importorskip('playwright.sync_api').expect
from test_operator_ui import operator


def open_manual(page):
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#position-mode-steps').click()


def enable(page):
    page.locator('#manual-enable').click()
    expect(page.locator('#confirm-action-dialog')).to_be_visible()
    page.locator('#confirm-action-accept').click()
    expect(page.locator('#manual-session-state')).to_contain_text('Motors enabled')
    expect(page.locator('.manual-step').first).to_be_enabled()


def settle(page, predicate):
    deadline = time.monotonic() + 5
    while not predicate():
        assert time.monotonic() < deadline
        page.wait_for_timeout(30)


def test_warning_cancel_does_not_change_controller(operator):
    page, c, _ = operator
    open_manual(page)
    before = dict(c.device.status)
    page.locator('#manual-enable').click()
    expect(page.locator('#confirm-action-message')).to_contain_text('physical travel limits are not verified')
    page.locator('#confirm-action-cancel').click()
    assert not c.manual_control.mode
    assert c.device.status['enabled'] == before['enabled']
    assert c.device.status['reference_mask'] == before['reference_mask']
    expect(page.locator('.manual-jog').first).to_be_disabled()


def test_speed_step_amount_and_release_to_stop(operator):
    page, c, directory = operator
    c.calibrations = [None, None]
    open_manual(page); enable(page)
    page.screenshot(path=str(directory / 'manual-controls.png'), full_page=True)
    expect(page.locator('.manual-speed[data-axis="1"][data-speed="slow"]')).to_have_attribute('aria-pressed', 'true')
    page.locator('.manual-speed[data-axis="1"][data-speed="medium"]').click()
    page.locator('#manual-amount-1').fill('7')
    expect(page.locator('#manual-amount-note-1')).to_contain_text('56 STEP pulses')
    page.locator('.manual-step[data-axis="1"][data-direction="1"]').click()
    expect(page.locator('#manual-position-1')).to_have_text('7.00')
    settle(page, lambda: c.manual_control.motion is None)
    assert c.device.status['position1_steps'] == 56
    button = page.locator('.manual-jog[data-axis="2"][data-direction="-1"]')
    box = button.bounding_box(); page.mouse.move(box['x'] + box['width']/2, box['y'] + box['height']/2)
    page.mouse.down(); page.wait_for_timeout(350); page.mouse.up()
    settle(page, lambda: c.manual_control.motion is None and c.device.status['state'] == 'IDLE')
    before = c.device.status['position2_steps']; page.wait_for_timeout(300)
    assert c.device.status['position2_steps'] == before and before < 0
    assert c.device.status['position1_steps'] == 56
    assert c.calibrations == [None, None] and c.device.status['enabled']


def test_leaving_position_stops_long_step_and_retains_controls(operator):
    page, c, _ = operator
    open_manual(page); enable(page)
    page.locator('#manual-amount-1').fill('1000')
    page.locator('.manual-step[data-axis="1"][data-direction="1"]').click()
    settle(page, lambda: c.device.status['state'] == 'MANUAL')
    page.get_by_role('button', name='2. Test setup', exact=True).click()
    settle(page, lambda: c.manual_control.motion is None and c.device.status['state'] == 'IDLE')
    assert c.manual_control.mode and c.device.status['enabled']
    assert c.device.status['position1_steps'] < 8000
    open_manual(page)
    expect(page.locator('.manual-step').first).to_be_enabled()


def test_lost_application_link_disables_new_manual_controls(operator):
    page, c, _ = operator
    open_manual(page); enable(page)
    page.route('**/api/v1/state', lambda route: route.abort())
    expect(page.locator('#connection-label')).to_contain_text('Application connection lost')
    expect(page.locator('.manual-step').first).to_be_disabled()
    expect(page.locator('.manual-jog').first).to_be_disabled()
    expect(page.locator('#stop-all')).to_be_enabled()


def test_higher_speed_choices_keep_slow_default_and_do_not_start_movement(operator):
    page, c, directory = operator
    open_manual(page); enable(page)
    expect(page.locator('.manual-speed[data-axis="1"]:visible')).to_have_count(8)
    expect(page.locator('.manual-speed[data-axis="1"][data-speed="slow"]')).to_have_attribute('aria-pressed', 'true')
    page.locator('.manual-speed[data-axis="1"][data-speed="rate625"]').click()
    expect(page.locator('#manual-amount-note-1')).to_contain_text('625 steps/s')
    expect(page.locator('.manual-speed[data-axis="2"][data-speed="slow"]')).to_have_attribute('aria-pressed', 'true')
    assert c.device.status['position1_steps'] == c.device.status['position2_steps'] == 0
    assert c.manual_control.motion is None
    page.screenshot(path=str(directory / 'manual-speeds-625.png'), full_page=True)


def test_full_step_and_acceleration_controls_match_warning_and_pulse_amount(operator):
    page, c, directory = operator
    open_manual(page)
    page.locator('#manual-profile-summary').click()
    page.locator('#manual-resolution').select_option('1')
    page.locator('#manual-acceleration').fill('5000')
    expect(page.locator('.manual-speed[data-axis="1"]:visible')).to_have_count(12)
    page.locator('#manual-enable').click()
    expect(page.locator('#confirm-action-message')).to_contain_text('full-step (SW5–SW8 all ON)')
    expect(page.locator('#confirm-action-message')).to_contain_text('5,000 full steps/s')
    page.locator('#confirm-action-accept').click()
    expect(page.locator('#manual-session-state')).to_contain_text('Motors enabled')
    page.locator('.manual-speed[data-axis="1"][data-speed="rate5000"]').click()
    expect(page.locator('#manual-amount-note-1')).to_contain_text('40 STEP pulses')
    expect(page.locator('#manual-amount-note-1')).to_contain_text('5000 steps/s')
    assert c.device.status['position1_steps'] == c.device.status['position2_steps'] == 0
    assert c.manual_control.snapshot()['microsteps'] == 1
    expect(page.locator('#manual-resolution')).to_be_disabled()
    expect(page.locator('#manual-acceleration')).to_be_disabled()
    page.locator('#manual-profile-summary').click()
    page.screenshot(path=str(directory / 'manual-full-step-5000.png'), full_page=True)
