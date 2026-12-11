/* Local operator interface hosted inside the native LabVIEW front panel. */
'use strict';
const $ = id => document.getElementById(id);
const API = '/api/v1/';
const interactionDebug = new URLSearchParams(location.search).get('interaction_debug') === '1';
const token = new URLSearchParams(location.search).get('token') || sessionStorage.getItem('loadFrameToken') || '';
if (token) sessionStorage.setItem('loadFrameToken', token);
if (location.search.includes('token=')) history.replaceState(null, '', location.pathname);
let machine = null, firstState = true, polling = false, noticeTimer = null;
let previewPlaying = false, previewFraction = 0, previewStart = 0;
let currentRun = null, selectedRun = null, recipeDirty = false;
let exportJob = null;
let uiAvailable = false;
let recapturePoint = null, calibrationTableKey = '', savedCalibrationList = [];
let connectionPending = null, portsSnapshot = [];
const pickerJobs = new Map();
const jogs = new Map();
const COLORS = ['#176b91', '#ce7423'];
const FIELDS = ['center', 'amplitude', 'frequency'];
const contactProfileNote = document.createElement('p'); contactProfileNote.id = 'contact-profile-note'; contactProfileNote.className = 'small muted';
$('interlocks').after(contactProfileNote);
const commissioningNote = document.createElement('p'); commissioningNote.id = 'commissioning-model-note'; commissioningNote.className = 'explanation'; commissioningNote.hidden = true;
$('reference-position').closest('.field-row').before(commissioningNote);
const interactionDiagnostics = {stateUpdates: 0, lastStateAt: 0, lastPointer: 'none'};
if (interactionDebug) {
  const overlay = document.createElement('pre'); overlay.id = 'interaction-debug';
  Object.assign(overlay.style, {position: 'fixed', left: '8px', bottom: '8px', zIndex: 100, pointerEvents: 'none', margin: 0, padding: '8px', maxHeight: 'none', background: '#10202eee', color: '#baf4d1', fontSize: '11px', whiteSpace: 'pre-wrap', maxWidth: '460px'});
  document.body.append(overlay);
  for (const name of ['pointerdown', 'pointerup', 'click']) document.addEventListener(name, event => {
    interactionDiagnostics.lastPointer = `${name} ${Math.round(event.clientX)},${Math.round(event.clientY)} → ${event.target.id || event.target.tagName}`;
  }, true);
  setInterval(() => {
    overlay.textContent = `View ${innerWidth} × ${innerHeight}, DPR ${devicePixelRatio}\nState #${interactionDiagnostics.stateUpdates}, age ${interactionDiagnostics.lastStateAt ? Date.now() - interactionDiagnostics.lastStateAt : '—'} ms\n${machine?.connection?.connected ? machine.connection.port || 'Simulation' : 'Disconnected'} / ${machine?.machine?.state || '—'}\n${interactionDiagnostics.lastPointer}`;
  }, 250);
}

/* One pair of actuator cards supports motor steps and calibrated distance. */
let positionMode = null, manualPending = false, manualProfileInitialized = false;
const manualSpeeds = {slow: 5, medium: 25, rate50: 50, fast: 100, rate250: 250, rate375: 375, rate500: 500, rate625: 625, rate1000: 1000, rate2000: 2000, rate3500: 3500, rate5000: 5000};
const manualSelection = {1: 'slow', 2: 'slow'};
for (const axis of [1, 2]) {
  const card = $(`position-${axis}`).closest('.position-card');
  const distance = document.createElement('div'); distance.className = 'distance-controls';
  [...card.children].filter(element => element.tagName !== 'H2').forEach(element => distance.append(element));
  card.append(distance);
  const controls = document.createElement('div'); controls.className = 'motor-step-controls'; controls.hidden = true;
  controls.innerHTML = `<div class="manual-position"><strong id="manual-position-${axis}">—</strong><span>full motor steps from session start</span></div>
    <div class="manual-speed-label">Jog / step speed <span class="unit">full motor steps / second</span></div><div class="manual-speed-options" role="group" aria-label="Actuator ${axis} speed">${Object.entries(manualSpeeds).map(([name, speed]) => `<button type="button" class="manual-speed" data-axis="${axis}" data-speed="${name}" aria-label="Actuator ${axis}: ${speed} full steps per second" aria-pressed="${name === 'slow'}">${speed}${name === 'slow' ? ' · Slow' : name === 'medium' ? ' · Medium' : name === 'fast' ? ' · Fast' : ''}</button>`).join('')}</div>
    <div class="jog-buttons manual-jog-buttons"><button type="button" class="manual-jog retract" data-axis="${axis}" data-direction="-1">◀ Jog In<span>Retract · hold to move</span></button><button type="button" class="manual-jog extend" data-axis="${axis}" data-direction="1">Jog Out ▶<span>Extend · hold to move</span></button></div>
    <div class="manual-increment"><label>Step amount <span class="unit">full motor steps</span><input id="manual-amount-${axis}" type="number" min="1" max="1000" step="1" value="40"></label><button type="button" class="secondary manual-step" data-axis="${axis}" data-direction="-1">Step In</button><button type="button" class="secondary manual-step" data-axis="${axis}" data-direction="1">Step Out</button></div>
    <p id="manual-amount-note-${axis}" class="small muted">40 full motor steps = 320 STEP pulses.</p>`;
  card.append(controls);
}

/* Add commissioning controls beside their related mechanical settings. */
for (const axis of [1, 2]) {
  const referenceNote = document.createElement('p');
  referenceNote.id = `position-reference-${axis}`; referenceNote.className = 'small muted';
  $(`position-${axis}`).closest('.position-value').after(referenceNote);
  const container = $(`machine-${axis}-speed`).closest('div');
  const accelerationLabel = document.createElement('label'); accelerationLabel.textContent = 'Acceleration limit (mm / s²)';
  const acceleration = document.createElement('input'); Object.assign(acceleration, {id: `machine-${axis}-accel`, type: 'number', min: '.001', step: '.1', value: '20'});
  accelerationLabel.append(acceleration); container.append(accelerationLabel);
  const invertLabel = document.createElement('label'); invertLabel.className = 'switch';
  const invert = document.createElement('input'); Object.assign(invert, {id: `machine-${axis}-invert`, type: 'checkbox'});
  invertLabel.append(invert, document.createTextNode('Reverse motor direction mapping')); container.append(invertLabel);
}
const otherPortsLabel = document.createElement('label'); otherPortsLabel.className = 'switch other-ports';
const otherPorts = document.createElement('input'); Object.assign(otherPorts, {id: 'show-other-ports', type: 'checkbox'});
otherPortsLabel.append(otherPorts, document.createTextNode('Show other serial ports'));
const portHint = document.createElement('p'); portHint.id = 'serial-port-hint'; portHint.className = 'small muted';
$('serial-port').closest('label').after(otherPortsLabel, portHint);
$('serial-port').setAttribute('aria-describedby', 'serial-port-hint');
otherPorts.addEventListener('change', renderPorts);
$('serial-port').addEventListener('blur', renderPorts);
$('serial-port').addEventListener('change', () => { $('serial-port').dataset.explicitSelection = 'true'; });

function number(id, label, min = -Infinity, max = Infinity) {
  const element = $(id), value = Number(element.value);
  const valid = element.value.trim() !== '' && Number.isFinite(value) && value >= min && value <= max;
  element.classList.toggle('invalid', !valid || element.dataset.draftInvalid === 'true');
  if (!valid) { const error = new Error(`${label} must be a number${Number.isFinite(min) && Number.isFinite(max) ? ` between ${min} and ${max}` : ''}.`); error.field = id; throw error; }
  return value;
}
function format(value, digits = 3) { return value == null || !Number.isFinite(Number(value)) ? '—' : (Math.abs(Number(value)) < .5 * 10 ** -digits ? 0 : Number(value)).toFixed(digits); }
function compact(value) { return value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString(undefined, {maximumFractionDigits: 4}); }
function clock(value) {
  const total = Math.max(0, Math.floor(Number(value) || 0));
  return [Math.floor(total / 3600), Math.floor(total / 60) % 60, total % 60].map(v => String(v).padStart(2, '0')).join(':');
}
function text(id, value) { const element = $(id), next = String(value); if (element.textContent !== next) element.textContent = next; }
function disabled(element, value) { if (element.disabled !== !!value) element.disabled = !!value; }
function note(message, error = false) {
  clearTimeout(noticeTimer); text('notice-message', message); $('notice').hidden = false;
  $('notice').classList.toggle('error', error);
  if (!error) noticeTimer = setTimeout(() => { $('notice').hidden = true; }, 7000);
}
$('notice-close').addEventListener('click', () => { clearTimeout(noticeTimer); $('notice').hidden = true; });
async function request(path, body, timeout = 4000) {
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(API + path, {method: body ? 'POST' : 'GET',
      headers: {Authorization: `Bearer ${token}`, 'X-LoadFrame-Plot': $('page-run').hidden ? 'none' : 'display', ...(body ? {'Content-Type': 'application/json'} : {})},
      body: body ? JSON.stringify(body) : undefined, signal: controller.signal, cache: 'no-store'});
    const result = await response.json();
    if (result.state) updateState(result.state);
    if (!response.ok || result.ok === false) throw new Error(result.error || `Application request failed (${response.status}).`);
    return result;
  } catch (error) {
    if (error.name === 'AbortError') throw new Error('The application did not respond in time. Check the machine state before repeating a motion command.');
    throw error;
  } finally { clearTimeout(timer); }
}
async function command(action, parameters = {}, success = '') {
  try {
    const result = await request('command', {action, ...parameters}, action === 'start' ? 120000 : action === 'unloaded_step' ? 15000 : ['connect', 'disconnect', 'set_adc_reference', 'calibration_reset_defaults'].includes(action) ? 15000 : 4000);
    if (success) note(success);
    return result.result === undefined ? result : result.result;
  } catch (error) { note(error.message, true); throw error; }
}
function safeAction(fn) { return (...args) => Promise.resolve().then(() => fn(...args)).catch(error => note(error.message || 'The operation could not be completed.', true)); }
function showPage(name) {
  if (name === 'calibration' && window.WorkspaceUI) { name = 'settings'; $('load-cell-settings').open = true; refreshSavedCalibrations().catch(() => {}); }
  if (name !== 'position') stopPositioning();
  document.querySelectorAll('.page').forEach(page => { page.hidden = page.id !== `page-${name}`; });
  document.querySelectorAll('.tab').forEach(tab => {
    const active = tab.dataset.page === name; tab.classList.toggle('active', active);
    if (active) tab.setAttribute('aria-current', 'page'); else tab.removeAttribute('aria-current');
  });
  if (name === 'results') refreshRuns().catch(() => {});
  if (name === 'calibration') refreshSavedCalibrations().catch(() => {});
  requestAnimationFrame(drawAll);
}
document.querySelectorAll('.tab').forEach(button => button.addEventListener('click', () => showPage(button.dataset.page)));

