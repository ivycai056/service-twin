/* ================= v25: EIL routing view, line checkpoint, safety lockouts, pilot review, agent run =================
   Rec 1 · EIL: routing by company, S/4HANA Public Cloud API rules, live map (map and routing adapted from teammate build v23)
   Rec 2 · line checkpoint (edge vision, shadow mode) and impact-to-incident lockouts
   Rec 3 · pilot review: KPIs against targets at each milestone, overrides with reasons, autonomy level requests */

const LEVELS = {0: 'L0', 1: 'L1', 2: 'L3', 3: 'L2', 4: 'Never'};
const LEVEL_HELP = {L0: 'Reads only', L1: 'Drafts or recommends, a person acts', L2: 'Prepares, a person approves', L3: 'Acts alone within set limits', Never: 'Not open to any agent'};
const LV_WORDS = {L0: 'Reads only', L1: 'Calls a person', L2: 'Prepares, a person approves', L3: 'Acts within set limits', Never: 'Not open to agents'};
const lvChip = l => `<span class="lvchip lv-${esc(l)}" title="${esc(LEVEL_HELP[l] || '')}">${esc(LV_WORDS[l] || l)}</span>`;
const ERP_SHORT = {ECC: 'SAP ECC', S4: 'S/4HANA (target)', S4PC: 'S/4HANA Public Cloud', OWN: 'Own ERP'};
const erpOf = t => {
  if (!S.routing || !t) return 'SAP ECC';
  const ent = t.kind === 'machine' ? ({C100: 'TMH', G200: 'RAY'})[t.plant || t.dealer] : ({T: 'TMH', R: 'RAY'})[t.brand];
  return ERP_SHORT[S.routing[ent || 'TMH']] || 'SAP ECC';
};

/* ---------------- KPI rows (pilot review) ---------------- */
const kpiNum = (v, unit) => v === null || v === undefined ? '—' : `${typeof v === 'number' ? v.toLocaleString() : esc(v)}${unit && unit !== 'units' ? (unit === '%' ? '%' : ' ' + esc(unit)) : ''}`;
const kpiMet = k => k.met === null ? '<span class="chip">Tracked</span>' : k.met ? '<span class="chip ok">Met</span>' : '<span class="chip warn">Not yet</span>';
const kpiTable = (rows, caption) => table(['KPI', 'Baseline', 'Target', 'Now', ''], rows.map(k => [
  raw(`${esc(k.name)} ${k.source === 'example' ? '<span class="srcnote" title="Entered by the pilot owner from the pilot log or survey">Entered</span>' : '<span class="srcnote m" title="Measured by Service Twin from its own records">Measured</span>'}`),
  raw(kpiNum(k.baseline, k.unit)), raw(k.target === null ? '—' : `${k.better === 'down' ? '≤ ' : '≥ '}${kpiNum(k.target, k.unit)}`),
  raw(`<strong>${kpiNum(k.current, k.unit)}</strong>`), raw(kpiMet(k))]), caption);

