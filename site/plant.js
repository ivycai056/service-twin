/* Columbus main assembly (Rec 2, Rec 3): plant flow, agent calls, unit records with the 3D truck, final inspection.
   Agents call a person. A person decides. Only a person restarts the line. */
let PLV = null, plantErr = '', callSel = '', punitSel = '', PUNIT = null, plantPoll = null;
const AGENT_LABEL = {buildtrace: 'Build trace', kitcheck: 'Kit check', paintcheck: 'Paint check', weldscan: 'Weld scan', mastfit: 'Mast fit check',
  ordermatch: 'Order match', qahelper: 'QA helper'};
const agentLabel = id => AGENT_LABEL[id] || id;
const hhmm = iso => { try { return new Date(iso).toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}); } catch (e) { return ''; } };
const sinceMin = iso => { const m = Math.max(0, Math.round((Date.now() - new Date(iso)) / 60000)); return m < 1 ? 'just now' : m === 1 ? '1 min ago' : `${m} min ago`; };

async function loadPlant() {
  try { PLV = await api('plant', {}); plantErr = ''; }
  catch (e) { plantErr = e.message; }
  render();
}
function plantReady() {
  if (plantErr) return card('', `<p>${esc(plantErr)}</p>${btn('Try again', "plantErr='';PLV=null;render()")}`);
  if (!PLV) { loadPlant(); return `<div class="skel" aria-busy="true"><div class="skel-row"></div><div class="skel-row"></div><div class="skel-row"></div></div>`; }
  return '';
}
function startPlantPoll() {
  if (plantPoll) return;
  plantPoll = setInterval(async () => {
    if (!S || !['lead', 'quality'].includes(S.user.role) || document.hidden) return;
    if (document.activeElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName)) return;
    try { const v = await api('plant?bg=1', {}); const changed = JSON.stringify(v.calls.map(c => c.id + c.status)) !== JSON.stringify((PLV || {calls: []}).calls.map(c => c.id + c.status)); PLV = v; if (changed) { try { await refresh(); } catch (e) { render(); } } } catch (e) { /* keep last view */ }
  }, 8000);
}
const openCalls = role => PLV ? PLV.calls.filter(c => c.status === 'open' && c.notify === role) : [];

/* ---------- the call banner and the line status ---------- */
function lineBanner() {
  if (!PLV) return '';
  if (PLV.line.status === 'stopped') return `<div class="banner stop"><span class="st stopc">Line stopped</span><p>${esc(PLV.line.reason)} Stopped ${esc(sinceMin(PLV.line.since))}.</p>${S.user.role === 'lead' ? btn('Restart the line', "go('calls')", 'dark') : ''}</div>`;
  const c = openCalls(S.user.role)[0];
  if (!c) return '';
  return `<div class="banner call"><span class="st call">Call</span><p><b>${esc(agentLabel(c.agent))}</b> called you ${esc(sinceMin(c.opened))}: ${esc(c.detail)}</p>${btn('Open the call', `openCall('${c.id}')`, 'dark')}</div>`;
}
function openCall(id) { callSel = id; view = S.user.role === 'quality' ? 'inspection' : 'calls'; toastMsg = ''; render(); const h = $('heading'); if (h) h.focus(); }