function config(index) {
  return (machine && (machine.axes_config || machine.configs || machine.axis_configs || machine.machine?.axes || [])[index]) || {steps_per_mm: 400};
}
function activity() {
  const state = String(machine?.machine?.state || '').toUpperCase(), phase = machine?.phase || '';
  const automatic = !!machine?.run?.active || ['RUNNING', 'ARMED', 'STOPPING'].includes(state) || /starting|approaching|saving results|stopping/i.test(phase);
  const manual = state === 'MANUAL' || !!machine?.manual_steps?.motion;
  return {automatic, manual, moving: automatic || manual, connected: uiAvailable && !!machine?.connection?.connected, faulted: !!machine?.machine?.fault_mask || state === 'FAULT'};
}
function connectionControls() {
  const pending = connectionPending || (machine?.connection?.connecting ? {action: 'connect', port: machine.connection.port, mode: 'serial'} : null);
  const operation = activity(), busy = !!pending || !uiAvailable;
  disabled($('connect-device'), operation.connected || operation.moving || busy);
  disabled($('disconnect-device'), !operation.connected || busy);
  disabled($('device-mode'), operation.connected || operation.moving || busy);
  disabled($('serial-port'), operation.connected || operation.moving || busy || $('device-mode').value !== 'serial');
  disabled($('show-other-ports'), operation.connected || operation.moving || busy);
  text('connect-device', pending?.action === 'connect' ? 'Connecting…' : 'Connect');
  text('disconnect-device', pending?.action === 'disconnect' ? 'Disconnecting…' : 'Disconnect');
  $('connect-device').setAttribute('aria-busy', String(pending?.action === 'connect'));
  if (pending) {
    text('connection-label', pending.action === 'connect' ? 'Connecting to controller…' : 'Disconnecting controller…');
    text('device-description', pending.action === 'connect' ? `Opening ${pending.mode === 'serial' ? pending.port || 'the controller' : 'the virtual frame'}. A Mega may take a few seconds to restart and respond. Please wait.` : 'Stopping acquisition and releasing the controller. Please wait.');
  }
}
function renderPorts() {
  const select = $('serial-port');
  // Changing options while a native select is open can dismiss its menu or
  // discard the pending click. Apply discovered-port changes after it closes.
  if (document.activeElement === select) return;
  const selected = machine?.connection?.connected && machine.connection.port ? machine.connection.port : select.value;
  const portOf = port => typeof port === 'string' ? port : port.device || port.port;
  const known = port => typeof port !== 'string' && (port.known_arduino || /arduino|mega 2560/i.test(port.description || ''));
  const usb = port => typeof port !== 'string' && (port.usb || port.vid != null) || /\/dev\/tty(?:ACM|USB)/.test(portOf(port));
  const relevant = portsSnapshot.filter(port => known(port) || usb(port));
  const visible = portsSnapshot.filter(port => $('show-other-ports').checked || known(port) || usb(port) || portOf(port) === selected);
  const key = JSON.stringify(visible);
  if (key !== select.dataset.ports) {
    select.dataset.ports = key; select.replaceChildren(new Option("Select the Mega's port", ''));
    visible.forEach(port => {
      const path = portOf(port), description = typeof port === 'string' ? port : port.label || `${port.description && port.description !== 'n/a' ? port.description + ' · ' : ''}${path}`;
      select.add(new Option(description, path));
    });
  }
  const preferred = portsSnapshot.filter(port => typeof port !== 'string' && port.preferred);
  const choice = visible.some(port => portOf(port) === selected) ? selected : select.dataset.explicitSelection !== 'true' && preferred.length === 1 ? portOf(preferred[0]) : '';
  if (select.value !== choice) select.value = choice;
  const hidden = portsSnapshot.length - visible.length;
  text('serial-port-hint', relevant.length ? `${relevant.length} USB / Arduino ${relevant.length === 1 ? 'port' : 'ports'} detected.${hidden ? ` ${hidden} other serial ports hidden.` : ''}` : 'No USB Arduino is detected. Check its data cable, or show other serial ports for an unrecognized adapter.');
}
function manualChecks(axis) {
  const checks = machine?.manual_readiness_by_axis?.[String(axis)] || machine?.manual_readiness || (machine?.readiness || []).filter(item => !['recipe', 'idle', 'interlocks'].includes(item.code));
  return uiAvailable ? checks : [{code: 'application_link', ready: false, message: 'Application connection lost; wait for current controller status before positioning.'}, ...checks];
}
function manualBlockers(checks) {
  const failed = new Map(checks.filter(item => !item.ready).map(item => [item.code, item]));
  return [...failed.values()].filter(item => !item.detail_of || !failed.has(item.detail_of));
}
function renderManualReadiness() {
  const operation = activity(), checks = uiAvailable ? machine?.manual_readiness || manualChecks(1) : manualChecks(1), blocked = manualBlockers(checks);
  const container = $('position-readiness'), messages = [...new Set(blocked.map(item => item.message))];
  const key = JSON.stringify(messages);
  if (container.dataset.messages !== key) {
    container.dataset.messages = key; container.replaceChildren();
    if (messages.length) {
      const title = document.createElement('strong'); title.textContent = 'Manual motion: checks needed'; container.append(title);
      const list = document.createElement('ul'); messages.forEach(message => { const item = document.createElement('li'); item.textContent = message; list.append(item); }); container.append(list);
    }
  }
  container.hidden = !messages.length || operation.automatic;
  document.querySelectorAll('.jog,.step-axis').forEach(button => {
    const axis = Number(button.dataset.axis), direction = Number(button.dataset.direction);
    const reasons = manualBlockers(manualChecks(axis)).map(item => item.message);
    const shift = axis === 1 ? 1 : 3, bit = 1 << (shift + (direction > 0 ? 1 : 0));
    if ((Number(machine?.machine?.interlock_active_mask) || 0) & bit) reasons.push(`Actuator ${axis} ${direction > 0 ? 'maximum' : 'minimum'} limit is active; this direction is blocked.`);
    const cannotMove = !operation.connected || operation.automatic || operation.faulted || reasons.length || button.classList.contains('step-axis') && operation.moving;
    disabled(button, cannotMove);
    button.title = reasons.join(' ') || (operation.automatic ? 'Stop the active test before manual positioning.' : '');
  });
  renderUnloadedCheck();
}
function renderUnloadedCheck() {
  const session = machine?.manual_steps || {}, active = !!session.enabled, operation = activity();
  if (!manualProfileInitialized && machine?.manual_steps) {
    $('manual-resolution').value = String(session.microsteps || 8);
    $('manual-acceleration').value = String(session.acceleration_full_steps_s2 || 400);
    manualProfileInitialized = true;
  }
  if (active) { $('manual-resolution').value = String(session.microsteps); $('manual-acceleration').value = String(session.acceleration_full_steps_s2); }
  const microsteps = Number($('manual-resolution').value) || 8, pulseLimit = session.pulse_limit || 5000;
  const acceleration = Number($('manual-acceleration').value), maximumRate = Math.floor(pulseLimit / microsteps);
  const profileValid = Number.isFinite(acceleration) && acceleration >= 10 && acceleration <= 100000;
  $('manual-acceleration').classList.toggle('invalid', !profileValid);
  text('manual-profile-summary', `${microsteps === 1 ? 'Full-step' : '8× microstepping'} · maximum ${maximumRate.toLocaleString()} full steps/s · acceleration ${compact(acceleration)} steps/s²`);
  disabled($('manual-resolution'), active || manualPending || operation.moving);
  disabled($('manual-acceleration'), active || manualPending || operation.moving);
  if (!positionMode && operation.connected) positionMode = (machine?.machine?.reference_mask === 3 && !machine?.mechanical_setup_required) ? 'distance' : 'steps';
  if (active) positionMode = 'steps';
  const stepsView = (positionMode || 'steps') === 'steps', motion = session.motion;
  $('position-mode-steps').setAttribute('aria-pressed', String(stepsView));
  $('position-mode-distance').setAttribute('aria-pressed', String(!stepsView));
  disabled($('position-mode-distance'), active || operation.moving);
  disabled($('position-mode-steps'), operation.moving);
  $('manual-session').hidden = !stepsView; $('manual-session-note').hidden = !stepsView; $('manual-driver-settings').hidden = !stepsView;
  document.querySelectorAll('.distance-controls').forEach(element => { element.hidden = stepsView; });
  document.querySelectorAll('.motor-step-controls').forEach(element => { element.hidden = !stepsView; });
  document.querySelectorAll('.position-card').forEach(element => element.classList.toggle('motor-step-mode', stepsView));
  $('position-loads').hidden = false;
  $('zero-both').hidden = stepsView;
  if (stepsView) $('position-readiness').hidden = true;
  $('unloaded-banner').hidden = !active;
  text('unloaded-banner', 'Manual motor-step control · force and physical travel limits are not verified');
  text('manual-enable', active ? 'Exit step controls · keep holding' : 'Enable step controls');
  disabled($('manual-enable'), !operation.connected || manualPending || (!active && (operation.faulted || operation.moving || !!machine?.capture?.active || !profileValid)));
  text('manual-session-state', manualPending ? 'Updating controls…' : !operation.connected ? 'Connection unavailable' : operation.faulted ? 'Fault · reset required' : active ? operation.moving ? 'Manual motion active' : 'Motors enabled · holding' : 'Controls disabled');
  $('manual-session-state').classList.toggle('enabled', active);
  text('manual-session-note', active ? 'Hold Jog In / Out to move; release to stop. Step In / Out moves the entered amount once. Stop Motion stops both axes and keeps holding enabled.' : 'Enable controls after reading the warning. Confirm the driver resolution and acceleration below; distance calibration is not required.');
  const acquisitionTooFast = (machine?.machine?.rate_hz ?? 100) > (machine?.capabilities?.maximum_motion_rate_hz ?? 500);
  if (acquisitionTooFast) text('manual-session-note', 'Apply 100, 200 or 250 Hz in Test setup before moving. 500 Hz is available for stationary live readings only.');
  for (const axis of [1, 2]) {
    if (manualSpeeds[manualSelection[axis]] > maximumRate) manualSelection[axis] = 'slow';
    const offset = active && operation.connected ? (Number(machine.machine[`position${axis}_steps`]) - session.origin_steps[axis - 1]) / session.microsteps : null;
    text(`manual-position-${axis}`, offset == null ? '—' : format(offset, 2));
    const input = $(`manual-amount-${axis}`), amount = Number(input.value), valid = input.value.trim() !== '' && Number.isInteger(amount) && amount >= 1 && amount <= 1000;
    input.classList.toggle('invalid', !valid);
    text(`manual-amount-note-${axis}`, valid ? `${amount} full motor steps = ${amount * microsteps} STEP pulses · ${manualSpeeds[manualSelection[axis]]} steps/s.` : 'Enter a whole number from 1 to 1,000 full motor steps.');
    const baseBlocked = !active || !operation.connected || operation.faulted || manualPending || operation.automatic || acquisitionTooFast;
    disabled(input, operation.moving || manualPending);
    document.querySelectorAll(`.manual-speed[data-axis="${axis}"]`).forEach(button => {
      const rate = manualSpeeds[button.dataset.speed];
      button.hidden = rate > maximumRate;
      button.setAttribute('aria-pressed', String(button.dataset.speed === manualSelection[axis]));
      button.title = `${rate} full motor steps/s = ${rate * microsteps} STEP pulses/s${rate === maximumRate ? ' · firmware ceiling' : ''}. Acceleration limits short moves.`;
      disabled(button, operation.moving || manualPending);
    });
    document.querySelectorAll(`.manual-step[data-axis="${axis}"]`).forEach(button => {
      const shift = axis === 1 ? 1 : 3, bit = 1 << (shift + (Number(button.dataset.direction) > 0 ? 1 : 0));
      disabled(button, baseBlocked || operation.moving || !valid || !!((machine?.machine?.interlock_active_mask || 0) & bit));
    });
    document.querySelectorAll(`.manual-jog[data-axis="${axis}"]`).forEach(button => {
      const held = jogs.get(axis)?.button === button, shift = axis === 1 ? 1 : 3;
      const bit = 1 << (shift + (Number(button.dataset.direction) > 0 ? 1 : 0));
      disabled(button, baseBlocked || (operation.moving && !held) || !!((machine?.machine?.interlock_active_mask || 0) & bit));
    });
  }
}
$('position-mode-steps').addEventListener('click', () => { stopAllJogs(); positionMode = 'steps'; renderUnloadedCheck(); });
$('position-mode-distance').addEventListener('click', () => { stopAllJogs(); positionMode = 'distance'; renderManualReadiness(); });
$('manual-enable').addEventListener('click', safeAction(async () => {
  if (manualPending) return;
  if (machine?.manual_steps?.enabled) {
    stopAllJogs(); manualPending = true; renderUnloadedCheck();
    try { await command('manual_disable', {}, 'Step controls closed; motor holding remains enabled. Confirm physical references before a test.'); positionMode = 'distance'; }
    finally { manualPending = false; renderUnloadedCheck(); }
    return;
  }
  const microsteps = Number($('manual-resolution').value);
  const acceleration = number('manual-acceleration', 'Acceleration', 10, 100000);
  const maximumRate = Math.floor((machine?.manual_steps?.pulse_limit || 5000) / microsteps);
  const accepted = await confirmAction('Enable manual motor movement?',
    `Manual movement bypasses load-cell calibration. Calibrated force stops and physical travel limits are not verified, so movement can damage the actuators or fixture.

Use only with the mechanism unloaded and clear, and keep your physical E-stop available. Jog stops when released; a Step click completes the amount entered. Confirm BOTH physical drivers are set to ${microsteps === 1 ? "full-step (SW5–SW8 all ON)" : "8× microstepping (OFF/OFF/ON/ON)"}. One full motor step uses ${microsteps} STEP ${microsteps === 1 ? "pulse" : "pulses"}. Check direction with a small step.

This profile allows up to ${maximumRate.toLocaleString()} full steps/s with acceleration ${acceleration.toLocaleString()} steps/s². Reaching maximum speed takes about ${(maximumRate / acceleration).toFixed(2)} s from rest. High rates and acceleration are unqualified and may stall the motors.

Enabling requests motor holding and clears distance references. Normal automatic tests remain locked.`,
    'I understand · enable motors');
  if (!accepted) return;
  manualPending = true; renderUnloadedCheck();
  try { await command('manual_enable', {warning_acknowledged: true, unloaded_clear: true, driver_setting_confirmed: true, microsteps, acceleration_full_steps_s2: acceleration}, 'Manual controls enabled. Start with Slow and a small step.'); }
  finally { manualPending = false; renderUnloadedCheck(); }
}));
$('manual-resolution').addEventListener('change', renderUnloadedCheck);
$('manual-acceleration').addEventListener('input', renderUnloadedCheck);
for (const axis of [1, 2]) $(`manual-amount-${axis}`).addEventListener('input', renderUnloadedCheck);
document.querySelectorAll('.manual-speed').forEach(button => button.addEventListener('click', () => { manualSelection[Number(button.dataset.axis)] = button.dataset.speed; renderUnloadedCheck(); }));
document.querySelectorAll('.manual-step').forEach(button => button.addEventListener('click', safeAction(async () => {
  if (manualPending || button.disabled) return;
  const axis = Number(button.dataset.axis), amount = number(`manual-amount-${axis}`, 'Step amount', 1, 1000);
  if (!Number.isInteger(amount)) throw new Error('Step amount must be a whole number of full motor steps.');
  manualPending = true; renderUnloadedCheck();
  try { await command('manual_step', {control_id: machine.manual_steps.control_id, motion_epoch: machine.manual_steps.motion_epoch, axis, direction: Number(button.dataset.direction), full_steps: amount, speed: manualSelection[axis]}); }
  finally { manualPending = false; renderUnloadedCheck(); }
})));
function confirmAction(title, message, accept = 'Continue') {
  return new Promise(resolve => {
    const dialog = $('confirm-action-dialog');
    if (dialog.open) { resolve(false); return; }
    text('confirm-action-title', title); text('confirm-action-message', message); text('confirm-action-accept', accept);
    const finish = accepted => { dialog.close(); cleanup(); resolve(accepted); };
    const acceptHandler = () => finish(true), cancelHandler = () => finish(false), escapeHandler = event => { event.preventDefault(); finish(false); };
    const cleanup = () => { $('confirm-action-accept').removeEventListener('click', acceptHandler); $('confirm-action-cancel').removeEventListener('click', cancelHandler); dialog.removeEventListener('cancel', escapeHandler); };
    $('confirm-action-accept').addEventListener('click', acceptHandler); $('confirm-action-cancel').addEventListener('click', cancelHandler); dialog.addEventListener('cancel', escapeHandler); dialog.showModal();
  });
}
async function confirmSetup(label, always = false) {
  if (!always && !machine?.machine?.enabled) return true;
  return confirmAction(label, 'This changes reference or calibration assumptions. Motor holding stays enabled. Confirm affected physical references again afterward. Distance zero and force tare are separate operations.', 'Continue with setup');
}
function draftProblems() {
  if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') return window.TestSetupUI.problems();
  const errors = [];
  let proposed;
  try { proposed = recipe(true); } catch (error) { return [{fields: error.field ? [error.field] : [], message: error.message}]; }
  proposed.axes.forEach((axis, index) => {
    if (!axis.enabled) return;
    const settings = config(index), n = index + 1;
    if (Number.isFinite(settings.minimum_mm) && (axis.center_mm - axis.amplitude_mm < settings.minimum_mm - 1e-8 || axis.center_mm + axis.amplitude_mm > settings.maximum_mm + 1e-8)) {
      errors.push({fields: [`axis-${n}-center`, `axis-${n}-amplitude`], message: `Actuator ${n}: travel must stay between ${compact(settings.minimum_mm - zeroMm(index))} and ${compact(settings.maximum_mm - zeroMm(index))} mm from its display zero.`});
    }
    const speed = 2 * Math.PI * axis.frequency_hz * axis.amplitude_mm;
    const acceleration = (2 * Math.PI * axis.frequency_hz) ** 2 * axis.amplitude_mm;
    if (Number.isFinite(settings.max_speed_mm_s) && speed > settings.max_speed_mm_s + 1e-8) errors.push({fields: [`axis-${n}-frequency`, `axis-${n}-amplitude`], message: `Actuator ${n}: peak speed ${compact(speed)} mm/s exceeds ${compact(settings.max_speed_mm_s)} mm/s. Reduce amplitude or frequency.`});
    if (Number.isFinite(settings.acceleration_mm_s2) && acceleration > settings.acceleration_mm_s2 + 1e-8) errors.push({fields: [`axis-${n}-frequency`, `axis-${n}-amplitude`], message: `Actuator ${n}: peak acceleration exceeds ${compact(settings.acceleration_mm_s2)} mm/s². Reduce amplitude or frequency.`});
  });
  for (const index of [0, 1]) if (proposed.force_min_N[index] >= proposed.force_max_N[index]) errors.push({fields: [`force-min-${index + 1}`, `force-max-${index + 1}`], message: `Load cell ${index + 1}: minimum force must be below maximum force.`});
  return errors;
}
function renderDraftStatus() {
  const errors = draftProblems(), state = activity();
  const stops = [1, 2].map(n => [Number($(`force-min-${n}`).value), Number($(`force-max-${n}`).value)]);
  const stopHeading = document.querySelector('.force-limit-details > summary');
  if (stops.flat().every(Number.isFinite)) stopHeading.textContent = stops[0][0] === stops[1][0] && stops[0][1] === stops[1][1]
    ? `Force stops before tare: ${format(stops[0][0]/4.44822161526,1)} to ${format(stops[0][1]/4.44822161526,1)} lbf (${compact(stops[0][0])} to ${compact(stops[0][1])} N) · edit`
    : 'Force stops before tare · ' + stops.map(([lo, hi], i) => `cell ${i+1}: ${format(lo/4.44822161526,1)} to ${format(hi/4.44822161526,1)} lbf`).join(' · ');
  document.querySelectorAll('.specimen-test-fields input,.specimen-test-fields select').forEach(element => { element.classList.remove('invalid'); delete element.dataset.draftInvalid; });
  for (const id of [1, 2].flatMap(n => [`axis-${n}-center`, `axis-${n}-amplitude`, `axis-${n}-frequency`, `force-min-${n}`, `force-max-${n}`])) { $(id)?.classList.remove('invalid'); if ($(id)) delete $(id).dataset.draftInvalid; }
  for (const error of errors) for (const id of error.fields || []) if ($(id)) { $(id).dataset.draftInvalid = 'true'; $(id).classList.add('invalid'); }
  $('draft-errors').replaceChildren(); errors.forEach(error => { const p = document.createElement('p'); p.textContent = error.message; $('draft-errors').append(p); }); $('draft-errors').hidden = !errors.length;
  // Validate the displayed draft, rather than an older recipe bound to old zeros.
  const checks = (machine?.readiness || []).filter(item => !['recipe', 'test_setup', 'motion_rate'].includes(item.code)).map(item => item.code === 'connection' && !uiAvailable ? {...item, ready: false, message: 'Application connection lost; controller status is unknown'} : item);
  const maxMotionRate = machine?.capabilities?.maximum_motion_rate_hz ?? 500;
  checks.push({ready: Number($('sample-rate').value) <= maxMotionRate, message: Number($('sample-rate').value) <= maxMotionRate ? 'Selected rate supports actuator motion' : `Choose ${maxMotionRate} Hz or lower for a moving test; 500 Hz is stationary live acquisition only`});
  if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') checks.push(...window.TestSetupUI.checks());
  checks.push({ready: !errors.length, message: errors.length ? 'Correct the highlighted next-test settings' : 'Next-test motion and force limits are valid'});
  renderChecklist('readiness', checks);
  if (window.WorkspaceUI) window.WorkspaceUI.renderChecks(checks);
  $('start-test').disabled = !state.connected || state.moving || !checks.every(item => item.ready);
  text('recipe-status', state.automatic ? 'Next test draft · active test unchanged' : recipeDirty ? 'Next test · edited settings' : 'Next test settings');
  const active = machine?.recipe;
  $('active-recipe-summary').hidden = !state.automatic || !active?.axes;
  if (state.automatic && active?.axes) text('active-recipe-summary', `Active test: ${clock(active.duration_s)} at ${active.rate_hz} Hz. ` + active.axes.map((axis, i) => axis.enabled ? `Actuator ${i + 1}: ${compact(axis.amplitude_mm)} mm amplitude, ${compact(axis.frequency_hz)} Hz, ${compact(axis.phase_deg)}° phase.` : `Actuator ${i + 1}: held.`).join(' '));
  try {
    const proposed = recipe(), calibrations = machine?.calibrations || [];
    text('start-summary', `Before Start: ${clock(proposed.duration_s)} · ${proposed.rate_hz} samples/s per cell · ` + proposed.axes.map((axis, i) => axis.enabled ? `A${i + 1} ${compact(axis.center_mm - axis.amplitude_mm)} to ${compact(axis.center_mm + axis.amplitude_mm)} mm at ${compact(axis.frequency_hz)} Hz` : `A${i + 1} held`).join(' · ') + ` · Untared force limits: ${proposed.force_min_N.map((v, i) => `cell ${i + 1} ${compact(v)} to ${compact(proposed.force_max_N[i])} N`).join('; ')}. Calibrations: ${calibrations.map((cal, i) => `cell ${i + 1} ${cal?.calibration_id ? cal.calibration_id.slice(0, 10) : 'not saved'}`).join(', ')}. Results: ${$('output-dir').value.trim() || machine?.output_dir || 'default results folder'}.`);
  } catch (_) { text('start-summary', 'Complete the highlighted settings before starting.'); }
  if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') window.TestSetupUI.summary();
}
function zeroMm(index) {
  const zeros = machine?.zeros_steps || machine?.machine?.zeros_steps || [0, 0];
  return (Number(zeros[index]) || 0) / (Number(config(index).steps_per_mm) || 400);
}
function recipe(fromMachineCoordinates = false) {
  if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') return window.TestSetupUI.recipe(fromMachineCoordinates);
  const mode = $('sync-mode').value === 'opposite_phase' ? 'opposite' : $('sync-mode').value;
  const phase = mode === 'in_phase' ? 0 : mode === 'opposite' ? 180 : number('relative-phase', 'Phase', 0, 360);
  const axes = [1, 2].map(axis => ({enabled: $(`axis-${axis}-enabled`).checked,
    center_mm: number(`axis-${axis}-center`, `Actuator ${axis} center`) + (fromMachineCoordinates ? zeroMm(axis - 1) : 0),
    amplitude_mm: number(`axis-${axis}-amplitude`, `Actuator ${axis} amplitude`, 0, 100000),
    frequency_hz: number(`axis-${axis}-frequency`, `Actuator ${axis} frequency`, 0.001, 10),
    phase_deg: axis === 1 ? 0 : phase}));
  if (mode !== 'independent') axes[1].frequency_hz = axes[0].frequency_hz;
  const duration = number('duration-value', 'Duration', 0.00001, 86400) * Number($('duration-unit').value);
  if (duration < 1 || duration > 86400) throw new Error('Choose a test duration from 1 second to 24 hours.');
  if (!axes.some(axis => axis.enabled)) throw new Error('Include at least one actuator.');
  const limits = machine?.recipe || {};
  return {duration_s: duration, rate_hz: Number($('sample-rate').value), sync_mode: mode, axes,
    force_min_N: [1, 2].map(i => $(`force-min-${i}`) ? number(`force-min-${i}`, 'Minimum force') : limits.force_min_N?.[i - 1] ?? -100),
    force_max_N: [1, 2].map(i => $(`force-max-${i}`) ? number(`force-max-${i}`, 'Maximum force') : limits.force_max_N?.[i - 1] ?? 100)};
}
function loadRecipe(value, {restoring = false} = {}) {
  if (!value?.axes) return;
  const storedMode = localStorage.getItem('loadFrameTestMode');
  $('test-control-mode').value = restoring && (!value.control_mode || value.control_mode === 'position_sine') ? (storedMode || 'displacement_cycle') : value.control_mode || 'position_sine';
  if (window.TestSetupUI) window.TestSetupUI.load(value);
  $('sync-mode').value = value.sync_mode === 'opposite' ? 'opposite_phase' : value.sync_mode;
  $('relative-phase').value = value.axes[1].phase_deg || 0;
  value.axes.forEach((axis, index) => {
    const n = index + 1; $(`axis-${n}-enabled`).checked = axis.enabled;
    $(`axis-${n}-center`).value = axis.center_mm - zeroMm(index);
    $(`axis-${n}-amplitude`).value = axis.amplitude_mm;
    $(`axis-${n}-frequency`).value = axis.frequency_hz;
    if ($(`force-min-${n}`)) $(`force-min-${n}`).value = value.force_min_N?.[index] ?? -100;
    if ($(`force-max-${n}`)) $(`force-max-${n}`).value = value.force_max_N?.[index] ?? 100;
  });
  $('duration-unit').value = '1'; $('duration-value').value = value.duration_s;
  $('sample-rate').value = String(value.rate_hz);
  recipeDirty = false; updatePreview();
}
function updatePreview() {
  if (window.TestSetupUI) window.TestSetupUI.visibility();
  const mode = $('sync-mode').value;
  $('relative-phase').disabled = mode !== 'custom';
  $('phase-row').hidden = mode === 'independent';
  if (mode === 'in_phase') $('relative-phase').value = 0;
  if (mode === 'opposite_phase') $('relative-phase').value = 180;
  $('axis-2-frequency').disabled = mode !== 'independent';
  if (mode !== 'independent') $('axis-2-frequency').value = $('axis-1-frequency').value;
  try {
    const value = recipe(), phase = value.axes[1].phase_deg;
    if (value.control_mode && value.control_mode !== 'position_sine') { window.TestSetupUI.explain(value); renderDraftStatus(); drawPreview(); return; }
    value.axes.forEach((axis, index) => {
      text(`axis-${index + 1}-detail`, `${compact(2 * axis.amplitude_mm)} mm peak-to-peak · ${compact(1 / axis.frequency_hz)} s / cycle · ${compact(axis.center_mm - axis.amplitude_mm)} to ${compact(axis.center_mm + axis.amplitude_mm)} mm`);
    });
    text('phase-explanation', `${compact(phase / 360)} cycle · ${compact(phase / (360 * value.axes[0].frequency_hz))} seconds of phase lead`);
    let message = value.axes.map((axis, i) => axis.enabled ? `Actuator ${i + 1}: ${compact(axis.amplitude_mm)} mm either side of ${compact(axis.center_mm)} mm, ${compact(axis.frequency_hz)} cycles per second.` : `Actuator ${i + 1} is not included.`).join(' ');
    message += mode === 'independent' ? ' Independent frequencies: the cycle relationship changes over time.' : phase === 0 ? ' Both commanded waveforms have the same cycle timing.' : phase === 180 ? ' Actuator 2 is half a cycle ahead of actuator 1.' : ` Actuator 2 leads by ${compact(phase)}°.`;
    text('motion-explanation', message);
    const scans = Math.ceil(value.duration_s * value.rate_hz), gigabytes = scans * 1000 / 1e9;
    text('run-estimate', `${clock(value.duration_s)} duration · ${scans.toLocaleString()} two-channel scans · reserve approximately ${gigabytes.toFixed(2)} GB plus free-space margin. Full-rate CSV saving is automatic.`);
  } catch (error) { text('motion-explanation', error.message); }
  renderDraftStatus();
  drawPreview();
}
['sync-mode', 'relative-phase', 'duration-value', 'duration-unit', 'sample-rate', 'output-dir', ...[1, 2].flatMap(i => [`axis-${i}-enabled`, `force-min-${i}`, `force-max-${i}`, ...FIELDS.map(f => `axis-${i}-${f}`)])].forEach(id => {
  $(id).addEventListener('input', () => { recipeDirty = true; updatePreview(); });
});
$('reset-recipe').addEventListener('click', () => { if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') { window.TestSetupUI.reset(); return; } loadRecipe({duration_s: 60, rate_hz: 100, sync_mode: 'opposite', axes: [{enabled: true, center_mm: zeroMm(0), amplitude_mm: 1, frequency_hz: 0.5, phase_deg: 0}, {enabled: true, center_mm: zeroMm(1), amplitude_mm: 1, frequency_hz: 0.5, phase_deg: 180}]}); });
$('preview-time').addEventListener('input', () => { previewPlaying = false; text('preview-play', '▶ Play preview'); previewFraction = Number($('preview-time').value) / 1000; drawPreview(); });
$('preview-play').addEventListener('click', () => {
  previewPlaying = !previewPlaying; text('preview-play', previewPlaying ? 'Ⅱ Pause preview' : '▶ Play preview');
  if (previewPlaying) { if (previewFraction >= 1) previewFraction = 0; previewStart = performance.now() - previewFraction * 8000; requestAnimationFrame(animatePreview); }
});
function animatePreview(now) {
  if (!previewPlaying) return;
  previewFraction = Math.min(1, (now - previewStart) / 8000); $('preview-time').value = Math.round(previewFraction * 1000);
  drawPreview();
  if (previewFraction < 1) requestAnimationFrame(animatePreview);
  else { previewPlaying = false; text('preview-play', '▶ Play preview'); }
}

function canvasContext(id) {
  const canvas = $(id), box = canvas.getBoundingClientRect();
  if (box.width < 10 || box.height < 10) return null;
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  if (canvas.width !== Math.round(box.width * ratio) || canvas.height !== Math.round(box.height * ratio)) { canvas.width = Math.round(box.width * ratio); canvas.height = Math.round(box.height * ratio); }
  const ctx = canvas.getContext('2d'); ctx.setTransform(ratio, 0, 0, ratio, 0, 0); ctx.clearRect(0, 0, box.width, box.height);
  ctx.font = '11px "Segoe UI", Arial, sans-serif'; ctx.lineWidth = 1;
  return {ctx, width: box.width, height: box.height};
}
function line(ctx, x1, y1, x2, y2, color = '#dbe5eb', dash = []) { ctx.beginPath(); ctx.setLineDash(dash); ctx.strokeStyle = color; ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); ctx.setLineDash([]); }
function label(ctx, value, x, y, color = '#607381', align = 'left') { ctx.fillStyle = color; ctx.textAlign = align; ctx.fillText(value, x, y); }
function waveform(axis, time) { return axis.center_mm + axis.amplitude_mm * Math.sin(2 * Math.PI * ((time * axis.frequency_hz + axis.phase_deg / 360) % 1)); }
function drawPreview() {
  if (window.TestSetupUI && $('test-control-mode').value !== 'position_sine') { window.TestSetupUI.draw(); return; }
  const target = canvasContext('motion-preview'); if (!target) return;
  const {ctx, width: w, height: h} = target;
  let value; try { value = recipe(); } catch (_) { label(ctx, 'Enter valid motion settings to see a preview.', w / 2, h / 2, '#607381', 'center'); return; }
  const active = value.axes.filter(a => a.enabled), frequency = Math.min(...active.map(a => a.frequency_hz));
  const span = Math.min(3000, Math.max(0.3, 3 / frequency)), time = span * previewFraction;
  let min = Math.min(...active.map(a => a.center_mm - a.amplitude_mm)), max = Math.max(...active.map(a => a.center_mm + a.amplitude_mm));
  const padding = Math.max(0.5, (max - min) * 0.15); min -= padding; max += padding;
  const sketchH = Math.max(95, h * 0.34), left = 48, right = w - 15, top = sketchH + 18, bottom = h - 31;
  const y = v => bottom - (v - min) / (max - min) * (bottom - top), x = t => left + t / span * (right - left);
  value.axes.forEach((axis, index) => {
    const cx = w * (index ? 0.73 : 0.27), railTop = 23, railBottom = sketchH - 13;
    const sy = v => railBottom - (v - min) / (max - min) * (railBottom - railTop);
    label(ctx, `Actuator ${index + 1}`, cx, 12, axis.enabled ? COLORS[index] : '#a0aeb7', 'center');
    line(ctx, cx, railTop, cx, railBottom, '#d4dfe5'); line(ctx, cx - 28, sy(axis.center_mm), cx + 28, sy(axis.center_mm), '#b6c6cf', [3, 3]);
    if (axis.enabled) {
      ctx.lineWidth = 5; line(ctx, cx, sy(axis.center_mm - axis.amplitude_mm), cx, sy(axis.center_mm + axis.amplitude_mm), COLORS[index] + '44'); ctx.lineWidth = 1;
      ctx.fillStyle = COLORS[index]; ctx.fillRect(cx - 22, sy(waveform(axis, time)) - 6, 44, 12);
      label(ctx, `${format(waveform(axis, time), 2)} mm`, cx + 32, sy(waveform(axis, time)) + 4, COLORS[index]);
    } else label(ctx, 'Not included', cx, (railTop + railBottom) / 2, '#8d9da7', 'center');
  });
  for (let i = 0; i <= 4; i++) { const v = min + (max - min) * i / 4; line(ctx, left, y(v), right, y(v)); label(ctx, compact(v), left - 7, y(v) + 4, '#6d808d', 'right'); }
  for (let i = 0; i <= 4; i++) { const t = span * i / 4; label(ctx, `${compact(t)} s`, x(t), bottom + 19, '#6d808d', i === 0 ? 'left' : i === 4 ? 'right' : 'center'); }
  label(ctx, 'mm', 6, top + 2); ctx.save(); ctx.beginPath(); ctx.rect(left, top - 3, right - left, bottom - top + 6); ctx.clip();
  const drawnLimits = new Set();
  value.axes.forEach((axis, index) => {
    if (!axis.enabled) return;
    for (const key of ['minimum_mm', 'maximum_mm']) {
      const boundary = Number(config(index)[key]) - zeroMm(index);
      if (!Number.isFinite(boundary) || boundary < min || boundary > max || drawnLimits.has(boundary)) continue;
      drawnLimits.add(boundary); line(ctx, left, y(boundary), right, y(boundary), '#ba2b32', [5, 4]); label(ctx, 'travel limit', right - 4, y(boundary) - 5, '#ba2b32', 'right');
    }
  });
  value.axes.forEach((axis, index) => {
    if (!axis.enabled) return;
    line(ctx, left, y(axis.center_mm), right, y(axis.center_mm), COLORS[index] + '55', [4, 5]);
    ctx.beginPath(); ctx.strokeStyle = COLORS[index]; ctx.lineWidth = 2.3;
    for (let i = 0; i <= 360; i++) { const t = span * i / 360; const px = x(t), py = y(waveform(axis, t)); if (!i) ctx.moveTo(px, py); else ctx.lineTo(px, py); }
    ctx.stroke(); ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(x(time), y(waveform(axis, time)), 4, 0, Math.PI * 2); ctx.fillStyle = COLORS[index]; ctx.fill();
  });
  line(ctx, x(time), top, x(time), bottom, '#516a7a', [3, 4]); ctx.restore();
}
function drawSeries(id, rows, keys, unit, targets = false) {
  const target = canvasContext(id); if (!target) return;
  const {ctx, width: w, height: h} = target, left = 50, right = w - 15, top = 15, bottom = h - 28;
  const points = rows.filter(row => Number.isFinite(Number(row.elapsed_s ?? row.device_time_us / 1e6)));
  const values = points.flatMap(row => keys.map(key => row[key])).filter(v => v != null && Number.isFinite(Number(v))).map(Number);
  if (!values.length || points.length < 2) { label(ctx, 'Measurements will appear here when acquisition is running.', w / 2, h / 2, '#82929e', 'center'); return; }
  let lo = Math.min(...values), hi = Math.max(...values); const pad = Math.max((hi - lo) * 0.15, unit === 'N' ? 1 : 0.2); lo -= pad; hi += pad;
  const timeOf = row => Number(row.elapsed_s ?? row.device_time_us / 1e6), end = timeOf(points.at(-1)), start = timeOf(points[0]);
  const x = t => left + (t - start) / Math.max(0.001, end - start) * (right - left), y = v => bottom - (v - lo) / (hi - lo) * (bottom - top);
  for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4; line(ctx, left, y(v), right, y(v)); label(ctx, format(v, 1), left - 7, y(v) + 4, '#6d808d', 'right'); }
  for (let i = 0; i <= 4; i++) { const t = start + (end - start) * i / 4; label(ctx, `${format(t, 1)} s`, x(t), bottom + 19, '#6d808d', i === 0 ? 'left' : i === 4 ? 'right' : 'center'); }
  label(ctx, unit, 6, 13); ctx.save(); ctx.beginPath(); ctx.rect(left, top, right - left, bottom - top); ctx.clip();
  keys.forEach((key, index) => {
    ctx.beginPath(); ctx.strokeStyle = COLORS[index % 2]; ctx.lineWidth = index < 2 ? 1.8 : 1.2; ctx.setLineDash(key.includes('_target_') ? [10, 3, 2, 3] : index > 1 ? [5, 4] : []); let connected = false;
    for (const row of points) { const v = row[key]; if (v == null || !Number.isFinite(Number(v))) { connected = false; continue; } const px = x(timeOf(row)), py = y(Number(v)); if (!connected) ctx.moveTo(px, py); else ctx.lineTo(px, py); connected = true; }
    ctx.stroke(); ctx.setLineDash([]);
  }); ctx.restore();
}
function drawCalibration() {
  const target = canvasContext('cal-chart'); if (!target) return;
  const {ctx, width: w, height: h} = target, cal = selectedCalibration(), points = cal?.points || [];
  if (points.length < 2) { label(ctx, 'Capture at least three distinct loads, including zero.', w / 2, h / 2, '#82929e', 'center'); return; }
  const xs = points.map(p => p.voltage_V), ys = points.map(p => p.force_N), xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
  const xp = Math.max(.01, (xmax - xmin) * .1), yp = Math.max(1, (ymax - ymin) * .12), left = 50, right = w - 15, top = 18, bottom = h - 34;
  const x = v => left + (v - xmin + xp) / (xmax - xmin + xp * 2) * (right - left), y = v => bottom - (v - ymin + yp) / (ymax - ymin + yp * 2) * (bottom - top);
  for (let i = 0; i <= 4; i++) { const force = ymin - yp + (ymax - ymin + yp * 2) * i / 4; line(ctx, left, y(force), right, y(force)); label(ctx, format(force, 1), left - 7, y(force) + 4, '#607381', 'right'); }
  for (let i = 0; i <= 4; i++) { const volts = xmin - xp + (xmax - xmin + xp * 2) * i / 4; label(ctx, `${format(volts, 3)} V`, x(volts), bottom + 20, '#607381', 'center'); }
  label(ctx, 'N', 8, 15);
  if (cal.slope_N_per_V != null) { ctx.lineWidth = 1.8; line(ctx, x(xmin), y(cal.slope_N_per_V * xmin + cal.intercept_N), x(xmax), y(cal.slope_N_per_V * xmax + cal.intercept_N), COLORS[Number($('cal-channel').value) - 1]); ctx.lineWidth = 1; }
  points.forEach(point => { ctx.beginPath(); ctx.arc(x(point.voltage_V), y(point.force_N), 4, 0, Math.PI * 2); ctx.fillStyle = COLORS[Number($('cal-channel').value) - 1]; if (point.included === false) { ctx.strokeStyle = '#8899a4'; ctx.stroke(); } else ctx.fill(); });
}
function drawAll() {
  drawPreview(); drawCalibration();
  const rows = machine?.plot || [];
  const view = $('force-signal-view').value;
  const keys = view === 'raw' ? ['cell1_net_force_N', 'cell2_net_force_N'] : ['cell1_filtered_net_force_N', 'cell2_filtered_net_force_N', ...(view === 'both' ? ['cell1_net_force_N', 'cell2_net_force_N'] : [])];
  if (machine?.recipe?.control_mode === 'force_cycle') keys.push('cell1_target_net_force_N', 'cell2_target_net_force_N');
  drawSeries('live-force-chart', rows, keys, 'N', machine?.recipe?.control_mode === 'force_cycle');
  drawSeries('live-position-chart', rows, ['axis1_position_est_mm', 'axis2_position_est_mm', 'axis1_target_mm', 'axis2_target_mm'], 'mm', true);
}
window.addEventListener('resize', drawAll);

