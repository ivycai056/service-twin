// Service Twin front end. Plain JavaScript, no build step.
const $ = id => document.getElementById(id);
const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));

let token = sessionStorage.getItem('st_token') || '';
let S = null;              // state from the server
let view = '';             // current page for the signed-in role
let selected = '';         // selected truck id
let squint = null;         // Squint-today content for the selected truck
let evidence = null;
let justDone = '';        // job whose report was just submitted (highlighted on My jobs)       // integration evidence for the selected truck
const APP_VERSION = '31';   // must match APP_VERSION in app.py
let staleVersion = '';
const checksBy = {}, verifiedBy = {}, squintBy = {};   // procedure progress per truck
let checks = {};           // procedure checklist ticks for the selected truck
let verified = {};         // simulated AI photo checks for the selected truck
const drafts = {};         // what people typed into forms, kept when the screen redraws
const PRESENTER = {on: false, open: false, recs: false};   // hidden presenter tools (pilot environments only)
let CFG = {env: 'pilot', env_label: 'Pilot', auth: 'sandbox', integrations: 'sandbox', presenter: true};
let resetAsk = false;
let procOpen = false;
let tgraph = null, adminGraph = null;   // knowledge graph views        // keep the procedure list open across redraws
let toastMsg = '';
const reassigning = {};    // tracks supplier changes for each job until its report is submitted
const updateDraftBy = {};  // keeps generated customer/production update text after a render
const updateOpenBy = {};   // remembers whether each update editor is expanded
let L = {step: 'email', email: '', flow: '', name: '', realm: '', method: '', masked: '', code: '', error: '', busy: false};

const BRAND = {T: 'Toyota', R: 'Raymond'};
const MACHINE_IMG = {'RW-400': 'assets/machine.svg', 'PB-220': 'assets/press-brake.svg'};
const truckImg = t => t && t.kind === 'machine' ? (MACHINE_IMG[t.model] || 'assets/machine.svg') : (t && t.brand === 'R' ? 'assets/reach-truck.svg' : 'assets/forklift.jpg');
const noun = t => t && t.kind === 'machine' ? 'machine' : 'truck';
const Noun = t => noun(t)[0].toUpperCase() + noun(t).slice(1);
const curAsset = () => S && S.trucks.find(x => x.id === selected);

// Safety-sign style warnings (signal word + symbol + plain instruction), modeled on ANSI Z535 / ISO 3864.
// DANGER: will kill or seriously injure. WARNING: could. CAUTION: minor injury or damage. NOTICE: not a hazard to people.
const TRI = `<svg class="ico-tri" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.5 1.5 21h21z" fill="currentColor"/><path d="M11 9h2v6h-2zM11 16.5h2v2h-2z" fill="#fff"/></svg>`;
const HZ_ICON = {DANGER: TRI, WARNING: TRI, CAUTION: TRI, NOTICE: TRI, STOP: TRI};
function hz(level, title, body, extra = '', role = 'note') {
  const L = String(level || 'NOTICE').toUpperCase();
  return `<div class="hz hz-${L.toLowerCase()}" role="${role}"><div class="hz-head"><span class="hz-ico" aria-hidden="true">${HZ_ICON[L] || TRI}</span>
    <span class="hz-word">${esc(L)}</span></div><div class="hz-body">${title ? `<strong>${esc(title)}</strong>` : ''}${body ? `<p>${esc(body)}</p>` : ''}${extra}</div></div>`;
}
const hzChip = level => level ? `<span class="hzchip hz-${esc(level.toLowerCase())}">${TRI} ${esc(level)}</span>` : '';

let DEMO_ACCOUNTS = [];   // from the server: the accounts that exist in this edition
const DEMO_PASSWORD = 'ServiceTwin!26';

async function api(path, data, retried = false) {
  if (token && path !== 'ping' && !path.includes('bg=1')) lastActive = Date.now();
  const r = await fetch('/api/' + path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + token},
    body: data === undefined ? undefined : JSON.stringify(data)});
  let j;
  try { j = await r.json(); }
  catch (e) { throw Error('Service Twin is not reachable right now. Check your connection and try again.'); }
  if (r.status === 401 && token && j.stepup && !retried) {   // high-risk action: confirm it is you, then retry once
    await stepUp(j.stepup, j.action);
    return api(path, data, true);
  }
  if (r.status === 401 && token) { endSession(j.error); throw Error(j.error); }
  if (r.status >= 500 && typeof reportError === 'function') reportError('ServerError', `${r.status} on /api/${path.split('?')[0]}: ${j.error}`);
  if (!r.ok) { const err = Error(j.error); err.fields = j.fields; err.status = r.status; throw err; }
  if (j.version && j.version !== APP_VERSION) staleVersion = j.version;
  return j;
}

function toastLevel(m) {
  if (/^(Access denied|Refused)/.test(m)) return 'STOP';
  if (/Cloud unavailable|not reachable|older copy/.test(m)) return 'WARNING';
  if (/required|missing|Not enough|already|Revalidate|expired|denied|not /i.test(m)) return 'CAUTION';
  return '';
}
function toastHtml(m) {
  const lv = toastLevel(m);
  if (!m || !lv) return esc(m);
  const [first, ...rest] = m.split('. ');
  return hz(lv, first + (rest.length ? '.' : ''), rest.join('. '), '', 'presentation');
}
function toast(m) { toastMsg = m; const t = $('toast'); if (t) { t.innerHTML = toastHtml(m); t.className = toastLevel(m) ? 'toast hzwrap' : 'toast'; } }
const toastEl = () => (staleVersion ? hz('WARNING', 'This page is an older copy.', `Version ${APP_VERSION} is open; the server runs ${staleVersion}. Press Ctrl+F5 to reload it.`, '', 'alert') : '')
  + `<div id="toast" class="toast${toastLevel(toastMsg) ? ' hzwrap' : ''}" role="status" aria-live="polite">${toastHtml(toastMsg)}</div>`;
const keep = el => { drafts[el.id || el.name] = el.type === 'checkbox' ? el.checked : el.value; };
const dv = (id, d = '') => esc(drafts[id] ?? d);
const dc = id => drafts[id] ? 'checked' : '';
const plainWords = t => { const w = t.match(/[A-Za-z]{2,}/g) || []; const real = w.filter(x => /[aeiouy]/i.test(x) && !/[^aeiouy]{5,}/i.test(x)); return real.length >= 4 && new Set(real.map(x => x.toLowerCase())).size >= 3 && real.length >= w.length * 0.6; };
const REQ = '<span class="req" aria-hidden="true">*</span>';
const fe = id => `<p id="err-${id}" class="fielderr" hidden></p>`;
const errBox = f => `<div id="sum-${f}" class="errsum" role="alert" tabindex="-1" hidden></div>`;
function focusField(id) {
  const el = $(id);
  if (!el) return;
  const d = el.closest('details'); if (d) d.open = true;
  el.focus();
}
function showErrors(f, errs) {
  const form = $(f), box = $('sum-' + f);
  if (!form || !box) return;
  document.querySelectorAll('[aria-invalid]').forEach(el => { el.removeAttribute('aria-invalid'); el.removeAttribute('aria-describedby'); });
  form.querySelectorAll('.fielderr').forEach(p => { p.hidden = true; p.textContent = ''; });
  if (!errs.length) { box.hidden = true; box.innerHTML = ''; return true; }
  for (const [id, msg] of errs) {
    const p = $('err-' + id); if (p) { p.textContent = msg; p.hidden = false; }
    const el = $(id);
    if (el) { el.setAttribute('aria-invalid', 'true'); el.setAttribute('aria-describedby', 'err-' + id); }
  }
  box.innerHTML = `<p><strong>${errs.length === 1 ? '1 required item is' : errs.length + ' required items are'} missing:</strong></p>
    <ul>${errs.map(([id, m]) => `<li><a href="#${id}" onclick="focusField('${id}');return false">${esc(m)}</a></li>`).join('')}</ul>`;
  box.hidden = false; box.focus();
  return false;
}
function serverErrors(f, e) {
  if (e.status === 403) showActionDialog('Action not allowed', e.message);
  else if (e.fields) showErrors(f, Object.entries(e.fields));
  else toast(e.message);
}

/* ---------- icons: simple 24x24 line drawings, colored by the text around them ---------- */
const ICONS = {
  signal: '<path d="M4 18v-2M9 18v-5M14 18v-8M19 18V6"/>',
  arrowR: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  expand: '<path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7"/>',
  shrink: '<path d="M19 10h-5V5M5 14h5v5M14 10l7-7M10 14l-7 7"/>',
  xcircle: '<circle cx="12" cy="12" r="9"/><path d="M9 9l6 6M15 9l-6 6"/>',
  camera: '<path d="M4 8h3l2-3h6l2 3h3v11H4z"/><circle cx="12" cy="13" r="3.5"/>',
  cpu: '<rect x="6" y="6" width="12" height="12" rx="1"/><rect x="9.5" y="9.5" width="5" height="5"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21c0-4 4-6 8-6s8 2 8 6"/>',
  jobs: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4h6v3H9zM8 11h8M8 15h6"/>',
  wrench: '<path d="M14.5 6.5a4 4 0 0 0 5 5L12 19a2.1 2.1 0 0 1-3-3l7.5-7.5a4 4 0 0 1-2-2z"/><path d="M14.5 6.5 17 4"/>',
  box: '<path d="M3 7.5 12 3l9 4.5v9L12 21l-9-4.5z"/><path d="M3 7.5 12 12l9-4.5M12 12v9"/>',
  report: '<path d="M6 3h9l4 4v14H6z"/><path d="M15 3v4h4M9 12h7M9 16h5"/>',
  bulb: '<path d="M9 18h6M10 21h4"/><path d="M12 3a6 6 0 0 0-4 10.5c.7.7 1 1.5 1 2.5h6c0-1 .3-1.8 1-2.5A6 6 0 0 0 12 3z"/>',
  gauge: '<path d="M4 17a8 8 0 1 1 16 0"/><path d="M12 17l4-6"/><circle cx="12" cy="17" r="1.5"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/><path d="M8 9h8M8 12h5"/>',
  truck: '<path d="M3 6h11v9H3zM14 9h4l3 3v3h-7z"/><circle cx="7" cy="17.5" r="2"/><circle cx="17" cy="17.5" r="2"/>',
  factory: '<path d="M3 21V10l5 3V10l5 3V5h3v16z"/><path d="M16 21h5V9h-5M7 17h2M11 17h2"/>',
  map: '<path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z"/><path d="M9 4v14M15 6v14"/>',
  plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0z"/><path d="M12 17v4"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"/><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  nodes: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="7" r="2.5"/><circle cx="12" cy="18" r="2.5"/><path d="M8.3 7.2l7.4-.3M7.2 8.3l3.8 7.4M16.8 9.2 13.2 15.8"/>',
  db: '<ellipse cx="12" cy="5.5" rx="7" ry="2.5"/><path d="M5 5.5v13c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5v-13M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5"/>',
  id: '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="11" r="2.2"/><path d="M5.8 16c.6-1.6 1.8-2.4 3.2-2.4s2.6.8 3.2 2.4M14 10h4M14 13h3"/>',
  list: '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/><circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
  shield: '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z"/><path d="m8.5 12 2.5 2.5 4.5-5"/>',
  shieldalert: '<path d="M12 3 4.5 6v6c0 4.5 3.2 7.8 7.5 9 4.3-1.2 7.5-4.5 7.5-9V6z"/><path d="M12 8v5M12 16.5v.01"/>',
  lock: '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
  logout: '<path d="M10 4H5v16h5"/><path d="M14 8l4 4-4 4M18 12H9"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="m16 16 4.5 4.5"/>',
  pulse: '<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>',
  done: '<rect x="4" y="4" width="16" height="16" rx="3"/><path d="m8 12 3 3 5-6"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  home: '<path d="M3 11 12 4l9 7"/><path d="M5 10v10h14V10"/><path d="M10 20v-5h4v5"/>',
  bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l2 2H4z"/><path d="M10 20a2 2 0 0 0 4 0"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.6 2.6 0 0 1 5 1c0 1.8-2.5 2-2.5 3.5M12 17v.01"/>',
  arrowL: '<path d="M15 5l-7 7 7 7"/>', arrowR: '<path d="M9 5l7 7-7 7"/>',
  send: '<path d="M4 12 20 4l-5 16-3-7z"/><path d="m12 13 8-9"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
  phone: '<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>',
  refresh: '<path d="M20 8a8 8 0 0 0-14.3-2.5L4 7M4 16a8 8 0 0 0 14.3 2.5L20 17"/><path d="M4 3v4h4M20 21v-4h-4"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
  bot: '<rect x="4" y="8" width="16" height="11" rx="3"/><path d="M12 4v4M8.5 13h.01M15.5 13h.01M9 16.5h6M2 12v3M22 12v3"/><circle cx="12" cy="3.5" r="1"/>',
  flag: '<path d="M5 21V4"/><path d="M5 4h11l-2 4 2 4H5"/>',
  people: '<circle cx="9" cy="8" r="3"/><path d="M3 20c0-3.3 2.7-5.5 6-5.5s6 2.2 6 5.5"/><circle cx="17" cy="9" r="2.5"/><path d="M16 14.6c2.9.2 5 2.2 5 5.4"/>',
  pause: '<path d="M8 5v14M16 5v14"/>', play: '<path d="M7 4.5v15l12-7.5z"/>', cube: '<path d="M12 2.5 3.5 7v10l8.5 4.5 8.5-4.5V7z"/><path d="M3.5 7 12 11.5 20.5 7M12 11.5V21.5"/>',
};
const ico = (n, cls = '') => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true" focusable="false" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${ICONS[n] || ICONS.user}</svg>`;
/* ---------- presentation scope: the case is about the front end, so the integration layer is hidden by default ---------- */
let showBackend = false;
try { showBackend = localStorage.getItem('showBackend') === '1'; } catch (e) { /* storage blocked */ }
function toggleBackend(on) {
  showBackend = on;
  try { localStorage.setItem('showBackend', on ? '1' : '0'); } catch (e) { /* storage blocked */ }
  render();
}
/* ---------- AI agents people see; each says what it may do alone and where a person decides ---------- */
const AGENT_FALLBACK = {mapping: 'Mapping agent', changepoint: 'Change Point agent', coverage: 'Coverage agent', causefinder: 'Cause Finder agent', triage: 'Fault Triage agent', companion: 'Service Companion (Squint)', parts: 'Parts agent', linewatch: 'Line Watch agent',
  briefing: 'Breakdown Briefing agent', update: 'Update agent', curator: 'Knowledge Curator'};
