/* The agent thread (Rec 1 + Rec 2): one fault in the field, traced back to the plant step that built the truck.
   Each agent starts from what the one before it produced; a person decides at every hand-off; every read and write
   goes through the EIL. Shown to the technician (his part), the line lead (her part) and the integration administrator (all of it). */
const HOP_ICON = {triage: 'pulse', companion: 'chat', parts: 'box', approval: 'shield', finding: 'user', trace: 'link', decision: 'user', paintcheck: 'eye', loop: 'refresh'};
const HOP_SHORT = {triage: 'Fault Triage', companion: 'Service Companion', parts: 'Parts agent', approval: 'Dana approves', finding: 'Marcus tells the plant',
  trace: 'Build Trace', decision: 'Rosa decides', paintcheck: 'Paint check', loop: 'Back to the field'};
const HOP_WORD = {done: 'Done', now: 'Next', waiting: 'Waiting', skipped: 'Not needed'};
const thr = () => (S && S.thread) || null;

/* compact strip: where this screen sits in the thread */
function threadStrip(here, title = '') {
  const T = thr(); if (!T) return '';
  const i = T.hops.findIndex(h => h.key === here);
  return `<section class="tstripcard" aria-label="The agent thread">
    <div class="ts-head"><strong>${title || 'The agent thread'}</strong><span class="muted">${i >= 0 ? `This screen is step ${i + 1} of ${T.total}` : `${T.done} of ${T.total} steps done`}</span>
      ${S.user.role !== 'admin' ? `<span class="muted ts-who">Morgan sees the whole thread under Agent thread</span>` : ''}</div>
    <ol class="tstrip" style="--n:${T.hops.length}">${T.hops.map((h, k) => `<li class="ts-${h.status} k-${h.kind} ${h.key === here ? 'here' : ''}" title="${esc(h.name)}: ${esc(HOP_WORD[h.status])}">
      <span class="ts-dot" aria-hidden="true">${h.status === 'done' ? ico('check') : h.status === 'skipped' ? ico('x') : ico(HOP_ICON[h.key])}</span>
      <span class="ts-name"><span class="sr-only">Step ${k + 1}, ${esc(HOP_WORD[h.status])}: </span>${esc(HOP_SHORT[h.key])}</span></li>`).join('')}</ol></section>`;
}