function selectedCalibration() {
  const index = Number($('cal-channel').value) - 1;
  return machine?.calibration_drafts?.[index] || machine?.drafts?.[index] || machine?.calibrations?.[index] || null;
}
function renderCalibration() {
  const channel = Number($('cal-channel').value), cal = selectedCalibration(), latest = machine?.latest || {}, points = cal?.points || [];
  const active = machine?.calibrations?.[channel - 1], draft = machine?.calibration_drafts?.[channel - 1], busy = !activity().connected || activity().moving;
  const average = machine?.stability?.[channel - 1]?.voltage_V;
  text('cal-live-voltage', `${format(average, 4)} V`);
  text('cal-live-force', `${format(average != null && active?.slope_N_per_V != null ? active.slope_N_per_V * average + active.intercept_N : null, 3)} N`);
  text('cal-raw-readout', `Raw input: ${format(latest[`cell${channel}_voltage_V`], 4)} V · saved unchanged. Calibration readout averages the recent window.`);
  text('cal-data-path', machine?.capture?.data_path || `Raw + averaged captures: ${machine?.calibration_capture_dir || 'Documents/LoadFrameRuns/CalibrationCaptures'}`);
  const gain = active?.slope_N_per_V, zeroV = gain ? -active.intercept_N / gain : null;
  text('cal-conversion-summary', `Cell ${channel}: ${active?.source === 'nominal' ? 'NOMINAL / unverified' : active?.ready ? 'Verified measured calibration' : 'No verified conversion'} · gain ${format(gain == null ? null : gain / 4.4482216152605, 3)} lbf/V · zero-force voltage ${format(zeroV, 4)} V · display tare ${format((machine?.tares_N?.[channel - 1] ?? 0) / 4.4482216152605, 3)} lbf. Calibration input is before tare.`);
  text('cal-reset-backup', machine?.calibration_reset_backup ? `Previous settings backed up: ${machine.calibration_reset_backup}` : '');
  disabled($('cal-reset-defaults'), busy || !!machine?.machine?.enabled || !!machine?.capture?.active || !!machine?.manual_steps?.enabled);
  disabled($('cal-clear-tares'), busy || !!machine?.capture?.active);
  $('sim-cal-controls').hidden = !machine?.connection?.simulated;
  text('cal-active', active?.source === 'nominal' ? 'Nominal preset · not independently verified' : active?.calibration_id ? `${active.simulated ? 'Simulation · ' : ''}Active ID ${active.calibration_id.slice(0, 12)}` : 'No active verified calibration');
  text('cal-working-state', draft ? 'Editing a draft. Live force and tests keep using the active calibration until Save & activate.' : 'Showing the active calibration. Begin a new draft or correct a copy to make changes.');
  const tableKey = JSON.stringify({channel, points, slope: cal?.slope_N_per_V, intercept: cal?.intercept_N, draft: !!draft, busy, capture: !!machine?.capture?.active});
  if (tableKey !== calibrationTableKey) {
    calibrationTableKey = tableKey; const tbody = $('cal-points'); tbody.replaceChildren();
    if (!points.length) { const row = document.createElement('tr'), cell = document.createElement('td'); cell.colSpan = 7; cell.className = 'empty'; cell.textContent = 'Capture zero and several known loads. Saved active calibration is retained while editing.'; row.append(cell); tbody.append(row); }
    points.forEach((point, index) => {
      const row = document.createElement('tr'); row.classList.toggle('excluded-point', point.included === false);
      const residual = cal?.slope_N_per_V == null ? null : cal.slope_N_per_V * point.voltage_V + cal.intercept_N - point.force_N;
      [point.mass_kg == null ? `${compact(point.force_N)} N` : `${compact(point.mass_kg)} kg`, format(point.force_N, 4), format(point.voltage_V, 5), `${format(point.voltage_std_V, 5)} / ${format(point.filtering?.raw_voltage_std_V ?? point.voltage_std_V, 5)}`, point.count ?? '—', format(residual, 4)].forEach(value => { const td = document.createElement('td'); td.textContent = value; row.append(td); });
      const actions = document.createElement('td'); actions.className = 'point-actions';
      if (draft) {
        for (const [operation, title] of [['edit', 'Edit load'], ['recapture', 'Recapture'], [point.included === false ? 'include' : 'exclude', point.included === false ? 'Include' : 'Exclude'], ['delete', 'Remove']]) {
          const button = document.createElement('button'); button.className = 'secondary compact'; button.textContent = title; button.disabled = busy || !!machine?.capture?.active;
          button.addEventListener('click', () => pointAction(channel, index, operation)); actions.append(button);
        }
      } else actions.textContent = point.included === false ? 'Excluded from fit' : 'Saved';
      row.append(actions); tbody.append(row);
    });
  }
  const capture = machine?.capture || machine?.calibration_capture;
  if (capture?.active) text('cal-progress', `Capturing load cell ${capture.channel}… ${Math.round((capture.progress ?? 0) * 100)}%`);
  else if (capture?.error) text('cal-progress', capture.error);
  else if (recapturePoint?.channel === channel) text('cal-progress', `Ready to replace point ${recapturePoint.index + 1}. Apply the stated load and capture, or choose Capture as new point.`);
  else if (capture?.status === 'complete') text('cal-progress', capture.result?.passed ? 'Independent check passed. Save and activate this calibration.' : 'Stable reading captured. Apply the next known load, or calculate the fit.');
  else if (capture?.message) text('cal-progress', capture.message);
  const stable = machine?.stability?.[channel - 1];
  text('cal-stability', stable ? `${stable.stable ? '✓ Stable averaged reading' : 'Allow the load to settle'} · averaged σ ${format(stable.std_voltage_V, 5)} V · raw σ ${format(stable.raw_std_voltage_V, 5)} V · ${stable.averaging_ms || 100} ms blocks · ${stable.count || 0} raw readings` : 'Waiting for a fresh voltage window.');
  $('cal-stability').classList.toggle('stable', !!stable?.stable);
  if (cal?.source === 'nominal') {
    text('cal-fit-summary', 'Nominal conversion: force (lbf) = 120 × (voltage − 2.5). Negative = tension; positive = compression. No weights have been captured or independently verified for this preset.');
  } else if (cal?.slope_N_per_V != null) {
    text('cal-fit-summary', `Force = ${format(cal.slope_N_per_V, 6)} × voltage ${cal.intercept_N < 0 ? '−' : '+'} ${format(Math.abs(cal.intercept_N), 6)} N. Maximum fit error: ${format(cal.maximum_residual_N, 4)} N. ${cal.verification?.passed ? 'Independent check passed.' : 'Independent check required before saving.'}`);
  } else text('cal-fit-summary', 'Capture zero and several known loads, then calculate and independently verify the conversion.');
  $('cal-save').disabled = !draft?.ready || !!capture?.active || busy;
  $('cal-capture').disabled = !draft || !!capture?.active || busy;
  $('cal-fit').disabled = !draft || !!capture?.active || busy;
  $('cal-verify').disabled = !draft || draft.slope_N_per_V == null || !!capture?.active || busy;
  $('cal-cancel-draft').disabled = !draft || busy;
  $('cal-copy-active').disabled = !active?.calibration_id || busy || !!capture?.active;
  $('cal-begin').disabled = busy || !!capture?.active;
  drawCalibration();
}
function renderChecklist(containerId, entries) {
  const container = $(containerId), key = JSON.stringify(entries || []);
  if (container.dataset.entries === key) return;
  container.dataset.entries = key; container.replaceChildren();
  for (const entry of entries || []) { const span = document.createElement('span'); span.className = `ready-item${entry.neutral ? ' neutral' : entry.ready ? entry.warning ? ' warning' : '' : ' blocked'}`; span.textContent = entry.message || entry.code; container.append(span); }
}
function faultMessages(mask) {
  const definitions = [
    [1, 'Emergency-stop circuit open', 'Release/check the physical stop circuit, reset the fault, then verify or establish the physical references.'],
    [2, 'Actuator 1 minimum limit', 'Inspect the minimum-travel switch and move away only using the commissioned recovery procedure.'],
    [4, 'Actuator 1 maximum limit', 'Inspect the maximum-travel switch and move away using the commissioned recovery procedure.'],
    [8, 'Actuator 2 minimum limit', 'Inspect the minimum-travel switch and move away using the commissioned recovery procedure.'],
    [16, 'Actuator 2 maximum limit', 'Inspect the maximum-travel switch and move away using the commissioned recovery procedure.'],
    [32, 'Force limit exceeded', 'Inspect the specimen and loading, reduce force safely, and check untared limits before resetting.'],
    [64, 'Load-cell data invalid', 'Check conditioner wiring, voltage range, calibration, and fresh acquisition before resetting.'],
    [128, 'Controller communication lost', 'Check USB/application connection. Reconcile the machine state before resetting; motion will not resume automatically.'],
    [256, 'Acquisition buffer overrun', 'Stop and inspect the incomplete recording. Check communication and the acquisition profile before restarting.'],
    [512, 'Controller timing fault', 'Keep the frame stopped and have a technician inspect timing and firmware diagnostics.'],
    [1024, 'Machine configuration fault', 'Review mechanical settings, travel, calibration, and references.'],
    [2048, 'Electronic Stop All active', 'Inspect the stopped frame, then use Reset electronic stop / fault. Reset does not restart motion.']
  ];
  return definitions.filter(([bit]) => mask & bit).map(([, name, recovery]) => ({name, recovery}));
}
function renderFaultGuidance(faults) {
  const container = $('fault-guidance'); if (!container) return;
  const key = JSON.stringify(faults); if (container.dataset.key === key) return; container.dataset.key = key;
  container.replaceChildren(); container.hidden = !faults.length;
  faults.forEach(fault => { const item = document.createElement('p'), name = document.createElement('strong'); name.textContent = fault.name + '. '; item.append(name, document.createTextNode(fault.recovery)); container.append(item); });
}
async function refreshPresets() {
  const result = await command('recipe_list'), presets = Array.isArray(result) ? result : result.recipes || [];
  const selected = $('recipe-presets').value; $('recipe-presets').replaceChildren(new Option('Choose a saved test…', ''));
  presets.forEach(item => $('recipe-presets').add(new Option(item.name, item.name))); $('recipe-presets').value = selected;
}
async function refreshSavedCalibrations() {
  const channel = Number($('cal-channel').value);
  const result = await command('calibration_list', {channel});
  if (channel !== Number($('cal-channel').value)) return;
  savedCalibrationList = Array.isArray(result) ? result : result.calibrations || [];
  $('saved-calibration').replaceChildren(new Option('Choose a verified calibration…', ''));
  savedCalibrationList.forEach(cal => $('saved-calibration').add(new Option(`${cal.sensor_id} · ${cal.created_utc?.slice(0, 10) || ''} · ${cal.calibration_id.slice(0, 10)}`, cal.calibration_id)));
}
function pointAction(channel, index, operation) {
  const cal = selectedCalibration(), point = cal?.points?.[index]; if (!point) return;
  const dialog = $('cal-point-dialog'); if (dialog.open) return;
  const titles = {edit: 'Correct reference load', exclude: 'Exclude this point from the fit', include: 'Include this point in the fit', delete: 'Remove this captured point', recapture: 'Recapture this reference load'};
  text('cal-point-title', `${titles[operation]} · point ${index + 1}`);
  $('cal-point-force').value = point.force_N; $('cal-point-force-label').hidden = operation !== 'edit'; $('cal-point-reason').value = '';
  const finish = () => { dialog.close(); $('cal-point-accept').removeEventListener('click', apply); $('cal-point-cancel').removeEventListener('click', finish); dialog.removeEventListener('cancel', cancel); };
  const cancel = event => { event.preventDefault(); finish(); };
  const apply = safeAction(async () => {
    const reason = $('cal-point-reason').value.trim(); if (!reason) throw new Error('Enter a short reason so this calibration change can be traced later.');
    if (operation === 'recapture') {
      recapturePoint = {channel, index, reason}; $('cal-unit').value = 'N'; $('cal-load').value = point.force_N;
      text('cal-progress', `Point ${index + 1} selected for recapture. Apply ${compact(point.force_N)} N, let it settle, then Capture stable reading.`); $('cal-new-point').hidden = false;
    } else {
      const parameters = {channel, index, operation, reason}; if (operation === 'edit') parameters.force_N = number('cal-point-force', 'Corrected reference force');
      await command('calibration_point', parameters, 'Calibration draft updated. Recalculate and independently verify it before saving.');
    }
    finish();
  });
  $('cal-point-accept').addEventListener('click', apply); $('cal-point-cancel').addEventListener('click', finish); dialog.addEventListener('cancel', cancel); dialog.showModal();
}
function renderFilterStatus(value) {
  const mode = $('force-signal-view').value, filtered = mode !== 'raw';
  $('filter-info').hidden = !value.connection?.connected;
  $('filter-info').classList.toggle('raw-view', !filtered);
  text('filter-label', filtered ? 'FILTERED force · 25 Hz · 2nd order low-pass' : 'RAW force · filtering bypassed for display');
  text('filter-description', `Raw + filtered data are both saved in ${value.output_dir}/<test>/samples_*.csv. Filter settings: metadata.json. Protection uses raw force.`);
  text('force-view-explanation', mode === 'both' ? 'Solid: 25 Hz filtered · dashed: raw. Both are saved with each test.' : filtered ? `25 Hz filtered force · phase delay at 10 Hz: approximately ${Number(value.filtering?.response_10hz?.equivalent_delay_ms ?? 7.55).toFixed(2)} ms at ${value.filtering?.sample_rate_hz ?? 100} Hz sampling. Raw and filtered measurements are saved together.` : 'RAW force · unfiltered. Filtered measurements are also saved with each test.');
  if (value.recipe?.control_mode === 'force_cycle') text('force-view-explanation', $('force-view-explanation').textContent + ' Dash-dot lines: requested net load targets. The local controller uses its separate 20 Hz feedback filter.');
}
$('force-signal-view').addEventListener('change', () => { if (machine) updateState(machine); });
$('cal-open-data').addEventListener('click', safeAction(async () => { await command('open_calibration_folder'); }));
$('cal-clear-tares').addEventListener('click', safeAction(async () => { await command('clear_tare', {channel: 0}, 'Both force tares cleared. Readings now show force before tare.'); }));
$('cal-reset-defaults').addEventListener('click', safeAction(async () => {
  const simulated = !!machine?.connection?.simulated;
  if (!await confirmAction('Restore default calibration for both cells?', simulated ? 'Back up both current profiles, discard drafts, clear force tares, and reconnect the virtual controller with its default profiles.' : 'Back up both profiles and drafts, clear force tares, then reconnect the Mega with the nominal 0 V = −300 lbf, 2.5 V = zero, 5 V = +300 lbf mapping. This clears controller position references. The nominal profile does not change the conditioner’s hardware voltage range.', 'Back up & restore defaults')) return;
  await command('calibration_reset_defaults', {confirmed: true}, 'Default profiles restored; force tares cleared. Measured calibrations were backed up.');
  $('force-signal-view').value = 'filtered'; recapturePoint = null;
  if (machine) updateState(machine);
}));
function renderLoadWarnings(value) {
  const connected = !!value.connection?.connected, monitor = value.load_warnings || {}, cells = monitor.cells || [];
  const problems = cells.filter(cell => cell.status !== 'normal');
  const overload = cells.some(cell => cell.status === 'overload' || cell.status === 'saturated');
  $('load-warning').hidden = !connected || !problems.length;
  $('load-warning').classList.toggle('overload', overload);
  text('load-warning', problems.map(cell => {
    const label = `Load cell ${cell.channel}`;
    if (cell.status === 'overload') return `${label}: ${format(cell.force_lbf, 1)} lbf ${cell.direction} · OVER 200 lbf${cell.nominal ? ' (nominal)' : ''}`;
    if (cell.status === 'saturated') return `${label}: voltage at ADC limit · load magnitude unavailable; check load and conditioner`;
    return `${label}: fresh valid force unavailable · 200 lbf warning cannot be evaluated`;
  }).join(' | ') + (overload ? '. Warning uses force before tare. Force stop limits are configured separately.' : ''));
  $('load-monitor-summary').hidden = !connected || !!problems.length;
  text('load-monitor-summary', cells.map(cell => `Cell ${cell.channel}: ${format(cell.force_lbf, 1)} lbf${cell.force_lbf == null ? '' : ` ${cell.direction}`}${cell.nominal ? ' · nominal / unverified' : ''}`).join(' | ') + ' · RAW before tare · warning above ±200 lbf');
  const table = $('nominal-reference-rows');
  if (!table.children.length) {
    for (const point of value.load_cell_defaults?.reference_table || []) {
      const row = document.createElement('tr');
      [format(point.conditioned_voltage_V, 2), format(point.force_lbf, 0), format(point.force_N, 2), point.force_lbf < 0 ? 'Tension' : point.force_lbf > 0 ? 'Compression' : 'Zero'].forEach(value => { const td = document.createElement('td'); td.textContent = value; row.append(td); });
      table.append(row);
    }
  }
}
function updateState(value) {
  uiAvailable = true;
  machine = value;
  interactionDiagnostics.stateUpdates++; interactionDiagnostics.lastStateAt = Date.now();
  const connection = value.connection || {}, status = value.machine || {}, latest = value.latest || {}, run = value.run || {};
  const machineState = typeof status === 'string' ? status : status.state || status.name || 'Disconnected';
  const phase = machineState === 'MANUAL' ? 'Manual positioning' : !value.phase || /^(Connected\/Disarmed|Disconnected)$/.test(value.phase) ? machineState : value.phase;
  const connected = !!connection.connected, simulated = !!connection.simulated;
  renderLoadWarnings(value);
  renderFilterStatus(value);
  if (connected && $('device-mode').value !== (simulated ? 'simulation' : 'serial')) $('device-mode').value = simulated ? 'simulation' : 'serial';
  $('connection-pill').classList.toggle('connected', connected); $('connection-pill').classList.toggle('simulated', connected && simulated);
  text('connection-label', connected ? simulated ? 'SIMULATION · virtual frame' : `Arduino Mega · ${connection.port || 'connected'}` : 'Frame disconnected');
  text('machine-state', String(phase).replaceAll('_', ' '));
  text('device-description', connected ? simulated ? 'Virtual inputs and motors. No physical frame is controlled.' : 'Arduino Mega connected. Voltage inputs and interlocks are read on the controller.' : 'Choose simulation to explore the complete workflow, or connect the Arduino Mega.');
  text('footer-text', connected && simulated ? 'SIMULATION — virtual loads and motor motion' : 'Load frame operator application');
  for (const i of [1, 2]) {
    const referenced = connected && !value.mechanical_setup_required && !!(Number(status.reference_mask) & (1 << (i - 1)));
    text(`position-${i}`, referenced ? format(latest[`axis${i}_position_est_mm`], 3) : '—');
    text(`position-reference-${i}`, !connected ? 'Connect the controller to read position.' : referenced ? 'Physical reference established · position estimated from motor steps.' : `Not referenced · controller counter ${Number(status[`position${i}_steps`] ?? 0).toLocaleString()} steps. Establish the known physical position in Machine setup.`);
    text(`position-force-${i}`, `${format(latest[`cell${i}_${$('force-signal-view').value === 'raw' ? '' : 'filtered_'}net_force_N`], 3)} N`);
    text(`live-force-${i}`, `${format(latest[`cell${i}_${$('force-signal-view').value === 'raw' ? '' : 'filtered_'}net_force_N`], 3)} N`);
    text(`live-voltage-${i}`, `Raw ${format(latest[`cell${i}_voltage_V`], 4)} V · filtered ${format(latest[`cell${i}_filtered_voltage_V`], 4)} V`);
    const signal = $('force-signal-view').value === 'raw' ? '' : 'filtered_';
    const lbf = latest[`cell${i}_${signal}net_force_lbf`], nominal = value.calibrations?.[i - 1]?.source === 'nominal';
    const description = `${format(lbf, 2)} lbf · ${lbf == null ? 'unavailable' : lbf < 0 ? 'tension' : lbf > 0 ? 'compression' : 'zero'}${nominal ? ' · nominal' : ''} · ${signal ? 'filtered 25 Hz' : 'RAW'}`;
    text(`position-force-lbf-${i}`, description); text(`live-force-lbf-${i}`, description);
  }
  const contactNames = ['Emergency-stop circuit · D22', 'Actuator 1 minimum limit · D23', 'Actuator 1 maximum limit · D24', 'Actuator 2 minimum limit · D25', 'Actuator 2 maximum limit · D26'];
  const limitsNO = (value.capabilities?.limit_contact_type || connection.capabilities?.limit_contact_type) === 'normally_open';
  const stopMonitored = (value.capabilities?.emergency_stop_monitored ?? connection.capabilities?.emergency_stop_monitored) !== false;
  text('contact-profile-note', !connected ? 'Connect the controller to read its contact profile.' : simulated ? 'These are simulated protection inputs.' : (stopMonitored ? 'D22 monitors an NC stop contact. ' : 'The physical E-stop cuts actuator power directly; its state is not available to Arduino. Use GUI Stop All before restoring power, then verify position references. ') + (limitsNO ? 'D23–D26 use NO contacts that close at the limits. An open input does not establish switch installation.' : 'This firmware uses NC travel-limit contacts.'));
  $('commissioning-model-note').hidden = !value.commissioning_draft;
  if (value.commissioning_draft) text('commissioning-model-note', 'Provisional step-count model: ' + value.commissioning_draft.axes.map(axis => `actuator ${axis.axis}, 0–${axis.full_stroke_steps} steps, proposed midpoint ${axis.proposed_current_reference_steps} steps`).join('; ') + '. Draft only; not applied to the controller. The millimeter scale is unknown.');
  const contacts = connected ? contactNames.map((name, index) => {
    if (!index && !stopMonitored) return {ready: true, neutral: true, message: 'Physical E-stop: external actuator power cutoff · not monitored by Arduino'};
    const active = !!(status.interlock_active_mask & (1 << index)), normallyOpen = index > 0 && limitsNO;
    return {ready: !active, message: `${name} · ${normallyOpen ? 'NO' : 'NC'}: ${normallyOpen ? active ? 'closed / limit reached' : 'open / not triggered' : active ? 'open / tripped' : 'closed / healthy'}`};
  }) : [];
  renderChecklist('interlocks', [...contacts, ...(value.readiness || []).filter(item => ['reference', 'axes', 'fault'].includes(item.code))]);
  const operation = activity(), running = operation.automatic;
  const resetBlocked = !connected || operation.moving || !!(status.interlock_active_mask & 1);
  disabled($('reset-fault'), resetBlocked);
  $('reset-fault').title = status.interlock_active_mask & 1 ? 'D22 is still open. Install/check the normally closed emergency-stop circuit before Reset.' : !connected ? 'Connect the controller first.' : '';
  document.querySelectorAll('.normal-stop').forEach(button => { button.disabled = !connected || !operation.moving; });
  document.querySelectorAll('.zero-axis,#zero-both,#save-mechanics,#set-reference').forEach(button => { disabled(button, !connected || operation.moving); });
  document.querySelectorAll('.tare-cell').forEach(button => { const stable = !!value.stability?.[Number(button.dataset.channel) - 1]?.stable; disabled(button, !connected || operation.moving || !stable); button.title = stable ? 'Set the display tare from the recent stable averaged voltage' : 'Wait for a stable averaged reading before tare'; });
  connectionControls(); renderManualReadiness();
  const faulted = String(machineState).toLowerCase().includes('fault') || !!status.fault;
  if ($('stop-dialog').open) text('stop-dialog-state', !connected ? 'Connection unavailable. Device state is unknown.' : faulted ? 'Device reports motion inhibited. Reset is required before another operation.' : `Device state: ${machineState}`);
  const elapsed = run.elapsed_s ?? latest.elapsed_s ?? 0, duration = run.duration_s ?? value.recipe?.duration_s ?? 0;
  text('live-elapsed', clock(elapsed)); text('live-remaining', run.active ? `${clock(Math.max(0, duration - elapsed))} remaining` : run.status ? `Run ${run.status}` : 'No active test');
  text('live-rate', `${compact(value.measured_rate_hz ?? value.acquisition?.measured_rate_hz ?? value.recipe?.rate_hz)} Hz`);
  text('live-count', `${Number(run.rows_written ?? run.rows ?? run.scans ?? run.samples ?? 0).toLocaleString()} scans recorded`);
  text('live-status', run.phase || value.phase || run.status || machineState);
  const gaps = run.gaps ?? value.acquisition?.gaps ?? 0;
  const flags = Number(latest.quality_flags) || 0, issues = [];
  if (gaps) issues.push(`${gaps} missing scans`);
  if (flags & 12) issues.push('voltage at ADC limit');
  if (flags & 3072) issues.push('outside calibrated force range');
  if (flags & 256) issues.push('acquisition overrun');
  if (flags & 512) issues.push('host connection lost');
  if (value.latest && (flags & 3) !== 3) issues.push('invalid sensor reading');
  text('live-quality', issues.length ? `Data quality: ${issues.join(' · ')}` : 'Data quality: no reported gaps');
  $('live-progress').style.width = `${Math.max(0, Math.min(100, duration ? elapsed / duration * 100 : 0))}%`;
  if (run.directory || run.run_dir) { currentRun = run.directory || run.run_dir; text('live-run-dir', currentRun); }
  const faults = faultMessages(Number(status.fault_mask) || 0);
  text('live-error', faults.length ? faults.map(item => item.name + ': ' + item.recovery).join(' ') : value.error || run.error || '');
  renderFaultGuidance(faults);
  if (run.specimen) text('live-title', run.specimen);
  if (exportJob && value.jobs?.[exportJob]) {
    const job = value.jobs[exportJob];
    if (job.status === 'complete') {
      text('export-status', `CSV export saved: ${job.result.output || job.result.output_path || job.result.path} · ${Number(job.result.rows || 0).toLocaleString()} rows`);
      exportJob = null; $('export-csv').disabled = false;
    } else if (job.status === 'error') {
      text('export-status', job.error); exportJob = null; $('export-csv').disabled = false;
    }
  }
  for (const [jobId, targetId] of pickerJobs) {
    const job = value.jobs?.[jobId]; if (!job || !['complete', 'error'].includes(job.status)) continue;
    pickerJobs.delete(jobId);
    if (job.status === 'error') note(job.error, true);
    else if (!job.result?.cancelled && job.result?.path) { $(targetId).value = job.result.path; $(targetId).dispatchEvent(new Event('input', {bubbles: true})); }
  }
  portsSnapshot = value.ports || []; renderPorts();
  const rates = value.capabilities?.supported_rates_hz || connection.capabilities?.supported_rates_hz || value.capabilities?.supported_rates || value.supported_rates || [100];
  if (JSON.stringify(rates) !== $('sample-rate').dataset.rates) {
    const selectedRate = $('sample-rate').value; $('sample-rate').dataset.rates = JSON.stringify(rates); $('sample-rate').replaceChildren();
    rates.forEach(rate => $('sample-rate').add(new Option(`${rate.toLocaleString()} Hz per load cell${rate > 100 ? ' · experimental' : ''}${simulated ? ' · simulation' : ''}`, rate))); $('sample-rate').value = rates.includes(Number(selectedRate)) ? selectedRate : String(rates[0]);
  }
  if (firstState) {
    firstState = false; if (value.recipe) loadRecipe(value.recipe, {restoring: true});
    if (value.output_dir) $('output-dir').value = value.output_dir;
    [1, 2].forEach(i => {
      const c = config(i - 1); if (c.steps_per_mm) $(`machine-${i}-steps`).value = c.steps_per_mm;
      if (c.minimum_mm != null) $(`machine-${i}-min`).value = c.minimum_mm;
      if (c.maximum_mm != null) $(`machine-${i}-max`).value = c.maximum_mm;
      if (c.max_speed_mm_s != null) $(`machine-${i}-speed`).value = c.max_speed_mm_s;
      if (c.acceleration_mm_s2 != null) $(`machine-${i}-accel`).value = c.acceleration_mm_s2;
      $(`machine-${i}-invert`).checked = !!c.invert_direction;
    });
    if (!connected) showPage(window.WorkspaceUI ? 'position' : 'settings');
    refreshPresets().catch(() => {});
  }
  if (!$('adc-reference').dataset.dirty && document.activeElement !== $('adc-reference')) $('adc-reference').value = Number(value.capabilities?.adc_reference_V ?? connection.capabilities?.adc_reference_V ?? 5).toFixed(3);
  if (window.TestSetupUI) window.TestSetupUI.render();
  renderCalibration(); renderDraftStatus(); drawAll();
  window.dispatchEvent(new CustomEvent('loadframe:state', {detail: value}));
}
async function pollState() {
  if (polling) return;
  polling = true;
  try { await request('state', null, 2000); }
  catch (error) {
    uiAvailable = false;
    text('load-monitor-summary', 'Load readings unavailable · application connection lost');
    $('load-warning').hidden = false; $('load-warning').classList.remove('overload');
    text('load-warning', 'Load monitoring unavailable · application connection lost. The 200 lbf warning cannot be evaluated.');
    text('connection-label', 'Application connection lost'); $('connection-pill').classList.remove('connected');
    stopAllJogs(); connectionControls(); renderManualReadiness(); renderDraftStatus(); renderCalibration();
    document.querySelectorAll('.zero-axis,#zero-both,#save-mechanics,#set-reference,.tare-cell,#reset-fault').forEach(button => disabled(button, true));
    for (const i of [1, 2]) {
      text(`position-${i}`, '—'); text(`position-reference-${i}`, 'Position unavailable · application connection lost.');
      text(`position-force-${i}`, '— N'); text(`live-force-${i}`, '— N'); text(`live-voltage-${i}`, '— V');
      text(`position-force-lbf-${i}`, '— lbf · unavailable'); text(`live-force-lbf-${i}`, '— lbf · unavailable');
    }
    text('cal-live-voltage', '— V'); text('cal-live-force', '— N');
    text('machine-state', 'State unknown');
    if ($('stop-dialog').open) text('stop-dialog-state', 'Application connection lost. Device state is unknown.');
  } finally { polling = false; }
}

