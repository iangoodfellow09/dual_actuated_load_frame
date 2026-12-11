"""Portable launcher ownership and same-frame settings migration, no real hardware."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import sys
from unittest.mock import patch
import shlex

import pytest
from test_launcher import load_launcher

ROOT = Path(__file__).resolve().parents[2]


def installer_module():
    spec = importlib.util.spec_from_file_location('linux_installer', ROOT / 'scripts/install_linux.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


def test_browser_uses_a_private_bootstrap_and_no_existing_browser_profile(tmp_path):
    launcher = load_launcher()
    browser = tmp_path / 'google-chrome'; browser.write_text('#!/bin/sh\nexit 0\n'); browser.chmod(0o755)
    secret = 'test-private-bootstrap-secret'
    command, profile = launcher.browser_command('http://127.0.0.1:12345/?token='+secret, tmp_path, str(browser), 9225)
    assert secret not in '\n'.join(command)
    assert '--app='+(profile/'start.html').as_uri() in command
    assert secret in (profile/'start.html').read_text()
    assert profile.stat().st_mode & 0o777 == 0o700
    assert (profile/'start.html').stat().st_mode & 0o777 == 0o600
    assert '--disable-background-timer-throttling' in command
    other, second = launcher.browser_command('http://127.0.0.1:54321/', tmp_path, str(browser))
    assert second != profile and not any('remote-debugging-port' in arg for arg in other)


def test_snapshot_rebases_calibration_paths_and_preserves_an_existing_setup(tmp_path):
    install = installer_module(); source = tmp_path/'snapshot'; source.mkdir()
    (source/'calibration').mkdir(); (source/'calibration/cell.json').write_text('{"channel":1}')
    (source/'active_calibrations.json').write_text(json.dumps({'serial':['calibration/cell.json',None]}))
    (source/'machine.json').write_text('{"axes":[]}')
    (source/'startup.log').write_text('not part of a machine setup')
    destination = tmp_path/'another account'/'settings'
    assert install.restore_frame_settings(source,destination)
    active=json.loads((destination/'active_calibrations.json').read_text())
    assert active['serial'][0] == str(destination/'calibration/cell.json')
    assert not (destination/'startup.log').exists()
    assert not (destination/'token').exists()
    (destination/'machine.json').write_text('existing recipient setup')
    assert not install.restore_frame_settings(source,destination)
    assert (destination/'machine.json').read_text() == 'existing recipient setup'


def test_invalid_calibration_snapshot_does_not_create_recipient_settings(tmp_path):
    install=installer_module();source=tmp_path/'snapshot';source.mkdir()
    (source/'active_calibrations.json').write_text(json.dumps({'serial':['../../unrelated.json',None]}))
    destination=tmp_path/'settings'
    with pytest.raises(RuntimeError,match='bundled calibration'):
        install.restore_frame_settings(source,destination)
    assert not destination.exists()


def test_portable_shortcut_quotes_install_paths_and_selects_browser_mode(tmp_path, monkeypatch):
    spec=importlib.util.spec_from_file_location('desktop_installer',ROOT/'scripts/install_desktop.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    desktop_user=tmp_path/'recipient account';desktop_user.mkdir()
    monkeypatch.setenv('XDG_DATA_HOME',str(tmp_path/'app menu'))
    monkeypatch.setattr(sys,'argv',['install_desktop.py','--browser'])
    monkeypatch.setattr(module.shutil,'which',lambda _:None)
    with patch.object(Path,'home',return_value=desktop_user):
        module.main()
    shortcut=desktop_user/'Desktop/Load Frame.desktop';contents=shortcut.read_text()
    arguments=shlex.split(next(line[5:] for line in contents.splitlines() if line.startswith('Exec=')))
    assert arguments == [sys.executable,str(ROOT/'scripts/launch_load_frame.py'),'--browser']
    assert 'Terminal=false' in contents and shortcut.stat().st_mode & 0o111


def test_closing_owned_browser_stops_the_service_without_touching_hardware(tmp_path):
    # A deterministic browser stand-in checks the exact launch/close lifecycle.
    browser=tmp_path/'google-chrome'
    browser.write_text('#!'+sys.executable+'\n'+r'''
import html,json,os,pathlib,re,sys,urllib.request,urllib.parse
assert 'GSETTINGS_SCHEMA_DIR' not in os.environ
arg=next(x.split('=',1)[1] for x in sys.argv if x.startswith('--app='))
page=pathlib.Path(urllib.parse.unquote(urllib.parse.urlsplit(arg).path)).read_text()
url=html.unescape(re.search(r'content="0;url=([^"]+)"',page).group(1))
parsed=urllib.parse.urlsplit(url); token=urllib.parse.parse_qs(parsed.query)['token'][0]
base=urllib.parse.urlunsplit((parsed.scheme,parsed.netloc,'','',''))
request=urllib.request.Request(base+'/api/v1/state',headers={'Authorization':'Bearer '+token})
state=json.load(urllib.request.urlopen(request))['state']
assert not state['connection']['connected']
''');browser.chmod(0o755)
    runtime=tmp_path/'runtime'; state=tmp_path/'state'; original=(ROOT/'labview/bootstrap.html').read_bytes() if (ROOT/'labview/bootstrap.html').exists() else None
    process=subprocess.Popen([sys.executable,str(ROOT/'scripts/launch_load_frame.py'),'--browser',
        '--browser-executable',str(browser),'--runtime-dir',str(runtime),'--state-dir',str(state)],
        env={**os.environ,'DISPLAY':'','GSETTINGS_SCHEMA_DIR':'/snap/editor/schemas'},
        stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    output,error=process.communicate(timeout=20)
    assert process.returncode==0,error.decode()
    assert not (runtime/'service.json').exists() and not (runtime/'token').exists()
    assert not list(runtime.glob('browser-*'))
    current=(ROOT/'labview/bootstrap.html').read_bytes() if (ROOT/'labview/bootstrap.html').exists() else None
    assert current==original
