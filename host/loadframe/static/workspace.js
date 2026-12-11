/* Keep the operator's daily workflow separate from commissioning tools. */
'use strict';
(() => {
  const prepare = $('page-position'), test = $('page-test'), settings = $('page-settings');
  const button = (label, handler, id) => {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'secondary';
    b.textContent = label; if (id) b.id = id; b.addEventListener('click', safeAction(handler)); return b;
  };
  prepare.querySelector('h1').textContent = 'Prepare the frame';
  prepare.querySelector('.page-heading p').textContent = 'Confirm retracted machine zeros, position the attachments, then set each specimen zero. Motor holding stays on.';
  test.querySelector('h1').textContent = 'Set up and record a test';
  test.querySelector('.page-heading p').textContent = 'Choose displacement or load, review the motion, then start. Live test shows the recording and plots.';
  settings.querySelector('h1').textContent = 'Machine settings and calibration';
  settings.querySelector('.page-heading p').textContent = 'Commissioning tools. Normal positioning is in Prepare frame; force tare is in Test setup.';

  // References belong beside positioning. Force tare belongs with test loads.
  const refs = document.querySelector('.test-preparation');
  refs.querySelector('h2').textContent = 'Machine and specimen zeros';
  refs.querySelector('p').textContent = 'At full retraction with the specimen released, confirm each machine zero. Jog to the attachment/contact position and set each specimen zero. These buttons record the position; they do not command movement.';
  prepare.querySelector('.position-grid').after(refs);
  $('zero-both').textContent = 'Zero both displays';
  document.querySelectorAll('.zero-axis').forEach(b => { b.textContent = 'Zero display only'; });
  const loads = $('position-loads');
  loads.querySelector('h2').textContent = 'Load readings and force tare';
  const tareNote = document.createElement('p'); tareNote.className = 'small muted';
  tareNote.textContent = 'Tare sets the displayed test load to zero. It does not calibrate the cells or change force stops, which use force before tare.';
  loads.append(tareNote); test.querySelector('.test-criterion').before(loads);
  test.querySelector('.test-criterion h2').textContent = 'Choose the test behavior';
  prepare.querySelector('.page-heading .button-row').append(button('Next: Test setup →', () => showPage('test'), 'prepare-next'));
  test.querySelector('.page-heading').append(button('← Prepare frame', () => showPage('position')));

  // Connection/status stays in Prepare; measured electronics settings stay here.
  const connection = $('connect-device').closest('.panel');
  const analog = connection.querySelector('.analog-setup');
  if (analog) { analog.classList.add('panel'); settings.append(analog); }
  const connectionDetails = document.createElement('details'); connectionDetails.id = 'frame-connection'; connectionDetails.className = 'panel connection-details'; connectionDetails.open = true;
  const connectionSummary = document.createElement('summary'); connectionSummary.id = 'frame-connection-summary'; connectionSummary.textContent = 'Connect the load frame';
  connectionDetails.append(connectionSummary, connection); prepare.querySelector('.page-heading').after(connectionDetails);
  const resetShortcut = button('Review fault / reset', () => { connectionDetails.open = true; $('reset-fault').scrollIntoView({block: 'center'}); }, 'prepare-reset');

  const holding = document.createElement('section'); holding.className = 'panel holding-controls';
  holding.innerHTML = '<div><strong id="holding-status">Motor holding unavailable</strong><p class="small muted">Stops and reference setup keep the motors energized. Releasing holding can let these vertical actuators fall.</p></div>';
  holding.append(button('Enable holding', () => command('enable', {}, 'Motor holding enabled; no movement commanded.'), 'hold-motors'), resetShortcut,
    button('Release holding…', async () => {
      if (!await confirmAction('Release motor holding?', 'Gravity can pull the actuators down. Mechanically support BOTH actuators first. Releasing holding clears both machine and specimen references.', 'Both supported · release holding')) return;
      await command('disable', {}, 'Holding released. Confirm physical references again before moving.');
    }, 'release-holding'));
  connectionDetails.after(holding);

  // Calibration remains complete, under the same Settings destination.
  const calibration = $('page-calibration'); calibration.classList.remove('page'); calibration.hidden = false;
  const calTools = document.createElement('details'); calTools.id = 'load-cell-settings'; calTools.className = 'panel settings-tools';
  const calSummary = document.createElement('summary'); calSummary.textContent = 'Calibrate load cells · optional measured conversion';
  calTools.append(calSummary, calibration); settings.append(calTools);
  calTools.addEventListener('toggle', () => { if (calTools.open) { refreshSavedCalibrations().catch(() => {}); requestAnimationFrame(drawCalibration); } });
  // A saved preset is optional; it need not occupy the normal test form.
  const preset = document.querySelector('.preset-bar'), presets = document.createElement('details'); presets.className = 'preset-tools';
  const presetSummary = document.createElement('summary'); presetSummary.textContent = 'Saved test presets'; presets.append(presetSummary); preset.before(presets); presets.append(preset);
  const details = document.createElement('details'); details.className = 'readiness-details'; details.id = 'all-start-checks';
  const summary = document.createElement('summary'); summary.textContent = 'All machine checks';
  $('readiness').before(details); details.append(summary, $('readiness'));
  const review = document.createElement('details'); review.className = 'readiness-details';
  const reviewTitle = document.createElement('summary'); reviewTitle.textContent = 'Review motion and recording details';
  $('start-summary').before(review); review.append(reviewTitle, $('start-summary'), $('run-estimate'));
  const blockers = document.createElement('div'); blockers.id = 'start-blockers'; blockers.className = 'start-blockers'; blockers.setAttribute('role', 'status');
  document.querySelector('.output-row').before(blockers);

  // One compact measurement strip replaces two stacked explanatory banners.
  const strip = document.createElement('div'); strip.className = 'measurement-strip'; $('load-monitor-summary').before(strip);
  strip.append($('load-monitor-summary'), $('load-warning'), $('filter-info'));
  $('filter-description').title = $('filter-description').textContent;
  let checksKey = '';
  function renderChecks(checks) {
    const failed = [...new Set(checks.filter(c => !c.ready).map(c => c.message))], key = JSON.stringify(failed);
    if (key === checksKey) return; checksKey = key; blockers.replaceChildren();
    const title = document.createElement('strong'); title.textContent = failed.length ? 'Before you can start' : 'Ready to start'; blockers.append(title);
    for (const message of failed) { const p = document.createElement('p'); p.textContent = message; blockers.append(p); }
    blockers.classList.toggle('blocked', !!failed.length);
  }
  window.WorkspaceUI = {renderChecks};
  let wasConnected = false, hadOrigins = false;
  window.addEventListener('loadframe:state', () => {
    const a = activity(), enabled = !!machine?.machine?.enabled;
    const hasOrigins = !!machine?.test_setup?.axes?.every(x => x.machine_zero);
    if (hasOrigins && !hadOrigins && !machine?.manual_steps?.enabled) { positionMode = 'distance'; renderManualReadiness(); }
    hadOrigins = hasOrigins;
    text('holding-status', !a.connected ? 'Connect to read motor status' : enabled ? 'Motor holding enabled · driver power is external' : 'Holding released · support actuators against gravity');
    disabled($('hold-motors'), !a.connected || enabled || a.moving || a.faulted);
    disabled($('release-holding'), !a.connected || !enabled || a.moving);
    resetShortcut.hidden = !a.faulted;
    text('frame-connection-summary', !a.connected ? 'Connect the load frame' : a.faulted ? 'Controller fault · expand for details and reset' : 'Controller connected · connection and status');
    if (!a.connected || a.faulted) connectionDetails.open = true;
    else if (!wasConnected) connectionDetails.open = false;
    wasConnected = a.connected;
  });
  showPage('position');
})();