/* ---------- plant flow ---------- */
function plantFlowPage() {
  const wait = plantReady(); if (wait) return wait;
  const st = id => PLV.stations.find(s => s.id === id);
  const W = 1120, y = 196, cw = 34, gap = 4, n = PLV.line.pitches, px = i => i * (cw + gap) + cw / 2;
  const col = s => s.status === 'call' ? '#b26b00' : '#1e7b46';
  const box = (x, yy, w, s, extra = '') => {
    const call = s.status === 'call';
    return `<g class="stbox" tabindex="0" role="button" aria-label="${esc(s.name)}: ${call ? 'call open' : 'running'}" onclick="${call ? `openCall('${(PLV.calls.find(c => c.station === s.id && c.status === 'open') || {}).id}')` : ''}">
      <rect x="${x}" y="${yy}" width="${w}" height="88" rx="8" fill="${call ? '#fff4dc' : '#fff'}" stroke="${call ? '#b26b00' : '#dde1e6'}" stroke-width="${call ? 2 : 1}"/>
      <text x="${x + 14}" y="${yy + 24}" class="t1">${esc(s.name)}</text><text x="${x + 14}" y="${yy + 43}" class="t2">${esc(s.sensor || 'Racks and bins')}</text>
      <circle cx="${x + 18}" cy="${yy + 71}" r="4.5" fill="${col(s)}"/><text x="${x + 28}" y="${yy + 76}" class="t3" fill="${col(s)}">${call ? 'Call open' : s.id === 'storage' ? 'Stocked' : 'Running'}</text>${extra}</g>`;
  };
  const arr = (x1, y1, x2, y2, dash = false) => `<path d="M${x1} ${y1} L${x2} ${y2}" class="flowline${dash ? ' dash' : ''}" marker-end="url(#ah)"/>`;
  const stopped = PLV.line.status === 'stopped';
  const kx = px(16) - 95;
  const units = PLV.units;
  const svg = `<svg class="flowsvg" viewBox="0 0 ${W} 330" role="img" aria-label="Plant flow: feeders, 24 main line pitches and final inspection">
    <defs><marker id="ah" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8z" fill="#9aa3ad"/></marker></defs>
    ${box(0, 10, 150, st('weld'))}${arr(152, 54, 166, 54)}${box(170, 10, 160, st('paint'))}
    <path d="M250 100 L250 138 L${px(0)} 138 L${px(0)} ${y - 6}" class="flowline" marker-end="url(#ah)"/><text x="${px(0) + 6}" y="132" class="t4">Painted frame enters at pitch 1</text>
    ${box(px(11) - 85, 10, 170, st('mast'))}${arr(px(11), 100, px(11), y - 6)}<text x="${px(11) + 6}" y="158" class="t4">Mast joins at pitch 12</text>
    ${box(kx, 10, 190, st('kit'))}<path d="M${px(16)} 100 L${px(16)} ${y - 6}" class="flowline dash" marker-end="url(#ah)"/><text x="${px(16) + 6}" y="158" class="t4">Kits to each station, every ${PLV.line.kit_minutes} min</text>
    ${box(kx + 215, 10, 160, st('storage'))}${arr(kx + 213, 54, kx + 194, 54)}
    ${units.map((u, i) => `<g class="pitch" tabindex="0" role="button" aria-label="Pitch ${u.pitch}: unit ${u.serial}, ${u.model}" onclick="openPUnit('${u.serial}')">
      <rect x="${i * (cw + gap)}" y="${y}" width="${cw}" height="44" rx="4" class="${stopped ? 'stopped' : ''}"/><title>Pitch ${u.pitch}: ${u.serial}, ${u.model}, ${u.customer}</title></g>
      <text x="${px(i)}" y="${y + 62}" class="t5" text-anchor="middle">${u.pitch}</text>`).join('')}
    <text x="0" y="${y + 86}" class="t4">Main line pitches, mixed model. A unit moves one pitch about every ${PLV.line.pitch_minutes} minutes. Select a pitch to open its unit.</text>
    <line x1="${px(19)}" y1="${y + 66}" x2="${px(19)}" y2="${y + 100}" stroke="#1e7b46" stroke-width="2"/><circle cx="${px(19)}" cy="${y + 104}" r="5" fill="#1e7b46"/><text x="${px(19) + 10}" y="${y + 108}" class="t1s">Order match, pitch 20</text>
    ${arr(n * (cw + gap), y + 22, n * (cw + gap) + 22, y + 22)}
    ${box(n * (cw + gap) + 26, y - 22, W - n * (cw + gap) - 28, st('final'))}
    <text x="${n * (cw + gap) + 26}" y="${y + 86}" class="t4">QA signs off over 1,000 points</text></svg>`;
  const recent = PLV.calls.slice(0, 6);
  return `${lineBanner()}
    <p class="sub">${units.length} units are on the main line${stopped ? ', and the line is stopped' : ''}. Every step has a sensor station, and its agent calls a person when it finds something.</p>
    <section class="card flowcard">${svg}
      <div class="legend"><span class="st run">Running</span><span class="st call">An agent called a person</span><span class="st stopc">Stopped by a person</span></div></section>
    <div class="grid2">
      ${card('Calls today', table(['Time', 'Where', 'Agent', 'What it found', 'Decision'], recent.map(c => [hhmm(c.status === 'open' ? c.opened : c.decided), c.place, agentLabel(c.agent),
        raw(`<a href="#" onclick="openCall('${c.id}');return false">${esc(c.title)}</a>`),
        raw(c.status === 'open' ? '<span class="call strong">Open</span>' : `${esc(c.decision_text)}, ${esc(c.decided_by)}`)]), 'Calls today'))}
      ${card('When each station went live', table(['Station', 'Live since'], PLV.stations.filter(s => s.live).map(s => [s.name + (s.note ? ` (${s.note.toLowerCase()})` : ''), s.live])) +
        '<p class="muted small">Each station went live after the one before it met its targets.</p>')}</div>`;
}

