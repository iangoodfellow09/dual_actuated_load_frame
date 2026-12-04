/* Historical measurement review; never reads the current live plot for export. */
'use strict';
(() => {
  const page = document.getElementById('page-results');
  if (!page) return;
  const element = document.createElement('section');
  element.className = 'panel history-panel';
  element.innerHTML = `
    <div class="section-title"><div><h2 id="history-title">Review saved measurements</h2><p class="small muted" id="history-caption">Choose a saved test to load its recorded curves.</p></div><span class="badge" id="history-status">No run selected</span></div>
    <div class="history-summary" id="history-summary"></div>
    <div class="history-controls">
      <label>Plot<select id="history-mode"><option value="force_time">Force versus time</option><option value="force_distance">Force versus estimated actuator distance</option></select></label>
      <label>Signal<select id="history-signal"><option value="filtered">Filtered · recorded 25 Hz</option><option value="raw">Raw · unfiltered</option></select></label>
      <label>Force display<select id="history-force"><option value="net">Net force · tare removed</option><option value="absolute">Calibrated force · before tare</option></select></label>
      <label>From <span class="unit">device elapsed seconds</span><input id="history-start" type="number" step="any" placeholder="Beginning"></label>
      <label>To <span class="unit">device elapsed seconds</span><input id="history-end" type="number" step="any" placeholder="End"></label>
      <button class="secondary" id="history-apply" type="button">Apply interval</button>
      <button class="secondary" id="history-full" type="button">Full run</button>
    </div>
    <div class="history-chart-wrap"><canvas id="history-chart" role="img" aria-label="Historical force plot for the selected saved run"></canvas></div>
    <div class="history-toolbar"><span class="small muted">Full-resolution data remain in the original CSV.</span><div class="button-row"><button class="secondary" id="history-zoom-in" type="button">Zoom in</button><button class="secondary" id="history-zoom-out" type="button">Zoom out</button></div></div>
    <p class="small muted" id="history-help">Drag across the time plot to select an interval. Full-resolution CSV records are unchanged.</p>
    <p id="history-message" class="small" aria-live="polite">No saved run selected.</p>
  `;
  page.querySelector('.results-grid').before(element);
  const $ = id => document.getElementById(id);
  const colors = ['#176b91', '#ce7423'];
  let selected = null, result = null, generation = 0, loading = false, saving = false;
  let jobStates = {}, selection = null, cachedCanvasGeometry = null;
  const pending = new Map();
  const api = () => window.LoadFrameAPI || {command: window.command, note: window.note};
  const human = value => value == null || !Number.isFinite(Number(value)) ? '—' : Number(value).toLocaleString(undefined, {maximumFractionDigits: 4});
  const stateText = (id, value) => { $(id).textContent = value; };
  const directory = run => run?.directory || run?.run_dir || run?.path || '';
  const selectedId = run => run?.run_uuid || run?.run_id || null;

  function message(value, error = false) {
    stateText('history-message', value);
    $('history-message').classList.toggle('history-error', error);
  }
  function controls() {
    ['history-apply', 'history-full', 'history-zoom-in', 'history-zoom-out'].forEach(id => { $(id).disabled = !selected || loading; });
    $('export-plot').disabled = !result?.points?.length || loading || saving;
    $('export-plot').textContent = saving ? 'Saving plot…' : 'Save selected plot image';
  }
  function optionalNumber(id) {
    const text = $(id).value.trim();
    if (!text) return null;
    const value = Number(text);
    if (!Number.isFinite(value)) throw new Error('Enter finite start and end times.');
    return value;
  }
  function intervalEvent() {
    window.dispatchEvent(new CustomEvent('loadframe:history-interval', {detail: {
      run_dir: directory(selected), start_s: result?.range?.start_s ?? null, end_s: result?.range?.end_s ?? null}}));
  }
  async function loadInterval(start = null, end = null) {
    if (!selected) return;
    if (start != null && end != null && start > end) { message('Start time must precede end time.', true); return; }
    const expected = ++generation, run = selected;
    result = null; loading = true; selection = null;
    stateText('history-caption', 'Loading the selected run’s measurements…');
    message('Reading saved measurements. Controls and Stop All remain available.');
    controls(); draw();
    try {
      const response = await api().command('read_run_data', {run_dir: directory(run), start_s: start, end_s: end, max_points: 1000});
      if (response.job_id) {
        pending.set(response.job_id, {generation: expected, run, reading: false});
        consumeJobs();
      } else applyResult(response, expected, run);
    } catch (error) {
      if (expected === generation) { loading = false; message(error.message, true); controls(); draw(); }
    }
  }
  function applyResult(data, expected, run) {
    if (expected !== generation || directory(run) !== directory(selected)) return;
    const expectedUuid = selectedId(run);
    if (data.run_dir !== directory(run) || expectedUuid && data.run_uuid !== expectedUuid) {
      loading = false; result = null; message('The returned plot belongs to another run. Reselect the test.', true); controls(); draw(); return;
    }
    result = data; loading = false;
    const filteredAvailable = !!data.metadata?.filtering?.enabled;
    $('history-signal').querySelector('[value="filtered"]').disabled = !filteredAvailable;
    if (!filteredAvailable) $('history-signal').value = 'raw';
    $('history-start').value = data.range.start_s == null ? '' : Number(data.range.start_s.toFixed(6));
    $('history-end').value = data.range.end_s == null ? '' : Number(data.range.end_s.toFixed(6));
    renderSummary(data.metadata);
    stateText('history-caption', `${human(data.selected_rows)} selected scans of ${human(data.source_rows)} recorded · ${human(data.points.length)} overview points${data.decimated ? ' preserving extrema' : ''}`);
    message(data.warnings?.length ? data.warnings.join(' ') : 'Selected-run measurements loaded. Choose an interval, review the plot, or export the data.');
    intervalEvent(); controls(); draw();
  }
  async function consumeJobs() {
    for (const [id, request] of pending) {
      const summary = jobStates[id];
      if (!summary || !['complete', 'error'].includes(summary.status) || request.reading) continue;
      request.reading = true;
      try {
        const response = await api().command('read_job', {job_id: id, consume: true});
        const job = response.job || response;
        pending.delete(id);
        if (job.status === 'error') throw new Error(job.error || 'Unable to read this saved run.');
        applyResult(job.result, request.generation, request.run);
      } catch (error) {
        pending.delete(id);
        if (request.generation === generation) { loading = false; message(error.message, true); controls(); draw(); }
      }
    }
  }
  function renderSummary(metadata) {
    const target = $('history-summary'); target.replaceChildren();
    stateText('history-title', metadata.specimen || 'Recorded test');
    stateText('history-status', `${metadata.simulated ? 'SIMULATION · ' : ''}${metadata.status || 'unknown'}`);
    $('history-status').classList.toggle('history-incomplete', metadata.status !== 'complete');
    const lines = [
      ['Recorded', metadata.started_utc || metadata.created_utc || 'Start time unavailable'],
      ['Operator', metadata.operator || 'Not recorded'],
      ['Acquisition', `${human(metadata.rate_hz)} Hz per load cell · ${human(metadata.sample_count)} scans`],
      ['Stop reason', metadata.termination_reason || 'Not recorded'],
      ['Data gaps', human(metadata.sequence_gap_count || 0)],
      ['Calibration IDs', (metadata.calibration_ids || []).map((value, index) => `Cell ${index + 1}: ${value ? String(value).slice(0, 12) : 'unavailable'}`).join(' · ')],
      ['Run identity', metadata.run_uuid || 'Not recorded']
    ];
    lines.forEach(([name, value]) => { const line = document.createElement('div'), label = document.createElement('strong'), text = document.createElement('span'); label.textContent = name; text.textContent = value; line.append(label, text); target.append(line); });
  }

  function canvas() {
    const node = $('history-chart'), rect = node.getBoundingClientRect();
    if (rect.width < 10 || rect.height < 10) return null;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    if (node.width !== Math.round(rect.width * ratio) || node.height !== Math.round(rect.height * ratio)) { node.width = Math.round(rect.width * ratio); node.height = Math.round(rect.height * ratio); }
    const context = node.getContext('2d'); context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.fillStyle = '#ffffff'; context.fillRect(0, 0, rect.width, rect.height);
    context.font = '11px "Segoe UI", Arial, sans-serif';
    return {context, width: rect.width, height: rect.height};
  }
  function label(ctx, text, x, y, color = '#607381', align = 'left') { ctx.fillStyle = color; ctx.textAlign = align; ctx.fillText(text, x, y); }
  function fittedText(ctx, text, maximum) { let value = String(text); while (value.length > 1 && ctx.measureText(value).width > maximum) value = value.slice(0, -2); return value === String(text) ? value : value + '…'; }
  function line(ctx, x1, y1, x2, y2, color = '#dde6eb') { ctx.beginPath(); ctx.strokeStyle = color; ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke(); }
  function draw() {
    const target = canvas(); if (!target) return;
    const {context: ctx, width, height} = target;
    cachedCanvasGeometry = null;
    if (!result?.points?.length) {
      label(ctx, loading ? 'Loading selected-run measurements…' : selected ? 'No plotted measurements for this interval.' : 'Select a saved test to review its measurements.', width / 2, height / 2, '#7a8c98', 'center');
      return;
    }
    const mode = $('history-mode').value, absolute = $('history-force').value === 'absolute';
    const filtered = $('history-signal').value === 'filtered';
    const forceKeys = [1, 2].map(i => `cell${i}_${filtered ? 'filtered_' : ''}${absolute ? '' : 'net_'}force_N`);
    const positionKeys = ['axis1_position_est_mm', 'axis2_position_est_mm'];
    const points = result.points;
    const ys = points.flatMap(point => forceKeys.map(key => point[key])).filter(value => value != null && Number.isFinite(value));
    const xs = mode === 'force_time' ? points.map(point => point.elapsed_s) : points.flatMap(point => positionKeys.map(key => point[key])).filter(value => value != null && Number.isFinite(value));
    if (!xs.length || !ys.length) { label(ctx, 'Valid calibrated force is unavailable in this selected interval.', width / 2, height / 2, '#7a8c98', 'center'); return; }
    let xmin = Math.min(...xs), xmax = Math.max(...xs), ymin = Math.min(...ys), ymax = Math.max(...ys);
    const xpad = Math.max((xmax - xmin) * .025, mode === 'force_time' ? .005 : .01), ypad = Math.max((ymax - ymin) * .12, .05);
    xmin -= xpad; xmax += xpad; ymin -= ypad; ymax += ypad;
    const left = width < 500 ? 51 : 62, right = width - 16, top = 70, bottom = height - 62;
    const x = value => left + (value - xmin) / (xmax - xmin) * (right - left), y = value => bottom - (value - ymin) / (ymax - ymin) * (bottom - top);
    cachedCanvasGeometry = {left, right, xmin, xmax, mode};
    ctx.font = '600 12px "Segoe UI", Arial, sans-serif';
    label(ctx, mode === 'force_time' ? `${filtered ? 'FILTERED 25 Hz' : 'RAW'} ${absolute ? 'absolute' : 'net'} force vs time` : `${filtered ? 'FILTERED 25 Hz' : 'RAW'} ${absolute ? 'absolute' : 'net'} force vs estimated distance`, left, 18, '#213b4b');
    ctx.font = '10px "Segoe UI", Arial, sans-serif';
    label(ctx, fittedText(ctx, `${result.metadata.specimen || 'Recorded test'} · ${human(result.range.start_s)} to ${human(result.range.end_s)} s`, right - left), left, 35);
    for (let channel = 0; channel < 2; channel++) {
      const lx = left + channel * 115;
      ctx.setLineDash(channel ? [5, 3] : []); line(ctx, lx, 50, lx + 18, 50, colors[channel]); ctx.setLineDash([]);
      label(ctx, `Load cell ${channel + 1}`, lx + 23, 54, colors[channel]);
    }
    const ticks = width < 450 ? 3 : 5;
    for (let index = 0; index <= ticks; index++) {
      const value = xmin + (xmax - xmin) * index / ticks;
      label(ctx, human(value), x(value), bottom + 18, '#607381', index === 0 ? 'left' : index === ticks ? 'right' : 'center');
    }
    for (let index = 0; index <= 4; index++) {
      const value = ymin + (ymax - ymin) * index / 4; line(ctx, left, y(value), right, y(value)); label(ctx, human(value), left - 7, y(value) + 4, '#607381', 'right');
    }
    label(ctx, 'N', 8, top - 10);
    label(ctx, mode === 'force_time' ? 'Device elapsed time (s)' : 'Corresponding actuator estimated distance (mm)', (left + right) / 2, height - 30, '#607381', 'center');
    label(ctx, fittedText(ctx, `Run ${result.run_uuid} · ${result.decimated ? 'overview preserves extrema' : 'recorded scans'}`, width - 24), 12, height - 9);
    ctx.save(); ctx.beginPath(); ctx.rect(left, top, right - left, bottom - top); ctx.clip();
    for (let channel = 0; channel < 2; channel++) {
      let connected = false;
      ctx.beginPath(); ctx.strokeStyle = colors[channel]; ctx.lineWidth = 1.8; ctx.setLineDash(channel ? [6, 3] : []);
      for (const point of points) {
        const xv = mode === 'force_time' ? point.elapsed_s : point[positionKeys[channel]], yv = point[forceKeys[channel]];
        const mask = (1 << (channel + (filtered ? 4 : 0))) | (mode === 'force_distance' ? 1 << (channel + 2) : 0);
        if (point.series_break_mask & mask) connected = false;
        if (xv == null || yv == null || !Number.isFinite(xv) || !Number.isFinite(yv)) { connected = false; continue; }
        if (connected) ctx.lineTo(x(xv), y(yv)); else ctx.moveTo(x(xv), y(yv));
        connected = true;
      }
      ctx.stroke(); ctx.setLineDash([]);
    }
    if (selection) { ctx.fillStyle = '#176b9122'; ctx.fillRect(Math.min(selection.start, selection.end), top, Math.abs(selection.end - selection.start), bottom - top); }
    ctx.restore();
    stateText('history-help', mode === 'force_time' ? 'Drag across the time plot to select an interval. Overview decimation preserves extrema; full-resolution CSV is unchanged.' : 'Each force channel is paired with its same-number actuator estimate. Use the time fields to select cycles. This is not specimen strain.');
    $('history-chart').setAttribute('aria-label', `${result.metadata.specimen}: ${mode === 'force_time' ? 'force versus time' : 'force versus estimated actuator distance'}, selected ${human(result.range.start_s)} to ${human(result.range.end_s)} seconds; run ${result.run_uuid}`);
  }

  function selectRun(run) {
    if (!directory(run)) return;
    selected = run; result = null;
    stateText('history-title', run.specimen || run.name || 'Recorded test');
    stateText('history-status', 'Loading'); $('history-summary').replaceChildren();
    $('history-start').value = $('history-end').value = '';
    loadInterval();
  }
  window.addEventListener('loadframe:run-selected', event => selectRun(event.detail));
  window.addEventListener('loadframe:state', event => { jobStates = event.detail?.jobs || {}; consumeJobs(); });
  window.addEventListener('resize', draw);
  $('history-mode').addEventListener('change', draw);
  $('history-force').addEventListener('change', draw);
  $('history-signal').addEventListener('change', draw);
  $('history-apply').addEventListener('click', () => { try { loadInterval(optionalNumber('history-start'), optionalNumber('history-end')); } catch (error) { message(error.message, true); } });
  $('history-full').addEventListener('click', () => loadInterval());
  function zoom(factor) {
    if (!result || result.range.start_s == null || result.range.end_s == null) return;
    const middle = (result.range.start_s + result.range.end_s) / 2, half = Math.max(.005, (result.range.end_s - result.range.start_s) * factor / 2);
    loadInterval(Math.max(result.range.recorded_start_s, middle - half), Math.min(result.range.recorded_end_s, middle + half));
  }
  $('history-zoom-in').addEventListener('click', () => zoom(.5));
  $('history-zoom-out').addEventListener('click', () => zoom(2));
  $('history-chart').addEventListener('pointerdown', event => {
    if (loading || cachedCanvasGeometry?.mode !== 'force_time') return;
    const rect = event.currentTarget.getBoundingClientRect(), value = Math.max(cachedCanvasGeometry.left, Math.min(cachedCanvasGeometry.right, event.clientX - rect.left));
    selection = {start: value, end: value};
    try { event.currentTarget.setPointerCapture(event.pointerId); } catch (_) {}
    draw();
  });
  $('history-chart').addEventListener('pointermove', event => {
    if (!selection || !cachedCanvasGeometry) return;
    const rect = event.currentTarget.getBoundingClientRect(); selection.end = Math.max(cachedCanvasGeometry.left, Math.min(cachedCanvasGeometry.right, event.clientX - rect.left)); draw();
  });
  $('history-chart').addEventListener('pointercancel', () => { selection = null; draw(); });
  $('history-chart').addEventListener('pointerup', () => {
    if (!selection || !cachedCanvasGeometry) return;
    const {left, right, xmin, xmax} = cachedCanvasGeometry, chosen = selection; selection = null;
    if (Math.abs(chosen.start - chosen.end) < 5) { draw(); return; }
    const time = value => xmin + (value - left) / (right - left) * (xmax - xmin);
    loadInterval(Math.max(result.range.recorded_start_s, time(Math.min(chosen.start, chosen.end))), Math.min(result.range.recorded_end_s, time(Math.max(chosen.start, chosen.end))));
  });
  $('export-plot').addEventListener('click', async () => {
    if (!result?.points?.length || saving || loading) return;
    const imageRun = selected, imageResult = result, expected = generation;
    saving = true; controls();
    try {
      draw();
      const saved = await api().command('save_plot', {run_dir: directory(imageRun), run_uuid: imageResult.run_uuid,
        data_url: $('history-chart').toDataURL('image/png'), plot_type: $('history-mode').value, signal: $('history-signal').value,
        start_s: imageResult.range.start_s, end_s: imageResult.range.end_s});
      if (expected === generation) message(`Selected-run plot saved: ${saved.output}`);
    } catch (error) { if (expected === generation) message(error.message, true); }
    finally { saving = false; controls(); }
  });
  const observer = new MutationObserver(() => { if (!page.hidden) requestAnimationFrame(draw); });
  observer.observe(page, {attributes: true, attributeFilter: ['hidden']});
  window.LoadFrameHistory = {selectRun, loadInterval, getResult: () => result};
  $('results-manifest').textContent = 'Advanced run details';
  controls(); draw();
})();