$('connect-device').addEventListener('click', safeAction(async () => {
  if (connectionPending) return;
  const mode = $('device-mode').value, port = $('serial-port').value;
  if (mode === 'serial' && !port) { note('Select the Arduino Mega serial port.', true); return; }
  connectionPending = {action: 'connect', mode, port}; connectionControls();
  try {
    await command('connect', {mode, port}, mode === 'simulation' ? 'Virtual load frame connected. All motion and loads are simulated.' : 'Arduino Mega connected.');
    if (machine?.recipe) loadRecipe(machine.recipe, {restoring: true});
    if (activity().faulted) { showPage('position'); note('Arduino Mega connected. Motion is blocked; review the protection and machine status below.', true); }
    else showPage('position');
  } finally { connectionPending = null; if (machine) updateState(machine); else connectionControls(); }
}));
$('device-mode').addEventListener('change', connectionControls);
$('disconnect-device').addEventListener('click', safeAction(async () => {
  if (connectionPending) return;
  if (activity().moving && !await confirmAction('Stop and disconnect?', 'The current motion will stop and any active recording will be saved before the device is disconnected.', 'Stop, save & disconnect')) return;
  connectionPending = {action: 'disconnect'}; connectionControls();
  try { stopAllJogs(); await command('disconnect', {stop_and_save: true}, 'Device disconnected.'); }
  finally { connectionPending = null; if (machine) updateState(machine); else connectionControls(); }
}));
$('reset-fault').addEventListener('click', safeAction(() => command('reset_fault', {}, 'Reset requested. Check readiness before starting a new operation.')));
$('save-mechanics').addEventListener('click', safeAction(async () => {
  const axes = [1, 2].map(i => ({steps_per_mm: number(`machine-${i}-steps`, 'Steps per mm', .001, 1000000), minimum_mm: number(`machine-${i}-min`, 'Minimum travel'), maximum_mm: number(`machine-${i}-max`, 'Maximum travel'), max_speed_mm_s: number(`machine-${i}-speed`, 'Maximum speed', .001, 1000), acceleration_mm_s2: $(`machine-${i}-accel`) ? number(`machine-${i}-accel`, 'Acceleration', .001) : 20, invert_direction: $(`machine-${i}-invert`)?.checked || false}));
  axes.forEach((axis, index) => {
    if (axis.minimum_mm >= axis.maximum_mm) throw new Error(`Actuator ${index + 1}: minimum travel must be below maximum travel.`);
    if (axis.steps_per_mm * axis.max_speed_mm_s > 5000) throw new Error(`Actuator ${index + 1}: maximum speed exceeds 5,000 steps/s. Reduce it before applying settings.`);
  });
  if (!await confirmSetup('Apply mechanical settings?')) return;
  await command('machine_config', {axes, setup_confirmed: true}, 'Mechanical settings applied. Establish the physical reference for both actuators before motion.');
  renderDraftStatus();
}));
$('set-reference').addEventListener('click', safeAction(async () => {
  const axis = Number($('reference-axis').value), position_mm = number('reference-position', 'Known machine position');
  const settings = config(axis - 1);
  if (position_mm < settings.minimum_mm || position_mm > settings.maximum_mm) throw new Error('Known reference position must be inside the configured machine travel.');
  if (!await confirmSetup('Establish physical reference?')) return;
  await command('reference', {axis, position_mm, setup_confirmed: true}, `Actuator ${axis} physical reference set.`);
}));
async function zeroDistance(axis) {
  const centers = [1, 2].map(i => Number($(`axis-${i}-center`).value) + zeroMm(i - 1));
  await command('zero', {axis}, axis ? `Actuator ${axis} distance zeroed.` : 'Both displayed distances zeroed.');
  centers.forEach((center, index) => { if (Number.isFinite(center)) $(`axis-${index + 1}-center`).value = Number((center - zeroMm(index)).toFixed(8)); });
  updatePreview();
}
$('zero-both').addEventListener('click', safeAction(() => zeroDistance(0)));
document.querySelectorAll('.zero-axis').forEach(button => button.addEventListener('click', safeAction(() => zeroDistance(Number(button.dataset.axis)))));
document.querySelectorAll('.tare-cell').forEach(button => button.addEventListener('click', safeAction(() => command('tare', {channel: Number(button.dataset.channel)}, `Load cell ${button.dataset.channel} force tared. Calibration is unchanged.`))));
document.querySelectorAll('.step-axis').forEach(button => button.addEventListener('click', safeAction(() => {
  const axis = Number(button.dataset.axis); return command('move', {axis, delta_mm: Number(button.dataset.direction) * number(`increment-${axis}`, 'Move increment', .001, 10), speed_mm_s: number(`jog-speed-${axis}`, 'Move speed', .01, 20)});
})));
function stopJog(axis) {
  const jog = jogs.get(axis); if (!jog) return;
  clearInterval(jog.timer); jog.button.classList.remove('held'); jogs.delete(axis);
  request('command', jog.manual ? {action: 'manual_stop', axis, jog_id: jog.identity} : {action: 'jog_stop', axis}, 1000).catch(() => {});
}
function stopAllJogs() { [...jogs.keys()].forEach(stopJog); }
function stopPositioning() {
  stopAllJogs();
  if (machine?.manual_steps?.enabled) request('command', {action: 'manual_stop'}, 1000).catch(() => {});
}
function startManualJog(button) {
  if (button.disabled) return;
  const axis = Number(button.dataset.axis), session = machine?.manual_steps;
  if (!session?.enabled) return;
  stopAllJogs();
  const identity = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}`;
  const data = {action: 'manual_jog', control_id: session.control_id, motion_epoch: session.motion_epoch, jog_id: identity,
    axis, direction: Number(button.dataset.direction), speed: manualSelection[axis]};
  let inFlight = false;
  const renew = async () => {
    if (inFlight || !jogs.has(axis)) return;
    inFlight = true;
    try { await request('command', data, 750); }
    catch (error) { stopJog(axis); note(error.message, true); }
    finally { inFlight = false; }
  };
  button.classList.add('held');
  jogs.set(axis, {button, identity, manual: true, timer: setInterval(renew, 70)}); renew();
}
document.querySelectorAll('.manual-jog').forEach(button => {
  button.addEventListener('pointerdown', event => { event.preventDefault(); button.setPointerCapture?.(event.pointerId); startManualJog(button); });
  ['pointerup', 'pointercancel', 'lostpointercapture', 'blur'].forEach(name => button.addEventListener(name, () => stopJog(Number(button.dataset.axis))));
  button.addEventListener('keydown', event => { if ([' ', 'Enter'].includes(event.key)) { event.preventDefault(); if (!event.repeat) startManualJog(button); } });
  button.addEventListener('keyup', event => { if ([' ', 'Enter'].includes(event.key)) stopJog(Number(button.dataset.axis)); });
});
function startJog(button) {
  if (button.disabled) return;
  const axis = Number(button.dataset.axis); stopJog(axis);
  let speed; try { speed = number(`jog-speed-${axis}`, 'Jog speed', .01, 20); } catch (error) { note(error.message, true); return; }
  const data = {action: 'jog', axis, direction: Number(button.dataset.direction), speed_mm_s: speed, lease_ms: 250};
  let inFlight = false;
  const renew = async () => {
    if (inFlight || !jogs.has(axis)) return; inFlight = true;
    try { await request('command', data, 750); } catch (error) { stopJog(axis); note(error.message, true); } finally { inFlight = false; }
  };
  button.classList.add('held'); jogs.set(axis, {button, timer: setInterval(renew, 80)}); renew();
}
document.querySelectorAll('.jog').forEach(button => {
  button.addEventListener('pointerdown', event => { event.preventDefault(); button.setPointerCapture?.(event.pointerId); startJog(button); });
  ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(name => button.addEventListener(name, () => stopJog(Number(button.dataset.axis))));
  button.addEventListener('keydown', event => { if ([' ', 'Enter'].includes(event.key)) { event.preventDefault(); if (!event.repeat) startJog(button); } });
  button.addEventListener('keyup', event => { if ([' ', 'Enter'].includes(event.key)) stopJog(Number(button.dataset.axis)); });
  button.addEventListener('blur', () => stopJog(Number(button.dataset.axis)));
});
window.addEventListener('blur', stopPositioning);
document.addEventListener('visibilitychange', () => { if (document.hidden) stopPositioning(); });
window.addEventListener('pagehide', () => { stopAllJogs(); fetch(API + 'command', {method: 'POST', headers: {Authorization: `Bearer ${token}`, 'Content-Type': 'application/json'}, body: JSON.stringify({action: 'stop'}), keepalive: true}).catch(() => {}); });
$('start-test').addEventListener('click', safeAction(async () => {
  $('start-test').disabled = true;
  const value = recipe(true); await command('configure', {recipe: value});
  if (value.control_mode && value.control_mode !== 'position_sine' && !await confirmAction('Review and start test?', $('start-summary').textContent + (value.control_mode === 'force_cycle' ? '\nLoad feedback requires physical tuning. Begin at low load and frequency with the specified travel and speed bounds.' : ''), 'Start & record')) return;
  const parameters = {specimen: $('specimen').value.trim() || 'Load frame test', operator: $('operator').value.trim()};
  if ($('output-dir').value.trim()) parameters.output_dir = $('output-dir').value.trim();
  await command('start', parameters, 'Test start requested. Recording begins automatically.'); recipeDirty = false; showPage('run');
}));
document.querySelectorAll('.normal-stop').forEach(button => button.addEventListener('click', safeAction(async () => {
  const manual = activity().manual && !activity().automatic;
  stopAllJogs(); await command('stop', {}, manual ? 'Manual motion stopped. No fault reset is needed.' : 'Stopping the test and saving recorded data.');
  if (!manual) showPage('run');
})));
$('stop-all').addEventListener('click', safeAction(async () => {
  stopAllJogs(); text('stop-dialog-state', 'Waiting for device confirmation…');
  if (!$('stop-dialog').open) $('stop-dialog').showModal();
  try { await command('stop_all'); } catch (_) { text('stop-dialog-state', 'Stop could not be confirmed. Device state is unknown.'); }
}));
$('close-stop-dialog').addEventListener('click', () => $('stop-dialog').close());

function referenceLoad() {
  const value = number('cal-load', 'Reference load'), unit = $('cal-unit').value;
  return unit === 'lbf' ? {force_N: value * 4.4482216152605} : unit === 'N' ? {force_N: value} : {mass_kg: value * (unit === 'g' ? .001 : 1)};
}
$('cal-channel').addEventListener('change', () => {
  recapturePoint = null; $('cal-new-point').hidden = true;
  const cal = selectedCalibration(); $('cal-sensor').value = cal?.sensor_id || ''; $('cal-conditioner').value = cal?.conditioner_id || '';
  text('cal-progress', 'Capture zero and several known loads, then fit and verify.'); renderCalibration(); refreshSavedCalibrations().catch(() => {});
});
$('cal-begin').addEventListener('click', safeAction(async () => {
  const draft = machine?.calibration_drafts?.[Number($('cal-channel').value) - 1];
  if (draft?.points?.length && !await confirmAction('Replace unfinished calibration draft?', 'The current draft point table will be replaced. The active saved calibration remains unchanged.', 'Begin new draft')) return;
  await command('calibration_begin', {channel: Number($('cal-channel').value), sensor_id: $('cal-sensor').value.trim() || `Load cell ${$('cal-channel').value}`, conditioner_id: $('cal-conditioner').value.trim()}, 'Calibration started. Remove applied load and capture the baseline first.');
  recapturePoint = null; $('cal-new-point').hidden = true;
}));
$('sim-apply-load').addEventListener('click', safeAction(() => {
  const load = referenceLoad(); return command('set_simulated_load', {channel: Number($('cal-channel').value), force_N: load.force_N ?? load.mass_kg * 9.80665}, 'Virtual reference load applied. Allow the reading to settle before capturing.');
}));
$('cal-capture').addEventListener('click', safeAction(async () => {
  const channel = Number($('cal-channel').value), parameters = {channel, ...referenceLoad(), duration_s: number('cal-window', 'Capture duration', .5, 30)};
  if (recapturePoint?.channel === channel) Object.assign(parameters, {point_index: recapturePoint.index, reason: recapturePoint.reason});
  await command('calibration_capture', parameters);
  recapturePoint = null; $('cal-new-point').hidden = true;
  text('cal-progress', 'Capturing a stable voltage window…');
}));
$('cal-fit').addEventListener('click', safeAction(() => command('calibration_fit', {channel: Number($('cal-channel').value), tolerance_N: number('cal-tolerance', 'Fit tolerance', .000001)}, 'Fit calculated. Apply a different check weight for independent verification.')));
$('cal-verify').addEventListener('click', safeAction(() => command('calibration_verify', {channel: Number($('cal-channel').value), ...referenceLoad(), duration_s: number('cal-window', 'Capture duration', .5, 30), tolerance_N: number('cal-tolerance', 'Check tolerance', .000001)}, 'Independent check capture started.')));
$('cal-save').addEventListener('click', safeAction(async () => { await command('calibration_save', {channel: Number($('cal-channel').value)}, 'Calibration saved and activated. This cell’s previous force tare was cleared; tare again only after the reading has settled.'); await refreshSavedCalibrations(); }));

async function refreshRuns() {
  const result = await command('list_runs'), runs = Array.isArray(result) ? result : result.runs || [];
  const container = $('run-list'); container.replaceChildren();
  if (!runs.length) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = 'No saved tests yet. Start a test to record your first run.'; container.append(p); }
  runs.forEach(run => {
    const button = document.createElement('button'); button.className = 'run-entry';
    const title = document.createElement('strong'), detail = document.createElement('small');
    title.textContent = run.specimen || run.name || run.run_uuid || 'Recorded test';
    detail.textContent = `${run.simulated ? 'SIMULATION · ' : ''}${run.started_utc || run.created_utc || ''} · ${run.status || 'saved'} · ${Number(run.rows_written ?? run.rows ?? run.samples ?? 0).toLocaleString()} scans`;
    button.append(title, detail); button.addEventListener('click', () => {
      selectedRun = run; const directory = run.directory || run.run_dir || run.path || '';
      $('export-run-dir').value = directory; $('export-path').value = '';
      text('result-title', title.textContent); text('result-summary', detail.textContent);
      $('manifest-view').hidden = true; container.querySelectorAll('.run-entry').forEach(b => b.classList.toggle('selected', b === button));
      window.dispatchEvent(new CustomEvent('loadframe:run-selected', {detail: run}));
    }); container.append(button);
  });
}
$('refresh-runs').addEventListener('click', safeAction(refreshRuns));
async function openFolder(path) {
  if (!path) { note('Start a test or select a saved run first.', true); return; }
  await command('open_folder', {run_dir: path});
}
$('live-open-folder').addEventListener('click', safeAction(() => openFolder(currentRun)));
$('results-open-folder').addEventListener('click', safeAction(() => openFolder($('export-run-dir').value)));
$('results-manifest').addEventListener('click', safeAction(async () => {
  const path = $('export-run-dir').value; if (!path) throw new Error('Select a saved test first.');
  const result = await command('read_manifest', {run_dir: path}); text('manifest-view', JSON.stringify(result, null, 2)); $('manifest-view').hidden = false;
}));
$('export-csv').addEventListener('click', safeAction(async () => {
  const run_dir = $('export-run-dir').value.trim(); if (!run_dir) throw new Error('Select a saved run or enter its folder.');
  const parameters = {run_dir};
  if ($('export-path').value.trim()) parameters.output_path = $('export-path').value.trim();
  if ($('export-start').value !== '') parameters.start_s = number('export-start', 'Export start time');
  if ($('export-end').value !== '') parameters.end_s = number('export-end', 'Export end time');
  if ($('export-resolution').value) parameters.average_hz = Number($('export-resolution').value);
  const choice = $('export-channels')?.value || 'all';
  const identity = ['run_id', 'session_id', 'sample_seq', 'device_time_us', 'elapsed_s', 'host_rx_utc'];
  const quality = ['machine_state', 'quality_flags'];
  const groups = {
    forces: ['cell1_force_N', 'cell2_force_N', 'cell1_net_force_N', 'cell2_net_force_N', 'cell1_force_lbf', 'cell2_force_lbf', 'cell1_net_force_lbf', 'cell2_net_force_lbf', 'cell1_over_200lbf', 'cell2_over_200lbf'],
    cell1: ['cell1_adc_raw', 'cell1_voltage_V', 'cell1_force_N', 'cell1_net_force_N', 'cell1_force_lbf', 'cell1_net_force_lbf', 'cell1_over_200lbf', 'axis1_position_est_mm', 'axis1_target_steps'],
    cell2: ['cell2_adc_raw', 'cell2_voltage_V', 'cell2_force_N', 'cell2_net_force_N', 'cell2_force_lbf', 'cell2_net_force_lbf', 'cell2_over_200lbf', 'axis2_position_est_mm', 'axis2_target_steps'],
    filtered: ['cell1_filtered_voltage_V', 'cell2_filtered_voltage_V', 'cell1_filtered_force_N', 'cell2_filtered_force_N', 'cell1_filtered_net_force_N', 'cell2_filtered_net_force_N', 'cell1_filtered_force_lbf', 'cell2_filtered_force_lbf', 'cell1_filtered_net_force_lbf', 'cell2_filtered_net_force_lbf', 'cell1_filter_settled', 'cell2_filter_settled'],
    raw: ['cell1_adc_raw', 'cell2_adc_raw', 'cell1_voltage_V', 'cell2_voltage_V'],
    position: ['axis1_position_est_steps', 'axis2_position_est_steps', 'axis1_position_est_mm', 'axis2_position_est_mm', 'axis1_target_steps', 'axis2_target_steps']
  };
  if (['forces', 'cell1', 'cell2'].includes(choice)) {
    for (const i of choice === 'cell1' ? [1] : choice === 'cell2' ? [2] : [1, 2]) groups[choice].push(...['filtered_voltage_V', 'filtered_force_N', 'filtered_net_force_N', 'filtered_force_lbf', 'filtered_net_force_lbf', 'filter_settled'].map(key => `cell${i}_${key}`));
  }
  if (groups[choice]) parameters.columns = [...identity, ...groups[choice], ...quality];
  text('export-status', 'Exporting selected data…'); const result = await command('export', parameters);
  if (result.job_id) { exportJob = result.job_id; $('export-csv').disabled = true; }
  else text('export-status', result.message || `CSV export saved: ${result.output_path || result.output || result.path || 'inside the run folder'}`);
}));

/* Public pure helpers make preview/coordinate behavior testable without hardware. */
window.LoadFrameUI = {waveform, clock, recipe, zeroMm, loadRecipe, updateState, showPage};
window.LoadFrameAPI = {command, note};
window.addEventListener('loadframe:history-interval', event => {
  if ($('export-run-dir').value !== event.detail.run_dir) return;
  $('export-start').value = event.detail.start_s ?? ''; $('export-end').value = event.detail.end_s ?? '';
});
$('export-start').removeAttribute('min'); $('export-end').removeAttribute('min');
const channelLabel = document.createElement('label'); channelLabel.textContent = 'Channels to export';
const channelSelect = document.createElement('select'); channelSelect.id = 'export-channels';
for (const [value, name] of [['all', 'All recorded channels'], ['forces', 'Both load-cell forces'], ['cell1', 'Load cell / actuator 1'], ['cell2', 'Load cell / actuator 2'], ['raw', 'Raw ADC and voltages'], ['filtered', 'Filtered voltages and forces'], ['position', 'Estimated actuator positions and targets']]) channelSelect.add(new Option(name, value));
channelLabel.append(channelSelect); $('export-resolution').closest('label').before(channelLabel);

/* Routine path selection opens a native file dialog from this application. */
function addBrowse(inputId, kind, labelText) {
  const input = $(inputId), wrapper = document.createElement('span'); wrapper.className = 'path-choice'; input.before(wrapper); wrapper.append(input);
  const button = document.createElement('button'); button.className = 'secondary'; button.type = 'button'; button.textContent = labelText || 'Browse…';
  button.addEventListener('click', safeAction(async event => {
    event.preventDefault();
    const result = await command('choose_path', {kind, initial_path: input.value.trim() || machine?.output_dir || ''});
    pickerJobs.set(result.job_id, inputId);
  })); wrapper.append(button);
}
addBrowse('output-dir', 'directory'); addBrowse('export-path', 'csv');

const faultBox = document.createElement('div'); faultBox.id = 'fault-guidance'; faultBox.className = 'fault-guidance'; faultBox.hidden = true; $('reset-fault').before(faultBox);
const analogSetup = document.createElement('section'); analogSetup.className = 'analog-setup';
analogSetup.innerHTML = '<hr><h2>Load-cell voltage inputs</h2><p class="small"><strong>Load cell 1 → A0 · Load cell 2 → A1</strong><br>Conditioned 0–5 V outputs; signal return to Mega GND according to the conditioner wiring. These are analog A0/A1, not digital D0/D1.</p><label>Measured ADC reference / AVcc <span class="unit">V · commissioning measurement</span><input id="adc-reference" type="number" min="0.1" max="5.5" step="0.001" value="5"></label><button class="secondary" id="apply-adc-reference">Apply measured reference</button><p class="small muted">A changed reference invalidates both force calibrations. The measured value is saved for this controller. Remeasure after changing its power or USB arrangement, and recalibrate before the next test.</p>';
$('device-description').after(analogSetup);
$('adc-reference').addEventListener('input', () => { $('adc-reference').dataset.dirty = 'true'; });
$('apply-adc-reference').addEventListener('click', safeAction(async () => {
  const reference_V = number('adc-reference', 'Measured ADC reference', .1, 5.5);
  const old = machine?.capabilities?.adc_reference_V ?? machine?.connection?.capabilities?.adc_reference_V ?? 5;
  if (Math.abs(reference_V - old) < .000001) { note('The measured reference is already set.'); return; }
  if (!await confirmAction('Change measured ADC reference?', 'This briefly stops acquisition and invalidates both load-cell calibrations. It does not move the actuators or change their physical references. Calibrate both load cells again before motion.', 'Apply & recalibrate')) return;
  await command('set_adc_reference', {reference_V, setup_confirmed: true}, 'ADC reference applied. Recalibrate both load cells before motion.');
  delete $('adc-reference').dataset.dirty; await refreshSavedCalibrations();
}));

const calibrationTools = document.createElement('div'); calibrationTools.className = 'calibration-tools';
calibrationTools.innerHTML = '<div class="button-row"><button class="secondary" id="cal-copy-active">Correct a copy of active calibration</button><button class="secondary" id="cal-cancel-draft">Cancel draft / use active</button></div><p id="cal-working-state" class="small muted"></p><details><summary>Use a previous verified calibration</summary><label>Saved calibration<select id="saved-calibration"><option value="">Choose a verified calibration…</option></select></label><div class="button-row"><button class="secondary" id="cal-refresh-saved">Refresh list</button><button class="secondary" id="cal-load-saved">Use selected calibration</button></div></details>';
$('cal-begin').after(calibrationTools);
const stability = document.createElement('p'); stability.id = 'cal-stability'; stability.className = 'stability'; stability.setAttribute('aria-live', 'polite'); $('cal-progress').before(stability);
const newPoint = document.createElement('button'); newPoint.id = 'cal-new-point'; newPoint.className = 'secondary compact'; newPoint.textContent = 'Capture as new point instead'; newPoint.hidden = true; $('cal-progress').after(newPoint);
newPoint.addEventListener('click', () => { recapturePoint = null; newPoint.hidden = true; text('cal-progress', 'The next capture will add a new point.'); });
const tableHeader = $('cal-points').closest('table').querySelector('thead tr');
for (const title of ['Residual (N)', 'Point / actions']) { const th = document.createElement('th'); th.textContent = title; tableHeader.append(th); }
$('cal-copy-active').addEventListener('click', safeAction(async () => {
  const channel = Number($('cal-channel').value);
  if (machine?.calibration_drafts?.[channel - 1]?.points?.length && !await confirmAction('Replace calibration draft?', 'Replace the unfinished draft with a copy of the active verified calibration?', 'Copy active calibration')) return;
  await command('calibration_begin', {channel, copy_active: true}, 'Editing a copy. The active conversion is unchanged until the corrected draft is verified and saved.');
}));
$('cal-cancel-draft').addEventListener('click', safeAction(async () => {
  if (!await confirmAction('Cancel calibration draft?', 'Discard the draft changes and continue using the previously active calibration?', 'Discard draft')) return;
  await command('calibration_cancel', {channel: Number($('cal-channel').value)}, 'Draft discarded. The active calibration is unchanged.');
  recapturePoint = null; newPoint.hidden = true;
}));
$('cal-refresh-saved').addEventListener('click', safeAction(refreshSavedCalibrations));
$('cal-load-saved').addEventListener('click', safeAction(async () => {
  const identity = $('saved-calibration').value, cal = savedCalibrationList.find(item => item.calibration_id === identity);
  if (!cal) throw new Error('Select a verified calibration from the list.');
  if (!await confirmAction('Use selected calibration?', `Use calibration ${cal.calibration_id.slice(0, 12)} for ${cal.sensor_id} on load cell ${$('cal-channel').value}? Confirm that this identity matches the installed sensor and conditioner.`, 'Use this calibration')) return;
  await command('calibration_load', {channel: Number($('cal-channel').value), calibration_id: identity, sensor_id: cal.sensor_id}, 'Verified calibration activated. This cell’s previous force tare was cleared.');
}));
$('save-preset').addEventListener('click', safeAction(async () => {
  const name = $('preset-name').value.trim(); if (!name) throw new Error('Enter a name for these test settings.');
  const errors = draftProblems(); if (errors.length) throw new Error(errors[0].message);
  const existing = [...$('recipe-presets').options].some(option => option.value === name);
  if (existing && !await confirmAction('Replace saved test settings?', `Replace the preset named “${name}”? Recorded runs will not be changed.`, 'Replace preset')) return;
  await command('recipe_save', {name, recipe: recipe(true)}, 'Test settings saved.'); await refreshPresets(); $('recipe-presets').value = name;
}));
$('load-preset').addEventListener('click', safeAction(async () => {
  const name = $('recipe-presets').value; if (!name) throw new Error('Select saved test settings first.');
  if (recipeDirty && !await confirmAction('Load saved test settings?', 'Replace the current next-test draft with the saved settings? Any active test continues unchanged.', 'Load preset')) return;
  const result = await command('recipe_load', {name}); loadRecipe(result.recipe || result); $('preset-name').value = name; recipeDirty = true; renderDraftStatus();
}));
updatePreview(); pollState(); setInterval(pollState, 100);