/* ---------- calls ---------- */
function camFigure(c) {
  const e = c.evidence, boxes = (e.boxes || []).map(([x, y, w, h, k]) => k === 'ok' ? `<rect x="${x}" y="${y}" width="${w}" height="${h}" class="bx ok"/>`
    : k === 'label' ? `<rect x="${x}" y="${y}" width="${w}" height="${h}" class="bx lab"/><text x="${x + 10}" y="${y + 25}" class="bxt">${esc(e.label)}</text>`
    : `<rect x="${x}" y="${y}" width="${w}" height="${h}" class="bx miss"/>`).join('');
  const miss = (e.boxes || []).find(b => b[4] === 'miss');
  const tag = miss ? `<rect x="${Math.min(miss[0], 600 - 190)}" y="${Math.max(miss[1] - 30, 4)}" width="186" height="26" class="bx lab"/><text x="${Math.min(miss[0], 600 - 190) + 8}" y="${Math.max(miss[1] - 30, 4) + 18}" class="bxt">${esc(e.label)}</text>` : '';
  return `<figure class="camfig"><div class="cam"><img src="${esc(c.image)}" alt="Camera image at ${esc(c.place)}">
    <svg viewBox="0 0 600 340" preserveAspectRatio="none" aria-hidden="true">${e.kind === 'qa' ? lidarDots() : ''}${boxes}${tag}</svg></div>
    <figcaption>${esc(c.place)}, ${esc(hhmm(c.opened))}. Generated illustration of the station camera view.</figcaption></figure>`;
}
const lidarDots = () => [[232, 70], [236, 100], [240, 130], [244, 160], [248, 190], [252, 220], [320, 64], [372, 66], [424, 70], [300, 262], [446, 262], [520, 250]]
  .map(([x, y]) => `<circle cx="${x}" cy="${y}" r="4.5" fill="#2fbf6a" opacity=".9"/>`).join('') + '<line x1="232" y1="70" x2="252" y2="232" stroke="#f2a900" stroke-width="3"/>';
