/* Guided specimen-relative tests, using the same controls in browser and LabVIEW. */
'use strict';
(() => {
  const LBF = 4.44822161526;
  const mode = () => $('test-control-mode').value;
  const setup = i => machine?.test_setup?.axes?.[i] || {};
  const origin = i => (setup(i).specimen_zero?.position_steps || 0) / (config(i).steps_per_mm || 400);
  const sign = i => setup(i).observation?.extends === 'down' ? -1 : 1;
  const newMode = () => mode() !== 'position_sine';
  let referenceKey = '';

  function recipe(absolute = false) {
    const sync = $('sync-mode').value === 'opposite_phase' ? 'opposite' : $('sync-mode').value;
    const phase = sync === 'in_phase' || sync === 'independent' ? 0 : sync === 'opposite' ? 180 : number('relative-phase', 'Phase', 0, 360) % 360;
    const once = mode() === 'displacement_once', delay = once ? number('one-time-delay', 'Actuator 2 start delay', 0, 600) : 0;
    const duration = number('duration-value', 'Duration', .00001, 86400) * Number($('duration-unit').value);
    if (duration < 1 || duration > 86400) throw new Error('Choose a recording duration from 1 second to 24 hours.');
    const axes = [1, 2].map((n, i) => {
      const center = absolute ? origin(i) : 0;
      const direction = $(`test-direction-${n}`).value === 'up' ? 1 : -1;
      const force = mode() === 'force_cycle';
      return {enabled: $(`axis-${n}-enabled`).checked, center_mm: center, amplitude_mm: 0,
        target_up_mm: force ? null : direction * number(`test-distance-${n}`, 'Displacement', .1, 1e6),
        target_mm: force ? 0 : direction * sign(i) * number(`test-distance-${n}`, 'Displacement', .1, 1e6),
        frequency_hz: once ? 1 / (delay + 1) : number(`axis-${sync !== 'independent' ? 1 : n}-frequency`, 'Frequency', .001, 10),
        phase_deg: n === 1 ? 0 : once ? delay * 360 / (delay + 1) : phase, ramp_s: number(`test-ramp-${n}`, 'Move / ramp time', .1, 86400),
        force_low_N: number(`test-force-low-${n}`, 'Lower load target', -200, 200) * LBF,
        force_high_N: number(`test-force-high-${n}`, 'Upper load target', -200, 200) * LBF,
        force_gain_mm_s_N: number(`test-gain-${n}`, 'Force gain', .000001, 100),
        control_speed_mm_s: number(`test-speed-${n}`, 'Force speed', .001, 1000),
        control_min_mm: center - number(`test-inward-${n}`, 'Inward travel bound', .01, 1e6),
        control_max_mm: center + number(`test-outward-${n}`, 'Outward travel bound', .01, 1e6),
        force_polarity: setup(i).observation?.force_polarity || 1,
        tracking_tolerance_N: number(`test-tolerance-${n}`, 'Tracking tolerance', .01, 200) * LBF};
    });
    if (!axes.some(a => a.enabled)) throw new Error('Include at least one actuator.');
    if (mode() === 'force_cycle' && sync !== 'independent') axes[1].ramp_s = axes[0].ramp_s;
    return {control_mode: mode(), duration_s: duration, rate_hz: Number($('sample-rate').value), sync_mode: once ? 'independent' : sync, axes,
      force_min_N: [1, 2].map(n => number(`force-min-${n}`, 'Minimum force stop')),
      force_max_N: [1, 2].map(n => number(`force-max-${n}`, 'Maximum force stop'))};
  }
  function visibility() {
    const force = mode() === 'force_cycle', once = mode() === 'displacement_once';
    document.querySelector('.sync-panel').hidden = once;
    $('one-time-delay-field').hidden = !once;
    $('test-ramp-2').disabled = force && $('sync-mode').value !== 'independent';
    if (force && $('sync-mode').value !== 'independent') $('test-ramp-2').value = $('test-ramp-1').value;
    document.querySelectorAll('.specimen-test-fields').forEach(e => { e.hidden = !newMode(); });
    document.querySelectorAll('.force-test-fields').forEach(e => { e.hidden = !force; });
    document.querySelectorAll('.displacement-test-fields').forEach(e => { e.hidden = force; });
    document.querySelectorAll('.test-ramp-field').forEach(e => { e.hidden = !force && !once; });
    for (const n of [1, 2]) {
      $(`axis-${n}-center`).closest('label').hidden = newMode();
      $(`axis-${n}-amplitude`).closest('label').hidden = newMode();
      $(`axis-${n}-frequency`).closest('label').hidden = once;
    }
    text('test-criterion-note', force ? 'Load feedback runs on the Mega. Start at specimen zero, ramp to the lower load, then cycle. Tune at low load and frequency; 10 Hz tracking is not yet established. The bounded travel window and independent raw force stops remain active.' : once ? 'Start at each attachment’s own specimen zero. Move smoothly to the requested up/down displacement, then hold until recording ends. Stop does not retract the specimen.' : newMode() ? 'Each included actuator starts at its own specimen zero, cycles to its signed up/down endpoint, and returns. Actuator 2 waits for the selected phase delay before its first cycle.' : 'Advanced machine-coordinate sine mode. It approaches the shown initial waveform position before recording. Use the specimen-relative modes for the guided zero-to-target workflow.');
    const rate = Number($('sample-rate').value);
    text('current-acquisition-rate', `Live acquisition: ${machine?.machine?.rate_hz ?? '—'} Hz per cell · next test: ${rate} Hz.`);
    disabled($('apply-acquisition-rate'), !activity().connected || activity().moving || !!machine?.capture?.active || machine?.machine?.rate_hz === rate);
    text('acquisition-profile-note', `${rate.toLocaleString()} scans/s per channel = ${(2 * rate).toLocaleString()} voltage readings/s total. ${rate > 100 ? 'Experimental on this frame: check recorded scan gaps, overruns and timing before relying on this profile. ' : ''}Display refresh and the 25 Hz display filter do not reduce the saved raw sample rate. A0 and A1 are sampled sequentially.`);
    if (rate > (machine?.capabilities?.maximum_motion_rate_hz ?? 500)) text('acquisition-profile-note', '500 Hz is available for stationary live readings. Choose 100, 200 or 250 Hz for a moving test. The real Mega could not sustain 500 Hz acquisition with trajectory generation; motion is blocked before startup at this rate.');
  }
  function problems() {
    const result = [];
    try {
      const r = recipe(true);
      r.axes.forEach((a, i) => {
        if (!a.enabled) return;
        const c = config(i), n = i + 1, prefix = `Actuator ${n}: `;
        if (r.control_mode === 'force_cycle') {
          if (a.force_low_N >= a.force_high_N) result.push({fields: [`test-force-low-${n}`, `test-force-high-${n}`], message: prefix + 'lower target must be below upper target.'});
          const tare = machine?.tares_N?.[i] || 0;
          if (!(r.force_min_N[i] < a.force_low_N + tare && a.force_high_N + tare < r.force_max_N[i])) result.push({fields: [`test-force-low-${n}`, `test-force-high-${n}`], message: prefix + 'target loads plus tare must remain strictly inside the independent N force-stop limits. Limits are never raised automatically.'});
          if (Math.max(Math.abs(a.force_low_N + tare), Math.abs(a.force_high_N + tare)) > 200 * LBF) result.push({fields: [], message: prefix + 'absolute target including tare exceeds 200 lbf.'});
          if (!(c.minimum_mm <= a.control_min_mm && a.control_max_mm <= c.maximum_mm)) result.push({fields: [`test-inward-${n}`, `test-outward-${n}`], message: prefix + 'force-control travel window exceeds machine travel.'});
          if (a.control_speed_mm_s > c.max_speed_mm_s) result.push({fields: [`test-speed-${n}`], message: prefix + 'force speed exceeds the machine speed limit.'});
        } else {
          const distance = Number($(`test-distance-${n}`).value);
          if (Math.abs(distance * 10 - Math.round(distance * 10)) > 1e-7) result.push({fields: [`test-distance-${n}`], message: prefix + 'enter displacement in 0.1 mm increments.'});
          if (a.center_mm + Math.min(0, a.target_mm) < c.minimum_mm || a.center_mm + Math.max(0, a.target_mm) > c.maximum_mm) result.push({fields: [`test-distance-${n}`, `test-direction-${n}`], message: prefix + 'endpoint exceeds measured machine travel.'});
          if (Math.round(Math.abs(a.target_mm) * c.steps_per_mm) < 1) result.push({fields: [`test-distance-${n}`], message: prefix + 'displacement is smaller than one STEP pulse.'});
          const v = r.control_mode === 'displacement_once' ? Math.PI * distance / (2 * a.ramp_s) : Math.PI * a.frequency_hz * distance;
          const acc = r.control_mode === 'displacement_once' ? Math.PI ** 2 * distance / (2 * a.ramp_s ** 2) : 2 * (Math.PI * a.frequency_hz) ** 2 * distance;
          if (v * 1.2 > c.max_speed_mm_s || acc * 1.2 > c.acceleration_mm_s2) result.push({fields: [`test-distance-${n}`, `axis-${n}-frequency`, `test-ramp-${n}`], message: prefix + 'requested motion exceeds speed/acceleration including the 20% planner margin.'});
          if (r.control_mode === 'displacement_once' && a.ramp_s + a.phase_deg / (360 * a.frequency_hz) > r.duration_s) result.push({fields: [`test-ramp-${n}`], message: prefix + 'move and phase delay exceed recording duration.'});
        }
      });
      for (const i of [0, 1]) if (r.force_min_N[i] >= r.force_max_N[i]) result.push({fields: [`force-min-${i+1}`, `force-max-${i+1}`], message: `Cell ${i+1}: minimum force stop must be below maximum.`});
    } catch (error) { result.push({fields: error.field ? [error.field] : [], message: error.message}); }
    return result;
  }
  function checks() {
    const result = [];
    for (const i of [0, 1]) {
      if (!$(`axis-${i+1}-enabled`).checked) continue;
      const a = setup(i), actual = machine?.machine?.[`position${i+1}_steps`];
      const good = a.direction_scale_verified && a.machine_zero && a.specimen_zero;
      result.push({ready: !!good, message: good ? `Actuator ${i+1}: direction, scale and both zeros confirmed` : `Actuator ${i+1}: complete the reference steps above`});
      if (good) result.push({ready: Math.abs(actual - a.specimen_zero.position_steps) <= 1, message: Math.abs(actual - a.specimen_zero.position_steps) <= 1 ? `Actuator ${i+1}: at specimen zero` : `Actuator ${i+1}: return to specimen zero before Start`});
      if (mode() === 'force_cycle') result.push({ready: [-1,1].includes(a.observation?.force_polarity), message: `Actuator ${i+1}: verify the signed force response to extension in Machine setup`});
    }
    result.push({ready: !!machine?.capabilities?.test_control_supported, message: machine?.capabilities?.test_control_supported ? 'Controller supports specimen-relative tests' : 'Mega firmware 0.5.0 is required for this test mode'});
    return result;
  }
  function summary() {
    try {
      const r = recipe(true);
      const lines = r.axes.map((a, i) => {
        if (!a.enabled) return `A${i+1}: held`;
        if (r.control_mode === 'force_cycle') return `A${i+1}: ${compact(a.force_low_N/LBF)} to ${compact(a.force_high_N/LBF)} lbf, ${compact(a.frequency_hz)} Hz, travel ${compact(a.control_min_mm)}–${compact(a.control_max_mm)} machine mm`;
        const pulses = Math.round(a.target_mm * config(i).steps_per_mm);
        return `A${i+1}: ${$(`test-direction-${i+1}`).value} ${compact(Math.abs(a.target_mm))} mm (${pulses} pulses; attainable ${compact(Math.abs(pulses/config(i).steps_per_mm))} mm), from machine ${compact(a.center_mm)} to ${compact(a.center_mm+a.target_mm)} mm`;
      });
      text('start-summary', `${r.control_mode === 'force_cycle' ? 'Load cycling' : r.control_mode === 'displacement_once' ? 'One-time displacement, then hold' : 'Displacement cycling'} · ${lines.join(' · ')}. ${clock(r.duration_s)} recording at ${r.rate_hz} Hz per cell. Start requires specimen zero; no retract or approach is added. Force stops use the active raw conversion before tare. ${machine?.calibrations?.some(c=>c?.source==='nominal') ? 'Default calibration: nominal / unverified force. ' : ''}Raw and filtered CSV data are saved together.`);
    } catch (_) { text('start-summary', 'Complete the highlighted settings.'); }
  }
  function explain(r) {
    r.axes.forEach((a,i) => text(`axis-${i+1}-detail`, r.control_mode === 'force_cycle' ? `${compact(a.force_low_N/LBF)} to ${compact(a.force_high_N/LBF)} lbf · ${compact(a.frequency_hz)} Hz` : `0 → ${compact(Math.abs(a.target_mm))} mm ${$(`test-direction-${i+1}`).value} · ${r.control_mode === 'displacement_once' ? compact(a.ramp_s)+' s move, then hold' : compact(a.frequency_hz)+' Hz'}`));
    text('phase-explanation', `Actuator 2 starts ${compact(r.axes[1].phase_deg/(360*r.axes[1].frequency_hz))} s later. Both begin at their own zero.`);
    text('motion-explanation', r.control_mode === 'force_cycle' ? 'The graph shows requested force, not a prediction of motion or achieved load. Each axis ramps from its measured initial load before cycling. Bounded local feedback determines the actual movement.' : 'The graphic shows attachment up/down displacement from each independent specimen zero. Machine extension is mapped through the observed mounting direction. Phase delay keeps both axes at zero when Start is pressed.');
    text('run-estimate', `${Math.ceil(r.duration_s*r.rate_hz).toLocaleString()} two-channel scans · reserve approximately ${(r.duration_s*r.rate_hz*1000/1e9).toFixed(2)} GB plus margin. Requested force cycling frequency is not a verified tracking bandwidth.`);
  }
  function load(r) {
    if (r.control_mode === 'displacement_once') $('one-time-delay').value = Number((r.axes[1].phase_deg / (360 * r.axes[1].frequency_hz)).toFixed(4));
    r.axes.forEach((a,i) => {
      const n=i+1;
      if (r.control_mode !== 'position_sine') {
        $(`test-direction-${n}`).value = (a.target_up_mm ?? ((a.target_mm || 1) * sign(i))) >= 0 ? 'up' : 'down';
        $(`test-distance-${n}`).value = Math.abs(a.target_mm || 1);
      }
      for (const [field, value] of [['ramp',a.ramp_s??5], ['force-low',(a.force_low_N??0)/LBF], ['force-high',(a.force_high_N??10*LBF)/LBF], ['gain',a.force_gain_mm_s_N??.01], ['speed',a.control_speed_mm_s??.5], ['inward',(a.center_mm??0)-(a.control_min_mm??-1)], ['outward',(a.control_max_mm??1)-(a.center_mm??0)], ['tolerance',(a.tracking_tolerance_N??10*LBF)/LBF]]) $(`test-${field}-${n}`).value = Number(value.toFixed(6));
    });
    visibility();
  }
  function draw() {
    const target = canvasContext('motion-preview'); if (!target) return;
    const {ctx,width:w,height:h}=target;
    let r; try { r=recipe(); } catch (e) { label(ctx,e.message,15,30); return; }
    const force=r.control_mode==='force_cycle', active=r.axes.filter(a=>a.enabled);
    if (!active.length) return;
    const span=Math.min(3000, Math.max(...active.map(a => force ? a.ramp_s+3/a.frequency_hz : r.control_mode==='displacement_once' ? a.ramp_s+a.phase_deg/(360*a.frequency_hz)+1 : 3/a.frequency_hz)));
    const sample=(a,t,i)=> {
      if (force) { const initial = machine?.latest?.[`cell${i+1}_filtered_net_force_N`] ?? 0; const x = t < a.ramp_s ? initial + .5*(1-Math.cos(Math.PI*t/a.ramp_s))*(a.force_low_N-initial) : a.force_low_N+(a.force_high_N-a.force_low_N)*.5*(1-Math.cos(2*Math.PI*a.frequency_hz*Math.max(0,t-a.ramp_s-a.phase_deg/(360*a.frequency_hz)))); return x/LBF; }
      const t0=Math.max(0,t-a.phase_deg/(360*a.frequency_hz));
      return a.target_mm*sign(i)*.5*(1-Math.cos(r.control_mode==='displacement_once' ? Math.PI*Math.min(1,t0/a.ramp_s) : 2*Math.PI*a.frequency_hz*t0));
    };
    const vals=r.axes.flatMap((a,i)=>a.enabled ? Array.from({length:101},(_,j)=>sample(a,span*j/100,i)) : []);
    let lo=Math.min(0,...vals),hi=Math.max(0,...vals),pad=Math.max(.1,(hi-lo)*.15); lo-=pad; hi+=pad;
    const left=54,right=w-18,top=100,bottom=h-35, x=t=>left+t/span*(right-left), y=v=>bottom-(v-lo)/(hi-lo)*(bottom-top),now=span*previewFraction;
    label(ctx,force?'Requested load · negative tension / positive compression':'Attachment displacement · up + / down −',15,18);
    r.axes.forEach((a,i)=>{ const cx=w*(i?.72:.28); label(ctx,`Actuator ${i+1}`,cx,40,COLORS[i],'center'); label(ctx,a.enabled?`${format(sample(a,now,i),2)} ${force?'lbf':'mm'}`:'Held',cx,63,COLORS[i],'center'); if (!force && a.enabled) { line(ctx,cx-35,80,cx+35,80); const dy=Math.max(-16,Math.min(16,-sample(a,now,i)*12));ctx.fillStyle=COLORS[i];ctx.fillRect(cx-18,77+dy,36,6); }});
    for(let j=0;j<=4;j++){const v=lo+(hi-lo)*j/4;line(ctx,left,y(v),right,y(v));label(ctx,compact(v),left-6,y(v)+4,'#607381','right');label(ctx,`${compact(span*j/4)} s`,x(span*j/4),bottom+20,'#607381',j===0?'left':j===4?'right':'center');}
    label(ctx,force?'lbf':'mm',8,top);line(ctx,left,y(0),right,y(0),'#879ca9',[4,4]);
    r.axes.forEach((a,i)=>{if(!a.enabled)return;ctx.beginPath();ctx.strokeStyle=COLORS[i];ctx.lineWidth=2.3;for(let j=0;j<=360;j++){const t=span*j/360;if(!j)ctx.moveTo(x(t),y(sample(a,t,i)));else ctx.lineTo(x(t),y(sample(a,t,i)));}ctx.stroke();});line(ctx,x(now),top,x(now),bottom,'#607381',[3,3]);
  }
  function render() {
    visibility();
    const state = activity(), axes=machine?.test_setup?.axes || [];
    const key=JSON.stringify(axes)+state.moving+state.connected+!!machine?.manual_steps?.enabled+!!machine?.machine?.enabled;
    if(key===referenceKey)return;referenceKey=key;
    const root=$('test-reference-cards');root.replaceChildren();
    for(const i of [0,1]) {
      const a=setup(i), n=i+1, card=document.createElement('div');card.className='reference-card';
      const heading=document.createElement('h3');heading.textContent=`Actuator ${n}`;card.append(heading);
      const status=document.createElement('p');status.className='small';status.textContent=`${a.direction_scale_verified?'✓':'○'} Direction and measured scale · ${a.machine_zero?'✓':'○'} Retracted zero · ${a.specimen_zero?'✓':'○'} Specimen zero`;card.append(status);
      const coords=document.createElement('p');coords.className='small muted';coords.textContent=a.specimen_zero?`Specimen zero at ${(a.specimen_zero.position_steps/(config(i).steps_per_mm||400)).toFixed(3)} machine mm. Extension moves ${a.observation?.extends || 'unverified'}.`:'Confirm both retracted origins before positioning at the specimen.';card.append(coords);
      for(const [action,title] of [['direction','Verify direction / scale'],['machine_zero','Confirm fully retracted zero'],['specimen_zero','Set specimen contact zero']]) {
        const button=document.createElement('button');button.className='secondary';button.id=`${action}-${n}`;button.textContent=title;
        button.disabled=!state.connected||state.moving||(action!=='direction'&&!!machine?.manual_steps?.enabled)||(action==='machine_zero'&&!a.direction_scale_verified)||(action==='specimen_zero'&&!a.machine_zero);
        button.addEventListener('click',safeAction(async()=>{
          if(action==='direction'){showPage('settings');$(`verify-axis-${n}`).scrollIntoView({block:'center',behavior:'smooth'});return;}
          const message=action==='machine_zero'?'Confirm this actuator is physically fully retracted and the specimen is released. Motor holding stays enabled so gravity cannot release the actuator during this step. This records machine 0 mm and does not command movement.':'Confirm this actuator is at its own specimen attachment/contact position. This records its test zero without changing machine zero or travel limits. It does not tare force.';
          if(!await confirmAction(title+'?',message,'Confirm observed position'))return;
          await command(action,{axis:n,confirmed:true,fully_retracted:true,specimen_released:true,contact_confirmed:true},title+' saved.');updatePreview();
        }));card.append(button);
      }
      root.append(card);
    }
    disabled($('invalidate-positions'),!state.connected||state.moving);
  }
  const verify=document.createElement('section');verify.className='panel direction-verification';
  verify.innerHTML='<h2>Verify each actuator before specimen tests</h2><p class="small">With the specimen released, use small motor-step moves to observe direction. Positive must extend the actuator. Correct DIR inversion in mechanical settings and repeat the observation if needed. Measure travel for a known pulse count at the actual driver resolution; enter that pulses/mm and usable stroke, with minimum travel 0 mm.</p><div class="reference-cards">'+[1,2].map(n=>`<div class="reference-card" id="verify-axis-${n}"><h3>Actuator ${n}</h3><label class="check-label"><input id="verify-direction-${n}" type="checkbox">I observed positive motion physically extend this actuator</label><label class="check-label"><input id="verify-scale-${n}" type="checkbox">I measured pulses/mm and usable stroke at the current driver setting</label><label>Extension moves the specimen attachment<select id="verify-orientation-${n}"><option value="">Choose observed orientation…</option><option value="up">Up</option><option value="down">Down</option></select></label><label>Signed force response to extension<select id="verify-force-${n}"><option value="0">Not checked yet · displacement only</option><option value="1">Force increases toward compression (+)</option><option value="-1">Force decreases toward tension (−)</option></select></label><button class="primary" id="verify-save-${n}">Save observed setup</button></div>`).join('')+'</div>';
  $('page-settings').append(verify);
  for(const n of [1,2]) $(`verify-save-${n}`).addEventListener('click',safeAction(async()=>{
    await command('confirm_axis_setup',{axis:n,confirmed:true,positive_is_extension:$(`verify-direction-${n}`).checked,scale_measured:$(`verify-scale-${n}`).checked,extends:$(`verify-orientation-${n}`).value,force_polarity:Number($(`verify-force-${n}`).value)},`Actuator ${n} observed setup saved. Complete any outstanding reference steps in Test setup.`);
  }));
  $('invalidate-positions').addEventListener('click',safeAction(async()=>{if(await confirmAction('Invalidate position references?','Use this after external E-stop/power interruption, suspected stall, manual displacement or uncertain motion. Both machine/specimen references are cleared and motion is inhibited; existing motor holding is preserved.','Invalidate both references'))await command('invalidate_positions',{},'Position references invalidated. Reset the stop, then re-establish both retracted zeros with holding enabled.');}));
  $('one-time-delay').addEventListener('input',()=>{recipeDirty=true;updatePreview();});
  $('apply-acquisition-rate').addEventListener('click',safeAction(async()=>{
    await command('set_acquisition_rate',{rate_hz:Number($('sample-rate').value)},'Live acquisition rate applied. Both raw channels remain available; no movement was requested.');
  }));
  $('test-control-mode').addEventListener('change',()=>{localStorage.setItem('loadFrameTestMode',mode());recipeDirty=true;updatePreview();});
  document.querySelectorAll('.specimen-test-fields input,.specimen-test-fields select').forEach(e=>e.addEventListener('input',()=>{recipeDirty=true;updatePreview();}));
  function reset() {
    $('test-control-mode').value='displacement_cycle';$('sync-mode').value='in_phase';$('one-time-delay').value=0;
    for(const n of [1,2]) {
      $(`axis-${n}-enabled`).checked=true;$(`axis-${n}-frequency`).value=.5;$(`test-direction-${n}`).value='up';
      for(const [name,value] of [['distance',1],['ramp',5],['force-low',0],['force-high',10],['gain',.01],['speed',.5],['inward',1],['outward',1],['tolerance',10]])$(`test-${name}-${n}`).value=value;
    }
    $('duration-value').value=60;$('duration-unit').value=1;$('sample-rate').value=100;recipeDirty=true;updatePreview();
  }
  window.TestSetupUI={recipe,visibility,problems,checks,summary,explain,load,draw,render,reset};
  visibility();
})();
