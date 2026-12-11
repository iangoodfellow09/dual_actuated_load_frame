"""Daily workflow stays clear while live plotting and recording remain intact."""
import pytest
from test_operator_ui import operator, wait_phase
from loadframe.loadcell_defaults import nominal_calibration

expect = pytest.importorskip('playwright.sync_api').expect


def test_controls_are_grouped_by_their_effect_and_live_view_is_preserved(operator):
    page, c, _ = operator
    assert page.locator('.tabs .tab').count() == 5
    assert page.locator('#page-position .tare-cell').count() == 0
    assert page.locator('#page-test .tare-cell').count() == 2
    assert page.locator('#page-position #test-reference-cards').count() == 1
    assert page.locator('#page-settings #load-cell-settings #cal-channel').count() == 1
    assert page.locator('#page-run #live-force-chart').count() == 1
    assert page.locator('#page-run #live-position-chart').count() == 1
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    expect(page.locator('#holding-status')).to_contain_text('Holding released')
    page.locator('#hold-motors').click()
    expect(page.locator('#holding-status')).to_contain_text('holding enabled')
    page.locator('#release-holding').click()
    expect(page.locator('#confirm-action-message')).to_contain_text('Mechanically support BOTH')
    page.locator('#confirm-action-cancel').click()
    assert c.device.status['enabled']
    page.screenshot(path='/tmp/loadframe-clean-prepare.png', full_page=True)
    page.locator('#prepare-next').click()
    expect(page.locator('#position-loads')).to_be_visible()
    page.get_by_role('button', name='Live test', exact=True).click()
    expect(page.locator('#live-force-chart')).to_be_visible()


def test_default_calibration_and_changed_specimen_zero_validate_displayed_draft(operator):
    import time
    page, c, _ = operator
    c.calibrations = [nominal_calibration(i, simulated=True) for i in (1, 2)]
    c.command({'action': 'move', 'axis': 1, 'delta_mm': .1, 'speed_mm_s': .5})
    deadline = time.monotonic() + 3
    while c.device.status['state'] != 'IDLE':
        assert time.monotonic() < deadline
        page.wait_for_timeout(25)
    c.command({'action': 'specimen_zero', 'axis': 1, 'confirmed': True, 'contact_confirmed': True})
    page.locator('#test-control-mode').select_option('displacement_once')
    page.locator('#duration-value').fill('2')
    for n in (1, 2):
        page.locator(f'#test-distance-{n}').fill('.1')
        page.locator(f'#test-ramp-{n}').fill('1')
    expect(page.locator('#start-test')).to_be_enabled()
    expect(page.locator('#start-summary')).to_contain_text('nominal / unverified')
    page.screenshot(path='/tmp/loadframe-clean-test.png', full_page=True)
    page.locator('#start-test').click()
    expect(page.locator('#confirm-action-title')).to_contain_text('Review and start')
    page.locator('#confirm-action-accept').click()
    wait_phase(page, c, {'Complete', 'Incomplete', 'Fault'}, timeout=10)
    assert c.phase == 'Complete', c.error


def test_stationary_500_hz_has_a_clear_motion_limit_before_start(operator):
    page, c, _ = operator
    c.device.capabilities['maximum_motion_rate_hz'] = 250
    page.locator('#sample-rate').select_option('500')
    expect(page.locator('#start-test')).to_be_disabled()
    expect(page.locator('#start-blockers')).to_contain_text('250 Hz or lower')
    page.locator('#apply-acquisition-rate').click()
    expect(page.locator('#current-acquisition-rate')).to_contain_text('Live acquisition: 500 Hz')
    assert not c.device.status['enabled']
    page.locator('#sample-rate').select_option('250')
    expect(page.locator('#start-test')).to_be_enabled()
