"""Connection controls stay stable while polling and long handshakes are active."""

import time

import pytest
expect = pytest.importorskip('playwright.sync_api').expect
from test_operator_ui import operator


def test_notifications_do_not_move_tabs_or_buttons(operator):
    page, _, _ = operator
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#frame-connection > summary').click()
    before = page.locator('#connect-device').bounding_box()
    tabs = page.locator('.tabs').bounding_box()
    page.evaluate("window.LoadFrameAPI.note('Inspect the connection settings.', true)")
    expect(page.locator('#notice')).to_be_visible()
    assert page.locator('.tabs').bounding_box() == tabs
    assert page.locator('#connect-device').bounding_box() == before
    page.get_by_role('button', name='Dismiss notification').click()
    expect(page.locator('#notice')).to_be_hidden()
    assert page.locator('#connect-device').bounding_box() == before


def test_load_warning_does_not_shift_controls_while_the_operator_clicks(operator):
    page,c,_=operator
    page.get_by_role('button',name='1. Prepare frame',exact=True).click()
    page.locator('#frame-connection > summary').click()
    tabs=page.locator('.tabs').bounding_box()
    button=page.locator('#connect-device').bounding_box()
    c.device.set_load(1,1000)
    expect(page.locator('#load-warning')).to_be_visible()
    assert page.locator('.tabs').bounding_box()==tabs
    assert page.locator('#connect-device').bounding_box()==button
    c.device.set_load(1,0)
    expect(page.locator('#load-warning')).to_be_hidden()
    assert page.locator('.tabs').bounding_box()==tabs


def test_one_connect_click_survives_slow_handshake_and_repeated_clicks(operator, monkeypatch):
    page, coordinator, _ = operator
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#frame-connection > summary').click()
    page.locator('#disconnect-device').click()
    expect(page.locator('#connection-label')).to_contain_text('disconnected')
    calls = []
    original = coordinator.command
    def delayed(request):
        if request.get('action') == 'connect':
            assert request.get('mode') == 'simulation'
            calls.append(request)
            time.sleep(.5)
        return original(request)
    monkeypatch.setattr(coordinator, 'command', delayed)
    page.evaluate("document.getElementById('connect-device').click(); document.getElementById('connect-device').click()")
    expect(page.locator('#connect-device')).to_have_text('Connecting…')
    expect(page.locator('#connect-device')).to_be_disabled()
    expect(page.locator('#device-mode')).to_be_disabled()
    expect(page.locator('#serial-port')).to_be_disabled()
    expect(page.locator('#connection-label')).to_contain_text('Connecting')
    expect(page.locator('#connection-label')).to_contain_text('SIMULATION')
    assert len(calls) == 1


def test_mega_port_is_preferred_and_open_select_options_are_stable(operator, monkeypatch):
    page, _, _ = operator
    ports = [
        {'port': '/dev/fakeMega', 'description': 'Arduino Mega 2560', 'label': 'Arduino Mega 2560 · /dev/fakeMega', 'known_arduino': True, 'preferred': True, 'usb': True},
        {'port': '/dev/fakeAdapter', 'description': 'USB serial adapter', 'usb': True},
        {'port': '/dev/fakeLegacy', 'description': 'n/a', 'usb': False},
    ]
    monkeypatch.setattr('loadframe.coordinator.serial_ports', lambda: list(ports))
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    page.locator('#frame-connection > summary').click()
    page.locator('#disconnect-device').click()
    expect(page.locator('#connection-label')).to_contain_text('disconnected')
    page.locator('#device-mode').select_option('serial')
    expect(page.locator('#serial-port')).to_have_value('/dev/fakeMega')
    expect(page.locator('#serial-port option')).to_have_count(3)
    page.locator('#show-other-ports').check()
    expect(page.locator('#serial-port option')).to_have_count(4)
    page.locator('#serial-port').select_option('/dev/fakeLegacy')
    page.locator('#show-other-ports').uncheck()
    expect(page.locator('#serial-port')).to_have_value('/dev/fakeLegacy')
    page.locator('#serial-port').focus()
    page.evaluate("window.portNodeBefore = document.getElementById('serial-port').firstChild")
    ports.append({'port': '/dev/fakeNewUSB', 'description': 'Another adapter', 'usb': True})
    page.wait_for_timeout(350)
    assert page.evaluate("window.portNodeBefore === document.getElementById('serial-port').firstChild")
    page.locator('#page-position h1').click()
    expect(page.locator('#serial-port option[value="/dev/fakeNewUSB"]')).to_have_count(1)
    expect(page.locator('#serial-port')).to_have_value('/dev/fakeLegacy')


def test_positioning_explains_calibration_and_fault_blocks(operator):
    page, coordinator, _ = operator
    coordinator.calibrations[1] = None
    page.get_by_role('button', name='1. Prepare frame', exact=True).click()
    expect(page.locator('#position-readiness')).to_contain_text('calibrations')
    for selector in ('.step-axis[data-axis="1"][data-direction="1"]', '.jog[data-axis="1"][data-direction="1"]'):
        expect(page.locator(selector)).to_be_disabled()
    page.locator('#stop-all').click()
    page.locator('#close-stop-dialog').click()
    expect(page.locator('#position-readiness')).to_contain_text('Electronic Stop All')
    expect(page.locator('.step-axis[data-axis="2"][data-direction="-1"]')).to_be_disabled()
    assert coordinator.device.status['position1_steps'] == 0
    assert coordinator.device.status['position2_steps'] == 0