/* ---------------- Rec 3 · pilot review (manager) ---------------- */
let PV = null, pvErr = '';
async function loadPilots() { try { PV = await api('pilots', {}); pvErr = ''; } catch (e) { pvErr = e.message; } render(); }
async function decidePilot(id, unmet) {
  const f = 'pl-' + id, decision = (document.querySelector(`input[name="pd-${id}"]:checked`) || {}).value || '';
  try {
    await api('pilot/decide', {id, decision, note: (drafts['plNote' + id] || '').trim(), unmet});
    await loadPilots(); toast('Decision recorded at the milestone review.');
  } catch (e) {
    if (e.fields) showErrors(f, Object.entries(e.fields).map(([k, v]) => [k === 'plNote' ? 'plNote' + id : 'pd-' + id, v])); else toast(e.message);
  }
}
async function decideLevel(id, decision) {
  try {
    await api('level/decide', {id, decision, note: (drafts['lrNote' + id] || '').trim()});
    await loadPilots(); await refresh(); toast(decision === 'approved' ? 'Approved. The agent card now shows the new level.' : 'Declined. The agent stays at its level.');
  } catch (e) { if (e.fields) showErrors('lr-' + id, Object.entries(e.fields).map(([k, v]) => [k === 'lrNote' ? 'lrNote' + id : 'lrNote' + id, v])); else toast(e.message); }
}
function pilotCard(p) {
  const unmet = p.scored - p.met;
  const status = {running: ['Running', ''], expand: ['Expanding', 'ok'], hold: ['On hold', 'warn'], stop: ['Stopped', 'bad']}[p.status] || [p.status, ''];
  const decided = p.status !== 'running' ? `<p class="decided">${ico('check')} <strong>${esc(status[0])}</strong> · decided by ${esc(p.decided_name)} on ${esc(fmtTime(p.decided_ts))}${p.note ? ` · “${esc(p.note)}”` : ''}</p>` : '';
  const form = p.status === 'running' && p.can_decide ? `<form id="pl-${esc(p.id)}" class="pdform" novalidate onsubmit="return false">${errBox('pl-' + p.id)}
      <fieldset><legend>Decision at the ${esc(p.milestone.toLowerCase())} ${REQ}</legend>${fe('pd-' + p.id)}
        <div class="seg">${[['expand', 'Expand to the next wave'], ['hold', 'Hold and fix gaps'], ['stop', 'Stop the pilot']].map(([v, l]) =>
          `<label><input type="radio" name="pd-${esc(p.id)}" id="${v === 'expand' ? 'pd-' + esc(p.id) : ''}" value="${v}"> ${l}</label>`).join('')}</div></fieldset>
      <label for="plNote${esc(p.id)}">Note ${unmet ? `${REQ} <span class="muted">(${unmet} target${unmet === 1 ? '' : 's'} not met yet, so say why)</span>` : '<span class="muted">(needed unless you expand)</span>'}</label>${fe('plNote' + p.id)}
      <textarea id="plNote${esc(p.id)}" rows="2" oninput="keep(this)">${dv('plNote' + p.id)}</textarea>
      <div class="row" style="margin-top:8px">${btn('Record decision', `decidePilot('${esc(p.id)}',${unmet > 0})`, 'primary', !S.online)}</div></form>`
    : p.status === 'running' ? `<p class="muted">${ico('user')} Reviewed by ${esc(p.reviewer)}.</p>` : '';
  return `<section class="card pilot" aria-labelledby="ph-${esc(p.id)}">
    <div class="pilothead"><div>${rec(p.rec)} <span class="chip ${status[1]}">${esc(status[0])}</span>
      <h2 id="ph-${esc(p.id)}">${esc(p.name)}</h2><p class="muted">${esc(p.scope)} · ${esc(p.milestone)}, due ${esc(p.due)}</p></div>
      <div class="pilotscore"><span class="mono">${p.met} of ${p.scored}</span><small>targets met</small></div></div>
    ${kpiTable(p.kpis, 'Results against targets')}
    <h3>How people are adopting it</h3>${kpiTable(p.people, 'Adoption')}
    <details class="more"><summary>Overrides recorded with a reason (${p.overrides.length})</summary>${p.overrides.length ? table(['When', 'Who', 'Agent said', 'Person did', 'Why'],
      p.overrides.map(o => [fmtTime(o.ts), o.user_name, `${agentName(o.agent)}: ${o.recommendation}`, o.decision, o.reason])) : '<p class="muted">None yet. When someone goes against an agent, the reason shows here and is used to improve it.</p>'}</details>
    ${decided}${form}</section>`;
}
function pilotsPage() {
  if (!PV && !pvErr) { loadPilots(); return `<div class="skel" aria-busy="true"><div class="skel-row"></div><div class="skel-row"></div><div class="skel-row"></div></div>`; }
  if (pvErr) return card('', `<p>${esc(pvErr)}</p>${btn('Try again', 'pvErr="";PV=null;render()')}`);
  const lr = PV.level_requests;
  return `${rec('Rec 3 · Coached pilots that expand only after they meet their KPI targets')}
    <p class="muted">Each pilot runs with one process and one group of users. At the milestone review the owner checks the KPIs against the targets and decides to expand, hold or stop.
      <strong>Measured</strong> values come from Service Twin's own records; <strong>Entered</strong> values come from the pilot log and user surveys.</p>
    ${lr.length ? card('Agent level changes', lr.map(r => `<form id="lr-${r.id}" class="lvreq" novalidate onsubmit="return false">${errBox('lr-' + r.id)}
      <p><strong>${esc(r.agent_name)}</strong> ${lvChip(r.from_level)} → ${lvChip(r.to_level)} · ${esc(r.change)}</p>
      <p class="muted" style="font-size:14px">${esc(r.evidence)}</p>
      ${r.status === 'pending' && r.can_decide ? `<label for="lrNote${r.id}">Note <span class="muted">(required to decline)</span></label>${fe('lrNote' + r.id)}
        <input id="lrNote${r.id}" type="text" value="${dv('lrNote' + r.id)}" oninput="keep(this)">
        <div class="row" style="margin-top:8px">${btn('Approve the move', `decideLevel(${r.id},'approved')`, 'primary', !S.online)}${btn('Decline', `decideLevel(${r.id},'declined')`, '', !S.online)}</div>
        <p class="muted" style="font-size:13px">Moves to L2 or above also go to the AI Empowered Group with Legal and IT.</p>`
      : `<p class="decided">${r.status === 'pending' ? 'Waiting for the reviewer' : `${r.status === 'approved' ? 'Approved' : 'Declined'} by ${esc(r.decided_name)}${r.note ? ` · “${esc(r.note)}”` : ''}`}</p>`}</form>`).join('')) : ''}
    ${PV.pilots.map(pilotCard).join('')}`;
}