const agentName = id => ((S && S.agents || []).find(a => a.id === id) || {}).name || AGENT_FALLBACK[id] || id;
const agentTag = id => `<span class="agenttag" title="AI agent"><span>${esc(agentName(id))}</span></span>`;
const STEP_AGENTS = {safety: ['triage'], identify: ['triage', 'parts'], diagnose: ['companion'], parts: ['parts'], close: ['update', 'curator']};
function agentsPage() {
  return `${rec('Rec 1 · Controls in the EIL')} ${rec('Rec 3 · Agents earn autonomy')}<p class="muted">Each agent works for a person, under that person's identity, and stops where a person must decide.
      Agents start at ${lvChip('L0')} or ${lvChip('L1')} and move up only after a pilot review: ${['L0', 'L1', 'L2', 'L3'].map(l => `${lvChip(l)} ${LEVEL_HELP[l].toLowerCase()}`).join(' · ')}.</p>
    ${agentCards((S.agents || []).filter(mineAgent))}${(S.agents || []).some(a => !mineAgent(a)) ? `<details class="more section"><summary><strong>Other agents (${(S.agents || []).filter(a => !mineAgent(a)).length})</strong> <span class="muted">used by other roles</span></summary>${agentCards((S.agents || []).filter(a => !mineAgent(a)))}</details>` : ''}`;
}
const ROLE_WORD = {manager: /manager/i, tech: /technician/i, lead: /line lead/i, quality: /quality/i};
const mineAgent = a => !ROLE_WORD[S.user.role] || ROLE_WORD[S.user.role].test(a.users);
function agentCards(list) {
  return `<div class="agentgrid">${list.map(a => `<section class="card agentcard"><h2>${kico(a.icon, 'c1')}<span>${esc(a.name)}</span></h2>
      <p class="muted" style="margin-top:0">For ${esc(a.users)} · today at ${lvChip(a.level)} <span class="muted">${esc(LEVEL_HELP[a.level] || '')}</span></p><p>${esc(a.does)}</p>
      <dl class="agentdl"><dt>${ico('bot')} Does alone</dt><dd>${esc(a.alone)}</dd><dt>${ico('user')} A person decides</dt><dd>${esc(a.person)}</dd>
      <dt>${ico('x')} Never</dt><dd>${esc(a.never)}</dd></dl>
      <p class="review">${ico('shield')} ${esc(a.review || '')}</p>${a.note || a.history ? `<p class="muted" style="font-size:13px">${esc(a.note || a.history)}</p>` : ''}</section>`).join('')}</div>`;
}
const briefBy = {};
async function draftBrief(id) {
  try { briefBy[id] = await api('briefing', {truck: id}); render(); const el = $('brief-' + id); if (el) el.scrollIntoView({block: 'nearest'}); }
  catch (e) { toast(e.message); }
}
async function shareBrief(id) {
  const text = (drafts['briefText' + id] ?? briefBy[id].text).trim();
  try { await api('briefing/share', {truck: id, text}); await refresh(); toast('Briefing shared with plant and service leadership.'); }
  catch (e) { if (e.fields) showErrors('bf' + id, [['briefText' + id, Object.values(e.fields)[0]]]); else toast(e.message); }
}
function briefingCard(b) {
  return `<section class="card brief" id="brief-${esc(b.asset)}">${agentTag('briefing')}<h2 style="margin-top:8px">${esc(b.name)} (${esc(b.asset)})</h2>
    <p class="lead">${esc(b.headline)}</p>
    <div class="briefgrid">
      <div><h3>${ico('gauge')} Impact</h3><ul>${b.impact.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
      <div><h3>${ico('check')} Decisions needed</h3>${b.decisions.length ? `<ul>${b.decisions.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : '<p>None right now.</p>'}</div>
      <div><h3>${ico('shieldalert')} Risks</h3><ul>${b.risks.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div></div>
    <p class="src">Built from: ${b.sources.map(esc).join(' · ')}</p>
    <form id="bf${esc(b.asset)}" novalidate onsubmit="return false">${errBox('bf' + b.asset)}
      <label for="briefText${esc(b.asset)}">Review and edit before sharing ${REQ}</label>${fe('briefText' + b.asset)}
      <textarea id="briefText${esc(b.asset)}" rows="8" oninput="keep(this)">${esc(drafts['briefText' + b.asset] ?? b.text)}</textarea>
      <div class="row" style="margin-top:10px">${btn(ico('send') + '<span>Share with leadership</span> ' + tierChip(1), `shareBrief('${esc(b.asset)}')`, 'primary', !S.online)}
        ${btn('Close', `delete briefBy['${esc(b.asset)}'];render()`)}</div>
      <p class="muted" style="font-size:13px">A draft from the agent. You stay accountable for what is shared.</p></form></section>`;
}
function briefingsPage() {
  return `<p class="muted">${agentTag('briefing')} summarizes a broken machine or truck for management: what broke, the impact, when it will be fixed, the cost at risk and the decisions you need to make. You review and edit it before it is shared.</p>
    ${card('Down right now', table(['Asset', 'Fault', 'Hazard', 'Status', ''], S.trucks.map(t => [`${t.id}${t.name ? ' · ' + t.name : ''}`, `${t.telematics.fault} ${t.telematics.text}`,
      raw(hzChip(t.telematics.hazard_level)), t.status, raw(btn('Draft briefing', `draftBrief('${esc(t.id)}')`, 'primary'))]), 'Assets down'))}
    ${Object.values(briefBy).map(briefingCard).join('')}
    ${S.briefings.length ? card('Shared briefings', S.briefings.map(b => `<details class="more"><summary>${esc(b.asset)} · ${esc(b.who)} · ${esc(fmtTime(b.ts))}</summary><pre class="brieftext">${esc(b.body)}</pre></details>`).join('')) : ''}`;
}

/* ================= LINE LEAD: Frame Paint line with the Line Watch agent ================= */
let LS = null, lsAt = 0, line3d = null, line3dEl = null, linePoll = null, line3dFailed = '';
async function loadLine() { LS = await api('line?bg=1', {}); lsAt = Date.now(); }
function lineKey(x) { return x ? `${x.status}|${x.alert ? x.alert.id : ''}|${x.log.length}|${x.more_events}` : ''; }
function startLinePoll() {
  if (linePoll) return;
  linePoll = setInterval(async () => {
    if (!S || S.user.role !== 'lead' || !['line', 'andon'].includes(view) || document.hidden) return;
    const before = lineKey(LS);
    try { await loadLine(); } catch (e) { return; }
    if (lineKey(LS) !== before) { render(); return; }
    LS.andon.forEach((r, i) => { for (const k of ['pt', 'pa', 'st']) { const el = $(`an-${i}-${k}`); if (el) el.textContent = r[k]; } });
    const hs = $('heldFor'); if (hs) hs.textContent = mmss(LS.held_seconds);
    if (line3d) line3d.update(LS);
  }, 2000);
}
const mmss = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
async function lineAct(path, data, msg) {
  try { LS = await api(path, data); lsAt = Date.now(); render(); if (msg) toast(msg); }
  catch (e) { if (e.fields) { render(); showErrors(path === 'line/resume' ? 'resumeForm' : 'decideForm', Object.entries(e.fields)); } else toast(e.message); }
}
function decide(decision) {
  lineAct('line/decide', {id: LS.alert.id, decision, note: (drafts.lineNote || '').trim()},
    decision === 'hold' ? 'You held the line. The hold went to the line controls under your name.' : 'Line keeps running. Your decision is recorded.');
  delete drafts.lineNote;
}
function resumeLine() {
  lineAct('line/resume', {rsClear: !!drafts.rsClear, rsFixed: !!drafts.rsFixed, rsGuards: !!drafts.rsGuards}, 'Line restarted.');
  for (const k of ['rsClear', 'rsFixed', 'rsGuards']) delete drafts[k];
}
function mount3D() {
  const slot = $('line3d-slot');
  if (!slot || !LS) return;
  if (!line3dEl) { line3dEl = document.createElement('div'); line3dEl.className = 'line3d'; }
  slot.appendChild(line3dEl);
  if (line3d) { line3d.update(LS); return; }
  if (line3dFailed) return;
  import('./line3d.js?v=' + APP_VERSION).then(m => { line3d = m.mountLine3D(line3dEl); line3d.update(LS); })
    .catch(e => { line3dFailed = '3D view could not start in this browser (WebGL may be off).'; render(); });
}
function linePage() {
  if (!LS) { loadLine().then(render).catch(e => toast(e.message)); return '<p>Loading the line…</p>'; }
  const held = LS.status === 'held', A = LS.alert;
  const statusBox = `<div class="linestatus ${held ? 'held' : 'run'}" role="status">${ico(held ? 'pause' : 'play')}
    <div><strong>${held ? 'Held' : 'Running'}</strong><span>${held ? `Held for <span id="heldFor">${mmss(LS.held_seconds)}</span> · ${esc(LS.hold_reason)}` : `${esc(LS.line.conveyor)} · ${LS.line.carriers} carriers`}</span></div></div>`;
  const rec_ = A ? `<section class="card agentrec ${A.recommend}" aria-labelledby="recH">
      ${agentTag('linewatch')} <span class="tag">${Math.round(A.confidence * 100)}% confidence</span> <span class="tag">${esc(A.sensor)} · ${esc(LS.line.stations.find(x => x.id === A.station).name)}</span>
      <h2 id="recH" style="margin-top:10px">Recommends: ${A.recommend === 'hold' ? 'hold the line' : 'keep running'}</h2>
      <p class="lead"><strong>${esc(A.title)}.</strong> ${esc(A.detail)}</p>
      <div class="briefgrid"><div><h3>${ico('eye')} Evidence</h3><ul>${A.evidence.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
        <div><h3>${ico('shieldalert')} If ignored</h3><p>${esc(A.if_ignored)}</p><h3>${ico('wrench')} Suggested next step</h3><p>${esc(A.action)}</p></div></div>
      <form id="decideForm" novalidate onsubmit="return false">${errBox('decideForm')}
        <label for="lineNote">Note ${A.recommend === 'hold' ? '(required if you keep running)' : '(required if you hold)'}</label>${fe('lineNote')}
        <input id="lineNote" type="text" value="${dv('lineNote')}" oninput="keep(this)" placeholder="Why you decided this way">
        <div class="decide">${btn(ico('pause') + '<span>Hold the line</span>', "decide('hold')", A.recommend === 'hold' ? 'danger' : '', !S.online)}
          ${btn(ico('play') + '<span>Keep running</span>', "decide('run')", A.recommend === 'run' ? 'primary' : '', !S.online)}</div>
        <p class="muted" style="font-size:13px">${ico('user')} You decide. The agent cannot stop or start the conveyor. A hold is a normal controlled stop sent to the line controls under your name; emergency stops and guards stay hardwired in the safety system.</p></form></section>`
    : held ? card('Restart the line', `<form id="resumeForm" novalidate onsubmit="resumeLine();return false">${errBox('resumeForm')}
        <p>Before restarting, confirm in person:</p>
        <fieldset class="checks"><legend class="sr-only">Restart checks</legend>
          ${[['rsClear', 'The area is clear of people'], ['rsFixed', 'The cause is fixed'], ['rsGuards', 'Guards and booth doors are closed']].map(([k, l]) =>
            `<label class="checkrow"><input type="checkbox" id="${k}" ${dc(k)} onchange="keep(this)"> <span>${l} ${REQ}</span></label>${fe(k)}`).join('')}</fieldset>
        <div style="margin-top:10px">${btn(ico('play') + '<span>Restart line</span>', 'resumeLine()', 'primary', !S.online)}</div></form>`)
    : card('', `${agentTag('linewatch')}<p style="margin:10px 0">Watching ${LS.line.sensors.length} signals on the line. Nothing needs you right now.</p>
        <ul class="sensorlist">${LS.line.sensors.map(x => `<li><span class="dot" aria-hidden="true"></span><strong>${esc(x.id)}</strong> ${esc(x.kind)}: ${esc(x.what)}</li>`).join('')}</ul>
`);
  const view3d = view3dCard(A);
  const logT = lineLog();
  return `${statusBox}${rec_}${view3d}${logT}`;
}
function andonCard() {
  return card('', `<div class="andon" role="table" aria-label="Plant andon board">
      <div class="an-row an-head" role="row"><span role="columnheader">Line</span><span role="columnheader">T.T.</span><span role="columnheader">P.T.</span><span role="columnheader">P.A.</span><span role="columnheader">S.T.</span></div>
      ${LS.andon.map((r, i) => `<div class="an-row ${r.live ? 'live' : ''}" role="row"><span role="cell">${esc(r.line)}</span><span role="cell">${r.tt}</span><span role="cell" id="an-${i}-pt">${r.pt}</span>
        <span role="cell" id="an-${i}-pa" class="${r.pa < r.pt ? 'behind' : ''}">${r.pa}</span><span role="cell" id="an-${i}-st" class="st">${esc(r.st)}</span></div>`).join('')}</div>
    <p class="muted" style="font-size:13px">T.T. target · P.T. plan to now · P.A. built · S.T. stopped time. Frame Paint updates live.</p>`);
}
function andonPage() {
  if (!LS) { loadLine().then(render).catch(e => toast(e.message)); return '<p>Loading the board…</p>'; }
  return `<p class="muted">Every line in the plant against plan. Frame Paint is the line you lead.</p>${andonCard()}`;
}
function view3dCard(A) {
  return card(`${ico('cube')} Live 3D view`, `${line3dFailed ? `<p>${esc(line3dFailed)}</p>` : '<div id="line3d-slot" class="line3d-slot"></div>'}
    <div class="row" style="margin-top:8px">${btn('Reset view', 'line3d && line3d.home()')}${A ? btn('Show me where', 'line3d && line3d.focusAlert()') : ''}
      <span class="muted" style="font-size:13px">Drag to turn, scroll or pinch to zoom.</span></div>`, 'wide3d');
}
function lineLog() {
  return LS.log.length ? card('Decisions on this line', table(['Time', 'Agent saw', 'Agent said', 'Decision', 'By', 'Note'],
    LS.log.map(r => [fmtTime(r.ts), r.title, r.recommend ? (r.recommend === 'hold' ? 'Hold' : 'Keep running') : '-', {hold: 'Held', run: 'Kept running', restart: 'Restarted'}[r.decision], r.who, r.note || '']))) : '';
}
function renderLead() {
  const u = S.user;
  const tabs = {plantflow: 'Plant flow', calls: 'Calls and stops', punits: 'Units', agents: 'Agents', line: 'Frame paint line view', andon: 'Plant andon board',
    units: 'Build records (MES)', changes: 'Change points', briefings: 'Breakdown briefings'};
  if (!tabs[view]) view = 'plantflow';
  const selCall = view === 'calls' && callSel && PLV ? PLV.calls.find(x => x.id === callSel) : null;
  const title = selCall ? nbIds(esc(selCall.title)) : view === 'punits' && punitSel ? `Unit ${esc(punitSel)}` : tabs[view];
  let h = `<h1 id="heading" tabindex="-1">${title}</h1>`;
  if (view === 'plantflow') h += plantFlowPage();
  if (view === 'calls') h += callsPage();
  if (view === 'punits') h += punitsPage();
  if (view === 'andon') { h += andonPage(); startLinePoll(); }
  if (view === 'line') { h += linePage(); startLinePoll(); }
  if (view === 'units') h += unitsPage();
  if (view === 'changes') h += changesPage();
  if (view === 'briefings') h += briefingsPage();
  if (view === 'agents') h += agentsTablePage();
  startPlantPoll();
  setSurface('lead');
  const n = typeof openCalls === 'function' ? openCalls('lead').length : 0;
  $('app').innerHTML = `${acctBar(u)}<div class="dash">
    <nav class="sidenav" aria-label="Line lead">${navMore(tabs, ['plantflow', 'calls', 'punits', 'agents'],
      k => k === 'calls' && n ? ` <span class="navbadge" aria-label="${n} open">${n}</span>` : '')}</nav>
    <main>${!S.online ? hz('WARNING', 'Cloud unavailable.', 'Decisions are paused; the line keeps its last state.', '', 'alert') : ''}${toastEl()}${h}</main></div>`;
  if (view === 'line') mount3D();
}

function acctBar(u) {
  return `<header class="acct" aria-label="Your account">
    <span class="avatar role-${esc(u.role)}" aria-hidden="true">${esc(initials(u.name))}</span>
    <div class="acct-who"><strong>${esc(u.name)}</strong><span>${esc(u.title)}</span></div>
    <span class="status ${S.online ? 'on' : 'off'}"><span class="dot ${S.online ? '' : 'off'}" aria-hidden="true"></span>${S.online ? 'Online' : 'Offline'}</span>
    <span class="sess" title="Protected with MFA. You are signed out after ${IDLE_MIN} minutes without activity.">${ico('lock')}<span>Secure session</span></span>
    ${btn(ico('logout') + '<span>Sign out</span>', 'signOut()', 'ghost')}</header>`;
}
const navBtn = (k, label, cur, extra = '') => `<button type="button" ${cur ? 'aria-current="page"' : ''} onclick="go('${k}')">${ico(NAVICO[k] || 'list')}<span>${label}</span>${extra}</button>`;
// Each role sees its main tabs; everything else sits under More, still one click away.
const navMore = (tabs, main, badge = () => '') => {
  const b = k => navBtn(k, tabs[k], view === k, badge(k));
  const rest = Object.keys(tabs).filter(k => !main.includes(k));
  return main.filter(k => tabs[k]).map(b).join('') + (rest.length ? `<details class="navmore" ${rest.includes(view) ? 'open' : ''}>
    <summary>${ico('list')}<span>More</span></summary>${rest.map(b).join('')}</details>` : '');
};
const kico = (n, c) => `<span class="kico ${c}" aria-hidden="true">${ico(n)}</span>`;
const ROLE_ICON = {tech: 'wrench', manager: 'gauge', customer: 'truck', admin: 'plug', lead: 'eye', quality: 'flag'};
const ROLE_NAME = {tech: 'Technician', manager: 'Manager', customer: 'Customer', admin: 'Administrator', lead: 'Line lead', quality: 'Quality lead'};
const NAVICO = {jobs: 'jobs', squint: 'wrench', parts: 'box', report: 'report', requests: 'bulb', overview: 'gauge', approvals: 'check',
  board: 'plug', tips: 'chat', fleet: 'truck', reports: 'report', capability: 'map', integration: 'plug', eil: 'link', graph: 'nodes',
  sources: 'db', identity: 'id', audit: 'list', security: 'shield', updates: 'bell', help: 'help', line: 'factory', machines: 'wrench',
  agents: 'people', thread: 'nodes', plantflow: 'factory', calls: 'bell', punits: 'truck', inspection: 'check', pilots: 'gauge', checkpoint: 'camera', cpresults: 'gauge', andon: 'list', briefings: 'report', today: 'home', units: 'factory', changes: 'flag', coverage: 'people', findings: 'search'};
const STEPICO = {safety: 'shieldalert', identify: 'search', diagnose: 'pulse', parts: 'box', close: 'done'};

const btn = (label, action, cls = '', disabled = false, extra = '') =>
  `<button type="button" class="btn ${cls}" ${disabled ? 'disabled' : ''} onclick="${action}" ${extra}>${label}</button>`;
const card = (title, body, cls = '') => `<section class="card ${cls}">${title ? `<h2>${title}</h2>` : ''}${body}</section>`;
// keep IDs, part numbers, serials and emails on one line (browsers otherwise wrap after a hyphen: "T-" / "1042")
const nbIds = h => String(h).replace(/[^\s<>]+-[^\s<>]+/g, t => t.length <= 40 ? `<span class="nw">${t}</span>` : t);
const table = (heads, rows, caption = '') => `<div class="scroll"><table>${caption ? `<caption class="sr">${esc(caption)}</caption>` : ''}<thead><tr>${heads.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.length ? rows.map(r => `<tr>${r.map(x => `<td>${x && x.html !== undefined ? x.html : nbIds(esc(x))}</td>`).join('')}</tr>`).join('') : `<tr><td colspan="${heads.length}" class="muted">Nothing yet.</td></tr>`}</tbody></table></div>`;
const raw = html => ({html});
const initials = n => n.split(' ').map(x => x[0]).join('').slice(0, 2).toUpperCase();
const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 17 ? 'Good afternoon' : 'Good evening'; };

async function refresh() { S = await api('state'); render(); }
async function act(path, data, done) {
  try { await api(path, data); await refresh(); toast(done || 'Saved.'); return true; }
  catch (e) { if (e.status === 403) showActionDialog('Action not allowed', e.message); else toast(e.message); return false; }
}
function go(v) { if (typeof callSel !== 'undefined' && v !== view) { callSel = ''; punitSel = ''; PUNIT = null; } if (v === 'plantflow' || v === 'calls') PLV = null; if (v === 'pilots') PV = null; if (v === 'checkpoint' || v === 'cpresults') CP = null; if (v === 'security') secInfo = null; if (typeof unitSel !== 'undefined') unitSel = ''; view = v; toastMsg = ''; render(); const h = $('heading'); if (h) h.focus(); }

// A modal gives denied actions a clear, accessible explanation instead of hiding them in a transient toast.
function showActionDialog(title, message) {
  document.getElementById('actionDialog')?.remove();
  const dialog = document.createElement('dialog');
  dialog.id = 'actionDialog';
  dialog.className = 'action-dialog';
  dialog.innerHTML = `<div class="action-dialog-head">${hz('STOP', esc(title), esc(message), '', 'alert')}</div>
    <div class="row" style="justify-content:flex-end">${btn('Close', 'closeActionDialog()', 'primary')}</div>`;
  document.body.appendChild(dialog);
  dialog.showModal();
  dialog.querySelector('button')?.focus();
}
function closeActionDialog() {
  const dialog = $('actionDialog');
  if (dialog) dialog.close();
  dialog?.remove();
}

/* ================= SIGN-IN (simulated SSO) ================= */
async function ssoStart(email) {
  email = email ?? $('email').value; L.email = email;
  L.error = ''; L.busy = true; render();
  try {
    const r = await api('sso/start', {email});
    Object.assign(L, {step: 'password', flow: r.flow, name: r.name, email: r.email, realm: r.realm});
  } catch (e) { L.error = e.message; }
  L.busy = false; render(); const f = $('password') || $('email'); if (f) f.focus();
}
async function ssoPassword() {
  const password = $('password').value;
  L.error = ''; L.busy = true; render();
  try {
    const r = await api('sso/password', {flow: L.flow, password});
    Object.assign(L, {step: 'mfa', method: r.method, masked: r.masked, code: r.demo_code});
  } catch (e) { L.error = e.message; if (/expired/.test(e.message)) L.step = 'email'; }
  L.busy = false; render(); const f = $('otp') || $('password'); if (f) f.focus();
}
async function ssoVerify() {
  const code = $('otp').value;
  L.error = ''; L.busy = true; render();
  try {
    const r = await api('sso/verify', {flow: L.flow, code});
    token = r.token; sessionStorage.setItem('st_token', token);
    L = {step: 'email', email: '', flow: '', name: '', realm: '', method: '', masked: '', code: '', error: '', busy: false, saved: false};
    loginRealm = ''; view = ''; selected = ''; squint = null; evidence = null; checks = {}; verified = {};
    await refresh(); toast(`Signed in as ${S.user.name}.`);
    const h = $('heading'); if (h) h.focus();
  } catch (e) { L.error = e.message; if (/again/.test(e.message)) L.step = 'email'; L.busy = false; render(); }
}
function ssoBack() { L = {...L, step: 'email', flow: '', error: '', code: '', saved: false}; render(); const f = $('email') || $('savedAcct'); if (f) f.focus(); }
async function resetDemo() {
  try {
    await api('reset', {});
    resetAsk = false; token = ''; sessionStorage.removeItem('st_token'); S = null;
    for (const o of [checksBy, verifiedBy, squintBy, drafts]) for (const k in o) delete o[k];
    L = {step: 'email', email: '', flow: '', name: '', realm: '', method: '', masked: '', code: '', error: 'Pilot data reset. Sign in to start again.', busy: false};
    render();
  } catch (e) { L.error = e.message; render(); }
}
async function signOut() { try { await api('logout', {}); } catch (e) {} endSession('You signed out.'); }
/* ---------- security: step-up verification and idle sign-out ---------- */
const IDLE_MIN = 15, IDLE_WARN_MIN = 13;
let lastActive = Date.now(), idleWarned = false;
function stepUp(path, action) {
  return new Promise(async (resolve, reject) => {
    let code, st;
    try { st = await api('stepup/start', {for: path}); code = st.demo_code; } catch (e) { return reject(e); }
    if (st.reauth_url) {   // Microsoft Entra ID: sign in again in a pop-up, then continue
      const w = window.open(st.reauth_url, 'stepup', 'width=480,height=640');
      if (!w) return reject(Error('Allow pop-ups for Service Twin to confirm it is you.'));
      const ch = new BroadcastChannel('stepup');   // same-origin message from the callback page (works after the cross-site hop)
      ch.onmessage = ev => { ch.close(); ev.data === 'stepup-ok' ? resolve() : reject(Error('Verification failed. Try again.')); };
      return;
    }
    document.getElementById('stepupDialog')?.remove();
    const d = document.createElement('dialog');
    d.id = 'stepupDialog'; d.className = 'action-dialog stepup' + (CFG.auth === 'entra' ? '' : ' withphone');
    d.innerHTML = `<form method="dialog" novalidate>
      <div class="stepup-head">${ico('shield')}<div><h2>Confirm it's you</h2><p class="muted" style="margin:0">${esc(action)} is a high-risk action. Enter the code from your authenticator.</p></div></div>
      <div class="su-grid"><div>
      <label for="stepupCode">6-digit code</label>
      <input id="stepupCode" class="field" inputmode="numeric" autocomplete="one-time-code" maxlength="6">
      <p id="stepupErr" class="fielderr" role="alert"></p>
      <p class="muted" style="font-size:13px">Approve on your phone, or type the code it shows.</p>
      <div class="row" style="justify-content:flex-end">${btn('Cancel', "document.getElementById('stepupDialog').close('cancel')")}
        <button type="submit" class="btn primary" value="ok">${ico('shield')}<span>Verify</span></button></div></div>
      ${CFG.auth === 'entra' ? '' : authNotice(code, 'authenticator', `document.getElementById('stepupCode').value='${esc(String(code))}';document.querySelector('#stepupDialog form').requestSubmit()`, `Service Twin: ${action}?`)}</div></form>`;
    document.body.appendChild(d);
    d.querySelector('form').addEventListener('submit', async ev => {
      ev.preventDefault();
      try { await api('stepup/verify', {code: $('stepupCode').value}); d.close('ok'); d.remove(); resolve(); }
      catch (e) { $('stepupErr').textContent = e.message; $('stepupCode').setAttribute('aria-invalid', 'true'); if (/Start again/.test(e.message)) { d.close(); d.remove(); reject(e); } }
    });
    d.addEventListener('cancel', () => { d.remove(); reject(Error('Cancelled: the action needs a fresh verification.')); });
    d.addEventListener('close', () => { if (d.returnValue === 'cancel') { d.remove(); reject(Error('Cancelled: the action needs a fresh verification.')); } });
    d.showModal(); $('stepupCode').focus();
  });
}
['pointerdown', 'keydown', 'wheel', 'touchstart'].forEach(ev => addEventListener(ev, () => {
  if (!token) return;
  const was = lastActive; lastActive = Date.now();
  if (idleWarned) { idleWarned = false; document.getElementById('idleDialog')?.remove(); }
  if (Date.now() - was > 60000) api('ping', {active: true}).catch(() => {});   // tell the server about activity, at most once a minute
}, {passive: true}));
setInterval(() => {
  if (!token) return;
  const idle = (Date.now() - lastActive) / 60000;
  if (idle >= IDLE_MIN) { document.getElementById('idleDialog')?.remove(); api('ping', {}).catch(() => {}); return; }
  if (idle >= IDLE_WARN_MIN && !idleWarned) {
    idleWarned = true;
    const d = document.createElement('dialog');
    d.id = 'idleDialog'; d.className = 'action-dialog';
    d.innerHTML = `${hz('NOTICE', 'Still there?', `For security you will be signed out after ${IDLE_MIN} minutes without activity.`)}
      <div class="row" style="justify-content:flex-end">${btn('Sign out now', "document.getElementById('idleDialog').remove();signOut()")}
      ${btn('Stay signed in', "api('ping',{active:true});document.getElementById('idleDialog').remove();", 'primary')}</div>`;
    document.body.appendChild(d); d.showModal();
  }
}, 15000);
let secInfo = null;
function securityPage() {
  if (!secInfo) { api('security', {}).then(r => { secInfo = r; render(); }).catch(e => toast(e.message)); return '<p>Loading security status…</p>'; }
  const x = secInfo, A = x.audit, row = (icon, name, how, status, prod) => `<tr><td>${ico(icon)}</td><td><strong>${esc(name)}</strong><br><small class="muted">${esc(how)}</small></td>
    <td><span class="tag ${status === 'Enforced' ? 'okc' : status === 'Sandbox' ? 'warnc' : ''}">${esc(status)}</span></td><td><small>${esc(prod)}</small></td></tr>`;
  return `<p class="muted">${rec('Rec 1 · Controls in the EIL')} How Service Twin protects people, data and the systems of record in this environment, and what each control uses in production.</p>
    <div class="grid">
      ${card('', `${kico('lock', 'c1')}<div class="muted">Active sessions</div><div class="metric">${x.active_sessions}</div><small>${x.idle_minutes}-minute idle sign-out · ${x.session_hours}-hour limit</small>`, 'kpi')}
      ${card('', `${kico('shieldalert', 'c4')}<div class="muted">Failed sign-ins (last hour)</div><div class="metric">${x.failed_signins}</div><small>5 wrong passwords lock the account for 60 s</small>`, 'kpi')}
      ${card('', `${kico('x', 'c5')}<div class="muted">Requests blocked</div><div class="metric">${x.denied + x.stats.rate_limited + x.stats.too_large}</div><small>${x.denied} access denials · ${x.stats.rate_limited} rate-limited · ${x.stats.too_large} too large</small>`, 'kpi')}
      ${card('', `${kico('shield', 'c2')}<div class="muted">Step-up verifications</div><div class="metric">${x.stats.stepup_ok}</div><small>${x.stats.stepup_fail} wrong codes</small>`, 'kpi')}</div>
    ${card('Audit trail integrity', `<p>Every audit record carries a SHA-256 hash of the record before it, so editing or deleting any earlier record breaks the chain.</p>
      ${A.intact ? hz('NOTICE', `Chain intact: ${A.checked} records verified.`, `Latest hash ${A.head}…`) :
        hz('DANGER', `Chain broken at record ${A.broken_at}.`, `Record ${A.broken_at} (${A.record.action}, ${A.record.user}) was changed after it was written. ${A.checked} records checked.`, '', 'alert')}
      <div class="row">${btn(ico('refresh') + '<span>Verify again</span>', "secInfo=null;render()")}
        ${btn(ico('eye') + '<span>Security drill: alter a record</span>', "api('audit/tamper',{}).then(r=>{secInfo=null;render()}).catch(e=>toast(e.message))", 'danger')}</div>
      <p class="muted" style="font-size:13px">The drill needs a step-up verification and alters one sign-in record so the check can be tested. Available in pilot environments only.</p>
      <p class="muted" style="font-size:13px"><strong>Known limit:</strong> someone with direct access to this database could rewrite every record and recompute the whole chain. In production the latest hash is also copied, every few minutes, to write-once storage the application cannot change (immutable Azure Blob, streamed to Microsoft Sentinel), so a rebuilt chain would no longer match the stored anchor.</p>`)}
    ${card('Controls', `<div class="scroll"><table class="ctl"><thead><tr><th></th><th>Control</th><th>This environment</th><th>Production</th></tr></thead><tbody>
      ${row('id', 'Single sign-on with MFA', 'Email, password, then a one-time code; separate workforce and customer realms', x.auth_mode === 'entra' ? 'Enforced' : 'Sandbox', 'Microsoft Entra ID (workforce) and Entra External ID (customers), Conditional Access')}
      ${row('shield', 'Step-up verification for high-risk actions', `${x.high_risk.join('; ')}. Valid ${x.stepup_minutes} minutes.`, 'Enforced', 'Entra Conditional Access authentication context; Privileged Identity Management for admins')}
      ${row('clock', 'Session limits', `Signed out after ${x.idle_minutes} minutes idle (warning at ${IDLE_WARN_MIN}); ${x.session_hours}-hour maximum; token kept in this tab only`, 'Enforced', 'Entra sign-in frequency and continuous access evaluation')}
      ${row('lock', 'Session bound to the browser', 'A token copied into another browser is refused and the session ends', 'Enforced', 'Token protection (proof of possession) in Entra')}
      ${row('user', 'Least privilege', 'Every call checks role and dealer, plant or customer scope; out-of-scope requests get HTTP 403', 'Enforced', 'Entra groups to app roles; scopes enforced in the EIL (API Management policies)')}
      ${row('nodes', "Agent acts only as the person", 'Principal propagation: the agent carries the person\'s token; audit records both the person and the agent ID', 'Enforced', 'OAuth 2.0 on-behalf-of flow through SAP BTP and Azure API Management')}
      ${row('shieldalert', 'Autonomy levels L0–L3', 'L3 only within set limits ($500, one part, own stock); L2 needs a manager; clearing a safety lockout is never open to agents', 'Enforced', 'Policy in the EIL; SAP and Dynamics roles as the last line')}
      ${row('list', 'Tamper-evident audit', 'Hash chain over every audit record; check above', A.intact ? 'Enforced' : 'Chain broken', 'Immutable storage plus Microsoft Sentinel')}
      ${row('x', 'Abuse limits', `Rate limits: sign-in ${x.rate_limits.sso}, API ${x.rate_limits.api}; requests over ${x.max_body_kb} KB refused`, 'Enforced', 'Azure Front Door WAF and API Management rate-limit policies')}
      ${row('done', 'Input allow-lists', 'Work areas, related jobs, stock locations and technicians must come from the lists the server offers', 'Enforced', 'Same validation in the EIL APIs')}
      ${row('eye', 'Browser protections', 'Content Security Policy, no framing, no MIME sniffing, no referrer, camera and location blocked', 'Enforced', 'Same headers at Azure Front Door')}
      ${row('db', 'Data in transit and at rest', x.tls ? 'TLS terminated at the platform ingress; database on an encrypted volume' : 'Local network only; passwords kept only as salted PBKDF2 hashes', x.tls ? 'Enforced' : 'Sandbox', 'TLS 1.2+, encryption at rest, secrets in Azure Key Vault, private endpoints and SAP Cloud Connector')}
      ${row('factory', 'Agents never control plant equipment', 'Agents only read PLC alarms and line signals. A line hold or restart is the line lead\'s own command (with a restart checklist), sent as a normal controlled stop; emergency stops and guards stay hardwired', 'Enforced', 'OPC UA gateway in the plant DMZ (ISA/IEC 62443 zones); commands only through the line\'s MES/HMI with the person\'s identity')}
      </tbody></table></div>
      <p class="muted" style="font-size:13px">Environment: ${esc(CFG.env_label)} · sign-in ${CFG.auth === 'entra' ? 'through Microsoft Entra ID' : 'through the sandbox identity provider'} · integrations ${esc(CFG.integrations)}.</p>`)}
    ${card('Response headers on every page and API call', `<dl class="facts mono">${Object.entries(x.headers).map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl>`)}`;
}
function endSession(m) { secInfo = null; idleWarned = false; document.getElementById('idleDialog')?.remove(); token = ''; sessionStorage.removeItem('st_token'); S = null; L.step = 'email'; L.error = m || ''; render(); }

/* ================= SHARED: capability map ================= */
function capMap() {
  const rows = [
    ['Rec 1 · Headless ERP behind the EIL', 'Apps and agents call one EIL API; the EIL routes each write to the right ERP by company (Toyota and Raymond on ECC, THD on S/4HANA Public Cloud). Moving a company changes the adapter only', 'Morgan → EIL'],
    ['Rec 1 · Released APIs only', 'S/4HANA Public Cloud rules: writes only through SAP-released APIs, custom CDS views read only, configuration in Fiori; refusals are logged', 'Morgan → EIL → API rules'],
    ['Rec 1 · Plug-and-play onboarding', 'A new dealer system is mapped, tested, run in shadow, then a manager approves go-live; its trucks appear in the fleet', 'Morgan → Onboarding, then Dana → Approvals and Fleet'],
    ['Rec 1 · Controls in the EIL', 'Every write carries the person\'s token and the agent\'s ID; no one approves their own request; agents act at L0–L3 and never clear a lockout', 'Every action; Morgan → Event log'],
    ['Rec 1 · Knowledge graph', 'Trucks, units, parts, dealers and fixes linked across systems; agents answer with their sources', 'Technician → Identify; Morgan → More → Knowledge graph'],
    ['Rec 2 · Fault to fix', 'Merged telematics fault → job with hazard → Squint procedure with this truck\'s history → part reserved → written through the EIL', 'Marcus → My jobs → Job workspace'],
    ['Rec 2 · Impact to incident', 'An impact or failed pre-shift checklist locks the truck out; a technician inspects; a supervisor clears it in person', 'Marcus → My jobs; Dana → Fleet'],
    ['Rec 2 · Edge vision checkpoint', 'Camera station at the Frame Paint exit runs on an edge computer in shadow mode next to the inspector; results only go to the unit build record; the line lead decides', 'Rosa → Line checkpoint'],
    ['Rec 2 · Unit build record', 'One record per unit from weld to ship; a hold at the checkpoint opens a defect that stops shipping', 'Rosa → Unit records'],
    ['Rec 3 · Pilots that expand on KPI targets', 'Each pilot shows KPIs against targets at its milestone; the owner decides to expand, hold or stop', 'Dana → Pilot review'],
    ['Rec 3 · Overrides with a reason', 'People can always go against an agent; the reason is saved and reviewed', 'Job workspace, line checkpoint, Frame Paint line → Pilot review'],
    ['Rec 3 · Agents earn autonomy', 'Agents start at L0 or L1 and move up only through a reviewed request with evidence', 'Dana → Pilot review → Agent level changes; AI agents page'],
  ];
  return card('What the prototype shows for each recommendation', table(['Recommendation', 'What you see', 'Where'], rows)) +
  `<div class="grid">
    <section class="zone squint"><header><span class="badge squint">Squint today</span><strong>Kept as is</strong></header>
      <ul>
        <li>Answers from manuals and procedures the dealer controls, with follow-up troubleshooting</li>
        <li>Procedures from phone video and documents; operator notes; AI photo checks</li>
        <li>Back-office answers (HR, cross-team processes)</li>
      </ul>
      <p class="muted" style="font-size:13px">Simulated here with sample content. Squint reads TMHNA truck and part IDs through the EIL and never writes to SAP or Dynamics.</p></section>
    <section class="zone ours"><header><span class="badge ours">Our recommendations</span><strong>Added around Squint</strong></header>
      <ul>
        <li>The knowledge graph owned by TMHNA, not by any vendor</li>
        <li>The EIL with per-person identity, tiers and audit</li>
        <li>Closed Fault-to-Fix loop into SAP and dealer systems</li>
        <li>Plant 5 unit build record linking the plant to dealer findings</li>
      </ul></section></div>
    <p class="muted">Not in the prototype: Impact-to-Incident loop, unified operator app, Customer Hub marketplace, Omniverse digital twins, Digital Human mentor, voice capture, and live connections to any system.</p>`;
}

/* ================= TECHNICIAN: field mode ================= */
let scan = null;           // graph answer from the data plate lookup
let tipSent = false;
const fmtTime = ts => ts ? new Date(ts).toLocaleString([], {month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'}) : '';
const brandTag = b => `<span class="tag pill-${b}"><i aria-hidden="true"></i>${BRAND[b]}</span>`;
const rec = txt => PRESENTER.recs ? `<span class="rec">${esc(txt)}</span>` : '';
const tierChip = n => lvChip(LEVELS[n]);
const idChip = (label, id) => `<span class="idchip" title="${esc(label)}">${esc(id)}</span>`;

async function openJob(id) {
  selected = id; evidence = null; squint = squintBy[id] || null; scan = null; tipSent = false; tgraph = null;
  checks = (checksBy[id] ||= {}); verified = (verifiedBy[id] ||= {});
  for (const k of ['stockloc', 'qty', 'diagConfirm', 'diagNote', 'tipText', 'tipSafe', 'partUsed', 'laborMin', 'workNotes', 'cfCleared', 'cfLockout', 'cfCustomer']) delete drafts[k];
  view = 'squint'; toastMsg = ''; render();
  try { squint = squintBy[id] = await api('squint', {truck: id}); render(); }
  catch (e) { toast(e.message); }
  const h = $('heading'); if (h) h.focus();
}
async function scanPlate() {
  try {
    scan = await api('identify', {truck: selected});
    evidence = await api('ask', {truck: selected});
    tgraph = await api('graph', {truck: selected});
    stepBy[selected] = 'identify'; render(); toast(scan.kind === 'machine' ? `Machine record ${scan.equnr} (serial ${scan.serial}) matched in the TMHNA graph.` : `Data plate ${scan.serial} read and matched in the TMHNA graph.`);
    const s = $('scanResult'); if (s) s.focus();
  } catch (e) { toast(e.message); }
}
async function requestPart() {
  const loc = drafts.stockloc, qty = Number(drafts.qty || 0), note = (drafts.diagNote || '').trim();
  const pos = evidence.stock.find(s => s.location === loc);
  const errs = [];
  if (!pos) errs.push(['stockloc', 'Choose where the part comes from.']);
  if (!qty) errs.push(['qty', 'Choose a quantity.']);
  else if (pos && qty > pos.available) errs.push(['qty', `Only ${pos.available} available at ${pos.name}.`]);
  if (!showErrors('partForm', errs)) return;
  const de = diagErrors(curAsset());
  if (de.length) { goStep('diagnose'); showErrors('diagForm', de); return; }   // diagnosis first, then the part
  try {
    const r = await api('draft', {truck: selected, qty, location: loc, step3: !!checks[2], diag_confirmed: !!drafts.diagConfirm, diag_note: note});
    await refresh(); evidence = await api('ask', {truck: selected}); render();
    toast(r.tier === 2 ? `Reserved now by the Parts agent within set limits (${r.reason}). The write went through the EIL under your identity.`
                       : `Sent to your ${curAsset() && curAsset().kind === 'machine' ? 'maintenance supervisor' : 'service manager'} to approve: ${r.reason}.`);
    for (const k of ['stockloc', 'qty']) delete drafts[k];
  } catch (e) {
    if (e.fields && ['st2', 'diagConfirm', 'diagNote'].some(f => e.fields[f])) { goStep('diagnose'); serverErrors('diagForm', e); }
    else serverErrors('partForm', e);
  }
}
async function reassignPart() {
  const order = S.orders.find(o => o.id === Number(drafts.reassignOrder));
  const loc = drafts.stockloc;
  const qty = Number(drafts.qty || 0);
  if (!order || !loc) return showErrors('reassignForm', [['stockloc', 'Choose a supplier for this request.']]);
  if (!qty) return showErrors('reassignForm', [['qty', 'Choose a quantity.']]);
  try {
    // Send the quantity shown in the UI so reassignment and the reservation always use the same amount.
    const r = await api('reassign', {id: order.id, location: loc, qty});
    reassigning[selected] = false;
    delete drafts.reassignOrder;
    delete drafts.stockloc;
    delete drafts.qty;
    await refresh();
    evidence = await api('ask', {truck: selected});
    render();
    toast(r.tier === 2 ? `Supplier changed. The reservation was moved and posted within set limits.`
                       : `Supplier changed. The updated request now needs manager approval.`);
  } catch (e) {
    if (e.fields) showErrors('reassignForm', Object.entries(e.fields));
    else if (e.status === 403) showActionDialog('Supplier change not allowed', e.message);
    else toast(e.message);
  }
}
async function sendTip() {
  const body = (drafts.tipText || '').trim(), errs = [];
  if (body.length < 20) errs.push(['tipText', 'Write the tip in a sentence or two (at least 20 characters).']);
  if (!drafts.tipSafe) errs.push(['tipSafe', 'Confirm the tip follows the manufacturer procedure and safety rules.']);
  if (!showErrors('tipForm', errs)) return;
  try {
    await api('tip', {truck: selected, body, safe: true}); await refresh();
    tipSent = true; delete drafts.tipText; delete drafts.tipSafe; render();
    toast(curAsset() && curAsset().kind === 'machine' ? 'Tip sent for review. Once approved, maintenance technicians at both plants will see it for this alarm.'
      : 'Tip sent for review. Once approved, technicians at other dealers and brands will see it for this fault.');
  } catch (e) { serverErrors('tipForm', e); }
}
async function tryLockout() {
  try { await api('lockout/clear', {}); } catch (e) { showActionDialog('Action not allowed', e.message); }
}
function tick(i, el) {
  checks[i] = el.checked;
  const s = $('st2status');
  if (s && i === 2) { s.textContent = el.checked ? 'Done' : 'Not done: tick it in the procedure above'; s.classList.toggle('okc', el.checked); }
  const nav = document.querySelector('.stepnav'); if (nav && i < 3) { const t = curAsset(); if (t) nav.outerHTML = stepNav(t); }
}
async function submitReport() {
  const rt = drafts.reportTruck || selected || '';
  if (!rt) return showErrors('reportForm', [['reportTruck', 'Choose the job you worked on.']]);
  const ra = S.trucks.find(x => x.id === rt), mach = ra && ra.kind === 'machine';
  const sq = squintBy[rt], ck = checksBy[rt] || {}, vf = verifiedBy[rt] || {};
  const total = sq ? sq.steps.length : 0, done = sq ? sq.steps.filter((_, i) => ck[i]).length : 0;
  const minutes = /^\d+$/.test((drafts.laborMin || '').trim()) ? Number(drafts.laborMin) : NaN;
  const notes = (drafts.workNotes || '').trim(), errs = [];
  if (S.orders.some(o => o.truck === rt && o.status === 'draft')) errs.push(['partUsed', 'The part request for this job is still waiting for approval. Submit the report after it is approved.']);
  if (!total || done < total) errs.push(['stepsStatus', `Complete every procedure step for this ${noun(ra)} in the Job workspace.`]);
  if (!vf[3]) errs.push(['photoStatus', 'Run the AI photo check on procedure step 4.']);
  if (!drafts.partUsed) errs.push(['partUsed', 'Choose the part you used, or "No part used".']);
  if (!(minutes >= 1 && minutes <= 600)) errs.push(['laborMin', 'Enter labor time in minutes (1 to 600).']);
  if (notes.length < 20) errs.push(['workNotes', 'Describe the work performed (at least 20 characters).']);
  else if (!plainWords(notes)) errs.push(['workNotes', 'Describe the work in plain words (at least 4 real words), for example "Replaced pump motor, current back to 18 A".']);
  const CF = closeChecks(ra);
  for (const [k, , msg] of CF) if (!drafts[k]) errs.push([k, msg]);
  if (!showErrors('reportForm', errs)) return;
  try {
    await api('report', {truck: rt, notes, minutes, part_used: drafts.partUsed, steps_done: done, steps_total: total,
      photo_check: true, cfCleared: true, cfLockout: true, cfCustomer: true});
    for (const k of ['partUsed', 'laborMin', 'workNotes', 'cfCleared', 'cfLockout', 'cfCustomer']) delete drafts[k];
    await refresh(); justDone = rt; view = 'jobs';
    const nx = S.trucks.find(x => x.id === rt);
    toast(`Service report submitted for ${rt}. ${nx ? 'Next: ' + jobProgress(nx).next.toLowerCase() + '.' : ''}`);
    render(); const jc = document.querySelector('.justdone'); if (jc) jc.scrollIntoView({block: 'center'});
  } catch (e) { serverErrors('reportForm', e); }
}

// Continuous-improvement requests use the same required-field and server-validation pattern as service reports.
async function submitImprovementRequest() {
  const fields = [
    ['requestType', 'Choose the type of improvement request.'],
    ['requestTitle', 'Give the request a short title.'],
    ['requestDetails', 'Describe the current issue or opportunity.'],
    ['requestChange', 'Describe the proposed change.'],
    ['requestBenefit', 'Explain the expected benefit.'],
    ['requestLocation', 'Choose a work area from the list.'],
    ['requestUrgency', 'Choose an urgency level.']
  ];
  const values = Object.fromEntries(fields.map(([id]) => [id, (drafts[id] || '').trim()]));
  const errs = [];
  if (!values.requestType) errs.push([fields[0][0], fields[0][1]]);
  if (values.requestTitle.length < 5) errs.push([fields[1][0], 'Give the request a short title (at least 5 characters).']);
  if (values.requestDetails.length < 20) errs.push([fields[2][0], 'Describe the current issue or opportunity (at least 20 characters).']);
  if (values.requestChange.length < 20) errs.push([fields[3][0], 'Describe the proposed change (at least 20 characters).']);
  if (values.requestBenefit.length < 10) errs.push([fields[4][0], 'Explain the expected benefit (at least 10 characters).']);
  if (!values.requestLocation) errs.push([fields[5][0], fields[5][1]]);
  if (!values.requestUrgency) errs.push([fields[6][0], fields[6][1]]);
  if (!showErrors('improvementForm', errs)) return;
  try {
    await api('improvement/create', {
      request_type: values.requestType,
      title: values.requestTitle,
      details: values.requestDetails,
      proposed_change: values.requestChange,
      benefit: values.requestBenefit,
      location: values.requestLocation,
      related_asset: (drafts.requestAsset || '').trim(),
      urgency: values.requestUrgency
    });
    for (const [id] of fields) delete drafts[id];
    delete drafts.requestAsset;
    await refresh();
    toast('Continuous-improvement request submitted.');
  } catch (e) { serverErrors('improvementForm', e); }
}

async function decideImprovementRequest(id, decision) {
  const response = (drafts['response' + id] || '').trim();
  const form = 'improvementDecision' + id;
  if (!showErrors(form, response.length >= 10 ? [] :
      [[`response${id}`, 'Write an explanation of at least 10 characters.']])) return;
  try {
    await api('improvement/decision', {id, decision, response});
    delete drafts['response' + id];
    await refresh();
    toast(decision === 'approved' ? 'Improvement request approved.' : 'Improvement request denied.');
  } catch (e) { serverErrors(form, e); }
}

const improvementStatus = status => ({
  pending: ['Waiting for response', 'pending'],
  approved: ['Approved', 'okc'],
  denied: ['Denied', '']
}[status] || ['Unknown', '']);

function improvementRequestCard(request, reviewer = false) {
  const [label, cls] = improvementStatus(request.status);
  const response = request.status === 'pending' ? '' :
    `<p><strong>${request.status === 'approved' ? 'Approval' : 'Decision'} explanation:</strong> ${esc(request.response)}</p>
     <p class="muted">Responded by ${esc(request.responder_name)} · ${esc(fmtTime(request.updated))} UTC</p>`;
  const decision = request.status === 'pending' && reviewer ? `
    <form id="improvementDecision${request.id}" novalidate onsubmit="return false">${errBox('improvementDecision' + request.id)}
      <label for="response${request.id}">Explanation ${REQ}</label>${fe('response' + request.id)}
      <textarea id="response${request.id}" rows="3" oninput="keep(this)">${dv('response' + request.id)}</textarea>
      <div class="row" style="margin-top:10px">
        ${btn('Approve request', `decideImprovementRequest(${request.id},'approved')`, 'primary', !S.online)}
        ${btn('Deny request', `decideImprovementRequest(${request.id},'denied')`, '', !S.online)}
      </div>
    </form>` : '';
  return card('', `<div class="request-head"><strong>Request #${request.id} · ${esc(request.title)}</strong>
      <span class="tag ${cls}">${label}</span></div>
      <p class="request-meta">${esc(request.request_type)} · ${esc(request.urgency)} urgency · ${esc(request.location)}</p>
      <p><strong>Current issue or opportunity:</strong> ${esc(request.details)}</p>
      <p><strong>Proposed change:</strong> ${esc(request.proposed_change)}</p>
      <p><strong>Expected benefit:</strong> ${esc(request.benefit)}</p>
      ${request.related_asset ? `<p><strong>Related job or asset:</strong> ${esc(request.related_asset)}</p>` : ''}
      <p class="request-time"><strong>Submitted by</strong> ${esc(request.requester_name)} · ${esc(fmtTime(request.created))} UTC</p>
      ${response}${decision}`, request.status === 'pending' ? 'request-card pending' : 'request-card');
}

function improvementRequestsPage(reviewer = false) {
  const requests = S.improvement_requests;
  const pending = requests.filter(r => r.status === 'pending');
  const history = requests.filter(r => r.status !== 'pending');
  const form = reviewer ? '' : card('Submit an improvement request', `<p class="muted">Share an idea, process improvement, new agent request, or hazard notice from the floor.</p>
    <form id="improvementForm" novalidate onsubmit="submitImprovementRequest();return false">${errBox('improvementForm')}
      <label for="requestType">Request type ${REQ}</label>${fe('requestType')}
      <select id="requestType" class="field block" onchange="keep(this)">
        <option value="">Choose a type</option>
        ${['New agent', 'Process improvement', 'Hazard notice', 'Other'].map(v => `<option ${drafts.requestType === v ? 'selected' : ''}>${v}</option>`).join('')}
      </select>
      <label for="requestTitle">Short title ${REQ}</label>${fe('requestTitle')}
      <input id="requestTitle" type="text" value="${dv('requestTitle')}" oninput="keep(this)">
      <label for="requestDetails">What needs to improve? ${REQ}</label>${fe('requestDetails')}
      <textarea id="requestDetails" rows="3" placeholder="Describe the current issue, risk, or opportunity." oninput="keep(this)">${dv('requestDetails')}</textarea>
      <label for="requestChange">Proposed change ${REQ}</label>${fe('requestChange')}
      <textarea id="requestChange" rows="3" placeholder="Describe what you would like to change or add." oninput="keep(this)">${dv('requestChange')}</textarea>
      <label for="requestBenefit">Expected benefit ${REQ}</label>${fe('requestBenefit')}
      <textarea id="requestBenefit" rows="2" placeholder="Safety, quality, time, cost, or other benefit." oninput="keep(this)">${dv('requestBenefit')}</textarea>
      <label for="requestLocation">Work area or location ${REQ}</label>${fe('requestLocation')}
      <select id="requestLocation" class="field block" onchange="keep(this)"><option value="">Choose a work area</option>
        ${[...new Set(S.work_areas.map(w => w.group))].map(g => `<optgroup label="${esc(g)}">${S.work_areas.filter(w => w.group === g).map(w =>
          `<option value="${esc(w.id)}" ${drafts.requestLocation === w.id ? 'selected' : ''}>${esc(w.label)}</option>`).join('')}</optgroup>`).join('')}</select>
      <label for="requestAsset">Related job or asset (optional)</label>
      <select id="requestAsset" class="field block" onchange="keep(this)"><option value="">None</option>
        ${S.trucks.map(t => `<option value="${esc(t.id)}" ${drafts.requestAsset === t.id ? 'selected' : ''}>${esc(t.id)} · ${esc(t.kind === 'machine' ? t.name : t.model_name)}</option>`).join('')}</select>
      <label for="requestUrgency">Urgency ${REQ}</label>${fe('requestUrgency')}
      <select id="requestUrgency" class="field block" onchange="keep(this)">
        <option value="">Choose urgency</option>
        ${['Low', 'Medium', 'High', 'Safety-critical'].map(v => `<option ${drafts.requestUrgency === v ? 'selected' : ''}>${v}</option>`).join('')}
      </select>
      <div style="margin-top:12px">${btn('Submit request', 'submitImprovementRequest()', 'primary block', !S.online)}</div>
    </form>`);
  return `${form}${card(`Active requests${pending.length ? ` (${pending.length})` : ''}`,
    pending.length ? pending.map(r => improvementRequestCard(r, reviewer)).join('') :
      '<p class="muted">No improvement requests are waiting for a response.</p>')}${history.length ?
      card('Request history', history.map(r => improvementRequestCard(r, reviewer)).join('')) : ''}`;
}

function closeChecks(t) {
  return t && t.kind === 'machine' ? [
    ['cfCleared', 'Alarm cleared and a test cycle ran', 'Confirm the alarm is cleared and a test cycle ran.'],
    ['cfLockout', 'Lockout/tagout removed; machine back in production', 'Confirm lockout/tagout is removed and the machine is back in production.'],
    ['cfCustomer', 'Production supervisor told the machine is ready', 'Confirm the production supervisor was told the machine is ready.']] : [
    ['cfCleared', 'Fault code cleared and lift test passed', 'Confirm the fault code is cleared and the lift test passed.'],
    ['cfLockout', 'Lockout/tagout removed; truck returned to service', 'Confirm lockout/tagout is removed and the truck is back in service.'],
    ['cfCustomer', "Customer's site contact told the truck is ready", "Confirm the customer's site contact was told the truck is ready."]];
}
function photoCheck(i) { verified[i] = true; checks[i] = true; render(); toast('Photo check passed.'); }

/* ---------- job workspace, one step at a time ---------- */
const STEPS = [['safety', 'Safety'], ['identify', 'Identify'], ['diagnose', 'Diagnose'], ['parts', 'Parts'], ['close', 'Close out']];
const stepBy = {}, graphOpen = {};
const jobStep = () => stepBy[selected] || 'safety';
function goStep(k) {
  stepBy[selected] = k; toastMsg = '';
  if (k === 'close') drafts.reportTruck = selected;
  render(); window.scrollTo(0, 0);
  const h = $('stepHeading'); if (h) h.focus();
}
function stepDone(t, k) {
  const o = S.orders.find(x => x.truck === t.id && x.status !== 'rejected');
  const reported = S.reports.some(r => r.truck === t.id);
  return {safety: !!(checks[0] && checks[1]) || !!o || reported, identify: !!scan || !!o || reported,
          diagnose: !!(checks[2] && drafts.diagConfirm && (drafts.diagNote || '').trim().length >= 10) || !!o,
          parts: !!o, close: reported}[k];
}
function nextStep() {
  const t = curAsset(), k = jobStep(), i = STEPS.findIndex(x => x[0] === k);
  if (k === 'safety' && !showErrors('safetyForm', stepDone(t, 'safety') ? [] :
      [[checks[0] ? 'st1' : 'st0', `Tick both make-safe steps before you work on the ${noun(t)}.`]])) return;
  if (k === 'diagnose' && !showErrors('diagForm', diagErrors(t))) return;
  goStep(STEPS[i + 1][0]);
}
function diagErrors(t) {
  const errs = [];
  if (!checks[2]) errs.push(['st2', `Tick procedure step 3 (${squint ? squint.diag_label : 'diagnostic step'}) to show the diagnosis was done.`]);
  if (!drafts.diagConfirm) errs.push(['diagConfirm', `Confirm that you verified the fault on the ${noun(t)}.`]);
  if ((drafts.diagNote || '').trim().length < 10) errs.push(['diagNote', 'Enter the diagnostic reading (at least 10 characters).']);
  return errs;
}
function jobBar(t) {
  const lv = t.telematics.hazard_level;
  return `<div class="jobbar hzl-${esc((lv || 'none').toLowerCase())}">
    <div class="jobbar-main">${hzChip(lv)} <strong>${esc(t.telematics.fault)}</strong> · ${esc(t.kind === 'machine' ? t.name : t.id)}</div>
    <label class="sr-only" for="truckSel">Switch job</label>
    <select id="truckSel" class="jobswitch" onchange="openJob(this.value)" aria-label="Switch job">
      ${S.trucks.map(x => `<option value="${esc(x.id)}" ${x.id === selected ? 'selected' : ''}>${esc(x.id)}</option>`).join('')}</select></div>`;
}
function stepNav(t) {
  const cur = jobStep();
  return `<nav class="stepbar" aria-label="Your steps on this job"><ol>
    ${STEPS.map(([k, lab]) => `<li><button type="button" class="${k === cur ? 'cur' : ''} ${stepDone(t, k) ? 'done' : ''}" ${k === cur ? 'aria-current="step"' : ''}
      onclick="goStep('${k}')"><span class="sb-lab">${stepDone(t, k) ? ico('check') : ''}${lab}</span>${stepDone(t, k) ? '<span class="sr-only"> (done)</span>' : ''}</button></li>`).join('')}</ol></nav>`;
}
function stepFoot(k) {
  const i = STEPS.findIndex(x => x[0] === k);
  return `<div class="stepfoot">${i > 0 ? btn(ico('arrowL') + `<span>${STEPS[i - 1][1]}</span>`, `goStep('${STEPS[i - 1][0]}')`) : '<span></span>'}
    ${i < STEPS.length - 1 ? btn(`<span>${STEPS[i + 1][1]}</span>` + ico('arrowR'), 'nextStep()', 'primary') : ''}</div>`;
}
function procItem(i, st) {
  const loto = /lock ?out/i.test(st);
  return `<div class="check${loto ? ' loto' : ''}"><input type="checkbox" id="st${i}" ${checks[i] ? 'checked' : ''} onchange="tick(${i},this)"><div>
    ${loto ? `<span class="lotochip" aria-hidden="true">${ico('lock')} Lockout</span>` : ''}<label for="st${i}">${i + 1}. ${esc(st)}${loto ? '<span class="sr-only"> (lockout step)</span>' : ''}</label>
    ${i === 3 ? (verified[i] ? '<span class="tag okc">Photo check passed</span>' : btn('Take photo for AI check', `photoCheck(${i})`, '', false, 'style="margin-top:6px"')) : ''}</div></div>`;
}
function stepSafety(t) {
  const tm = t.kind === 'machine';
  return `${t.telematics.hazard ? hz(t.telematics.hazard_level, `Before you touch this ${noun(t)}`, t.telematics.hazard,
      `<p class="hz-src">From the TMHNA fault dictionary for ${esc(t.telematics.fault)}.</p>`, 'alert') : ''}
    <form id="safetyForm" novalidate onsubmit="nextStep();return false">${errBox('safetyForm')}
    ${card('Make it safe', squint ? squint.steps.slice(0, 2).map((st, i) => procItem(i, st) + fe('st' + i)).join('')
      : '<p class="muted">Loading the procedure…</p>')}</form>
    <details class="more"><summary>What no agent can do</summary>
      ${hz('DANGER', 'Agents never clear a safety lockout.', tm ? 'If a light curtain, guard switch or safety PLC locks this machine out, a supervisor inspects it and clears it in person.'
        : 'If an impact sensor or a failed pre-shift check locks this truck out, a technician inspects it and a supervisor clears it in person.')}
      ${btn('Ask the agent to clear a lockout ' + tierChip(4), 'tryLockout()', 'block', false)}</details>`;
}
function stepIdentify(t) {
  const tm = t.kind === 'machine';
  if (!scan) return card('', `<p>${tm ? 'Pull up the machine record: installed parts, the likely failing part and which spare to order.'
      : 'Pull up the truck record: what it was built with, the likely failing part and which part to order.'}</p>
    ${btn(`Pull up ${noun(t)} record ` + tierChip(0), 'scanPlate()', 'primary block', !S.online)}`);
  const s = scan, failing = s.failing, order = s.order_part;
  return `<div id="scanResult" tabindex="-1">${card(tm ? 'Machine record' : 'Truck identity', `
    <p class="lead">${esc(tm ? s.name : s.model_name)}<br><small class="muted">${esc(tm ? `${s.model_name} · ${s.site}` : `Serial ${s.serial} · ${s.config} · EC ${s.ec}`)}</small></p>
    <div class="keyrow"><span class="k">Likely cause</span><span>${idChip('Component', failing.id)} ${esc(failing.name)} <span class="tag hot">${Math.round(s.likelihood * 100)}%</span></span></div>
    <div class="keyrow"><span class="k">Order</span><span><strong>${idChip('Component', order.id)} ${esc(order.name)}</strong>
      ${order.id !== failing.id ? `<br><small class="muted">Replaces ${esc(failing.id)} (superseded in SAP)</small>` : ''}
      ${s.equivalents.length ? `<br><small>Or the approved ${s.equivalents.map(e => `${esc(BRAND[e.brand])} equivalent ${esc(e.id)}`).join(', ')}</small>` : ''}</span></div>
    ${rec('Rec 1 · Knowledge graph: answers with sources')}
    <details class="more"><summary>${tm ? 'Installed parts' : 'Parts as built'} (${s.assemblies.reduce((n, a) => n + a.parts.length, 0)})</summary>
      ${s.assemblies.map(a => `<p style="margin:8px 0 4px"><strong>${esc(a.name)}</strong> ${idChip('Assembly', a.id)}</p>
        <ul class="bom">${a.parts.map(p => `<li class="${p.id === failing.id ? 'hit' : ''}">${idChip('Component', p.id)} ${esc(p.name)}
          ${p.status === 'superseded' ? '<span class="tag">superseded</span>' : ''}</li>`).join('')}</ul>`).join('')}</details>
    <details class="more backend"><summary>Where each fact comes from</summary><dl class="facts lineage">${s.lineage.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')}</dl></details>`)}
    ${tgraph ? card(`How this ${noun(t)} connects`, graphOpen[selected]
      ? `${rec('Foundation · knowledge graph')}${kgMount('truck', tgraph, {expand: true, label: `Knowledge graph around ${noun(t)} ` + selected})}
         <p>${btn('Hide the graph', `graphOpen[selected]=false;render()`, 'link')}</p>`
      : `<p class="muted" style="font-size:14px">See everything above as one connected picture, with the source system of each record.</p>
         ${btn(ico('nodes') + '<span>Show knowledge graph</span>', `graphOpen[selected]=true;render()`, 'block', false)}`, graphOpen[selected] ? 'wide' : '') : ''}</div>`;
}
function stepDiagnose(t) {
  const tm = t.kind === 'machine', a = evidence;
  const sq = squint ? `<section class="zone squint compact" aria-labelledby="zq"><header><span class="badge squint">Squint today</span>
      <strong id="zq">${esc(squint.procedure_id)}: ${esc(squint.procedure)}</strong></header>
      <p>${esc(squint.copilot)}</p>
      ${squint.steps.map((st, i) => i < 2 ? '' : procItem(i, st) + (i === 2 ? fe('st2') : '')).join('')}
      <p class="muted" style="font-size:13px">Steps 1 and 2 are on the Safety step. Source: ${esc(squint.doc)}</p>
      <details class="more"><summary>Operator notes (${squint.notes.length})</summary><ul>${squint.notes.map(n => `<li>${esc(n)}</li>`).join('')}</ul></details></section>` : '';
  const hist = a ? card(`What fixed ${esc(a.fault)} before`, `
      <p class="lead"><strong>${a.matches} of ${a.history.length}</strong> repairs replaced the ${esc(a.family_name.toLowerCase())} · typical <strong>${a.minutes} min</strong></p>
      <p class="muted" style="font-size:14px">${tm ? `SAP maintenance orders from ${a.dealers} ${a.dealers === 1 ? 'plant' : 'plants'}` : `${a.dealers} dealers, both brands`}, matched on the normalized code.</p>
      ${a.tips.length ? `<details class="more"><summary>${a.tips.length} reviewed ${a.tips.length === 1 ? 'tip' : 'tips'} from other technicians</summary>${a.tips.map(x => `<div class="tip"><p>${esc(x.body)}</p>
        <small>${tm ? '' : brandTag(x.brand) + ' '}${esc(x.author)}, ${tm ? 'plant' : 'dealer'} ${esc(x.dealer)}</small></div>`).join('')}</details>` : ''}
      <details class="more"><summary>${tm ? 'Maintenance orders' : 'Service records'} (${a.history.length})</summary>${table(['Date', tm ? 'Plant' : 'Brand', tm ? 'Model' : 'Dealer', 'Part', 'Min'],
        a.history.map(h => [h.date, tm ? h.dealer : BRAND[h.brand], tm ? h.model : h.dealer, h.part, h.minutes]))}<p class="src">Source: ${esc(a.lineage.history)}</p></details>
      <p class="hint">Patterns are not a diagnosis. Confirm with the procedure.</p>
      ${overrideBox('companion', `${t.id} ${a.fault}`, `Replace the ${a.family_name.toLowerCase()} (part ${a.part.id})`)}`)
    : card('', `<p>Pull up the ${noun(t)} record to see what fixed this before.</p>${btn('Go to Identify', "goStep('identify')", 'link')}`);
  return `${sq}${hist}
    <form id="diagForm" novalidate onsubmit="nextStep();return false">${card('Your diagnosis', `${errBox('diagForm')}
      <label for="diagNote">Diagnostic reading (step 3: ${esc(squint ? squint.diag_label : '')}) ${REQ}</label>${fe('diagNote')}
      <textarea id="diagNote" rows="2" placeholder="${esc(squint ? squint.diag_example : '')}" oninput="keep(this)">${dv('diagNote')}</textarea>
      <label class="checkrow"><input type="checkbox" id="diagConfirm" ${dc('diagConfirm')} onchange="keep(this)"> <span>I verified the fault on the ${noun(t)} ${REQ}</span></label>${fe('diagConfirm')}`)}</form>`;
}
function stepParts(t) {
  const tm = t.kind === 'machine', a = evidence;
  if (!a) return card('', `<p>Pull up the ${noun(t)} record first.</p>${btn('Go to Identify', "goStep('identify')", 'link')}`);
  const o = S.orders.find(x => x.truck === t.id && x.status !== 'rejected');
  const reportSubmitted = S.reports.some(r => r.truck === t.id);
  if (o && !reassigning[t.id]) return card(`Request #${o.id}`, `<p class="lead">${esc(o.part)} ${esc(o.part_name)} × ${o.qty}</p>
      <p>${tierChip(o.tier)} <span class="tag">${{draft: `Waiting for your ${tm ? 'supervisor' : 'manager'} to approve`, approved: `Reserved · assigned to ${esc(o.assigned_name)}`}[o.status]}</span></p>
      <p class="muted" style="font-size:14px">From ${esc(o.location_name)} · ${esc(o.tier_reason)}</p>
      ${reportSubmitted ? '<p class="muted">This job is closed, so the supplier can no longer be changed.</p>'
        : o.status === 'approved' && o.tier !== 2 ? `<p class="muted">${ico('lock')} ${esc(o.approved_by || 'Your manager')} approved this request and assigned the job, so the supplier is locked. Ask your ${tm ? 'supervisor' : 'manager'} if it needs to change.</p>`
        : btn('Change supplier', `reassigning['${esc(t.id)}']=true;drafts.reassignOrder='${o.id}';drafts.stockloc='${esc(o.location)}';drafts.qty='${o.qty}';render()`, 'primary block', false)}`);

  const isReassign = !!o && reassigning[t.id];
  const declined = !o && S.orders.filter(x => x.truck === t.id && x.status === 'rejected')[0];
  const declinedNote = declined ? hz('NOTICE', `Request #${declined.id} was declined.`, `${declined.reason || ''} Submit a new request below if a part is still needed.`) : '';
  const selectedStock = a.stock.find(s => s.location === drafts.stockloc);
  const selectedQty = Number(drafts.qty || selectedStock?.available || 0);
  const stockRows = a.stock.map((s, i) => {
    const mine = s.tech && s.tech === a.my_van, off = s.available < 1, first = i === a.stock.findIndex(x => x.available > 0);
    return `<label class="stockrow ${off ? 'off' : ''}"><input type="radio" name="stockloc" ${first ? 'id="stockloc"' : ''} value="${esc(s.location)}" ${off ? 'disabled' : ''} ${drafts.stockloc === s.location ? 'checked' : ''} onchange="selectPartSupplier(this.value)">
      <span><strong>${esc(mine ? 'Your van' : s.name)}</strong> ${tierChip(s.tier)}<br><small>${esc(s.eta)}</small>
        ${off ? '' : `<br><small class="muted">${esc(s.tier === 2 ? 'Posts now' : (tm ? 'Supervisor approves' : 'Manager approves'))}: ${esc(s.tier_reason)}</small>`}</span>
      <span class="stock-amount"><strong>${s.available}</strong><small>parts available</small></span></label>`;
  }).join('');
  const quantityOptions = selectedStock ? Array.from({length: selectedStock.available}, (_, i) => i + 1) : [];
  const selectedCost = selectedStock ? selectedQty * a.part.price : 0;
  return declinedNote + card(isReassign ? `Change supplier for request #${o.id}` : `Get ${esc(a.part.id)}`, `<p class="lead">${esc(a.part.name)} · $${a.part.price.toLocaleString()} per part</p>
    ${isReassign ? '<p class="muted">Choose another supplier. The request will move with the selected quantity until this job is closed.</p>' : ''}
    <form id="${isReassign ? 'reassignForm' : 'partForm'}" novalidate onsubmit="${isReassign ? 'reassignPart()' : 'requestPart()'};return false">${errBox(isReassign ? 'reassignForm' : 'partForm')}
    <fieldset class="stock"><legend><strong>Supplier / stock location ${REQ}</strong></legend>${fe('stockloc')}${stockRows}</fieldset>
    <label for="qty">Quantity to order ${REQ}</label>${fe('qty')}
    <select id="qty" class="field block" onchange="keep(this)" ${selectedStock ? '' : 'disabled'}>
      <option value="">Choose a supplier first</option>
      ${quantityOptions.map(n => `<option value="${n}" ${String(drafts.qty) === String(n) ? 'selected' : ''}>${n} ${n === 1 ? 'part' : 'parts'}</option>`).join('')}</select>
    <div class="cost-summary" aria-live="polite"><span>Estimated total</span><strong>${selectedStock ? `$${selectedCost.toLocaleString()}` : 'Select a supplier'}</strong>
      <small>${selectedStock ? `${selectedQty || 0} × $${a.part.price.toLocaleString()} from ${esc(selectedStock.name)}` : 'The quantity is set to the supplier’s available count.'}</small></div>
    <div style="margin-top:12px">${btn(isReassign ? 'Save supplier change' : 'Request part reservation', isReassign ? 'reassignPart()' : 'requestPart()', 'primary block', !S.online)}</div>
    ${isReassign ? btn('Cancel supplier change', `reassigning['${esc(t.id)}']=false;delete drafts.stockloc;delete drafts.qty;render()`, 'link') : ''}</form>
    <details class="more"><summary>What the Parts agent may do alone</summary><p style="font-size:14px">One part at $${a.tier2_limit} or less from your own ${tm ? "plant's storeroom" : 'stock'} posts now (${lvChip('L3')} acts alone within set limits). Anything else, including another company's stock, is prepared for your ${tm ? 'supervisor' : 'manager'} to approve (${lvChip('L2')}). ${rec('Rec 1 · Controls enforced in the EIL')}</p>
      <p class="src">Source: ${esc(a.lineage.stock)}</p></details>`);
}
function selectPartSupplier(location) {
  const stockItem = evidence?.stock.find(s => s.location === location);
  if (!stockItem || stockItem.available < 1) return;
  // Choosing a supplier fills the quantity with that supplier's full available count.
  drafts.stockloc = location;
  drafts.qty = String(stockItem.available);
  render();
}
function stepClose(t) {
  const tm = t.kind === 'machine';
  const submitted = S.reports.find(r => r.truck === t.id);
  const savedUpdate = S.updates.find(u => u.truck === t.id);
  const updateDraft = updateDraftBy[t.id] ?? savedUpdate?.body ?? '';
  const updateOpen = !!updateOpenBy[t.id];
  const sq = squintBy[t.id], ck = checksBy[t.id] || {}, vf = verifiedBy[t.id] || {};
  const complete = sq && sq.steps.every((_, i) => ck[i]) && vf[3];
  return reportCard(t.id, true) + `
    <details class="more card"><summary>Share a tip for this ${tm ? 'alarm' : 'fault'} ${tierChip(1)}</summary>${tipSent ? '<p>Sent for review. Thanks.</p>' : `<form id="tipForm" novalidate onsubmit="sendTip();return false">
      ${errBox('tipForm')}
      <label for="tipText">What would help the next technician? ${REQ}</label>${fe('tipText')}
      <textarea id="tipText" rows="3" oninput="keep(this)">${dv('tipText')}</textarea>
      <label class="checkrow"><input type="checkbox" id="tipSafe" ${dc('tipSafe')} onchange="keep(this)"> <span>This tip follows the manufacturer procedure and safety rules ${REQ}</span></label>${fe('tipSafe')}
      <div style="margin-top:10px">${btn('Send for review', 'sendTip()', 'block', !S.online)}</div></form>`}</details>
    ${typeof plantFindingCard === 'function' ? plantFindingCard(t) : ''}
    ${btn((tm ? 'Draft production update ' : 'Draft customer update ') + tierChip(1), `toggleUpdateDraft('${esc(t.id)}')`, 'block', !S.online || !submitted, `aria-expanded="${updateOpen}"`)}
    ${!submitted ? '<p class="muted">Submit the service report first so the update can include the completed work.</p>' : ''}
    ${updateOpen ? `<section class="draft-update" aria-labelledby="updateDraftTitle"><h2 id="updateDraftTitle">${tm ? 'Production update draft' : 'Customer update draft'}</h2>
      <label for="customerUpdate">Suggested update</label>
      <textarea id="customerUpdate" rows="5" oninput="updateDraftBy['${esc(t.id)}']=this.value">${esc(updateDraft)}</textarea>
      <p class="muted">${savedUpdate ? `Last saved ${esc(fmtTime(savedUpdate.updated))}` : 'Edit the agent recommendation before sending.'}</p>
      <div class="row" style="margin-top:10px">${btn('Send', `sendUpdate('${esc(t.id)}')`, 'primary', !S.online)}
        ${btn('Delete Draft', `deleteUpdate('${esc(t.id)}')`, '', !S.online)}</div></section>` : ''}
    <div class="stepfoot">
      ${!complete ? btn('Go to Identify', "goStep('identify')", 'primary') : '<span></span>'}
      ${btn('Back to my jobs', "go('jobs')", '')}
    </div>`;
}
async function toggleUpdateDraft(truck) {
  updateOpenBy[truck] = !updateOpenBy[truck];
  if (updateOpenBy[truck] && updateDraftBy[truck] === undefined) {
    try {
      const r = await api('notify', {truck});
      updateDraftBy[truck] = r.draft;
    } catch (e) {
      updateOpenBy[truck] = false;
      if (e.status === 403) showActionDialog('Update not allowed', e.message);
      else toast(e.message);
      render();
      return;
    }
  }
  render();
}
async function sendUpdate(truck) {
  const body = (updateDraftBy[truck] ?? '').trim();
  if (!body) return toast('Write a customer update before sending.');
  try {
    await api('update/save', {truck, body});
    updateDraftBy[truck] = body; updateOpenBy[truck] = false;
    await refresh();
    const t = S.trucks.find(x => x.id === truck), m = t && t.kind === 'machine';
    toast(`${m ? 'Production' : 'Customer'} update sent.${t && jobProgress(t).done ? ' This job is complete.' : ''}`);
  } catch (e) {
    if (e.fields) toast(Object.values(e.fields)[0]);
    else if (e.status === 403) showActionDialog('Update not allowed', e.message);
    else toast(e.message);
  }
}
async function deleteUpdate(truck) {
  try {
    await api('update/delete', {truck});
    delete updateDraftBy[truck];
    updateOpenBy[truck] = false;
    await refresh();
    toast('Customer update draft deleted.');
  } catch (e) {
    if (e.status === 403) showActionDialog('Update not allowed', e.message);
    else toast(e.message);
  }
}
function jobWorkspace(t) {
  const k = jobStep(), lab = STEPS.find(x => x[0] === k)[1];
  const body = {safety: stepSafety, identify: stepIdentify, diagnose: stepDiagnose, parts: stepParts, close: stepClose}[k](t);
  return `${jobBar(t)}${stepNav(t)}
    <h1 id="heading" class="sr-only" tabindex="-1">Job workspace: ${esc(t.id)}</h1>
    <h2 id="stepHeading" class="stephead" tabindex="-1">${esc(lab)}</h2>
    <p class="stepagents">${STEP_AGENTS[k].map(agentTag).join(' ')} <span class="muted">help on this step · you decide</span></p>
    <div class="stepbody step-${k}">${body}</div>${agentRun(t)}${stepFoot(k)}`;
}
function reportCard(rt, fixed) {
  const sq = squintBy[rt], ck = checksBy[rt] || {}, vf = verifiedBy[rt] || {};
  const total = sq ? sq.steps.length : 0, done = sq ? sq.steps.filter((_, i) => ck[i]).length : 0;
  const parts = S.orders.filter(o => o.truck === rt && o.status === 'approved');
  const ra = S.trucks.find(x => x.id === rt);
  const submitted = S.reports.find(r => r.truck === rt);
  if (fixed && submitted) return card('Service report', `<p><span class="tag okc">Submitted</span></p><p>${esc(submitted.notes)}</p>
    <small class="muted">${submitted.minutes} min · part: ${esc(submitted.part_used === 'none' ? 'none' : submitted.part_used.split('#')[0])}</small>`);
  return card(fixed ? 'Service report' : '', `<form id="reportForm" novalidate onsubmit="submitReport();return false">
      ${errBox('reportForm')}
      <p class="muted" style="font-size:14px">Submit when the repair is finished. Fields marked ${REQ} are required.</p>
      ${fixed ? '' : `<label for="reportTruck">Job ${REQ}</label>
      <select id="reportTruck" class="field block" onchange="keep(this);render()"><option value="">Choose a job</option>
        ${S.trucks.map(t => `<option value="${esc(t.id)}" ${t.id === rt ? 'selected' : ''}>${esc(t.id)} · ${esc(t.telematics.fault)}</option>`).join('')}</select>`}
      ${rt ? `
      <div class="reqline"><span>Procedure steps ${REQ}</span><span id="stepsStatus" tabindex="-1" class="tag ${total && done === total ? 'okc' : ''}">${sq ? `${done} of ${total} done` : 'Not started'}</span></div>${fe('stepsStatus')}
      <div class="reqline"><span>AI photo check on step 4 ${REQ}</span><span id="photoStatus" tabindex="-1" class="tag ${vf[3] ? 'okc' : ''}">${vf[3] ? 'Passed' : 'Not run'}</span></div>${fe('photoStatus')}
      ${(!sq || done < total || !vf[3]) && !fixed ? `<p>${btn('Open the procedure for ' + esc(rt), `openJob('${esc(rt)}')`, 'link')}</p>` : ''}
      <label for="partUsed">Part used ${REQ}</label>${fe('partUsed')}
      <select id="partUsed" class="field block" onchange="keep(this)"><option value="">Choose</option>
        ${parts.map(o => `<option value="${esc(o.part)}#${o.id}" ${drafts.partUsed === `${o.part}#${o.id}` ? 'selected' : ''}>${esc(o.part)} × ${o.qty} (request #${o.id})</option>`).join('')}
        <option value="none" ${drafts.partUsed === 'none' ? 'selected' : ''}>No part used</option></select>
      <label for="laborMin">Labor time in minutes ${REQ}</label>${fe('laborMin')}
      <input id="laborMin" type="text" inputmode="numeric" value="${dv('laborMin')}" oninput="keep(this)">
      <label for="workNotes">Work performed ${REQ}</label>${fe('workNotes')}
      <textarea id="workNotes" rows="3" oninput="keep(this)">${dv('workNotes')}</textarea>
      <fieldset class="checks"><legend><strong>Before you close the job ${REQ}</strong></legend>
        ${closeChecks(ra).map(([k, lab]) => `<label class="checkrow"><input type="checkbox" id="${k}" ${dc(k)} onchange="keep(this)"> <span>${esc(lab)}</span></label>${fe(k)}`).join('')}
      </fieldset>
      <div style="margin-top:12px">${btn('Submit service report ' + tierChip(1), 'submitReport()', 'primary block', !S.online)}</div>` : ''}
      </form>`);
}

function renderTech() {
  const u = S.user;
  const tabs = {jobs: ['', 'My jobs'], squint: ['', 'Workspace'], report: ['', 'Report'], parts: ['', 'Parts'], requests: ['', 'Requests']};
  if (!tabs[view]) view = 'jobs';
  let h = '';
  if (view === 'jobs') {
    h += `<h1 id="heading" tabindex="-1">${greeting()}, ${esc(u.name.split(' ')[0])}</h1>
      <p class="muted">${S.trucks.length} open ${S.trucks.length === 1 ? 'job' : 'jobs'} for ${esc(u.org)} · opened by ${agentTag('triage')} from alarms and telematics</p>` +
      lockoutsTech() + `<h2 class="sect">Service jobs (${S.trucks.length})</h2>` + '<div class="joblist">' + S.trucks.map(t => card('', `<div class="job"><img src="${truckImg(t)}" alt=""><div>
        ${hzChip(t.telematics.hazard_level)}
        <strong>${esc(t.kind === 'machine' ? t.name : t.id)} · ${esc(t.telematics.fault)} ${esc(t.telematics.text)}</strong><br>
        <span class="muted">${esc(t.kind === 'machine' ? `${t.id} · ${t.site}` : t.model_name)}</span><br>
        <small>${t.kind === 'machine' ? `Alarm ${esc(t.telematics.platform_code)} from controller ${esc(t.telematics.device)} (OPC UA)` : `Reported by ${esc(t.telematics.platform)} telematics`}, ${esc(fmtTime(t.telematics.ts))}</small><br>
        </div></div>${progressStrip(t)}${typeof jobThreadNote === 'function' ? jobThreadNote(t) : ''}
        <div style="margin-top:12px">${btn(ico('arrowR') + `<span>${jobProgress(t).done ? 'View job' : 'Open job'}</span>`, `openJob('${esc(t.id)}')`, (jobProgress(t).done ? '' : 'primary ') + 'block')}</div>`, `jobcard ${justDone === t.id ? 'justdone' : ''} hzl-${esc((t.telematics.hazard_level || 'none').toLowerCase())}`)).join('') + '</div>';
  }
  if (view === 'squint') {
    const t = curAsset();
    if (!t) {
      h += `<h1 id="heading" tabindex="-1">Job workspace</h1>
        <label for="truckSel">Job</label>
        <select id="truckSel" class="field block" onchange="openJob(this.value)"><option value="">Choose a job</option>
        ${S.trucks.map(x => `<option value="${esc(x.id)}">${esc(x.id)} · ${esc(x.telematics.fault)}</option>`).join('')}</select>
        <p class="muted" style="margin-top:12px">Pick a job to start.</p>`;
    } else h += jobWorkspace(t);
  }
  if (view === 'parts') {
    const requestStatus = o => ({
      draft: ['Draft request · waiting approval', 'pending'],
      approved: ['Approved · reservation complete', 'okc'],
      rejected: ['Not approved · request declined', '']
    })[o.status];
    h += `<h1 id="heading" tabindex="-1">My parts requests</h1>` + (S.orders.length ? S.orders.map(o => {
      const [label, cls] = requestStatus(o);
      return card('', `<div class="request-head"><strong>Request #${o.id} · ${esc(o.truck)}</strong>${tierChip(o.tier)}</div>
        <p class="request-part">${esc(o.part)} ${esc(o.part_name)} × ${o.qty}</p>
        <p class="muted">From ${esc(o.location_name)}</p>
        <span class="tag ${cls}">${label}</span>
        <p class="request-time"><strong>${o.status === 'draft' ? 'Submitted' : o.status === 'approved' ? 'Approved' : 'Decision'}</strong>
          ${esc(fmtTime(o.status_at))} UTC</p>
        <p class="muted">${esc(o.tier_reason)}${o.approved_by ? ` · ${esc(o.approved_by)}` : ''}</p>
        ${o.reason ? `<p>Reason: ${esc(o.reason)}</p>` : ''}`);
    }).join('') : card('', `<p>No requests yet.</p>${btn('Go to my jobs', "go('jobs')", 'primary')}`));
    const mine = S.tips.filter(x => x.author === u.name);
    if (mine.length) h += `<h2 style="margin-top:20px">My tips</h2>` + mine.map(x => card('', `<p>${esc(x.body)}</p><span class="tag">${x.status === 'pending' ? 'Waiting for review' : esc(x.status)}</span>`)).join('');
  }
  if (view === 'report') {
    const rt = drafts.reportTruck || selected || '';
    const sq = squintBy[rt], ck = checksBy[rt] || {}, vf = verifiedBy[rt] || {};
    const total = sq ? sq.steps.length : 0, done = sq ? sq.steps.filter((_, i) => ck[i]).length : 0;
    const parts = S.orders.filter(o => o.truck === rt && o.status === 'approved');
    const ra = S.trucks.find(x => x.id === rt);
    h += `<h1 id="heading" tabindex="-1">Service report</h1>` + reportCard(rt, false) +
      S.reports.map(r => card('', `<strong>${esc(r.truck)}</strong> <span class="tag">${esc(r.status)}</span>
        <p>${esc(r.notes)}</p><small class="muted">${r.minutes} min · part: ${esc(r.part_used === 'none' ? 'none' : r.part_used.split('#')[0])}</small>`)).join('');
  }
  if (view === 'requests') {
    h += `<h1 id="heading" tabindex="-1">Continuous improvement requests</h1>` + improvementRequestsPage(false);
  }
  setSurface('tech', u.brands === 'R' ? 'brand-R' : 'brand-T');
  $('app').innerHTML = `${acctBar(u)}<div class="techwrap"><div class="shell">
    ${!S.online ? hz('WARNING', 'Cloud unavailable.', 'Requests are paused; nothing is posted until service returns.', '', 'alert') : ''}
    ${toastEl()}<main>${h}</main></div>
    <nav class="tabbar" aria-label="Technician"><div class="inner">${['jobs', 'squint', 'report'].map(k => navBtn(k, tabs[k][1], view === k)).join('')}
      <details class="tabmore" ${['parts', 'requests'].includes(view) ? 'data-cur' : ''}><summary>${ico('list')}<span>More</span></summary>
        <div class="tabsheet">${['parts', 'requests'].map(k => navBtn(k, tabs[k][1], view === k)).join('')}</div></details></div></nav></div>`;
}

/* ================= MANAGER: dashboard ================= */
async function approveOrder(id) {
  const tech = drafts['tech' + id] || '';
  if (!showErrors('apf' + id, tech ? [] : [['tech' + id, 'Choose a certified technician to assign.']])) return;
  try { await api('approve', {id, tech}); await refresh(); toast('Approved. Stock reserved, technician assigned and event published.'); }
  catch (e) { serverErrors('apf' + id, e); }
}
async function declineOrder(id) {
  const reason = (drafts['reason' + id] || '').trim();
  if (!showErrors('apf' + id, reason.length >= 10 ? [] : [['reason' + id, 'Give the technician a reason (at least 10 characters).']])) return;
  try { await api('reject', {id, reason}); delete drafts['dec' + id]; await refresh(); toast('Request declined. The technician sees your reason.'); }
  catch (e) { serverErrors('apf' + id, e); }
}
function decisionBlock(o) {
  if (o.epoch !== S.epoch) return hz('CAUTION', 'Made before the outage.', 'Revalidate stock first.') +
    btn('Revalidate', `act('revalidate',{id:${o.id}},'Request revalidated. You can approve it now.')`, 'primary', !S.online);
  const opts = o.suggested.map((t, i) => `<option value="${esc(t.id)}" ${drafts['tech' + o.id] === t.id ? 'selected' : ''}>${esc(t.name)}${i === 0 ? ' (best match)' : ''} · ${t.part_on_van ? 'has part on van · ' : ''}${t.miles} mi · certified to ${esc(t.expiry)}</option>`).join('');
  return `<form id="apf${o.id}" novalidate onsubmit="approveOrder(${o.id});return false">${errBox('apf' + o.id)}
    <label for="tech${o.id}">Assign technician ${REQ}</label>${fe('tech' + o.id)}
    <select id="tech${o.id}" class="field block" onchange="keep(this)"><option value="">Choose a technician</option>${opts}</select>
    ${o.excluded.length ? `<p class="muted" style="font-size:13px;margin-top:6px">Not suggested: ${o.excluded.map(x => `${esc(x.name)} (${esc(x.reason)})`).join('; ')}</p>` : ''}
    <div class="decide-row">${btn(ico('check') + '<span>Approve and assign</span>', `approveOrder(${o.id})`, 'primary', !S.online || !o.suggested.length)}
      ${btn(ico('xcircle') + '<span>Decline</span>', `drafts['dec${o.id}']=!drafts['dec${o.id}'];render();setTimeout(()=>{const r=$('reason${o.id}');if(r)r.focus()},0)`, 'decline', !S.online, `aria-expanded="${!!drafts['dec' + o.id]}"`)}</div>
    ${drafts['dec' + o.id] ? `<div class="declinebox"><label for="reason${o.id}">Why are you declining? The technician sees this. ${REQ}</label>${fe('reason' + o.id)}
      <textarea id="reason${o.id}" rows="2" oninput="keep(this)" placeholder="Use the pump on van 14 instead; it is closer">${dv('reason' + o.id)}</textarea>
      <div class="decide-row">${btn('Decline request', `declineOrder(${o.id})`, 'decline', !S.online)}${btn('Cancel', `drafts['dec${o.id}']=false;render()`)}</div>
      <p class="muted" style="font-size:13px;margin:6px 0 0">Nothing is reserved. The job shows "Declined" to the technician with your reason.</p></div>` : ''}</form>`;
}
const openOrder = {};
function orderCard(o) {
  const head = `<span class="oc-title"><strong>#${o.id} · ${esc(o.truck)}</strong> · ${esc(o.part)} × ${o.qty}</span>
    <span class="oc-meta">${tierChip(o.tier)} <span class="tag ${o.status === 'approved' ? 'okc' : ''}">${esc({draft: 'Needs decision', approved: 'Approved', rejected: 'Declined'}[o.status])}</span></span>`;
  const detail = `<p style="margin:8px 0 4px">${esc(o.part_name)} · requested by ${esc(o.owner_name)}, ${esc(fmtTime(o.created))}</p>
    <p class="muted" style="font-size:14px;margin:0 0 8px">From ${esc(o.location_name)} (${o.available} available now). ${o.tier === 2 ? 'No approval needed' : 'Why this needs you'}: ${esc(o.tier_reason)}</p>`;
  if (o.status === 'draft') {
    const open = openOrder[o.id] ?? (S.orders.find(x => x.status === 'draft') === o);   // first pending opens by default
    return `<details class="ordercard pending" ${open ? 'open' : ''} ontoggle="openOrder[${o.id}]=this.open">
      <summary>${head}<span class="oc-cta">Review</span></summary>${rec('Rec 1 · No one approves their own request')}${detail}${o.owner === S.user.id
        ? hz('NOTICE', 'You made this request.', 'Another manager must approve it (four-eyes rule). You can still decline it.') + decisionBlock(o).replace(/<button[^>]*approveOrder[\s\S]*?<\/button>/, '')
        : decisionBlock(o)}</details>`;
  }
  return `<details class="ordercard" ${openOrder[o.id] ? 'open' : ''} ontoggle="openOrder[${o.id}]=this.open"><summary>${head}</summary>${detail}
    <p>${o.status === 'approved' ? `Assigned to <strong>${esc(o.assigned_name)}</strong> · ${esc(o.approved_by)}.` : `Declined: ${esc(o.reason)}`}</p></details>`;
}
function managerToday(pendingTips, pendingRequests, plant) {
  const waits = [
    [pendingTips.length, plant ? 'Plant tips to review before they are shared' : 'Field tips to review before they are shared', 'tips'],
    [pendingRequests.length, 'Improvement requests to answer', 'requests'],
    [(S.incidents || []).filter(r => r.status === 'inspected' && r.result === 'ok').length, 'Safety lockouts inspected and waiting for you to clear', 'fleet']];
  const open = S.trucks.filter(t => t.telematics);
  const jobs = table([plant ? 'Machine' : 'Truck', 'Fault', 'Where', 'Status', 'Reported'], open.map(t => [
    raw(`<strong class="mono">${esc(t.id)}</strong><br><small class="muted">${nbIds(esc(t.model_name || t.model))}</small>`),
    raw(`${hzChip(t.telematics.hazard_level)} <span class="mono">${esc(t.telematics.fault)}</span> ${esc(t.telematics.text)}`),
    t.site, t.status, fmtTime(t.telematics.ts)]), 'Open jobs');
  return `<div class="split jobsfirst">
    ${card(`Open ${plant ? 'machine' : 'service'} jobs (${open.length})`, open.length ? jobs : '<p class="muted">No open jobs.</p>')}
    ${card('Waiting on you', `<ul class="todo">${waits.map(([n, l, v]) => `<li><span class="todo-n mono ${n ? 'on' : ''}">${n}</span><span>${l}</span>${n ? btn('Open', `go('${v}')`, 'small') : '<span class="muted">Clear</span>'}</li>`).join('')}</ul>`)}
</div>`;
}
/* Fleet: brand-coded truck cards, lockouts, then parts grouped by part number */
function fleetPage(plant) {
  const trucks = S.trucks || [], inc = S.incidents || [];
  const locked = id => inc.some(r => r.truck === id && r.status !== 'cleared');
  const state = t => locked(t.id) ? ['bad', 'Locked out'] : t.telematics ? ['warn', 'Fault open'] : ['ok', 'In service'];
  const nT = trucks.filter(t => t.brand === 'T').length, nR = trucks.filter(t => t.brand === 'R').length;
  const nFault = trucks.filter(t => t.telematics).length, nLock = trucks.filter(t => locked(t.id)).length;
  const tile = (cls, icon, n, label) => `<div class="ftile ${cls}"><span class="ftico" aria-hidden="true">${ico(icon)}</span><div><b class="mono">${n}</b><span>${label}</span></div></div>`;
  const kpis = `<div class="ftiles">${tile('all', plant ? 'factory' : 'truck', trucks.length, plant ? 'Machines' : 'Trucks in your region')}
    ${plant ? '' : tile('t', 'truck', nT, 'Toyota') + tile('r', 'truck', nR, 'Raymond')}
    ${tile('warn', 'wrench', nFault, 'With an open fault')}${tile('bad', 'lock', nLock, 'Locked out')}</div>`;
  const cards = `<div class="fgrid">${trucks.map(t => {
    const [c, label] = state(t), tm = t.telematics;
    return `<article class="fcard brand-${esc(t.brand || 'X')} st-${c}">
      <div class="fc-img"><img src="${truckImg(t)}" alt="" loading="lazy"><span class="fc-id mono">${esc(t.id)}</span></div>
      <div class="fc-body">
        <div class="fc-top">${t.brand ? brandTag(t.brand) : ''}<span class="chip ${c}">${label}</span></div>
        <h3>${esc(t.model_name || t.name || t.model || '')}</h3>
        <p class="fc-meta">${[t.model, t.org_name || t.dealer, t.site].filter(Boolean).map(esc).join(' · ')}</p>
        <p class="fc-hours">${ico('clock')}${t.hours === null || t.hours === undefined ? 'Hour meter not reported' : Number(t.hours).toLocaleString() + ' hours'}</p>
        ${tm ? `<div class="fc-fault">${hzChip(tm.hazard_level)}<span><b class="mono">${esc(tm.fault)}</b> ${esc(tm.text)}</span></div>
          <p class="fc-status">${esc(t.status || '')}</p>` : `<div class="fc-fault ok">${ico('check')}<span>No open faults</span></div>`}
      </div></article>`; }).join('')}</div>`;
  const parts = {};
  (S.positions || []).forEach(p => { (parts[p.part] ||= {name: p.part_name, rows: []}).rows.push(p); });
  const partsTbl = `<div class="plist">${Object.entries(parts).map(([pn, g]) => {
    const tot = g.rows.reduce((a, p) => a + (+p.available || 0), 0), res = g.rows.reduce((a, p) => a + (+p.reserved || 0), 0);
    return `<div class="prow"><div class="p-name"><b class="mono">${esc(pn)}</b><span>${esc(g.name)}</span></div>
      <div class="p-tot ${tot ? 'ok' : 'none'}"><b class="mono">${tot}</b><span>available${res ? ` · ${res} reserved` : ''}</span></div>
      <ul class="p-locs">${g.rows.map(p => `<li class="${+p.available ? 'has' : 'empty'}"><span>${esc(p.name)}</span><b class="mono">${p.available}</b>${+p.reserved ? `<small>${p.reserved} res.</small>` : ''}</li>`).join('')}</ul></div>`; }).join('')}</div>`;
  return kpis + lockoutsManager() + card(plant ? 'Machines' : `Trucks (${trucks.length})`, cards, 'fleetcard') + card('Parts by location', partsTbl);
}
function renderManager() {
  const u = S.user;
  const pending = S.orders.filter(o => o.status === 'draft');
  const pendingTips = S.tips.filter(x => x.status === 'pending');
  const pendingRequests = S.improvement_requests.filter(r => r.status === 'pending');
  const tabs = {overview: 'Today', fleet: 'Fleet', agents: 'Agents', pilots: 'Pilot review', briefings: 'Breakdown briefings', tips: 'Field tips', reports: 'Reports', requests: 'Requests'};
  const k = S.kpis, plant = !!u.plant;
  if (plant) { tabs.fleet = 'Machines'; tabs.units = 'Unit records'; tabs.changes = 'Change points'; }
  if (!tabs[view]) view = 'overview';
  let h = `<h1 id="heading" tabindex="-1">${tabs[view]}</h1>`;
  if (view === 'approvals') view = 'overview';
  if (view === 'overview') {
    const fr = (label, n, d, src) => `<div class="fillrow"><span class="fr-lab">${label}</span><span class="fr-val">${d ? `${n} of ${d}` : 'None yet'}</span>
      <span class="fr-bar" role="img" aria-label="${n} of ${d}"><span style="width:${d ? Math.round(100 * n / d) : 0}%"></span></span></div>`;
    const tot = k.tier2 + k.tier3;
    const decisions = pending.length + (S.connector_requests || []).length;
    h += `<p class="muted">${greeting()}, ${esc(u.name.split(' ')[0])}. ${plant ? 'Here are the machines your maintenance team looks after.' : 'Here is your region across both brands.'}</p>
      <div class="todaygrid">
        <div>${decisions ? card(`Needs your decision (${decisions})`, connectorApprovals() + pending.map(orderCard).join('')) : card('Needs your decision', `<p class="muted">${ico('check')} Nothing is waiting for you. New parts requests over the set limit show up here.</p>`)}
          ${S.orders.some(o => o.status !== 'draft') ? `<details class="more section"><summary><strong>Decided requests (${S.orders.filter(o => o.status !== 'draft').length})</strong></summary>${S.orders.filter(o => o.status !== 'draft').map(orderCard).join('')}</details>` : ''}</div>
        ${card('How the pilot is going', `<div class="fillrows">
          ${fr(plant ? 'Machine jobs with the right spare confirmed before work starts' : 'Jobs with the right part confirmed before the visit', k.confirmed, k.jobs)}
          ${fr(plant ? 'Reservations filled from a plant storeroom' : 'Reservations filled from a van or dealer, not the DC', k.local, k.approved)}
          <div class="fillrow"><span class="fr-lab">Who posted the reservations</span><span class="fr-val">${tot ? `${tot} total` : 'None yet'}</span>
            <span class="fr-bar" role="img" aria-label="${k.tier2} by the agent within limits, ${k.tier3} approved by you"><span style="width:${tot ? Math.round(100 * k.tier2 / tot) : 0}%"></span><span class="alt" style="width:${tot ? Math.round(100 * k.tier3 / tot) : 0}%"></span></span>
            <span class="fr-legend"><span><i></i>Agent, within limits (${k.tier2})</span><span><i class="alt"></i>Approved by you (${k.tier3})</span></span></div>
          ${fr(plant ? 'Reviewed tips shared across plants' : 'Reviewed field tips shared across dealers', k.tips_shared, k.tips_shared + k.tips_pending)}
          <p class="muted" style="font-size:13px;margin:0"><span class="dot ${S.online ? '' : 'off'}"></span> ${S.online ? 'Connected through the EIL' : 'Integration offline'}</p></div>`)}
      </div>
      ${managerToday(pendingTips, pendingRequests, plant)}`;
    if (!plant && typeof threadStrip === 'function' && S.thread && S.thread.approval && S.thread.approval.order && !S.thread.approval.l3)
      h = h.replace('<div class="todaygrid">', threadStrip('approval', 'Where your approval sits in the agent thread') + '<div class="todaygrid">');
  }
  if (view === 'tips') {
    h += `<p class="muted">${plant ? 'Tips maintenance technicians capture on the floor. Approved tips are linked to the alarm code and part family, so both plants see them.'
      : 'Tips technicians capture in the field. Approved tips are linked to the fault code and part family, so both brands see them at every dealer.'}</p>` +
      (pendingTips.length ? pendingTips.map(x => card('', `<p>${esc(x.body)}</p><small>${brandTag(x.brand)} ${esc(x.author)} · dealer ${esc(x.dealer)} · ${esc(x.fault)} / ${esc(x.family)}</small>
        <div class="row" style="margin-top:10px">${btn('Approve and share', `act('tip/review',{id:${x.id},approve:true},'Tip approved and shared across dealers.')`, 'primary', !S.online)}
        ${btn('Reject', `act('tip/review',{id:${x.id},approve:false},'Tip rejected.')`, '', !S.online)}</div>`)).join('') : card('', '<p class="muted">No tips waiting for review.</p>')) +
      card('Shared tips', table(['Tip', 'From', 'Fault', 'Reviewer'], S.tips.filter(x => x.status === 'approved').map(x => [x.body, `${x.author} (${BRAND[x.brand]}, ${x.dealer})`, x.fault, x.reviewer])));
  }
  if (view === 'fleet') h += fleetPage(plant);
  if (view === 'reports') h += card('Technician reports', table([plant ? 'Machine' : 'Truck', 'Technician', 'Work performed', 'Minutes', 'Part used', 'Status'], S.reports.map(r => [r.truck, r.owner, r.notes, r.minutes, r.part_used === 'none' ? 'None' : r.part_used.split('#')[0], r.status]))) +
    card(plant ? 'Production updates' : 'Customer updates', table([plant ? 'Machine' : 'Truck', 'Message', 'Sent'], S.updates.map(u => [u.truck, u.body, fmtTime(u.updated)])));
  if (view === 'requests') h += improvementRequestsPage(true);
  if (view === 'units') h += unitsPage();
  if (view === 'changes') h += changesPage();
  if (view === 'briefings') h += briefingsPage();
  if (view === 'agents') h += agentsTablePage();
  if (view === 'pilots') h += pilotsPage();
  setSurface('manager');
  const nb = n => n ? ` <span class="navbadge" aria-label="${n} waiting">${n}</span>` : '';
  $('app').innerHTML = `${acctBar(u)}<div class="dash">
    <nav class="sidenav" aria-label="Manager">
      ${navMore(tabs, ['overview', 'fleet', 'agents', 'pilots'], key => nb(key === 'overview' ? pending.length + (S.connector_requests || []).length : key === 'tips' ? pendingTips.length : key === 'requests' ? pendingRequests.length : 0))}</nav>
    <main>${!S.online ? hz('WARNING', 'Cloud unavailable.', 'Approvals are paused. Requests made before the outage must be revalidated.', '', 'alert') : ''}${toastEl()}${h}</main></div>`;
}

/* ================= CUSTOMER: self-service portal ================= */
function renderCustomer() {
  const u = S.user;
  const tabs = {fleet: 'My fleet', updates: 'Service updates', help: 'Help'};
  if (!tabs[view]) view = 'fleet';
  const stageOf = s => /reserved/.test(s) ? 3 : /requested/.test(s) ? 2 : 1;
  let h = '';
  if (view === 'fleet') {
    h += `<div class="hero"><h1 id="heading" tabindex="-1">${greeting()}, ${esc(u.name.split(' ')[0])}</h1>
      <p>${esc(u.org)} · ${S.trucks.length} ${S.trucks.length === 1 ? 'truck' : 'trucks'} with open service</p></div>
      <div class="grid">${S.trucks.map(t => {
        const st = stageOf(t.status);
        return card('', `<img class="truckimg" src="${truckImg(t)}" alt="">
          <h2 style="margin-top:12px">${BRAND[t.brand]} · ${esc(t.id)}</h2>
          <p class="muted">${esc(t.model_name)} · ${esc(t.site)} · ${Number(t.hours).toLocaleString()} hours</p>
          <p style="font-size:14px">Fault reported automatically by ${esc(t.telematics.platform)}, ${esc(fmtTime(t.telematics.ts))}</p>
          <p><strong>${esc(t.status)}</strong></p>
          <ol class="tracker" aria-label="Service progress, step ${st} of 4">${['Reported', 'Parts requested', 'Parts reserved', 'Repaired'].map((x, i) => `<li class="${i < st ? 'done' : ''}">${x}</li>`).join('')}</ol>`);
      }).join('')}</div>`;
  }
  if (view === 'updates') {
    h += `<h1 id="heading" tabindex="-1">Service updates</h1>` + (S.updates.length ? S.updates.map(u => card('', `
      <div class="row" style="justify-content:space-between"><strong>${esc(u.truck)}</strong><span class="muted" style="font-size:13px">${esc(fmtTime(u.updated))} UTC</span></div>
      <p>${esc(u.body)}</p>`)).join('') : card('', '<p class="muted">No updates yet. Your service team will post updates here.</p>'));
  }
  if (view === 'help') {
    h += `<h1 id="heading" tabindex="-1">Help</h1>` + card('', `<p>You see only the trucks your account is authorized for. Repair details stay with your service team; you see status and updates.</p>
      <p class="muted">Contact details are not part of this prototype.</p>`);
  }
  setSurface('customer');
  $('app').innerHTML = `${acctBar(u)}<nav class="portal-nav" aria-label="Customer portal"><div class="inner">
      ${Object.entries(tabs).map(([k, v]) => `<button type="button" class="tab" ${view === k ? 'aria-current="page"' : ''} onclick="go('${k}')">${ico(NAVICO[k] || 'list')}<span>${v}</span></button>`).join('')}</div></nav>
    <main class="portal">${toastEl()}${h}</main>`;
}

/* ================= ADMIN: operations console ================= */
let ppResult = null;
const FT = {}, filt = {};   // filterable tables: their rows/columns, and the filters people chose
const fmtTs = ts => (ts || '').replace('T', ' ').slice(0, 19);
function ftBody(name) {
  const {rows, cols, filters, search} = FT[name], f = filt[name] || {};
  const q = (f.q || '').trim().toLowerCase();
  let out = rows.filter(r => filters.every(([key]) => !f[key] || r[key] === f[key])
    && (!q || search.some(k => String(r[k] ?? '').toLowerCase().includes(q))));
  out = out.slice().sort((a, b) => (a.ts < b.ts ? 1 : a.ts > b.ts ? -1 : 0) * (f.sort === 'old' ? -1 : 1));
  return `<p class="muted ftcount" aria-live="polite">Showing ${out.length} of ${rows.length}, ${f.sort === 'old' ? 'oldest' : 'newest'} first</p>`
    + table(cols.map(c => c[0]), out.map(r => cols.map(c => c[1](r))));
}
function ftSet(name, key, value) { (filt[name] ||= {})[key] = value; $('ft-' + name).innerHTML = ftBody(name); }
function ftClear(name) { filt[name] = {}; render(); }
function ftable(name, rows, cols, filters = [], search = ['summary']) {
  FT[name] = {rows, cols, filters, search};
  const f = filt[name] || {};
  const sel = (key, label, values) => `<label class="fl">${esc(label)}<select class="field" onchange="ftSet('${name}','${key}',this.value)">
      <option value="">All</option>${values.map(v => `<option ${f[key] === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>`;
  return `<div class="filters" role="group" aria-label="Filter ${esc(name)}">
      <label class="fl">Search<input type="text" class="field" value="${esc(f.q || '')}" oninput="ftSet('${name}','q',this.value)" placeholder="Type to filter"></label>
      ${filters.map(([key, label]) => sel(key, label, [...new Set(rows.map(r => r[key]).filter(Boolean))].sort())).join('')}
      <label class="fl">Order<select class="field" onchange="ftSet('${name}','sort',this.value)">
        <option value="new" ${f.sort !== 'old' ? 'selected' : ''}>Newest first</option><option value="old" ${f.sort === 'old' ? 'selected' : ''}>Oldest first</option></select></label>
      ${btn('Clear filters', `ftClear('${name}')`, 'link')}</div>
    <div id="ft-${name}">${ftBody(name)}</div>`;
}
const sevTag = s => raw(`<span class="sev ${esc(s)}">${esc(s)}</span>`);
async function runPropagation() {
  try {
    ppResult = await api('eil/test', {});
    render();
    showActionDialog('Action was denied', ppResult.result.message);
  } catch (e) { showActionDialog('Test could not run', e.message); }
}
function propagationResult(result) {
  if (!result) return '';
  // Translate the API response into an action summary instead of exposing raw JSON to the person reviewing it.
  return card('Requested action and result', `<dl class="facts">
      <dt>Action requested</dt><dd>${esc(result.request.action)}</dd>
      <dt>Requested by</dt><dd>${esc(result.request.acting_for)}</dd>
      <dt>Resource</dt><dd>${esc(result.request.truck_name)}</dd>
      <dt>Agent identity</dt><dd><span class="mono">${esc(result.request.agent)}</span></dd>
      <dt>Permission result</dt><dd><span class="tag">Denied · HTTP ${result.result.status}</span></dd>
      <dt>Why</dt><dd>${esc(result.result.message)}</dd>
    </dl>`);
}
function renderAdmin() {
  const u = S.user;
  const nErr = S.alerts.filter(a => a.severity === 'error').length;
  const pendingRequests = S.improvement_requests.filter(r => r.status === 'pending');
  const tabs = {thread: 'Agent thread', eil: 'EIL', board: 'Onboarding', audit: 'Event log', integration: `EIL status${nErr ? ` <span class="navbadge" aria-label="${nErr} errors">${nErr}</span>` : ''}`, graph: 'Knowledge graph', sources: 'Data sources', security: 'Security', identity: 'Identity & access', requests: `Requests${pendingRequests.length ? ` (${pendingRequests.length})` : ''}`};
  if (!tabs[view]) view = 'thread';
  let h = `<h1 id="heading" tabindex="-1">${tabs[view].split(' <span')[0]}</h1>`;
  if (view === 'integration') {
    const errs = S.alerts.filter(a => a.severity === 'error').length;
    h += card(`Integration errors and alerts`, `${rec('Rec 1 · EIL monitoring')}
      <p class="muted" style="font-size:14px">${errs ? `<strong class="sevtxt">${errs} error${errs === 1 ? '' : 's'}</strong> · ` : ''}Refused writes, access denials, failed sign-ins and quarantined records, newest first.</p>
      ${S.alerts.length ? ftable('alerts', S.alerts, [
        ['Time (UTC)', r => fmtTs(r.ts)], ['Severity', r => sevTag(r.severity)], ['Type', r => r.kind], ['Source', r => r.source], ['Detail', r => r.message]],
        [['severity', 'Severity'], ['kind', 'Type']], ['message', 'source', 'kind']) : '<p>No errors or alerts.</p>'}`, 'alerts') + `<div class="grid">
      ${card('', `${kico('link', 'c1')}<div class="muted">ERP routing</div><div class="metric" style="font-size:18px">Toyota ${esc(ERP_SHORT[S.routing.TMH])}</div><p class="mono">contract: api/v1 (unchanged)</p>${btn('Open routing', "go('eil')", 'primary')}`, 'kpi')}
      ${card('', `${kico('plug', 'c2')}<div class="muted">Cloud availability</div><div class="metric"><span class="dot ${S.online ? '' : 'off'}"></span>${S.online ? 'Online' : 'Offline'}</div><p>Pending requests need revalidation after recovery.</p>${btn(S.online ? 'Simulate outage' : 'Restore service', "act('outage',{},'Availability changed.')", 'primary')}`, 'kpi')}
      ${card('', `${kico('send', 'c3')}<div class="muted">Reservation events</div><div class="metric">${S.events.length}</div><p class="mono">topic: parts.reserved</p>`, 'kpi')}</div>
      ${card('Data flow', `<div class="flow mono"><span class="box squint">Squint app</span>→<span class="box ours">Identity (Entra ID)</span>→<span class="box ours">Service Twin API v1</span>→<span class="box ours">EIL: knowledge graph and controls</span>→<span class="box ours">Adapter by company</span>→<span class="box">Toyota ${esc(ERP_SHORT[S.routing.TMH])} · Raymond ${esc(ERP_SHORT[S.routing.RAY])} · THD ${esc(ERP_SHORT[S.routing.THD])}</span></div>
        <div class="flow mono" style="margin-top:8px"><span class="box">Telematics: MyInsights, iWAREHOUSE</span>→<span class="box ours">Fault events into the graph</span></div>
        <p class="muted" style="margin-top:10px">Green outline: Squint today. Black outline: the TMHNA layer. Grey: systems of record.</p>`)}
      ${card('Inventory by location', table(['Part', 'Location', 'On hand', 'Reserved', 'Available', 'System of record'], S.positions.map(p => [`${p.part} ${p.part_name}`, p.name, p.on_hand, p.reserved, p.available, p.source])))}
      ${card('Telematics fault feed (normalized)', table(['Truck', 'Platform', 'Device', 'Platform code', 'TMHNA code', 'Received'], S.telematics.map(e => [e.truck, e.platform, e.device, e.platform_code, e.fault, fmtTime(e.ts)])))}`;
  }
  if (view === 'graph') {
    if (!adminGraph) { api('graph', {all: true}).then(g => { adminGraph = g; render(); }).catch(e => toast(e.message)); h += '<p>Loading the graph…</p>'; }
    else h += `${rec('Foundation · knowledge graph')}<p class="muted">Every record and relationship loaded from the source systems:
      ${adminGraph.nodes.length} records, ${adminGraph.edges.length} relationships. Turn groups on and off, drag circles to rearrange them, select a circle for details.</p>`
      + card('', kgMount('all', adminGraph, {expand: true, showRel: false, label: 'Full TMHNA knowledge graph'}));
  }
  if (view === 'thread') h += threadPage();
  if (view === 'eil') h += eilPage();
  if (view === 'sources') {
    const D = S.data;
    adminGraph = null;
    h += `${rec('Foundation · knowledge graph and master data')}<p class="muted">The knowledge graph is rebuilt from extracts of each system. In production these arrive through the
      integration tools TMHNA already runs; here they are files in <span class="mono">integration/sources</span>.</p>
      <div class="grid">
        ${card('', `${kico('nodes', 'c1')}<div class="muted">Graph nodes</div><div class="metric">${D.stats.nodes}</div>`, 'kpi')}
        ${card('', `${kico('link', 'c2')}<div class="muted">Relationships</div><div class="metric">${D.stats.edges}</div>`, 'kpi')}
        ${card('', `${kico('shieldalert', 'c4')}<div class="muted">Records quarantined</div><div class="metric">${D.stats.quarantined}</div><small>failed a data quality rule</small>`, 'kpi')}
        ${card('', `${kico('send', 'c3')}<div class="muted">Writes waiting to send</div><div class="metric">${D.outbox.length}</div><small>no live connections in the demo</small>`, 'kpi')}
      </div>
      <div class="row" style="margin-bottom:16px">${btn('Re-run extracts and rebuild graph', "act('rebuild',{},'Graph rebuilt from the source extracts.')", 'primary')}</div>
      ${card('Source systems', table(['System', 'Objects loaded (records)', 'Production connection', 'Refresh'],
        D.systems.map(s => [s.name, D.runs.filter(r => r.system === s.key).map(r => `${r.object} (${r.records})`).join('; ') || 'Sign-in only', s.prod, s.refresh])))}
      ${card('Quarantine', table(['System', 'Object', 'Rule failed', 'Record'], D.quarantine.map(q => [(D.systems.find(s => s.key === q.system) || {name: q.system}).name, q.object, q.rule, raw(`<span class="mono">${esc(q.record)}</span>`)])))}
      ${card('Outbox: writes to systems of record', D.outbox.length ? `<div class="filters"><label class="fl">System<select class="field" onchange="filt.outboxSys=this.value;render()">
          <option value="">All</option>${[...new Set(D.outbox.map(o => o.target.split(' · ')[0]))].map(v => `<option ${filt.outboxSys === v ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
          <label class="fl">Order<select class="field" onchange="filt.outboxOld=this.value==='old';render()"><option value="new">Newest first</option><option value="old" ${filt.outboxOld ? 'selected' : ''}>Oldest first</option></select></label></div>`
        + (filt.outboxOld ? D.outbox.slice().reverse() : D.outbox).filter(o => !filt.outboxSys || o.target.startsWith(filt.outboxSys)).map(o => `<details class="outbox"><summary><span class="muted">${esc(fmtTs(o.ts))}</span> · <strong>${esc(o.target)}</strong> · ${esc(o.operation)} · ${esc(o.ref)} <span class="tag">${esc(o.status)}</span></summary><pre class="mono">${esc(o.payload)}</pre></details>`).join('')
        : '<p class="muted">Nothing yet. Approving a parts request or a field tip queues the writes to SAP, the dealer system and Squint.</p>')}
      <div class="grid">
        ${card('Node types', table(['Type', 'Count'], D.node_types.map(x => [x.type, x.n])))}
        ${card('Relationship types', table(['Relationship', 'Count'], D.edge_types.map(x => [x.rel, x.n])))}
      </div>`;
  }
  if (view === 'requests') h += improvementRequestsPage(true);
  if (view === 'identity') {
    h += card('Directory (from Microsoft Entra ID)', table(['Name', 'Email', 'Role', 'Brands', 'Entra groups', 'Sign-in'], S.directory.map(d => [d.name, d.email, d.title, d.brands.split('').map(b => BRAND[b]).join(' + '), d.groups.join(', '), d.role === 'customer' ? 'Password + email code' : 'Password + authenticator'])))
      + card('Access policy', `<ul>
        <li>Workforce: password and authenticator code. Customers: password and email code.</li>
        <li>5 wrong passwords lock the account for 60 seconds. Sessions end after 30 minutes.</li>
        <li>The server checks brand, dealer or customer account on every request, not just the screen.</li>
        <li>Technicians draft, managers approve. Customers see status only.</li></ul>`)
      + card('Technician certifications (training records)', table(['Technician', 'Dealer', 'Certified on', 'Expires'], S.techs.map(t => [t.name, t.dealer, t.models, t.expiry])));
  }
  if (view === 'audit') {
    h += `${rec('Rec 1 · Controls in the EIL: person and agent in every log line')}<p class="muted">Every sign-in, request, approval, refusal, published event, telematics fault, outbox write and quarantined record in one log.</p>`
      + card('Event log', ftable('events', S.eventlog, [
        ['Time (UTC)', r => fmtTs(r.ts)], ['Type', r => r.type], ['Category', r => r.category], ['Person or source', r => r.who],
        ['Agent (machine ID)', r => r.agent || '-'], ['Detail', r => r.summary]],
        [['type', 'Type'], ['category', 'Category'], ['who', 'Person or source']], ['summary', 'who', 'category', 'type']));
  }
  if (view === 'board') h += boardPage();
  if (view === 'security') h += securityPage();
  setSurface('admin');
  $('app').innerHTML = `${acctBar(u)}<div class="dash">
    <nav class="sidenav" aria-label="Administrator">
      ${navMore(Object.fromEntries(Object.entries(tabs).map(([k, v]) => [k, v.split(' <span')[0]])), ['thread', 'eil', 'board', 'audit'], k => tabs[k].includes('<span') ? ' <span' + tabs[k].split(' <span')[1] : '')}</nav>
    <main>${toastEl()}${h}</main></div>`;
}

// IDs such as T-1042, P5-60972, 100-2345B or EC30-41042 must never wrap at their hyphen
const ID_RE = /[A-Za-z0-9]*\d[A-Za-z0-9]*(?:-[A-Za-z0-9]+)+|[A-Za-z]+-\d[A-Za-z0-9-]*/g;
function keepIdsTogether(root) {
  if (!root) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {acceptNode: n => n.parentElement.closest('svg,textarea,script,style,option,select,.nw,pre,code') || !/\d-|-\d/.test(n.data) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
  const nodes = []; let n; while ((n = w.nextNode())) nodes.push(n);
  for (const t of nodes) {
    const parts = t.data.split(ID_RE), ids = t.data.match(ID_RE);
    if (!ids) continue;
    const f = document.createDocumentFragment();
    parts.forEach((p, i) => { if (p) f.appendChild(document.createTextNode(p)); if (i < ids.length) { const s = document.createElement('span'); s.className = 'nw'; s.textContent = ids[i]; f.appendChild(s); } });
    t.replaceWith(f);
  }
}
function render() {
  if (!S) { renderLogin(); document.body.classList.toggle('hide-backend', !showBackend); renderPresenter(); if (typeof renderAsk === 'function') renderAsk(); return; }
  ({tech: renderTech, manager: renderManager, customer: renderCustomer, admin: renderAdmin, lead: renderLead, quality: renderQuality})[S.user.role]();
  document.body.classList.toggle('hide-backend', !showBackend);
  document.querySelectorAll('#app svg[id^="kgsvg-"]').forEach(s => kgDraw(s.id.slice(6)));
  keepIdsTogether(document.getElementById('app'));
  renderPresenter();
  if (typeof renderAsk === 'function') renderAsk();
}