/* ---------- technician: tell the plant ---------- */
const AREA_OPTS = [['paint', 'Paint or finish on the frame'], ['weld', 'Frame welds'], ['mast', 'Mast welds or fit']];
function plantFindingCard(t) {
  const T = thr();
  if (!T || T.asset !== t.id || !T.link) return '';
  const L = T.link, f = T.finding, P = T.plant;
  const head = `<div class="pf-built">${ico('factory')}<div><strong>Built at Columbus Plant 5 as <span class="nw">${esc(L.serial)}</span></strong>
    <span>${nbIds(`${esc(t.id)} → equipment serial ${esc(L.equipment)} (SAP) → plant serial ${esc(L.serial)} (MES) · shipped to ${esc(L.ship_to)}`)}</span></div></div>`;
  if (!f) return `<section class="card pfcard">${threadStrip('finding', 'Your part of the agent thread')}
    <h2>${ico('link')} Tell the plant that built this truck ${lvChip('L1')}</h2>${head}
    <p class="muted">Saw something on the walk-around that the factory caused? ${agentTag('buildtrace')} takes it to the plant step that built that part and calls the line lead who owns it. You do not need to know who that is.</p>
    <form id="ffForm" novalidate onsubmit="sendFinding('${esc(t.id)}');return false">${errBox('ffForm')}
      <label for="ffArea">Where on the truck ${REQ}</label>${fe('ffArea')}
      <select id="ffArea" class="field block" onchange="keep(this)"><option value="">Choose</option>${AREA_OPTS.map(([k, l]) => `<option value="${k}" ${drafts.ffArea === k ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <label for="ffText">What you saw ${REQ}</label>${fe('ffText')}
      <textarea id="ffText" rows="3" oninput="keep(this)" placeholder="Top coat chipping in flakes along the overhead guard weld seam, both sides, about 40 mm. No rust yet.">${dv('ffText')}</textarea>
      <label class="checkrow"><input type="checkbox" id="ffPhoto" ${dc('ffPhoto')} onchange="keep(this)"> <span>Attach the photo from my walk-around ${REQ}</span></label>${fe('ffPhoto')}
      <div style="margin-top:10px">${btn(ico('send') + '<span>Send to the plant</span>', `sendFinding('${esc(t.id)}')`, 'primary block', !S.online)}</div></form></section>`;
  const tr = T.hops.find(h => h.key === 'trace');
  const plantSaid = P.decision === 'watch'
    ? `<li class="pf-ok">${ico('check')}<span><strong>${esc(P.decided_by)}</strong> had Paint check start watching every frame for this.</span></li>
       ${P.follow === 'decided' ? `<li class="pf-ok">${ico('check')}<span>Paint check then caught unit 61184 with thin paint (52 µm) before the oven. ${esc(P.follow_by)} sent it to touch-up. Your finding stopped the next one.</span></li>`
         : P.follow === 'open' ? `<li>${ico('eye')}<span>Paint check has already called the line lead about another unit.</span></li>` : ''}`
    : P.decision ? `<li>${ico('check')}<span>${esc(P.decided_by)} sent it to quality.</span></li>` : `<li>${ico('clock')}<span>Waiting for the line lead to decide.</span></li>`;
  return `<section class="card pfcard sent">${threadStrip('finding', 'Your part of the agent thread')}
    <h2>${ico('link')} Sent to the plant · <span class="nw">${esc(f.id)}</span></h2>${head}
    <p class="pf-quote">“${esc(f.detail)}”</p>
    <ul class="pf-steps"><li class="pf-ok">${ico('check')}<span>${agentTag('buildtrace')} ${nbIds(esc(tr.gave))}.</span></li>${plantSaid}</ul></section>`;
}
async function sendFinding(truck) {
  const d = {truck, area: ($('ffArea') || {}).value || '', text: (($('ffText') || {}).value || '').trim(), photo: !!($('ffPhoto') || {}).checked};
  try {
    const r = await api('finding', d);
    ['ffArea', 'ffText', 'ffPhoto'].forEach(k => delete drafts[k]);
    await refresh();
    toast(`Sent. Build Trace matched ${truck} to ${r.serial}${r.out ? ` and found ${r.out} readings out of spec` : ''}, then called the line lead.`);
  } catch (e) { if (e.fields) showErrors('ffForm', Object.entries(e.fields)); else toast(e.message); }
}
function jobThreadNote(t) {
  const T = thr();
  if (!T || T.asset !== t.id || !T.link) return '';
  const P = T.plant;
  const ap = T.approval && T.approval.status === 'draft' && !T.approval.l3 ? ' Your part request is waiting for the service manager.' : '';
  const txt = (!T.finding ? `Built at Plant 5 as ${T.link.serial}. Seen something the factory caused? Tell the plant at Close out.`
    : P.follow === 'decided' ? `Your finding ${T.finding.id} reached the plant: Paint check now watches for it and caught unit 61184.`
    : P.decision ? `Your finding ${T.finding.id} reached the plant: ${P.decision === 'watch' ? 'Paint check is watching for it.' : 'sent to quality.'}`
    : `Your finding ${T.finding.id} is with the Frame Paint line lead.`) + ap;
  return `<p class="jobthread">${ico('link')}<span>${nbIds(esc(txt))}</span></p>`;
}

/* ---------- line lead: the field finding call ---------- */
function fieldEvidence(c) {
  const e = c.evidence, st = e.step || {readings: []};
  return `<div class="ffbox"><div class="ff-who"><span class="avatar" aria-hidden="true">${esc(initials(e.reporter))}</span>
      <div><strong>${esc(e.reporter)}</strong><span>${esc(e.reporter_title)} · ${esc(e.truck)} at ${esc(e.site)}${e.hours ? ` · ${Number(e.hours).toLocaleString()} hours` : ''}</span></div>
      <span class="chip info">${esc(e.finding)}</span></div>
    <p class="pf-quote">“${esc(e.text)}”</p><p class="muted small">${esc(e.area)} · photo attached in Squint</p></div>
    <h2>How Build Trace found the build record</h2>
    <ol class="ffchain">${e.chain.map(([k, v, src]) => `<li><span class="muted small">${esc(k)}</span><b class="mono">${esc(v)}</b><small>${esc(src)}</small></li>`).join('')}</ol>
    <h2>${esc(st.name || '')} that day · ${esc(st.station || '')}, ${esc(typeof plantTime === 'function' ? plantTime(st.start) : st.start)}${st.shift ? `, shift ${esc(st.shift)}` : ''}</h2>
    ${table(['Reading', 'Value', 'Limit', ''], st.readings.map(r => [r.name, raw(`<span class="${r.out ? 'call strong' : ''}">${esc(r.value)} ${esc(r.unit)}</span>`), r.limit, raw(r.out ? '<span class="chip bad">Out of spec</span>' : '<span class="chip ok">In spec</span>')]))}
    <p class="muted small">Shipped to ${esc(e.ship_to)} as model ${esc(e.model)}. Build Trace read these through the EIL and wrote nothing.</p>`;
}
function becauseBanner(c) {
  const b = c.evidence && c.evidence.because;
  if (!b) return '';
  return `<div class="because">${ico('link')}<div><strong>Paint check is watching because of ${esc(b.finding)}</strong>
    <span>${esc(b.reporter)} found chipping on ${esc(b.truck)} (built here as ${esc(b.serial)}${b.then ? `; ${esc(b.then)} that day` : ''}). ${esc(b.decided_by)} started this watch.</span></div></div>`;
}

/* ---------- integration administrator: the whole thread ---------- */
let threadGraph = null, threadSig = '';
function threadGraphData() {
  const g = thr().graph, sig = g.nodes.length + ':' + g.edges.length;
  if (sig !== threadSig) { threadGraph = g; threadSig = sig; }
  return threadGraph;
}
function threadPage() {
  const T = thr();
  if (!T) return card('', '<p class="muted">The thread is not available.</p>');
  const agents = T.hops.filter(h => h.kind === 'agent'), people = T.hops.filter(h => h.kind === 'person');
  const tiles = `<div class="ftiles">
    <div class="ftile all"><span class="ftico" aria-hidden="true">${ico('nodes')}</span><div><b class="mono">${T.done}/${T.total}</b><span>Steps done</span></div></div>
    <div class="ftile t"><span class="ftico" aria-hidden="true">${ico('bot')}</span><div><b class="mono">${agents.length}</b><span>Agents, each starting from the last</span></div></div>
    <div class="ftile r"><span class="ftico" aria-hidden="true">${ico('user')}</span><div><b class="mono">${people.filter(h => h.status === 'done').length}/${people.length}</b><span>People who decided</span></div></div>
    <div class="ftile bad"><span class="ftico" aria-hidden="true">${ico('shield')}</span><div><b class="mono">0</b><span>Decisions made by an agent</span></div></div></div>`;
  const hop = (h, i) => `<li class="thop ts-${h.status} k-${h.kind}">
    <span class="th-rail" aria-hidden="true"><span class="th-dot">${h.status === 'done' ? ico('check') : h.status === 'skipped' ? ico('x') : ico(HOP_ICON[h.key])}</span></span>
    <article class="th-card">
      <header><span class="th-n mono">${i + 1}</span><h3>${esc(h.name)}</h3>
        ${h.level ? `<span class="lvpill lv-${esc(h.level)}">${esc(h.level)} · ${esc(LEVEL_WORD[h.level] || '')}</span>` : h.kind === 'person' ? `<span class="tag">${esc(h.who)}</span>` : ''}
        <span class="chip ${h.status === 'done' ? 'ok' : h.status === 'now' ? 'warn' : h.status === 'skipped' ? 'info' : ''}">${esc(HOP_WORD[h.status])}</span>
        ${h.ts ? `<span class="muted small th-ts">${esc(fmtTime(h.ts))}</span>` : ''}</header>
      <div class="th-io"><div><span class="th-lab">${ico('arrowR')}Started from</span><p>${nbIds(esc(h.took))}</p></div>
        <div><span class="th-lab">${ico('check')}${h.status === 'done' ? 'Produced' : 'Will produce'}</span><p>${nbIds(esc(h.gave))}</p></div></div>
      <p class="th-eil">${ico('plug')}<span>${nbIds(esc(h.eil))}</span></p></article></li>`;
  return `${rec('Rec 1 · Controls in the EIL')} ${rec('Rec 2 · Field to plant')}
    <p class="sub">One fault on a customer truck, followed all the way back to the plant step that built it. Each agent starts from what the one before it
      produced, a person decides at every hand-off, and every read and write goes through the EIL with the person's identity and the agent's ID.
      The thread fills in as Marcus and Rosa work.</p>
    ${tiles}${threadStrip('', 'The thread at a glance')}
    <div class="thgrid"><ol class="thlist">${T.hops.map(hop).join('')}</ol>
      <aside>${card('The thread as a knowledge graph', `<p class="muted small">It grows as each step happens. Drag the circles; select one to see where it came from.</p>
        ${kgMount('thread', threadGraphData(), {label: 'The agent thread as a knowledge graph', showRel: true, all: true})}`, 'thgraph')}
        ${card('Controls on this thread', `<ul class="thctl">
          <li>${ico('lock')}<span>Every write carries the person's token and the agent's ID. The only SAP write is the part reservation: by the Parts agent inside its L3 limits, or, over them, only after a manager approves with a fresh authenticator check.</span></li>
          <li>${ico('shield')}<span>Four eyes: no one approves their own request, and no agent approves anything.</span></li>
          <li>${ico('user')}<span>Agents call; people decide. Build Trace and Paint check are L1: they cannot change a station limit, a recipe or the line.</span></li>
          <li>${ico('link')}<span>The link from ${esc(T.asset)} to ${esc(T.link ? T.link.serial : '')} comes from SAP EQUI and the MES serial, matched in the knowledge graph, not typed by anyone.</span></li>
          <li>${ico('list')}<span>Each step is in the ${btn('Event log', "go('audit')", 'link')} with its hash chain.</span></li></ul>`)}</aside></div>`;
}