function evidenceBlock(c) {
  const e = c.evidence;
  if (e.kind === 'kit') return `<h2>What the order calls for</h2>${table(['Item', 'Expected', 'Seen by camera'], e.items.map(([a, b, n]) => n < b ? [raw(`<span class="call strong">${esc(a)}</span>`), b, raw(`<span class="call strong">${n}</span>`)] : [a, b, n]))}`;
  if (e.kind === 'paint') return `<h2>Film gauge on the last carriers</h2>${table(['Unit', 'Left rail', 'Right rail', 'Target'], e.readings.map(([u, l, r]) => [u, u === c.unit ? raw(`<span class="call strong">${esc(l)}</span>`) : l, r, e.target]))}<p class="muted small">${esc(e.reading_note)}</p>`;
  return '';
}
function callDetail(c) {
  const mine = c.notify === S.user.role && c.status === 'open';
  const sug = c.options.find(o => o.key === c.suggested);
  return `<p class="crumb"><a href="#" onclick="callSel='';render();return false">All calls</a></p>
    <div class="callhead">${c.status === 'open' ? `<span class="st call">Call open</span><span class="call strong small">${esc(sinceMin(c.opened))}</span>` : `<span class="st run">Decided</span><span class="muted small">${esc(c.decision_text)} by ${esc(c.decided_by)} at ${esc(hhmm(c.decided))}</span>`}</div>
    <p class="sub"><span class="agentname" tabindex="0" title="${esc(agentHelp(c.agent))}">${esc(agentLabel(c.agent))}</span> called ${c.notify === 'lead' ? 'the line lead' : 'QA'} at ${esc(hhmm(c.opened))}. ${esc(c.evidence.leaves || '')}</p>
    ${['buildtrace', 'paintcheck'].includes(c.agent) && thr() && thr().finding ? threadStrip(c.agent === 'buildtrace' ? 'decision' : 'paintcheck', 'Where this call sits in the agent thread') : ''}${becauseBanner(c)}
    <div class="callgrid"><section class="card">${c.evidence.kind === 'field' ? fieldEvidence(c) : camFigure(c) + evidenceBlock(c)}</section>
    <section class="card decidecard">${mine ? `<h2>What do you want to do?</h2><p>${esc(agentLabel(c.agent))} suggests: ${esc(c.suggestion)}</p>
      <form id="callForm" novalidate onsubmit="return false">${errBox('callForm')}
      ${c.options.map(o => btn(esc(o.label), `decideCall('${c.id}','${o.key}')`, o.key === c.suggested ? 'dark block big' : o.effect === 'stop' ? 'stopbtn block big' : 'block big', !S.online)).join('')}
      <label for="callNote">Note</label>${fe('callNote')}<input id="callNote" type="text" value="${dv('callNote')}" oninput="keep(this)" placeholder="What you saw, if you go against the suggestion"></form>
      <p class="rule">${esc(agentLabel(c.agent))} can call you and suggest. It cannot ${c.station === 'kit' ? 'move a cart, change the order or stop the line' : 'stop or start the line'}. If no one answers in 3 minutes it calls the team leader. Restarting after a stop is always done by a person on the floor.</p>`
      : `<h2>Decision</h2><p>${c.status === 'open' ? `This call went to ${c.notify === 'lead' ? 'the line lead' : 'QA'}.` : `${esc(c.decision_text)} by ${esc(c.decided_by)}.`}</p>${c.note ? `<p class="muted">Note: ${esc(c.note)}</p>` : ''}<p class="muted small">Suggested: ${esc(sug ? sug.label : '')}</p>`}
    </section></div>`;
}
function callsPage() {
  const wait = plantReady(); if (wait) return wait;
  if (callSel) { const c = PLV.calls.find(x => x.id === callSel); if (c) return callDetail(c); }
  const restart = PLV.line.status === 'stopped' && S.user.role === 'lead' ? card('Restart the line', `<p>${esc(PLV.line.reason)}</p><form id="restartForm" novalidate onsubmit="return false">${errBox('restartForm')}
      <p>Before restarting, confirm in person:</p><fieldset class="checks"><legend class="sr-only">Restart checks</legend>
      ${[['rsClear', 'The area is clear of people'], ['rsFixed', 'The cause is fixed'], ['rsGuards', 'Guards and doors are closed']].map(([k, l]) =>
        `<label class="checkrow"><input type="checkbox" id="${k}" ${dc(k)} onchange="keep(this)"> <span>${l} ${REQ}</span></label>${fe(k)}`).join('')}</fieldset>
      ${btn('Restart line', 'restartLine()', 'dark', !S.online)}</form>`, 'stopcard') : '';
  const open = PLV.calls.filter(c => c.status === 'open'), done = PLV.calls.filter(c => c.status !== 'open');
  const row = c => `<li><a href="#" onclick="openCall('${c.id}');return false"><span class="st ${c.status === 'open' ? 'call' : 'run'}">${c.status === 'open' ? 'Open' : 'Decided'}</span>
      <span class="cl-title">${esc(c.title)}</span><span class="muted small">${esc(agentLabel(c.agent))}, ${esc(c.place)}, ${esc(hhmm(c.status === 'open' ? c.opened : c.decided))}${c.status === 'open' ? '' : ` · ${esc(c.decision_text)} by ${esc(c.decided_by)}`}</span></a></li>`;
  return `${restart}${lineBanner()}
    <section class="card"><h2>Open calls</h2>${open.length ? `<ul class="calllist">${open.map(row).join('')}</ul>` : `<p class="muted">No open calls. Agents call you here when a station finds something.</p>`}</section>
    <section class="card"><h2>Decided today</h2><ul class="calllist">${done.map(row).join('')}</ul></section>`;
}
async function decideCall(id, option) {
  const note = ($('callNote') || {}).value || '';
  try {
    const r = await api('plant/decide', {id, option, note});
    delete drafts.callNote; PLV = await api('plant', {}); await refresh();
    const nx = r.thread && r.thread.released;
    toast(nx ? 'Watch started. Paint check just called you: it caught another unit with thin paint.' : `${r.decision_text}. Recorded under your name${r.overriding ? ', with your note' : ''}.`);
    if (nx) callSel = nx;
    if (option === 'stop') callSel = '';
    render();
  } catch (e) { if (e.fields) showErrors('callForm', Object.entries(e.fields).map(([k, m]) => [k === 'note' ? 'callNote' : 'callNote', m])); else toast(e.message); }
}
async function restartLine() {
  const d = Object.fromEntries(['rsClear', 'rsFixed', 'rsGuards'].map(k => [k, !!($(k) || {}).checked]));
  try { await api('plant/restart', d); ['rsClear', 'rsFixed', 'rsGuards'].forEach(k => delete drafts[k]); PLV = await api('plant', {}); toast('Line restarted. Recorded under your name.'); render(); }
  catch (e) { if (e.fields) showErrors('restartForm', Object.entries(e.fields)); else toast(e.message); }
}
async function plantNextCall() {
  try { const c = await api('plant/next', {}); PLV = await api('plant', {}); toast(`${agentLabel(c.agent)} called ${c.notify === 'lead' ? 'the line lead' : 'QA'}.`); render(); }
  catch (e) { toast(e.fields ? Object.values(e.fields)[0] : e.message); }
}