/* ---------------- Rec 2 · line checkpoint (line lead) ---------------- */
let CP = null, cpErr = '';
async function loadCheckpoint() { try { CP = await api('checkpoint', {}); cpErr = ''; } catch (e) { cpErr = e.message; } render(); }
async function cpNext() {
  if (view !== 'checkpoint') { view = 'checkpoint'; }
  try { CP = await api('checkpoint/next', {}); render(); toast(CP.pending ? `${CP.pending.serial} flagged. You decide.` : 'Unit checked: camera and inspector both passed it.'); }
  catch (e) { if (e.fields) toast(Object.values(e.fields)[0]); else toast(e.message); }
}
async function cpDecide(id, decision) {
  try {
    CP = await api('checkpoint/decide', {id, decision, note: (drafts.cpNote || '').trim()});
    delete drafts.cpNote; render();
    toast(decision === 'hold' ? 'Unit held. A defect is open on its build record, so it will not ship until it is fixed.' : 'Unit kept moving. Your reason is saved for the pilot review.');
  } catch (e) { if (e.fields) showErrors('cpForm', Object.entries(e.fields).map(([k, v]) => [k === 'cpNote' ? 'cpNote' : 'cpNote', v])); else toast(e.message); }
}
const callChip = (x, d) => x === 'flag' ? `<span class="chip warn">${ico('flag')} Flag</span>${d ? ` <span>${esc(d)}</span>` : ''}` : '<span class="chip ok">Pass</span>';
function camRegion(text) {
  const t = (text || '').toLowerCase();
  if (/counterweight/.test(t)) return {x: 20, y: 70, w: 74, h: 78, name: 'counterweight'};
  if (/bracket/.test(t)) return {x: 268, y: 58, w: 40, h: 36, name: 'rear bracket'};
  return {x: 96, y: 128, w: 150, h: 30, name: 'frame rail'};
}
function camSvg(r, view) {
  // A simple side or top view of a truck frame as the station camera sees it, with the agent's box on any defect.
  const side = view === 'side';
  const frame = side
    ? `<rect x="18" y="66" width="80" height="86" rx="6" fill="#5b6570"/><rect x="92" y="122" width="160" height="34" rx="3" fill="#6b7580"/>
       <rect x="246" y="40" width="14" height="116" fill="#6b7580"/><rect x="262" y="40" width="10" height="116" fill="#59636d"/>
       <rect x="100" y="34" width="10" height="90" fill="#6b7580"/><rect x="100" y="30" width="150" height="10" fill="#6b7580"/>
       <rect x="272" y="62" width="30" height="28" fill="#59636d"/><circle cx="60" cy="160" r="15" fill="#2b2f34"/><circle cx="220" cy="160" r="15" fill="#2b2f34"/>`
    : `<rect x="30" y="40" width="250" height="100" rx="8" fill="#6b7580"/><rect x="30" y="40" width="70" height="100" rx="8" fill="#5b6570"/>
       <rect x="110" y="56" width="150" height="68" rx="4" fill="#7b8590"/><rect x="280" y="50" width="22" height="80" fill="#59636d"/>`;
  const flagged = r && r.camera === 'flag', missed = r && r.camera === 'pass' && r.inspector === 'flag';
  const reg = camRegion(flagged ? r.camera_defect : r && r.inspector_defect);
  const box = !r || !side ? '' : flagged
    ? `<rect x="${reg.x}" y="${reg.y}" width="${reg.w}" height="${reg.h}" fill="none" stroke="#f2a900" stroke-width="3"/>
       <rect x="${reg.x}" y="${reg.y - 20}" width="${Math.max(reg.w, 118)}" height="18" fill="#f2a900"/><text x="${reg.x + 5}" y="${reg.y - 7}" font-size="11.5" font-weight="600" fill="#1b1b1b">${r.confidence < 0.8 ? 'Possible defect' : 'Defect'} · ${Math.round(r.confidence * 100)}%</text>`
    : missed ? `<rect x="${reg.x}" y="${reg.y}" width="${reg.w}" height="${reg.h}" fill="none" stroke="#c4314b" stroke-width="2" stroke-dasharray="5 4"/>
       <text x="${reg.x - 132}" y="${reg.y - 6}" font-size="11.5" fill="#fff">Gap the camera cannot measure</text>` : '';
  return `<svg viewBox="0 0 320 190" role="img" aria-label="${side ? 'Side' : 'Top'} camera view of ${r ? esc(r.serial) : 'an empty station'}">
    <rect width="320" height="190" fill="#20262d"/><line x1="0" y1="176" x2="320" y2="176" stroke="#3a424b"/>${r ? frame : `<text x="160" y="100" text-anchor="middle" font-size="13" fill="#9aa4ae">No unit at the station</text>`}${box}</svg>`;
}
function cameraView(r) {
  const flagged = r && r.camera === 'flag', missed = r && r.camera === 'pass' && r.inspector === 'flag';
  const result = !r ? 'Waiting for the next unit' : flagged ? `${r.confidence < 0.8 ? 'Possible defect' : 'Defect found'}: ${r.camera_defect}` : `No paint defect found · ${Math.round(r.confidence * 100)}% sure`;
  return `<section class="card camview" aria-labelledby="camH">
    <div class="cam-head"><h2 id="camH">${ico('camera')} Station cameras${r ? ` · <span class="mono">${esc(r.serial)}</span>` : ''}</h2>
      <span class="muted">${ico('cpu')} Edge computer at the station · result in under a second · video stays at the plant</span></div>
    <div class="cam-tiles"><figure>${camSvg(r, 'side')}<figcaption>Camera 1 · left side</figcaption></figure><figure>${camSvg(r, 'top')}<figcaption>Camera 2 · top</figcaption></figure></div>
    <p class="cam-result ${flagged ? 'warn' : r ? 'ok' : ''}">${flagged ? ico('flag') : r ? ico('check') : ico('camera')} <strong>${esc(result)}</strong></p>
    ${missed ? `<p class="note">${ico('cube')} The inspector found "${esc(r.inspector_defect)}". A 2D camera sees color and shape, not gaps in millimeters. This is the case for adding a 3D sensor (lidar or a laser scanner) here.</p>` : ''}
    <p class="muted" style="font-size:13px;margin:6px 0 0">Only the result goes to the unit build record. The station never stops the conveyor.</p></section>`;
}
function checkpointPage() {
  if (!CP && !cpErr) { loadCheckpoint(); return `<div class="skel" aria-busy="true"><div class="skel-row"></div><div class="skel-row"></div><div class="skel-row"></div></div>`; }
  if (cpErr) return card('', `<p>${esc(cpErr)}</p>${btn('Try again', 'cpErr="";CP=null;render()')}`);
  const P = CP.pending, last = P || CP.recent[0] || null;
  const now = P ? `<section class="card cpnow" aria-labelledby="cpH">${agentTag('vision')} ${lvChip('L1')}
      <h2 id="cpH">${esc(P.serial)} needs your decision</h2>
      <div class="cpcalls"><div><h3>${ico('camera')} Camera</h3>${callChip(P.camera, P.camera_defect)}<p class="muted">${Math.round(P.confidence * 100)}% sure</p></div>
        <div><h3>${ico('user')} Inspector</h3>${callChip(P.inspector, P.inspector_defect)}<p class="muted">${esc(CP.inspector.replace(/ \(.*/, ''))}</p></div></div>
      <form id="cpForm" novalidate onsubmit="return false">${errBox('cpForm')}
        <label for="cpNote">Note ${P.camera === 'flag' ? '(required if you keep it moving)' : '(required if you hold it)'}</label>${fe('cpNote')}
        <input id="cpNote" type="text" value="${dv('cpNote')}" oninput="keep(this)" placeholder="What you saw on the unit">
        <div class="decide">${btn(ico('pause') + '<span>Hold the unit</span>', `cpDecide(${P.id},'hold')`, P.camera === 'flag' || P.inspector === 'flag' ? 'danger' : '', !S.online)}
          ${btn(ico('play') + '<span>Keep it moving</span>', `cpDecide(${P.id},'run')`, '', !S.online)}</div>
        <p class="muted" style="font-size:13px">You decide. A hold opens a defect on the unit's build record so it cannot ship until it is fixed.</p></form></section>`
    : card('Your decision', `<p>${ico('check')} Nothing needs you right now. ${CP.queued ? `Next on the conveyor: <span class="mono">${esc(CP.next_serial)}</span>.` : 'The conveyor is clear.'}</p>
      ${CP.queued && !CFG.presenter ? btn(ico('camera') + '<span>Next unit arrives</span>', 'cpNext()', '') : ''}`);
  return `${rec('Rec 2 · Edge vision at the Columbus checkpoint, shadow mode')}
    <div class="cpsplit">${cameraView(last)}${now}</div>
    <p class="muted" style="font-size:13px">${ico('camera')} ${esc(CP.station.sensors)} · ${ico('cube')} 3D sensing not installed · Shadow mode since ${esc(CP.station.since)}. How the camera compares with the inspector is under <a href="#" onclick="go('cpresults');return false">Camera vs inspector</a>.</p>`;
}
function cpResultsPage() {
  if (!CP && !cpErr) { loadCheckpoint(); return `<div class="skel" aria-busy="true"><div class="skel-row"></div><div class="skel-row"></div></div>`; }
  if (cpErr) return card('', `<p>${esc(cpErr)}</p>${btn('Try again', 'cpErr="";CP=null;render()')}`);
  const x = CP.stats, pct = Math.min(100, Math.round(100 * x.checked / CP.shadow_target));
  return `${rec('Rec 2 · Shadow mode before the camera counts')}${rec('Rec 3 · Expand only after meeting the KPI targets')}
    <div class="split">${card('Shadow mode progress', `
    <div class="meter" role="img" aria-label="${x.checked} of ${CP.shadow_target} units compared"><span style="width:${pct}%"></span></div>
    <p class="muted" style="font-size:13px">${x.checked} of ${CP.shadow_target} units compared before the review with Greg Holt</p>
    <dl class="cpstats"><dt>Agreement with the inspector</dt><dd><strong>${x.agreement}%</strong> <span class="muted">target ${CP.agree_target}%</span></dd>
      <dt>Both flagged</dt><dd>${x.both}</dd><dt>Only the camera flagged</dt><dd>${x.camera_only} <span class="muted">(${x.confirmed_camera_only} confirmed on recheck)</span></dd>
      <dt>Only the inspector flagged</dt><dd>${x.inspector_only} <span class="muted">(${x.fit_missed} fit or size)</span></dd></dl>`)}
    ${card('What this tells us', `<p class="note">${ico('cube')} ${x.fit_missed ? `The camera missed ${x.fit_missed} fit or size defect${x.fit_missed === 1 ? '' : 's'}. Cameras see color and shape, not gaps in millimeters. If these keep showing up, add a 3D sensor (lidar or a laser scanner) at this station.` : 'No fit or size defects so far.'}</p>
      <p class="muted" style="font-size:14px">The camera only starts to count once it agrees with the inspector ${CP.agree_target}% of the time over ${CP.shadow_target} units. Until then the inspector's call is the one that holds a unit.</p>`)}</div>
    ${card('Last 8 units at the checkpoint', table(['Time', 'Unit', 'Camera', 'Inspector', 'Decision', 'By', 'Note'], CP.recent.map(r => [fmtTime(r.ts), raw(`<span class="mono">${esc(r.serial)}</span>`),
      raw(callChip(r.camera, r.camera_defect)), raw(callChip(r.inspector, r.inspector_defect)),
      r.camera === 'pass' && r.inspector === 'pass' ? 'Passed' : r.decision ? (r.decision === 'hold' ? 'Held' : 'Kept moving') : 'Waiting', r.decided_by || '—', r.note])), 'Checkpoint log')}`;
}

/* ---------------- Rec 2 · impact to incident: safety lockouts ---------------- */
const incStatus = r => ({locked: '<span class="chip bad">Locked out</span>', inspected: r.result === 'ok' ? '<span class="chip warn">Inspected, waiting for a supervisor</span>' : '<span class="chip bad">Needs repair</span>', cleared: '<span class="chip ok">Cleared</span>'})[r.status];
async function inspectLockout(id) {
  const result = (document.querySelector(`input[name="incr-${id}"]:checked`) || {}).value || '';
  try { await api('incident/inspect', {id, result, note: (drafts['incNote' + id] || '').trim()}); delete drafts['incNote' + id]; await refresh(); toast('Inspection recorded. A supervisor clears the lockout.'); }
  catch (e) { if (e.fields) showErrors('inc-' + id, Object.entries(e.fields).map(([k, v]) => [k === 'incNote' ? 'incNote' + id : 'incr-' + id, v])); else toast(e.message); }
}
async function clearLockout(id) {
  try { await api('incident/clear', {id, in_person: !!drafts['incPerson' + id]}); await refresh(); toast('Lockout cleared. The truck can be used again.'); }
  catch (e) { if (e.status === 403) showActionDialog('Not allowed', e.message); else toast(e.message); }
}
function lockoutsTech() {
  const list = (S.incidents || []).filter(r => r.status !== 'cleared');
  if (!list.length) return '';
  return `<h2 class="sect">Safety lockouts (${list.length})</h2>` + list.map(r => card('', `${agentTag('triage')}
    <p style="margin:8px 0 4px;display:flex;gap:8px;align-items:center"><strong class="mono">${esc(r.truck)}</strong> ${incStatus(r)}</p>
    <p>${esc(r.detail)}</p><small class="muted">${esc(r.source)} · ${esc(fmtTime(r.ts))}</small>
    ${r.status === 'locked' ? `<form id="inc-${r.id}" class="plainform" novalidate onsubmit="return false" style="margin-top:10px">${errBox('inc-' + r.id)}
      <fieldset><legend>What the inspection found ${REQ}</legend>${fe('incr-' + r.id)}
        <label class="checkrow"><input type="radio" name="incr-${r.id}" id="incr-${r.id}" value="ok"> <span>Safe to clear</span></label>
        <label class="checkrow"><input type="radio" name="incr-${r.id}" value="repair"> <span>Needs repair first</span></label></fieldset>
      <label for="incNote${r.id}">What you checked ${REQ}</label>${fe('incNote' + r.id)}
      <textarea id="incNote${r.id}" rows="2" oninput="keep(this)" placeholder="Rear guard, mast and load backrest checked; no cracks">${dv('incNote' + r.id)}</textarea>
      <div style="margin-top:8px">${btn('Record inspection', `inspectLockout(${r.id})`, 'primary block', !S.online)}</div>
      <p class="muted" style="font-size:13px">The truck stays locked out until a supervisor clears it. No agent can clear a lockout.</p></form>`
      : `<p class="muted" style="margin-top:8px">${ico('check')} You recorded: ${esc(r.inspection)}</p>`}`, 'jobcard')).join('');
}
function lockoutsManager() {
  const list = S.incidents || [];
  if (!list.length) return '';
  return card(`Safety lockouts (${list.filter(r => r.status !== 'cleared').length} open)`, `${rec('Rec 2 · Impact to incident')}
    <p class="muted" style="font-size:14px">${agentTag('triage')} opens a lockout from an impact or a failed pre-shift checklist in the merged telematics feed. A technician inspects; you clear it.</p>
    ${table(['Truck', 'What happened', 'Status', 'Inspection', ''], list.map(r => [raw(`<strong class="mono">${esc(r.truck)}</strong><br><small class="muted">${esc(r.source)}</small>`), r.detail, raw(incStatus(r)),
      r.inspected_by ? `${r.inspected_name}: ${r.inspection}` : 'Not inspected yet',
      raw(r.status === 'cleared' ? `<small>Cleared by ${esc(r.cleared_name)}</small>` : r.status === 'inspected' && r.result === 'ok'
        ? `<label class="checkrow"><input type="checkbox" ${dc('incPerson' + r.id)} id="incPerson${r.id}" onchange="keep(this)"> <span>I checked with the technician on site</span></label>${btn('Clear lockout', `clearLockout(${r.id})`, 'primary small', !S.online)}`
        : '<small class="muted">Waits for the inspection</small>')]), 'Safety lockouts')}`);
}

/* ---------------- Rec 1 · override an answer (technician) ---------------- */
async function sendOverride(agent, subject, recommendation) {
  try { await api('override', {agent, subject, recommendation, reason: (drafts.ovReason || '').trim(), decision: 'Did not follow the answer'});
    delete drafts.ovReason; toast('Saved. Your reason goes to the pilot review and is used to improve the agent.'); render(); }
  catch (e) { if (e.fields) showErrors('ovForm', [['ovReason', Object.values(e.fields)[0]]]); else toast(e.message); }
}
const overrideBox = (agent, subject, recommendation) => `<details class="more override"><summary>${ico('x')} This answer does not fit this ${esc(subject.split(' ')[0].startsWith('M-') ? 'machine' : 'truck')}</summary>
  <form id="ovForm" novalidate onsubmit="return false">${errBox('ovForm')}<label for="ovReason">Why it does not fit ${REQ}</label>${fe('ovReason')}
  <textarea id="ovReason" rows="2" oninput="keep(this)" placeholder="Pump was replaced last month; the fault is the relief valve">${dv('ovReason')}</textarea>
  <div style="margin-top:8px">${btn('Send reason', `sendOverride('${agent}','${esc(subject)}','${esc(recommendation)}')`, '', !S.online)}</div>
  <p class="muted" style="font-size:13px">You can always go against the agent. Your reason is reviewed at the pilot milestone.</p></form></details>`;

/* ---------------- Agent run on a job (adapted from teammate build v23) ---------------- */
function jobProgress(t) {
  const os = (S.orders || []).filter(o => o.truck === t.id);
  const o = os.find(x => x.status === 'draft') || os.find(x => x.status === 'approved') || os[0];
  const upd = (S.updates || []).find(x => x.truck === t.id), rep = (S.reports || []).find(x => x.truck === t.id);
  const ev = typeof evidence !== 'undefined' && evidence && evidence.truck === t.id ? evidence : null;
  const tm = t.kind === 'machine', mgr = tm ? 'your supervisor' : 'your manager';
  const noPart = rep && !o;
  const s = (state, text, next) => ({state, text, next});
  const steps = [
    {k: 'fault', label: 'Fault detected', who: 'Agent', ...s('done', `${t.telematics.platform} ${t.telematics.fault} opened this job`)},
    {k: 'fix', label: 'Likely fix found', who: 'Agent', ...(ev ? s('done', `${ev.matches} past fixes point to part ${ev.part.id}`) : o || rep ? s('done', o ? `Part ${o.part}` : 'Fix confirmed on site')
      : s('wait', 'Matches past fixes for this fault', 'Go to Identify to see the likely fix'))},
    {k: 'check', label: 'You check the fault', who: 'You', ...(o || rep ? s('done', 'Checked on site') : s('wait', 'Confirm the fault on site', 'Check the fault on site'))},
    {k: 'part', label: 'Part reserved', who: 'Agent', ...(noPart ? s('skip', 'No part used') : o ? s('done', `${o.part} × ${o.qty}`) : s('wait', 'Finds stock across both brands', 'Reserve the part'))},
    {k: 'approve', label: 'Parts approval', who: tm ? 'Supervisor' : 'Manager', ...(noPart ? s('skip', 'Not needed') : !o ? s('wait', 'Only if the part is over the set limit')
      : o.tier === 2 ? s('skip', 'Not needed, within the set limit') : o.status === 'approved' ? s('done', `Approved by ${o.approved_by}`)
      : o.status === 'rejected' ? s('stop', `Declined: ${o.reason || 'see Parts'}`, 'Part declined. Open Parts to see why')
      : s('wait', o.tier_reason, `Waiting on ${mgr} to approve the part`))},
    {k: 'sap', label: 'Posted to SAP', who: 'System', ...(noPart ? s('skip', 'Nothing to post') : o && o.status === 'approved' ? s('done', `Through the EIL to ${erpOf(t)}`) : s('wait', `Through the EIL to ${erpOf(t)}`, 'Posting the reservation'))},
    {k: 'report', label: 'Service report', who: 'You', ...(rep ? s('done', 'Submitted') : s('wait', 'After the repair', 'Submit the service report'))},
    {k: 'update', label: tm ? 'Production update' : 'Customer update', who: 'You', ...(upd ? s('done', `Sent ${fmtTime(upd.updated)}`) : s('wait', 'Agent drafts it, you send it', tm ? 'Send the production update' : 'Send the customer update'))}];
  const first = steps.find(x => !['done', 'skip'].includes(x.state));
  if (first && first.state === 'wait') first.state = 'next';
  return {steps, first, done: !first, next: first ? (first.next || first.text) : 'Job complete', count: steps.filter(x => ['done', 'skip'].includes(x.state)).length};
}
const AR_WORD = {done: 'Done', skip: 'Not needed', next: 'Now', wait: 'Waiting', stop: 'Declined'};
function agentRun(t) {
  const P = jobProgress(t);
  return `<details class="agentrunbox" ${window.innerWidth > 700 ? 'open' : ''}><summary><strong>Job progress</strong> <span class="muted">${P.count} of ${P.steps.length} · ${esc(P.next)}</span></summary>
    <ol class="agentrun">${P.steps.map(x => `<li class="ar-${x.state}"><span class="ar-label">${esc(x.label)}</span>
      <span class="ar-who"><span class="ar-whotag w-${x.who === 'You' ? 'you' : x.who === 'Agent' ? 'agent' : 'other'}">${esc(x.who)}</span> ${AR_WORD[x.state]}</span>
      ${['next', 'stop'].includes(x.state) ? `<span class="ar-text">${esc(x.text)}</span>` : ''}</li>`).join('')}</ol></details>`;
}
function progressStrip(t) {
  const P = jobProgress(t);
  return `<div class="jprog"><ol aria-label="Job progress, ${P.count} of ${P.steps.length} done">${P.steps.map(x => `<li class="ar-${x.state}" title="${esc(x.label)}: ${AR_WORD[x.state]}"><span class="sr-only">${esc(x.label)}: ${AR_WORD[x.state]}</span></li>`).join('')}</ol>
    <p class="jprog-next ${P.done ? 'ok' : P.first.state === 'stop' ? 'bad' : ''}">${P.done ? ico('check') + ' ' : ''}<strong>${P.done ? 'Job complete' : 'Next:'}</strong> ${P.done ? '' : esc(P.next)}</p></div>`;
}

/* ---------------- Rec 1 · EIL page (administrator) ---------------- */
let s4Result = null;
async function s4Try(op) {
  try { s4Result = await api('s4check', {op}); } catch (e) { s4Result = {error: e.message, name: (S.s4ops.find(o => o.id === op) || {}).name}; }
  await refresh();
}
function archMap() {
  const ob = (S.data && S.data.outbox) || [];
  const node = (title, sub, stat, cls = '') => `<div class="am-node ${cls}"><strong>${title}</strong><small>${sub}</small>${stat !== '' ? `<span class="am-stat">${stat}</span>` : ''}</div>`;
  const writes = f => ob.filter(f).length;
  const refusals = S.alerts.filter(a => /Public Cloud|never open|403|503/i.test(a.kind)).length;
  const erpNode = (id, short) => { const m = S.routing[id]; return node(`${short} → ${ERP_SHORT[m]}`, m === 'ECC' ? 'BAPIs through Cloud Connector' : 'Released APIs only for writes', id === 'THD' ? '' : `${writes(o => o.target.startsWith('SAP') && (m === 'ECC' ? o.target.includes('ECC') : o.target.includes('S/4')))} writes`, m === 'ECC' ? 'am-ecc' : 'am-s4'); };
  return card('How everything connects', `<div class="archmap ${S.online ? '' : 'am-offline'}">
    <div class="am-col"><h3>Apps and assistants</h3>
      ${node(`${ico('wrench')} Technicians (Squint)`, 'Toyota and Raymond dealers', '')}${node(`${ico('user')} Managers, line leads, customers`, 'One app per role', '')}
      ${node(`Agents and Joule`, 'Call the EIL; never the ERP directly', '')}</div>
    <div class="am-arrow" aria-hidden="true">Entra ID<br>sign-in</div>
    <div class="am-col am-core"><h3>Enterprise Integration Layer</h3>
      ${S.online ? '' : `<p class="am-down">${ico('shieldalert')} Cloud unavailable: writes refused, nothing posted</p>`}
      ${node('Integration Suite (API v1)', 'One API · routes by company', `${ob.length} writes queued`, 'am-in')}
      ${node('Controls', 'Roles, approvals, L0–L3, audit', `${refusals} refused`, refusals ? 'am-in am-warn' : 'am-in')}
      ${node('Kafka events', 'Trucks and plant edge, one stream', `${S.events.length} events`, 'am-in')}
      ${node('Knowledge graph', 'Trucks, units, parts, dealers', `${S.data.stats.nodes} records`, 'am-in')}</div>
    <div class="am-arrow" aria-hidden="true">Governed<br>APIs</div>
    <div class="am-col"><h3>Systems of record</h3>${erpNode('TMH', 'Toyota')}${erpNode('RAY', 'Raymond')}${erpNode('THD', 'THD')}
      ${node('Dealer systems', 'Dynamics 365 at dealers', `${writes(o => o.target.startsWith('Dynamics'))} writes`)}${node('Plants', 'iSeries (AS400), MES, edge station', 'read only')}</div></div>
    <p class="sr-only">Apps and agents sign in through Entra ID to the EIL, which routes each write to Toyota ${esc(ERP_SHORT[S.routing.TMH])}, Raymond ${esc(ERP_SHORT[S.routing.RAY])}, THD ${esc(ERP_SHORT[S.routing.THD])}, dealer systems and the plants.</p>`, 'archcard');
}
function eilPage() {
  const E = S.data.eil;
  const routing = card('ERP by company', `${rec('Rec 1 · Headless ERP: apps talk to the EIL, not the ERP')}
    ${table(['Company', 'ERP today', 'What the EIL uses', ''], S.entities.map(e => [raw(`<strong>${esc(e.name)}</strong><br><small class="muted">${esc(e.note)}</small>`),
      ERP_SHORT[S.routing[e.id]], S.routing[e.id] === 'ECC' ? 'ECC adapter (BAPIs through Cloud Connector)' : S.routing[e.id] === 'OWN' ? 'Its own adapter, same API' : 'Released S/4HANA APIs only',
      raw(e.movable ? btn(e.id === 'NEW' ? (S.routing.NEW === 'OWN' ? 'Route to SAP' : 'Route to own ERP') : (S.routing[e.id] === 'ECC' ? 'Route to S/4HANA' : 'Route back to ECC'),
        `act('adapter',{entity:'${e.id}'},'${esc(e.name)} rerouted. Other companies and the EIL API are unchanged.')`, 'small') : '<span class="muted">Confirmed current state</span>')]))}
    <p class="muted" style="font-size:13px">Confirmed by TMHNA: Toyota and Raymond on SAP ECC, THD on S/4HANA Public Cloud. Moving a company changes only the adapter behind the EIL; apps and agents keep the same API.
      Stock in Columbus belongs to Toyota and stock in Greene to Raymond, so using the other company's stock is an intercompany transfer that a person approves.</p>`);
  const policy = card('S/4HANA Public Cloud API rules (THD today, the rule for every brand)', `<p class="muted" style="font-size:14px">Writes only through SAP-released APIs. Custom CDS views can read but not write. Configuration is done in the Fiori apps. Try what an agent would ask for:</p>
    ${table(['Operation', 'API', 'Kind', ''], S.s4ops.map(o => [o.name, raw(`<span class="mono">${esc(o.api)}</span>`), o.kind, raw(btn('Try it', `s4Try('${o.id}')`, 'small nowrap'))]))}
    ${s4Result ? `<p class="${s4Result.error ? 'warnline' : 'okline'}" role="status">${ico(s4Result.error ? 'shieldalert' : 'check')} ${esc(s4Result.name || '')}: ${esc(s4Result.error || 'Allowed. Logged in the event log.')}</p>` : ''}`);
  return `${archMap()}${routing}${policy}
    <details class="more section"><summary><strong>Connections, agent tools and the identity test</strong> <span class="muted">for integration staff</span></summary>
    ${card('Connections (each system connected once)', table(['Connection', 'Sign-in', 'Through', 'Used by'], E.connections.map(x => [raw(`<strong>${esc(x.name)}</strong><br><small class="muted">${esc(x.system)}</small>`),
      raw(`<span class="tag ${x.kind === 'user' ? 'user' : 'mach'}">${x.kind === 'user' ? 'Person\'s token' : 'Machine credential'}</span><br><small>${esc(x.auth)}</small>`), x.via, x.used_by])))}
    ${card('Tools agents may call through the EIL', table(['Tool', 'Level', 'Connection', 'Who may use it'], E.tools.map(x => [raw(`<span class="mono">${esc(x.name)}</span>`),
      raw(`${lvChip(LEVELS[x.tier])} <small>${esc(LEVEL_HELP[LEVELS[x.tier]])}</small>`), x.conn, x.who]))
      + `<p class="muted" style="font-size:14px">The Parts agent may act alone (L3) for one part, $${E.tier2_limit} or less, from the requester's own stock. Anything else is prepared for a manager to approve (L2).</p>`)}
    ${card('Principal propagation test', `<p>Simulate the agent, acting for Marcus Lee (Toyota, dealer D1), asking for Raymond truck R-2088.</p>
      ${btn('Run test', 'runPropagation()')}<div id="ppResult">${propagationResult(ppResult)}</div>`)}</details>`;
}
