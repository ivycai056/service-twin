/* ================= Rec 2 · Plant 5 unit build record =================
   One record per unit from the MES, the andon system and the 4M change ledgers. Read-only toward the plant:
   nothing here changes the schedule, the route or a machine. Agents flag, warn and suggest; people decide. */
let U = null, uLoading = false, uError = '', unitSel = '', UD = null, udLoading = false, udError = '';
const suggestBy = {}, choiceBy = {};

const STEP_ABBR = {FW: 'Frame weld', FP: 'Frame paint', MW: 'Mast weld', MP: 'Mast paint', MA: 'Mast assembly',
  TA: 'Truck assembly', CVI: 'CVI', TD: 'Touch-up', SHIP: 'Ship'};
const plantTime = ts => ts ? new Date(ts).toLocaleString([], {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/Indiana/Indianapolis'}) : '';
const plantClock = ts => ts ? new Date(ts).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit', timeZone: 'America/Indiana/Indianapolis'}) : '';
const areaName = id => ((U && U.areas) || []).find(a => a.id === id)?.name || id;

async function loadUnits(force) {
  if ((U && !force) || uLoading) return;
  uLoading = true; uError = '';
  try { U = await api('units', {}); } catch (e) { uError = e.message; }
  uLoading = false; render();
}
async function openUnit(serial) {
  unitSel = serial; UD = null; udError = ''; udLoading = true; render();
  try { UD = await api('units/detail', {unit: serial}); } catch (e) { udError = e.message; }
  udLoading = false; render();
  const h = $('unitHeading'); if (h) h.focus();
}
function closeUnit() { unitSel = ''; UD = null; render(); }
async function unitAct(path, data, msg, form) {
  try {
    const r = await api(path, data);
    await loadUnits(true);
    if (unitSel) UD = await api('units/detail', {unit: unitSel});
    if (msg) toast(typeof msg === 'function' ? msg(r) : msg);
    render();
    return r;
  } catch (e) { if (form) serverErrors(form, e); else toast(e.message); }
}

/* ---------- shared pieces ---------- */
function unitSkeleton(rows = 6) {
  return `<div class="skel" aria-busy="true" aria-label="Loading">${'<div class="skel-row"></div>'.repeat(rows)}</div>`;
}
function unitsSourceLine() {
  return `<p class="muted srcline">${ico('clock')} Plant clock <strong class="mono">${esc(plantTime(U.plant_now))}</strong> · ${esc(U.source)} · read-only, no writes to the MES or machine controls${U.rejected ? ` · ${U.rejected} records set aside by the schema check` : ''}</p>`;
}
function routeStrip() {
  // Two branches join at truck assembly: frame weld → frame paint, mast weld → mast paint → mast assembly.
  const at = code => U.units.filter(u => (u.here || []).includes(code)).length;
  const box = (code, label) => `<div class="rs-box ${at(code) ? 'busy' : ''}"><span>${esc(label)}</span><strong class="mono">${at(code)}</strong></div>`;
  const ready = U.units.filter(u => u.ready).length, shipped = U.units.filter(u => u.status === 'shipped').length;
  return `<figure class="routestrip" aria-label="Units at each step of the Plant 5 route">
    <div class="rs-branches"><div class="rs-row">${box('FW', 'Frame weld')}<span class="rs-arr" aria-hidden="true">→</span>${box('FP', 'Frame paint')}</div>
    <div class="rs-row">${box('MW', 'Mast weld')}<span class="rs-arr" aria-hidden="true">→</span>${box('MP', 'Mast paint')}<span class="rs-arr" aria-hidden="true">→</span>${box('MA', 'Mast assembly')}</div></div>
    <span class="rs-join" aria-hidden="true">⟩</span>
    <div class="rs-row">${box('TA', 'Truck assembly')}<span class="rs-arr" aria-hidden="true">→</span>${box('CVI', 'CVI')}<span class="rs-arr" aria-hidden="true">→</span>${box('TD', 'Touch-up and decal')}<span class="rs-arr" aria-hidden="true">→</span>
      <div class="rs-box"><span>Ready / shipped</span><strong class="mono">${ready} / ${shipped}</strong></div></div>
    <figcaption class="muted">Units at each step now, from the MES.</figcaption></figure>`;
}
function flagChips(u) {
  const out = [];
  if (u.open_defects) out.push(`<span class="chip bad">${u.open_defects} open defect${u.open_defects > 1 ? 's' : ''}</span>`);
  if (u.open_checks) out.push(`<span class="chip warn">${u.open_checks} extra check${u.open_checks > 1 ? 's' : ''} due</span>`);
  if (u.oos) out.push(`<span class="chip warn">${u.oos} reading${u.oos > 1 ? 's' : ''} out of spec</span>`);
  return out.join(' ') || '<span class="muted">None</span>';
}

/* ---------- Units ---------- */
function unitsPage() {
  loadUnits();
  if (uError) return card('', hz('WARNING', 'Unit records did not load.', uError, btn(ico('refresh') + '<span>Try again</span>', 'loadUnits(true)'), 'alert'));
  if (!U) return unitSkeleton(8);
  if (unitSel) return unitDetailPage();
  const live = U.units.filter(u => u.status !== 'shipped'), shipped = U.units.filter(u => u.status === 'shipped');
  const tbl = rows => table(['Unit', 'Model', 'Order', 'Where now', 'Flags', ''], rows.map(u => [
    raw(`<span class="mono">${esc(u.serial)}</span>`), raw(`${brandTag(u.brand === 'TM' ? 'T' : 'R')} ${esc(u.model)}`),
    raw(`<span class="mono">${esc(u.ord)}</span>`), u.at, raw(flagChips(u)),
    raw(btn('Open record', `openUnit('${esc(u.serial)}')`, 'small'))]), 'Units');
  return `${rec('Rec 2 · Plant 5 unit build record')}${unitsSourceLine()}${routeStrip()}
    ${card(`On the line (${live.length})`, tbl(live))}
    ${card(`Shipped (${shipped.length})`, shipped.length ? tbl(shipped) : '<p class="muted">No shipped units in this export.</p>')}`;
}

function readingCell(r) {
  if (typeof r.value !== 'number') return `${esc(r.name)}: <strong>${esc(r.value)}</strong>`;
  const bad = (r.low !== null && r.value < r.low) || (r.high !== null && r.value > r.high);
  const lim = r.high === null ? `min ${r.low}` : `${r.low}–${r.high}`;
  return `<span class="${bad ? 'oos' : ''}">${esc(r.name)}: <strong class="mono">${esc(r.value)}</strong> ${esc(r.unit)} <span class="muted">(${esc(lim)})</span>${bad ? ' <span class="chip bad">out of spec</span>' : ''}</span>`;
}
function stepStatus(s) {
  return {done: '<span class="chip ok">Done</span>', in_progress: '<span class="chip info">In progress</span>', pending: '<span class="muted">Not yet</span>'}[s.status];
}

function unitDetailPage() {
  const back = btn(ico('arrowL') + '<span>All units</span>', 'closeUnit()');
  if (udError) return `${back}${card('', hz('WARNING', 'This record did not load.', udError, btn('Try again', `openUnit('${esc(unitSel)}')`), 'alert'))}`;
  if (!UD) return `${back}${unitSkeleton(10)}`;
  const u = UD, quality = S.user.role === 'quality';
  const cvi = u.steps.find(s => s.code === 'CVI');
  let h = `<div class="row" style="justify-content:space-between;align-items:center">${back}
</div>
    <h2 id="unitHeading" tabindex="-1" class="unithead"><span class="mono">${esc(u.serial)}</span> ${brandTag(u.brand === 'TM' ? 'T' : 'R')} ${esc(u.model)}</h2>
    <p class="muted">Order <span class="mono">${esc(u.ord)}</span> · ${u.status === 'shipped' ? `Shipped to ${esc(u.ship_to)}` : esc(u.at)} · decal ${esc(u.decal)}</p>`;

  // 1. Open items first: defects, extra checks, watch items
  const openChecks = u.changes.filter(ch => !ch.check);
  if (u.defects.length || openChecks.length || u.watch.length) {
    h += u.defects.map(defectCard).join('');
    if (openChecks.length) h += card(`Extra CVI checks from change points (${openChecks.length})`, `${agentTag('changepoint')}
      <p class="muted" style="margin-top:6px">${cvi.status === 'pending' ? 'This unit has not reached CVI yet. These checks are due when it does, and it cannot ship until they are recorded.' : 'Record each check at CVI. A fail opens a defect on this unit.'}</p>
      ${openChecks.map(ch => checkForm(u, ch)).join('')}`);
    if (u.watch.length) h += card('CVI watch items', `<ul class="plain">${u.watch.map(w => `<li>${ico('eye')} <strong>${esc(areaName(w.area))}:</strong> ${esc(w.text)}</li>`).join('')}</ul>`);
  } else {
    h += card('', `<p class="muted">${ico('check')} No open defects, extra checks or watch items on this unit.</p>`);
  }

  // 2. The route
  h += card('Build route', `<div class="scroll"><table class="routetbl"><thead><tr><th scope="col">Step</th><th scope="col">Station</th><th scope="col">Shift</th><th scope="col">Start</th><th scope="col">End</th><th scope="col">Readings</th><th scope="col">Status</th></tr></thead><tbody>
    ${u.steps.map(s => `<tr class="${s.readings.some(r => typeof r.value === 'number' && ((r.low !== null && r.value < r.low) || (r.high !== null && r.value > r.high))) ? 'hasoos' : ''}">
      <th scope="row">${esc(s.name)}</th><td>${esc(s.station)}</td><td class="mono">${esc(s.shift || '')}</td>
      <td class="mono">${esc(plantTime(s.start))}</td><td class="mono">${esc(plantClock(s.end))}</td>
      <td>${s.readings.length ? s.readings.map(readingCell).join('<br>') : '<span class="muted">—</span>'}</td><td>${stepStatus(s)}</td></tr>`).join('')}
    </tbody></table></div><p class="muted" style="font-size:13px">Readings from the plant OPC UA gateway through the MES. Spec limits are illustrative.</p>`);

  // 3. Context: stops, change points, findings
  h += `<div class="split">${card('Andon stops while this unit was there', u.stops.length ? table(['Step', 'Started', 'Stopped for', 'Reason'], u.stops.map(s =>
      [STEP_ABBR[s.step], plantTime(s.start), `${Math.floor(s.seconds / 60)} min ${String(s.seconds % 60).padStart(2, '0')} s`, s.reason])) : '<p class="muted">No stops in this unit\'s steps.</p>')}
    ${card('Change points that touched this unit', u.changes.length ? table(['When', 'Change', 'Extra check'], u.changes.map(ch =>
      [plantTime(ch.ts), raw(`<strong>${esc(ch.kind)}</strong> · ${esc(areaName(ch.area))}<br>${esc(ch.description)}`),
       raw(ch.check ? `<span class="chip ${ch.check.result === 'pass' ? 'ok' : 'bad'}">${ch.check.result === 'pass' ? 'Pass' : 'Fail'}</span>` : '<span class="chip warn">Due</span>')])) : '<p class="muted">No change points touched this unit.</p>')}</div>`;
  if (u.findings.length) h += card('Dealer findings on this unit', u.findings.map(f => `<p><strong>${esc(f.title)}</strong><br>${esc(f.detail)}</p>
    <small class="muted">${esc(f.id)} · ${esc(f.source)} · ${esc(f.reported_by)} · ${esc(f.hours)} hours · ${esc(plantTime(f.reported))}</small>`).join(''));
  return h;
}

function checkForm(u, ch) {
  const f = `chk-${ch.id}`;
  return `<div class="checkrow"><p><strong>${esc(ch.kind)} change · ${esc(areaName(ch.area))}</strong> <span class="muted">${esc(plantTime(ch.ts))}</span><br>${esc(ch.description)}</p>
    ${S.user.role !== 'quality' ? '<p class="muted">The quality lead records this check at CVI.</p>' : !u.can_check_cvi ? '' : `
    <form id="${f}" novalidate onsubmit="return false">${errBox(f)}
      <fieldset class="seg" id="cr${ch.id}" tabindex="-1"><legend>Result ${REQ}</legend>${fe('cr' + ch.id)}
        <label><input type="radio" name="res-${ch.id}" value="pass" ${drafts['res' + ch.id] === 'pass' ? 'checked' : ''} onchange="drafts['res${ch.id}']='pass'"> Pass</label>
        <label><input type="radio" name="res-${ch.id}" value="fail" ${drafts['res' + ch.id] === 'fail' ? 'checked' : ''} onchange="drafts['res${ch.id}']='fail';render()"> Fail</label></fieldset>
      <label for="cn${ch.id}">${drafts['res' + ch.id] === 'fail' ? 'What did you find? ' + REQ : 'Note (optional)'}</label>${fe('cn' + ch.id)}
      <textarea id="cn${ch.id}" rows="2" oninput="drafts['note${ch.id}']=this.value" placeholder="${drafts['res' + ch.id] === 'fail' ? 'For example: thin top coat on the left frame rail, 52 µm at the gauge' : ''}">${esc(drafts['note' + ch.id] || '')}</textarea>
      ${btn('Record check', `recordCheck(${ch.id},'${esc(u.serial)}')`, 'primary', !S.online)}</form>`}</div>`;
}
async function recordCheck(id, serial) {
  const res = drafts['res' + id], note = (drafts['note' + id] || '').trim(), errs = [];
  if (!res) errs.push(['cr' + id, 'Choose pass or fail.']);
  if (res === 'fail' && note.length < 10) errs.push(['cn' + id, 'Describe what you found (at least 10 characters).']);
  if (!showErrors(`chk-${id}`, errs)) return;
  const r = await unitAct('units/check', {change: id, serial, result: res, note}, x => x.defect ? 'Check failed. A defect is open on this unit; ask the Cause Finder agent below.' : 'Check recorded as pass.', `chk-${id}`);
  if (r) { delete drafts['res' + id]; delete drafts['note' + id]; }
}

/* ---------- Cause Finder (suggests; the quality lead decides) ---------- */
function defectCard(d) {
  const s = d.suggestion, decided = s && s.decision, quality = S.user.role === 'quality';
  let body = `<p>${esc(d.text)}</p><small class="muted">${d.source === 'dealer' ? `Dealer finding ${esc(d.ref)} via Squint` : `CVI, ${esc(d.ref)}`} · ${esc(areaName(d.area))} · ${esc(plantTime(d.ts))}</small>`;
  if (d.status !== 'open') {
    body += `<div class="decided">${ico('check')} <strong>Cause confirmed by ${esc(s ? s.decided_name : '')}:</strong> ${esc(d.cause)}</div>
      ${quality ? `<details class="more"><summary>Add a CVI watch item for ${esc(areaName(d.area))}</summary>${watchForm(d.area, `Check ${d.text.toLowerCase()} on units from ${areaName(d.area).toLowerCase()} until the cause is fixed`, `defect ${d.id}`)}</details>` : ''}`;
    return card(`Defect · cause confirmed`, body, 'defect done');
  }
  body += `<div class="agentbox">${agentTag('causefinder')} <span class="muted">suggests · you decide</span>`;
  if (!s || decided) {
    body += `${decided === 'rejected' ? `<p class="muted">Last suggestion rejected by ${esc(s.decided_name)}: ${esc(s.chosen)}</p>` : ''}
      <p>Ranks likely causes from this unit's readings, stops and change points, and cites each one.</p>
      ${quality ? btn(ico('search') + '<span>Find likely causes</span>', `askCause(${d.id})`, 'primary', suggestBy[d.id] === 'busy') : '<p class="muted">The quality lead runs this.</p>'}
      ${suggestBy[d.id] === 'busy' ? `<div aria-live="polite" class="muted" style="margin-top:8px">Reading this unit's record…</div>${unitSkeleton(3)}` : ''}`;
  } else {
    const live = s.source === 'live';
    body += `<p class="srcbadge ${live ? 'live' : 'rules'}">${live ? `Live model · ${esc(s.model)}` : 'Offline rules (no model key set)'}${s.note ? ` · ${esc(s.note)}` : ''}</p>
      ${s.candidates.length ? `<form id="dec-${s.id}" novalidate onsubmit="return false">${errBox('dec-' + s.id)}
        <fieldset id="dc${s.id}" tabindex="-1"><legend class="sr-only">Likely causes, most likely first</legend>${fe('dc' + s.id)}
        ${s.candidates.map((x, i) => `<label class="cand"><input type="radio" name="cand-${s.id}" ${choiceBy[s.id] === i ? 'checked' : ''} onchange="choiceBy[${s.id}]=${i}" ${quality ? '' : 'disabled'}>
          <div><div><span class="chip ${x.strength === 'strong' ? 'bad' : x.strength === 'medium' ? 'warn' : ''}">${esc(x.strength)}</span> <strong>${esc(x.cause)}</strong></div>
          <p class="muted" style="margin:4px 0">${esc(x.why)}</p>
          <ul class="evid">${x.evidence.map(e => `<li><span class="mono">${esc(e.id)}</span> ${esc(e.kind)}: ${esc(e.text)}</li>`).join('')}</ul>
          <p style="margin:4px 0"><strong>Check:</strong> ${esc(x.check)}</p></div></label>`).join('')}
        <label class="cand"><input type="radio" name="cand-${s.id}" ${choiceBy[s.id] === 'none' ? 'checked' : ''} onchange="choiceBy[${s.id}]='none';render()" ${quality ? '' : 'disabled'}><div><strong>None of these</strong></div></label></fieldset>
        <label for="dn${s.id}">${choiceBy[s.id] === 'none' ? 'Why none of these fit ' + REQ : 'Note (optional)'}</label>${fe('dn' + s.id)}
        <input id="dn${s.id}" type="text" value="${esc(drafts['dn' + s.id] || '')}" oninput="drafts['dn${s.id}']=this.value">
        ${quality ? `<div class="row" style="margin-top:10px">${btn('Confirm cause', `decideCause(${s.id})`, 'primary', !S.online)}${btn('Ask again', `askCause(${d.id})`)}</div>` : ''}
        <p class="muted" style="font-size:13px">${ico('user')} You decide. Confirming records the cause on this unit. It does not change the line, the schedule or any machine.</p></form>`
      : `<p>${esc(s.note)}</p>`}`;
  }
  return card('Defect · open', body + '</div>', 'defect');
}
async function askCause(id) {
  suggestBy[id] = 'busy'; render();
  await unitAct('units/suggest', {defect: id}, r => r.source === 'live' ? 'Cause Finder answered (live model).' : 'Cause Finder answered (offline rules).');
  suggestBy[id] = '';
  render();
}
async function decideCause(sid) {
  const ch = choiceBy[sid], note = (drafts['dn' + sid] || '').trim(), errs = [];
  if (ch === undefined) errs.push(['dc' + sid, 'Choose one of the causes, or "None of these".']);
  if (ch === 'none' && note.length < 10) errs.push(['dn' + sid, 'Say why none of these fit (at least 10 characters).']);
  if (!showErrors('dec-' + sid, errs)) return;
  await unitAct('units/decide', {suggestion: sid, choice: ch, note}, r => r.confirmed ? 'Cause confirmed and recorded on the unit.' : 'Suggestion rejected; the defect stays open.', 'dec-' + sid);
}

/* ---------- Change points (4M) ---------- */
function changeForm() {
  const role = S.user.role, areas = role === 'lead' ? U.areas.filter(a => a.id === 'C100-PAINT') : U.areas;
  return card('Log a change point', `${agentTag('changepoint')}<p class="muted" style="margin-top:6px">Anything that changed in man, method, material or machine. The next ${3} units through that area get an extra check at CVI and cannot ship until it is recorded.</p>
    <form id="cpForm" novalidate onsubmit="submitChange();return false">${errBox('cpForm')}
      <label for="cpKind">What changed ${REQ}</label>${fe('cpKind')}
      <select id="cpKind" class="field block" onchange="keep(this)"><option value="">Choose</option>
        ${[['Man', 'Man · staffing or who does the work'], ['Method', 'Method · how the work is done'], ['Material', 'Material · a part, lot or supplier'], ['Machine', 'Machine · equipment, tooling or settings']].map(([v, l]) => `<option value="${v}" ${drafts.cpKind === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <label for="cpArea">Area ${REQ}</label>${fe('cpArea')}
      <select id="cpArea" class="field block" onchange="keep(this)"><option value="">Choose</option>
        ${areas.map(a => `<option value="${a.id}" ${drafts.cpArea === a.id ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select>
      <label for="cpDesc">What exactly changed ${REQ}</label>${fe('cpDesc')}
      <textarea id="cpDesc" rows="2" maxlength="400" placeholder="For example: new supplier lot 26-1192 loaded on Booth 2" oninput="keep(this)">${dv('cpDesc')}</textarea>
      <div style="margin-top:12px">${btn('Log change point', 'submitChange()', 'primary', !S.online)}</div></form>`);
}
async function submitChange() {
  const errs = [];
  if (!drafts.cpKind) errs.push(['cpKind', 'Choose what changed: man, method, material or machine.']);
  if (!drafts.cpArea) errs.push(['cpArea', 'Choose the area where it changed.']);
  const desc = (drafts.cpDesc || '').trim();
  if (desc.length < 15) errs.push(['cpDesc', 'Describe the change (at least 15 characters), for example "New supplier lot 26-1192 loaded".']);
  if (!showErrors('cpForm', errs)) return;
  const r = await unitAct('units/change', {kind: drafts.cpKind, area: drafts.cpArea, description: desc},
    x => `Change point logged. Extra CVI check on ${x.flagged.map(f => f.serial).join(', ') || 'the next units through the area'}.`, 'cpForm');
  if (r) { delete drafts.cpKind; delete drafts.cpArea; delete drafts.cpDesc; render(); }
}
function changesPage() {
  loadUnits();
  if (uError) return card('', hz('WARNING', 'Change points did not load.', uError, btn('Try again', 'loadUnits(true)'), 'alert'));
  if (!U) return unitSkeleton(6);
  const chip = f => `<button type="button" class="chip ${f.check ? (f.check.result === 'pass' ? 'ok' : 'bad') : 'warn'} linkchip" onclick="go('units');openUnit('${esc(f.serial)}')" title="Open ${esc(f.serial)}">${esc(f.serial)} · ${f.check ? (f.check.result === 'pass' ? 'pass' : 'fail') : 'due'}</button>`;
  return `${rec('Rec 2 · Change points from the 4M ledgers')}${unitsSourceLine()}<div class="split">${changeForm()}
    ${card('Why this matters', `<p>The plant keeps method, material and machine change ledgers on paper at each department board. Nothing links a change to the units built right after it.</p>
      <p>Here a logged change flags the next units for one extra check at CVI, so a problem from the change is caught before the truck leaves the plant.</p>`)}</div>
    ${card(`Change points (${U.changes.length})`, table(['When', 'What changed', 'Area', 'Logged by', 'Units flagged for an extra CVI check'], U.changes.map(ch => [
      plantTime(ch.ts), raw(`<strong>${esc(ch.kind)}</strong><br>${esc(ch.description)}`), areaName(ch.area), ch.by_name, raw(ch.flagged.map(chip).join(' '))])))}`;
}

/* ---------- Shift coverage ---------- */
function coveragePage() {
  loadUnits();
  if (uError) return card('', hz('WARNING', 'Coverage did not load.', uError, btn('Try again', 'loadUnits(true)'), 'alert'));
  if (!U) return unitSkeleton(6);
  const cv = U.coverage, quality = S.user.role === 'quality';
  const warn = cv.processes.filter(p => p.level === 'warning');
  const lvl = {ok: '<span class="chip ok">Covered</span>', note: '<span class="chip">Below plant target</span>', warning: '<span class="chip bad">Short</span>'};
  return `${rec('Rec 2 · Shift coverage from the skills matrix')}
    <p class="muted">${agentTag('coverage')} Shift ${esc(cv.shift)}, ${esc(new Date(cv.date + 'T12:00').toLocaleDateString([], {month: 'short', day: 'numeric'}))}. A safety-critical process needs at least ${cv.rule.safety_critical_min_present} proficient people present (level ${cv.rule.proficient_level} or higher); the plant's own target is ${cv.rule.plant_target_present}.</p>
    ${warn.length ? hz('WARNING', `${warn.map(p => p.id).join(', ')} ${warn.length > 1 ? 'are' : 'is'} short this shift.`, `${warn.map(p => `${p.name}: ${p.present} proficient present`).join('; ')}. The team leader decides who covers; ask a level 2 associate only with a trainer beside them.`, '', 'alert') : ''}
    ${card('Coverage by process', table(['Process', 'Rank', 'Safety-critical', 'Proficient people present', 'Status', 'Can cover now'], cv.processes.map(p => [
      raw(`<strong>${esc(p.id)}</strong> <span class="muted">${esc(p.name.split('·')[1] || '')}</span>`), p.rank, p.safety_critical ? 'Yes' : 'No',
      raw(`<span class="mono">${p.present} of ${p.proficient}</span>`), raw(lvl[p.level]), p.cover.join(', ') || '—'])))}
    ${card("Today's attendance", `<p class="muted">Used for shift coverage only. Never for performance reviews or discipline.</p>` + table(['Associate', 'Status', 'Processes at level 3 or 4', 'Today', ''], cv.people.map(a => [
      a.name, a.status, Object.entries(a.levels).filter(([, v]) => v >= cv.rule.proficient_level).map(([k]) => k).join(', ') || '—',
      raw(a.absent ? `<span class="chip warn">Absent · ${esc(a.absent.kind)}</span>` : '<span class="chip ok">Present</span>'),
      raw(quality ? (a.absent ? btn('Mark present', `unitAct('units/absence',{associate:'${a.id}',absent:false},'${esc(a.name)} marked present.')`, 'small', !S.online)
        : btn('Mark absent (sudden)', `unitAct('units/absence',{associate:'${a.id}',absent:true,kind:'sudden'},'${esc(a.name)} marked absent. Coverage updated.')`, 'small', !S.online)) : '')]), 'Attendance'))}`;
}

/* ---------- Field findings ---------- */
function watchForm(area, text, source) {
  const k = 'wf' + source.replace(/\W/g, '');
  if (drafts[k + 'a'] === undefined) { drafts[k + 'a'] = area; drafts[k + 't'] = text; }
  return `<form id="${k}" novalidate onsubmit="return false">${errBox(k)}
    <label for="watchArea">Area to watch ${REQ}</label>${fe('watchArea')}
    <select id="watchArea" class="field block" onchange="drafts['${k}a']=this.value">${U.areas.map(a => `<option value="${a.id}" ${drafts[k + 'a'] === a.id ? 'selected' : ''}>${esc(a.name)}</option>`).join('')}</select>
    <label for="watchText">What CVI should check ${REQ}</label>${fe('watchText')}
    <textarea id="watchText" rows="2" oninput="drafts['${k}t']=this.value">${esc(drafts[k + 't'])}</textarea>
    ${btn('Add watch item', `addWatch('${k}','${esc(source)}')`, 'primary', !S.online)}</form>`;
}
async function addWatch(k, source) {
  const text = (drafts[k + 't'] || '').trim(), errs = [];
  if (text.length < 15) errs.push(['watchText', 'Say what CVI should check (at least 15 characters).']);
  if (!showErrors(k, errs)) return;
  await unitAct('units/watch', {area: drafts[k + 'a'], text, source}, 'Watch item added. CVI sees it on every unit until you close it.', k);
}
function findingsPage() {
  loadUnits();
  if (uError) return card('', hz('WARNING', 'Findings did not load.', uError, btn('Try again', 'loadUnits(true)'), 'alert'));
  if (!U) return unitSkeleton(4);
  const quality = S.user.role === 'quality';
  return `${rec('Rec 2 · Dealer finding back to the build record')}
    <p class="muted">Findings dealers file in Squint that point at a truck built here. Each one opens that unit's build record.</p>
    ${U.findings.length ? U.findings.map(f => card(esc(f.title), `<p>${esc(f.detail)}</p>
      <small class="muted">${esc(f.id)} · ${esc(f.source)} · ${esc(f.reported_by)} · dealer ${esc(f.dealer)} · ${esc(f.hours)} hours · ${esc(plantTime(f.reported))}</small>
      <div class="row" style="margin-top:10px">${btn(ico('search') + `<span>Open build record ${esc(f.serial)}</span>`, `go('units');openUnit('${esc(f.serial)}')`, 'primary')}
      ${f.defect ? `<span class="chip ${f.defect.status === 'open' ? 'warn' : 'ok'}">${f.defect.status === 'open' ? 'Cause not confirmed yet' : 'Cause confirmed'}</span>` : ''}</div>
      ${quality ? `<details class="more"><summary>Add a CVI watch item from this finding</summary>${watchForm(f.area_hint, `Check top coat thickness and adhesion along the overhead guard weld seam`, f.id)}</details>` : ''}`)).join('')
      : card('', '<p class="muted">No dealer findings point at Plant 5 units yet. When a dealer files one in Squint, it shows here with the unit\'s build record.</p>')}
    ${card(`CVI watch items (${U.watch.filter(w => w.active).length} active)`, table(['Area', 'Check', 'From', 'Added by', 'Status', ''], U.watch.map(w => [
      areaName(w.area), w.text, w.source, w.by_name, w.active ? 'Active' : 'Closed',
      raw(w.active && quality ? btn('Close', `unitAct('units/watch/close',{id:${w.id}},'Watch item closed.')`, 'small') : '')]), 'Watch items'))}`;
}

/* ---------- Quality lead: today ---------- */
function qualityToday() {
  loadUnits();
  if (uError) return card('', hz('WARNING', 'Plant data did not load.', uError, btn('Try again', 'loadUnits(true)'), 'alert'));
  if (!U) return unitSkeleton(6);
  const defects = U.units.filter(x => x.open_defects), due = U.units.filter(x => x.open_checks && x.status !== 'shipped');
  const gaps = U.coverage.processes.filter(p => p.level === 'warning');
  const finds = U.findings.filter(f => f.defect && f.defect.status === 'open');
  const tile = (n, label, sub) => card('', `<div class="muted">${label}</div><div class="metric">${n}</div><small class="muted">${sub}</small>`, 'kpi');
  const open = (serial, label = 'Open record') => btn(label, `go('units');openUnit('${esc(serial)}')`, 'small');
  const rows = [
    ...defects.map(x => [raw(`<span class="chip bad">Defect</span>`), raw(`<span class="mono">${esc(x.serial)}</span> · ${esc(x.model)}`), x.status === 'shipped' ? 'Shipped' : x.at, raw(open(x.serial))]),
    ...due.map(x => [raw(`<span class="chip warn">Extra CVI check</span>`), raw(`<span class="mono">${esc(x.serial)}</span> · ${esc(x.model)}`), x.at, raw(open(x.serial))]),
    ...gaps.map(p => [raw(`<span class="chip bad">Coverage</span>`), `${p.id} ${p.name.split('·')[1] || ''}: ${p.present} proficient present`, 'This shift', raw(btn('Open coverage', "go('coverage')", 'small'))])];
  const recent = U.changes.slice(0, 3);
  return `${unitsSourceLine()}
    <div class="grid">${tile(defects.length, 'Units with an open defect', 'Cause not confirmed yet')}
      ${tile(due.length, 'Units due an extra CVI check', 'Cannot ship until recorded')}
      ${tile(gaps.length, 'Safety-critical processes short', `Shift ${esc(U.coverage.shift)}`)}
      ${tile(finds.length, 'Dealer findings waiting', 'Linked to a Plant 5 unit')}</div>
    ${card(`Needs you (${rows.length})`, rows.length ? table(['', 'Unit or process', 'Where', ''], rows, 'Needs you') : '<p class="muted">Nothing needs you right now.</p>')}
    ${card('Latest change points', table(['When', 'What changed', 'Area', 'Units flagged'], recent.map(ch => [plantTime(ch.ts),
      raw(`<strong>${esc(ch.kind)}</strong> · ${esc(ch.description)}`), areaName(ch.area), ch.flagged.map(f => f.serial).join(', ')])) +
      `<div style="margin-top:10px">${btn('All change points', "go('changes')", 'small')}</div>`)}`;
}

/* ---------- Quality lead workspace ---------- */
function renderQuality() {
  const u = S.user;
  const tabs = {inspection: 'Final inspection', punits: 'Units', today: 'Quality today', units: 'Build records (MES)', changes: 'Change points', coverage: 'Shift coverage', findings: 'Field findings', agents: 'Agents'};
  if (!tabs[view]) view = 'inspection';
  let h = `<h1 id="heading" tabindex="-1">${unitSel && view === 'units' ? 'Unit build record' : view === 'inspection' && PLV ? `Final inspection, unit ${esc(PLV.final_unit.serial)}` : view === 'punits' && punitSel ? `Unit ${esc(punitSel)}` : tabs[view]}</h1>`;
  if (view === 'inspection') h += inspectionPage();
  if (view === 'punits') h += punitsPage();
  if (view === 'today') h += qualityToday();
  if (view === 'units') h += unitsPage();
  if (view === 'changes') h += changesPage();
  if (view === 'coverage') h += coveragePage();
  if (view === 'findings') h += findingsPage();
  if (view === 'agents') h += agentsTablePage();
  startPlantPoll();
  setSurface('quality');
  const badge = n => n ? ` <span class="navbadge" aria-label="${n} need attention">${n}</span>` : '';
  const counts = U ? {units: U.units.reduce((a, x) => a + x.open_defects + x.open_checks, 0), coverage: U.coverage.warnings,
    findings: U.findings.filter(f => f.defect && f.defect.status === 'open').length, today: 0} : {};
  $('app').innerHTML = `${acctBar(u)}<div class="dash">
    <nav class="sidenav" aria-label="Quality">${navMore(tabs, ['inspection', 'punits', 'today', 'agents'], k => badge(counts[k]))}</nav>
    <main>${!S.online ? hz('WARNING', 'Cloud unavailable.', 'Records are read-only until service is restored.', '', 'alert') : ''}${toastEl()}${h}</main></div>`;
}