/* ---------- units and the 3D truck ---------- */
function openPUnit(serial) { punitSel = serial; PUNIT = null; view = 'punits'; render(); }
async function loadUnit() { try { PUNIT = await api('plant/unit', {serial: punitSel}); } catch (e) { toast(e.message); punitSel = ''; } render(); }
const PIN = {weld: [300, 363, 300, 438], kit: [404, 186, 470, 140], paint: [410, 363, 410, 438], mast: [540, 140, 622, 116], order: [360, 92, 360, 40], final: [150, 262, 104, 190]};
function truckSvg(u) {
  const b = u.built, fade = on => on ? '' : 'opacity=".16"';
  const pins = u.checks.map((c, i) => { const [x1, y1, x2, y2] = PIN[c.key];
    const fill = c.state === 'done' ? '#16191d' : c.state === 'open' ? '#b26b00' : '#fff', fg = c.state === 'done' || c.state === 'open' ? '#fff' : '#8a929c';
    return `<g><line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${c.state === 'open' ? '#b26b00' : '#9aa3ad'}"/><circle cx="${x2}" cy="${y2}" r="13" fill="${fill}" stroke="${c.state === 'later' || c.state === 'next' ? '#b9c0c8' : fill}" stroke-width="1.5"/><text x="${x2}" y="${y2 + 5}" fill="${fg}" text-anchor="middle" class="pinn">${i + 1}</text><title>${esc(c.name)}</title></g>`; }).join('');
  const flag = u.checks.find(c => c.key === 'paint' && c.state === 'open') ? '<rect x="236" y="350" width="260" height="26" fill="none" stroke="#f2a900" stroke-width="3"/>' : '';
  return `<svg viewBox="0 0 720 470" class="trucksvg" role="img" aria-label="Model of unit ${esc(u.serial)} with its check points">
    <defs><linearGradient id="fl" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#e4e7eb"/><stop offset="1" stop-color="#d5d9de"/></linearGradient>
    <linearGradient id="bodyg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#f27a3c"/><stop offset="1" stop-color="#d95a22"/></linearGradient></defs>
    <rect width="720" height="470" fill="url(#fl)"/><ellipse cx="360" cy="402" rx="270" ry="26" fill="#c6cbd1"/>
    <g ${fade(b.wheels)}><circle cx="208" cy="372" r="36" fill="#2f3439"/><circle cx="478" cy="368" r="42" fill="#2f3439"/></g>
    <g ${fade(b.mast)}><rect x="548" y="70" width="16" height="320" fill="#4a5058"/></g>
    <g ${fade(b.body)}><path d="M120 250 Q112 250 112 262 L112 372 Q112 384 124 384 L232 384 L232 250 Z" fill="#d95a22"/><path d="M120 250 L232 250 L232 268 L112 268 Q112 252 120 250Z" fill="#b8481a"/>
      <path d="M228 236 L470 236 L500 300 L500 352 L228 352 Z" fill="url(#bodyg)"/><path d="M228 236 L470 236 L476 250 L228 250 Z" fill="#c94f1c"/></g>
    <rect x="236" y="352" width="260" height="22" fill="#b8481a"/><rect x="228" y="374" width="272" height="10" fill="#9c3d16"/>
    <g ${fade(b.guard)}><path d="M300 236 L300 196 Q300 186 312 186 L330 186 L340 236Z" fill="#2f3439"/><rect x="330" y="222" width="70" height="14" rx="4" fill="#2f3439"/>
      <rect x="262" y="96" width="10" height="142" fill="#33383e"/><rect x="452" y="96" width="10" height="142" fill="#33383e"/><rect x="252" y="88" width="230" height="12" fill="#33383e"/>
      <line x1="430" y1="236" x2="408" y2="190" stroke="#33383e" stroke-width="7"/><ellipse cx="404" cy="186" rx="20" ry="6" fill="#33383e"/></g>
    <g ${fade(b.mast)}><rect x="522" y="62" width="20" height="330" fill="#5b6169"/><rect x="532" y="62" width="4" height="330" fill="#6f757d"/><rect x="516" y="190" width="48" height="10" fill="#3d4248"/>
      <rect x="544" y="300" width="24" height="84" fill="#3d4248"/><path d="M560 376 L676 376 L676 386 L560 386Z" fill="#2b2f34"/></g>
    <g ${fade(b.wheels)}><circle cx="196" cy="384" r="38" fill="#24282c"/><circle cx="196" cy="384" r="16" fill="#9aa0a7"/><circle cx="462" cy="380" r="45" fill="#24282c"/><circle cx="462" cy="380" r="19" fill="#9aa0a7"/></g>
    ${flag}${pins}</svg>`;
}
function unitRecord(u) {
  const word = {done: ['Passed', 'run'], open: ['Open', 'call'], next: ['Next', 'plan'], later: ['Later', 'plan']};
  return `<p class="crumb"><a href="#" onclick="punitSel='';PUNIT=null;render();return false">All units</a></p>
    <p class="sub">${esc(u.model)} for ${esc(u.customer)}, order ${esc(u.order)}. Now at ${esc(u.where.label.toLowerCase())}${u.open.length ? ` with ${u.open.length} open flag` : ''}.</p>
    <dl class="meta4"><div><dt>Options on the order</dt><dd>${esc(u.options.join(', '))}</dd></div><div><dt>Where it is</dt><dd>${esc(u.where.label)}</dd></div>
      <div><dt>Checks done</dt><dd>${u.done} of ${u.checks.length}</dd></div><div><dt>Open flags</dt><dd class="${u.open.length ? 'call' : ''}">${u.open.length ? esc(u.open.map(x => x.name).join(', ')) : 'None'}</dd></div></dl>
    <div class="unitgrid"><section class="card viewer"><div class="v3d" id="v3d">${truckSvg(u)}</div>
      <div class="vbar"><span class="muted small">Faded parts are not fitted yet. The numbers match the checks.</span></div></section>
    <section class="card"><h2>Checks on this unit</h2><ol class="path">${u.checks.map((c, i) => `<li><span class="num ${c.state}">${i + 1}</span><div><h3>${esc(c.name)}</h3><p>${esc(c.text)}</p>
      ${c.state === 'open' && c.call ? `<p><a href="#" onclick="openCall('${c.call}');return false">Open the call</a></p>` : ''}</div><span class="res ${word[c.state][1]}">${word[c.state][0]}</span></li>`).join('')}</ol></section></div>`;
}
function punitsPage() {
  if (punitSel) { if (!PUNIT || PUNIT.serial !== punitSel) { loadUnit(); return '<div class="skel" aria-busy="true"><div class="skel-row"></div></div>'; } return unitRecord(PUNIT); }
  const wait = plantReady(); if (wait) return wait;
  const rows = [...PLV.feeders.map(u => ({...u, at: u.step === 'paint' ? 'Frame paint' : 'Frame weld'})),
    ...PLV.units.slice().map(u => ({...u, at: `Pitch ${u.pitch}`})), {...PLV.final_unit, at: 'Final inspection'}];
  const flagged = new Set(PLV.calls.filter(c => c.status === 'open').map(c => c.unit));
  return `<p class="sub">Every unit in the plant right now. Open one to see its checks and where they happened on the truck.</p>
    ${card('', table(['Unit', 'Model', 'Order', 'Where', 'Flags'], rows.map(u => [raw(`<a href="#" onclick="openPUnit('${u.serial}');return false">${esc(u.serial)}</a>`), u.model,
      `${u.order}, ${u.customer}`, u.at, raw(flagged.has(u.serial) ? '<span class="call strong">1 open</span>' : '<span class="muted">None</span>')]), 'Units in the plant'))}`;
}

/* ---------- final inspection (QA) ---------- */
function inspectionPage() {
  const wait = plantReady(); if (wait) return wait;
  const c = PLV.calls.find(x => x.station === 'final' && x.unit === PLV.final_unit.serial);
  if (!c) return card('', '<p class="muted">No unit is waiting in final inspection.</p>');
  const e = c.evidence, man = PLV.qa_manual || {}, open = c.status === 'open';
  const doneManual = e.manual.filter(m => man[m]).length;
  return `<p class="sub">${esc(c.unit_info.model)} for ${esc(c.unit_info.customer)}, order ${esc(c.unit_info.order)}. The QA helper measured what it can. You check the rest and sign off.</p>
    <div class="qagrid"><section class="card">${camFigure(c)}</section>
    <section class="card"><h2>QA checklist</h2><p class="muted small" style="margin:0">${e.points.toLocaleString()} points. The QA helper filled in ${e.measured} it can measure.</p>
      <div class="meter" role="img" aria-label="${e.measured + doneManual} of ${e.points} filled in"><span style="width:${Math.round(100 * e.measured / e.points)}%"></span></div>
      ${table(['Check', 'Result', 'By'], [...e.checks.map(([k, r, s, by]) => [k, raw(`<span class="${s === 'ok' ? 'run' : 'call'} strong">${esc(r)}</span>`), raw(`<span class="nowrap">${esc(by)}</span>`)]),
        ...e.manual.map(m => [m, raw(man[m] ? '<span class="run strong">Checked</span>' : `<label class="checkrow inline"><input type="checkbox" ${open ? '' : 'disabled'} onchange="qaCheck('${esc(m)}',this.checked)"> <span>Mark checked</span></label>`), man[m] ? man[m].by : 'You'])], 'QA checklist')}
      ${open ? `<form id="callForm" novalidate onsubmit="return false">${errBox('callForm')}<div class="row gap">${c.options.map(o => btn(esc(o.label), `decideCall('${c.id}','${o.key}')`, o.key === c.suggested ? 'dark' : '', !S.online)).join('')}</div>
        <label for="callNote">Note</label>${fe('callNote')}<input id="callNote" type="text" value="${dv('callNote')}" oninput="keep(this)" placeholder="Needed if you sign off against the QA helper"></form>
        <p class="muted small">Only you can sign off a unit. The QA helper never passes one on its own.</p>`
        : `<p class="strong">${esc(c.decision_text)} by ${esc(c.decided_by)} at ${esc(hhmm(c.decided))}.</p>`}</section></div>`;
}
async function qaCheck(item, on) {
  try { await api('plant/qacheck', {unit: PLV.final_unit.serial, item, result: on ? 'ok' : ''}); PLV = await api('plant', {}); render(); }
  catch (e) { toast(e.message); }
}

/* ---------- agents, in plain words ---------- */
const LEVEL_WORD = {L0: 'Reads only', L1: 'Calls a person', L2: 'Prepares, a person approves', L3: 'Acts within set limits', Never: 'Not open to agents'};
const PLANT_AGENTS = [
  {name: 'Build trace', watches: 'Findings technicians send from the field, and the truck in the knowledge graph', can: 'Follows the truck to its plant serial and build record, and calls the line lead who owns the step', cannot: 'Change a station limit, a recipe or the build schedule', decides: 'Line lead', level: 'L1'},
  {name: 'Weld scan', watches: '3D laser scans of every frame and mast after welding', can: 'Calls the weld lead when a frame is out of tolerance', cannot: 'Reject a frame or change the weld program', decides: 'Weld lead', level: 'L1'},
  {name: 'Paint check', watches: 'Booth cameras and the film gauge on each carrier', can: 'Calls the line lead and suggests touch-up or a stop', cannot: 'Stop or start the line', decides: 'Line lead', level: 'L1'},
  {name: 'Kit check', watches: 'A camera over each kit cart, and the customer order', can: 'Calls kitting and the line lead when a kit does not match the order', cannot: 'Move a cart or change the order', decides: 'Line lead', level: 'L1'},
  {name: 'Mast fit check', watches: '3D scans of bracket and rail gaps', can: 'Calls the mast lead when a gap is over 1.5 mm', cannot: 'Release a mast to the line', decides: 'Mast lead', level: 'L1'},
  {name: 'Order match', watches: 'Cameras at pitch 20 and the customer order', can: 'Calls the team leader when an option does not match', cannot: 'Change the order or the build sequence', decides: 'Team leader', level: 'L1'},
  {name: 'QA helper', watches: 'Final inspection cameras and lidar', can: 'Fills in the checks it can measure on the QA checklist', cannot: 'Sign off a unit', decides: 'QA inspector', level: 'L2'}];
const SERVICE_PLAIN = {triage: 'Fault triage', companion: 'Service companion', parts: 'Parts finder', update: 'Update writer', curator: 'Tip reviewer', briefing: 'Breakdown briefing'};
function agentHelp(id) { const a = PLANT_AGENTS.find(x => x.name === agentLabel(id)); return a ? `${a.name}. Watches: ${a.watches}. Cannot: ${a.cannot}.` : ''; }
const AGENT_ICON = {'Build trace': 'link', 'Fault triage': 'pulse', 'Service companion': 'chat', 'Parts finder': 'box', 'Update writer': 'send', 'Tip reviewer': 'bulb', 'Breakdown briefing': 'report',
  'Weld scan': 'cube', 'Paint check': 'eye', 'Kit check': 'list', 'Mast fit check': 'gauge', 'Order match': 'check', 'QA helper': 'shield'};
const LEVEL_TEXT = {L0: 'Reads data, changes nothing', L1: 'Flags and suggests, a person decides', L2: 'Drafts the action, a person approves it', L3: 'Does it alone, inside set limits'};
const lvMeter = l => { const n = {L0: 1, L1: 2, L2: 3, L3: 4}[l] || 0;
  return `<span class="lvmeter lv-${esc(l)}" role="img" aria-label="Autonomy ${esc(l)}: ${n} of 4">${[1, 2, 3, 4].map(k => `<i class="${k <= n ? 'on' : ''}"></i>`).join('')}</span>`; };
function agentTile(a) {
  return `<article class="agtile lv-${esc(a.level)}">
    <header><span class="agico" aria-hidden="true">${ico(AGENT_ICON[a.name] || 'bot')}</span>
      <div class="agname"><h3>${esc(a.name)}</h3><span class="lvpill">${esc(a.level)} · ${esc(LEVEL_WORD[a.level] || a.level)}</span></div>${lvMeter(a.level)}</header>
    <dl class="agfacts">
      <div><dt>${ico('eye')}Watches</dt><dd>${esc(a.watches)}</dd></div>
      <div class="can"><dt>${ico('bot')}Can do</dt><dd>${esc(a.can)}</dd></div>
      <div class="cannot"><dt>${ico('x')}Cannot do</dt><dd>${esc(a.cannot)}</dd></div>
      <div class="dec"><dt>${ico('user')}Who decides</dt><dd>${esc(a.decides)}</dd></div>
    </dl></article>`;
}
function agentsTablePage() {
  const svc = (S.agents || []).filter(a => SERVICE_PLAIN[a.id]).map(a => ({name: SERVICE_PLAIN[a.id], watches: a.does.split('. ')[0], can: a.alone.replace(/\s*\(L\d\)/, ''),
    cannot: a.never, decides: a.person.split(';')[0], level: a.level}));
  const plantRole = ['lead', 'quality'].includes(S.user.role) || (S.user.role === 'manager' && /plant|maintenance/i.test(S.user.title));
  const first = plantRole ? PLANT_AGENTS : svc, second = plantRole ? svc : PLANT_AGENTS;
  const count = l => [...first, ...second].filter(a => a.level === l).length;
  const grid = list => `<div class="aggrid">${list.map(agentTile).join('')}</div>`;
  return `<p class="sub">Agents are software that watch one thing and help the person who owns it. Each one has a job, a limit and a person who decides. An agent gets more room only after its results show it has earned it.</p>
    <ol class="levels lvsteps">${['L0', 'L1', 'L2', 'L3'].map(l => `<li class="lv-${l}"><span class="lvnum">${l}</span><div><strong>${LEVEL_WORD[l]}</strong><span>${esc(LEVEL_TEXT[l])}</span></div><b class="lvcount" aria-label="${count(l)} agents">${count(l)}<small>agents</small></b></li>`).join('')}</ol>
    <section class="agsection"><h2>${plantRole ? 'In the plant' : 'In service'} <span class="agn">${first.length}</span></h2>${grid(first)}</section>
    <details class="more section agmore"><summary><strong>${plantRole ? 'In service' : 'In the plant'}</strong> <span class="agn">${second.length}</span> <span class="muted">used by other teams</span></summary>${grid(second)}</details>
    <p class="muted small">In production these run on SAP Joule Studio or as custom agents on BTP. In this pilot a Claude model stands in for both.</p>`;
}
