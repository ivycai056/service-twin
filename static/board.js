/* ================= Rec 1 · Onboarding: plug a new system into the EIL ================= */
let BD = null, bLoading = false, bError = '', bSel = '', bDisc = null, bMap = null, bBusy = '';
const CN_STEPS = [['discovered', 'Discover'], ['mapped', 'Mapping'], ['tested', 'Contract tests'], ['shadow', 'Shadow run'],
  ['awaiting approval', 'Go-live approval'], ['live', 'Live']];

async function loadBoard(force) {
  if ((BD && !force) || bLoading) return;
  bLoading = true; bError = '';
  try { BD = await api('board', {}); } catch (e) { bError = e.message; }
  bLoading = false; render();
}
const activeOb = () => BD && BD.onboarding.find(o => o.step !== 'rejected');
async function boardAct(path, data, msg, form) {
  bBusy = path; render();
  try {
    const r = await api(path, data);
    await loadBoard(true);
    if (path === 'board/map') bMap = r.mapping.map(x => ({...x}));
    if (msg) toast(msg);
    bBusy = ''; render();
    return r;
  } catch (e) { bBusy = ''; render(); if (form) serverErrors(form, e); else toast(e.message); }
}
const cnChip = s => {
  const m = {live: 'ok', sandbox: 'info', standby: '', draft: '', testing: 'warn', shadow: 'warn', 'awaiting approval': 'warn'};
  const l = {sandbox: 'Sandbox', standby: 'Standby (cutover)', live: 'Live', draft: 'Draft', testing: 'Testing', shadow: 'Shadow run', 'awaiting approval': 'Awaiting approval'};
  return `<span class="chip ${m[s] ?? ''}">${esc(l[s] || s)}</span>`;
};

function boardPage() {
  loadBoard();
  if (bError) return card('', hz('WARNING', 'The integration board did not load.', bError, btn('Try again', 'loadBoard(true)'), 'alert'));
  if (!BD) return unitSkeleton(8);
  const ob = activeOb();
  const domains = [...new Set(BD.connectors.map(x => x.domain))];
  const sel = BD.connectors.find(x => x.id === bSel);
  let h = `${rec('Rec 1 · Plug-and-play onboarding into the EIL')}
    <p class="muted" style="max-width:820px">Every system connects once, through one contract per business object. Experiences and agents call the
    contract, never the system behind it, so a new dealer system, an acquired business or the S/4HANA cutover is a change here, not in every app.</p>
    <div class="row" style="justify-content:space-between;margin:12px 0">
      <div class="row">${['live', 'sandbox', 'standby'].map(s => `<span class="muted">${cnChip(s)} ${BD.connectors.filter(x => x.status === s).length}</span>`).join('')}</div>
      ${ob && ob.step !== 'live' ? '' : btn(ico('plug') + '<span>Connect a new system</span>', "bSel='';document.getElementById('cnStart')?.scrollIntoView({behavior:'smooth'});drafts.cnOpen=1;render()", 'primary')}</div>`;
  h += `<div class="split boardsplit">${card(`Connected systems (${BD.connectors.length})`, `<div class="scroll"><table class="board"><thead><tr><th>System</th><th>Contract</th><th>Direction</th><th>Status</th><th>Records</th></tr></thead><tbody>
    ${domains.map(dm => `<tr class="grp"><th colspan="5" scope="rowgroup">${esc(dm)}</th></tr>` + BD.connectors.filter(x => x.domain === dm).map(x => `
      <tr class="${x.id === bSel ? 'sel' : ''}" onclick="bSel='${esc(x.id)}';render()" tabindex="0" onkeydown="if(event.key==='Enter'){bSel='${esc(x.id)}';render()}">
        <td><strong>${esc(x.name)}</strong><br><small class="muted">${esc(x.protocol)}</small></td><td>${esc(x.contract)}</td><td>${esc(x.direction)}</td>
        <td>${cnChip(x.status)}</td><td style="text-align:right">${x.records ? Number(x.records).toLocaleString() : '—'}</td></tr>`).join('')).join('')}
    </tbody></table></div>`)}
    ${sel ? card(esc(sel.name), `<dl class="facts">
      <dt>System</dt><dd>${esc(sel.system)}</dd><dt>How it connects</dt><dd>${esc(sel.protocol)}</dd><dt>Sign-in</dt><dd>${esc(sel.auth)}</dd>
      <dt>Contract</dt><dd>${esc(sel.contract)}</dd><dt>Direction</dt><dd>${esc(sel.direction)}</dd><dt>Owner</dt><dd>${esc(sel.owner)}</dd>
      <dt>Status</dt><dd>${cnChip(sel.status)} ${esc(sel.health || '')}</dd><dt>Last test</dt><dd>${esc(fmtTime(sel.last_test) || '—')}</dd>
      <dt>Notes</dt><dd>${esc(sel.notes || '')}</dd></dl>
      ${sel.id === 'sap-s4' || sel.id === 'sap-ecc' ? `<p class="muted">The ECC to S/4HANA switch is on ${btn('EIL connections', "go('eil')", 'link')}: the same request goes to either system.</p>` : ''}`)
      : card('How a new system is connected', `<ol class="howlist">
        <li><strong>Template</strong>: start from a tested connector for that kind of system.</li>
        <li><strong>Connection</strong>: the credential stays in Key Vault; new connections are read-only.</li>
        <li><strong>Mapping</strong>: the Mapping agent drafts field mapping to the TMHNA contract; a person approves it.</li>
        <li><strong>Contract tests</strong>: brand, model, serial and duplicate checks against SAP and the knowledge graph.</li>
        <li><strong>Shadow run</strong>: shows what would change, with nothing written.</li>
        <li><strong>Go-live</strong>: a named business owner, never the builder, approves.</li></ol>`)}</div>`;
  h += onboardingCard(ob);
  return h;
}

function cnStepper(step) {
  const i = CN_STEPS.findIndex(s => s[0] === step);
  return `<ol class="cnsteps" aria-label="Connection steps">${CN_STEPS.map(([k, l], n) => `<li class="${n < i ? 'done' : n === i ? 'cur' : ''}"><span>${n + 1}</span>${l}</li>`).join('')}</ol>`;
}

function onboardingCard(ob) {
  if (!ob) {
    if (!drafts.cnOpen) return '';
    const T = BD.templates;
    if (!drafts.cnTemplate) drafts.cnTemplate = 'dealer-dms';
    if (drafts.cnUrl === undefined) { drafts.cnUrl = BD.demo.base_url; drafts.cnCred = BD.demo.credential; drafts.cnScopes = ['read-assets', 'read-workorders']; }
    return card('Connect a new system', `<form id="cnStart" novalidate onsubmit="startConn();return false">${errBox('cnStart')}
      <fieldset class="tpl" id="cnTemplate" tabindex="-1"><legend>Template ${REQ}</legend>${fe('cnTemplate')}
      ${Object.entries(T).map(([k, t]) => `<label class="tplopt ${k !== 'dealer-dms' ? 'off' : ''}"><input type="radio" name="tpl" value="${k}" ${drafts.cnTemplate === k ? 'checked' : ''} ${k !== 'dealer-dms' ? 'disabled' : ''} onchange="drafts.cnTemplate=this.value">
        <span><strong>${esc(t.name)}</strong><small class="muted">${esc(t.protocol)} · ${esc(t.direction)} · contract ${esc(t.contract)}${k !== 'dealer-dms' ? ' · in use above' : ''}</small></span></label>`).join('')}</fieldset>
      <div class="split">
        <div><label for="cnSys">System</label><input id="cnSys" type="text" value="${esc(BD.demo.system)}" readonly>
          <label for="cnUrl">System address ${REQ}</label>${fe('cnUrl')}<input id="cnUrl" type="text" value="${dv('cnUrl')}" oninput="keep(this)"></div>
        <div><label for="cnCred">Credential (Key Vault reference) ${REQ}</label>${fe('cnCred')}<input id="cnCred" type="text" value="${dv('cnCred')}" oninput="keep(this)">
          <small class="muted">The secret never passes through this screen or the browser.</small>
          <fieldset id="cnScopes" tabindex="-1" style="margin-top:10px"><legend>May read ${REQ}</legend>${fe('cnScopes')}
          ${[['read-assets', 'Trucks and customers'], ['read-workorders', 'Open work orders'], ['write', 'Write back (not allowed for a new connection)']].map(([k, l]) =>
            `<label class="checkrow"><input type="checkbox" ${(drafts.cnScopes || []).includes(k) ? 'checked' : ''} onchange="drafts.cnScopes=(drafts.cnScopes||[]).filter(x=>x!=='${k}').concat(this.checked?['${k}']:[])"> <span>${l}</span></label>`).join('')}</fieldset></div></div>
      <div class="row" style="margin-top:12px">${btn(ico('plug') + '<span>Start connection</span>', 'startConn()', 'primary', !S.online || !!bBusy)}${btn('Cancel', 'drafts.cnOpen=0;render()')}</div></form>`, 'cnwizard');
  }
  const cfg = ob.config;
  let body = cnStepper(ob.step);
  if (ob.step === 'discovered' || ob.step === 'mapped') {
    if (!bDisc && !bBusy) { bBusy = 'disc'; api('board/discover', {id: ob.id}).then(r => { bDisc = r; bBusy = ''; render(); }).catch(e => { bBusy = ''; toast(e.message); }); }
    body += bDisc ? `<h3>What the system sends</h3><p class="muted">${bDisc.count} records · ${bDisc.fields.length} fields, read from ${esc(cfg.base_url)}</p>
      <div class="scroll"><table class="sample"><thead><tr>${bDisc.fields.map(f => `<th>${esc(f)}</th>`).join('')}</tr></thead><tbody>
      ${bDisc.sample.map(r => `<tr>${bDisc.fields.map(f => `<td>${esc(r[f])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>` : unitSkeleton(3);
  }
  if (ob.step === 'discovered') body += `<div class="row" style="margin-top:12px">${btn('Draft the mapping', `boardAct('board/map',{id:${ob.id}},'Mapping drafted. Check each row before approving.')`, 'primary', !!bBusy)}
    ${agentTag('mapping')}<small class="muted">Suggests; a person approves every field.</small></div>`;
  if (ob.step === 'mapped') {
    if (!bMap) bMap = ob.mapping.map(x => ({...x}));
    const src = ob.mapping_source || 'rules';
    body += `<h3 style="margin-top:16px">Map to the TMHNA asset contract (asset v1)</h3>
      <p class="srcbadge ${src.startsWith('live') ? 'live' : 'rules'}">${src.startsWith('live') ? 'Drafted by the Mapping agent (' + esc(src.split(':')[1] || 'model') + ')' : 'Drafted by name-matching rules (no model key in this environment)'}</p>
      <form id="cnMapF" novalidate onsubmit="return false">${errBox('cnMapF')}<div id="cnMap" tabindex="-1">${fe('cnMap')}</div>
      <div class="scroll"><table><thead><tr><th>TMHNA field</th><th>From source field</th><th>Confidence</th><th>Why</th></tr></thead><tbody>
      ${bMap.map((m, i) => `<tr><td>${esc(BD.labels[m.target])}${BD.required.includes(m.target) ? ' ' + REQ : ''}</td>
        <td><select class="field" aria-label="Source for ${esc(BD.labels[m.target])}" onchange="bMap[${i}].source=this.value;bMap[${i}].why='Set by a person';bMap[${i}].confidence=1;render()">
          <option value="">Not mapped</option>${bDisc ? bDisc.fields.map(f => `<option ${m.source === f ? 'selected' : ''}>${esc(f)}</option>`).join('') : ''}</select></td>
        <td>${m.source ? `<span class="chip ${m.confidence >= .9 ? 'ok' : m.confidence >= .6 ? 'warn' : 'bad'}">${Math.round(m.confidence * 100)}%</span>` : '—'}</td><td class="muted">${esc(m.why)}</td></tr>`).join('')}
      </tbody></table></div>
      <div class="row" style="margin-top:12px">${btn(ico('check') + '<span>Approve mapping and run contract tests</span>', `boardAct('board/test',{id:${ob.id},mapping:bMap},'Contract tests finished.','cnMapF')`, 'primary', !!bBusy)}</div></form>`;
  }
  if (['tested', 'shadow', 'awaiting approval', 'live'].includes(ob.step)) {
    const t = ob.tests;
    body += `<h3 style="margin-top:4px">Contract tests</h3><div class="testgrid"><ul class="checks">${t.checks.map(x => `<li class="${x.ok ? 'ok' : x.outcome === 'blocks' ? 'no' : 'held'}">${ico(x.ok ? 'check' : x.outcome === 'blocks' ? 'x' : 'shieldalert')}<span>${esc(x.name)}<small class="muted">${esc(x.detail)}</small></span></li>`).join('')}</ul>
      <div class="counts">${[['pass', 'Pass', 'ok'], ['warning', 'Load with warning', 'warn'], ['conflict', 'Conflict: a person decides', 'bad'], ['quarantine', 'Quarantined', 'bad']].map(([k, l, c]) =>
        `<div><strong>${t.counts[k]}</strong><span class="chip ${c}">${l}</span></div>`).join('')}</div></div>
      <details class="more"><summary>Every record (${t.total})</summary>${table(['Record', 'Serial', 'Result', 'Why'], t.records.map(p => [p.key, p.serial,
        raw(`<span class="chip ${p.level === 'pass' ? 'ok' : p.level === 'warning' ? 'warn' : 'bad'}">${esc(p.level)}</span>`), p.issues.join(' ') || 'All checks passed']))}</details>`;
  }
  if (ob.step === 'tested') body += `<div class="row" style="margin-top:12px">${btn(ico('eye') + '<span>Run in shadow mode</span>', `boardAct('board/shadow',{id:${ob.id}},'Shadow run finished. Nothing was written.')`, 'primary', !!bBusy)}
    ${btn('Change the mapping', `bMap=null;boardAct('board/map',{id:${ob.id}})`, '', !!bBusy)}</div>
    ${ob.decision_note ? hz('NOTICE', 'Sent back by the business owner', ob.decision_note) : ''}`;
  if (['shadow', 'awaiting approval', 'live'].includes(ob.step)) {
    const s = ob.shadow;
    body += `<h3 style="margin-top:16px">Shadow run</h3><div class="shadow">
      <div><strong>${s.would_add_trucks}</strong><span>trucks would join the knowledge graph</span></div>
      <div><strong>${s.would_add_customers.length}</strong><span>customers: ${esc(s.would_add_customers.join(', '))}</span></div>
      <div><strong>${s.held_back.length}</strong><span>records held back for a person</span></div>
      <div><strong>${s.writes_to_sap}</strong><span>writes to SAP</span></div></div>
      <p class="muted">New dealer in the graph: ${esc(s.would_add_dealer)}. Visible to: ${esc(s.visible_to)}.</p>`;
  }
  if (ob.step === 'shadow') {
    if (!drafts.cnApprover) drafts.cnApprover = (BD.approvers[0] || {}).id;
    body += `<form id="cnReq" novalidate onsubmit="return false">${errBox('cnReq')}<label for="cnApprover">Business owner who approves go-live ${REQ}</label>${fe('cnApprover')}
      <select id="cnApprover" class="field" onchange="keep(this)">${BD.approvers.map(a => `<option value="${esc(a.id)}" ${drafts.cnApprover === a.id ? 'selected' : ''}>${esc(a.name)}, ${esc(a.title)}</option>`).join('')}</select>
      <div class="row" style="margin-top:12px">${btn(ico('send') + '<span>Request go-live</span>', `boardAct('board/request',{id:${ob.id},approver:drafts.cnApprover},'Go-live request sent to the business owner.','cnReq')`, 'primary', !!bBusy)}</div></form>`;
  }
  if (ob.step === 'awaiting approval') body += hz('NOTICE', `Waiting for ${esc((BD.approvers.find(a => a.id === ob.approver) || {}).name || ob.approver)} to approve go-live.`,
    'The person who built a connection can never approve it. The owner sees the test results and the shadow run before deciding.');
  if (ob.step === 'live') body += hz('NOTICE', `Live. ${ob.shadow.would_add_trucks} trucks from ${esc(cfg.dealer_name)} are in the knowledge graph.`,
    `Approved by ${esc((BD.approvers.find(a => a.id === ob.decided_by) || {}).name || ob.decided_by)} on ${esc(fmtTime(ob.decided))}. Service managers for the region now see them in Fleet; nothing was written to SAP.`,
    `<div class="row" style="margin-top:8px">${btn('Open the knowledge graph', "go('graph')", 'small')}${btn('Data sources', "go('sources')", 'small')}</div>`);
  return card(`${esc(cfg.name)} <span class="muted" style="font-weight:400">· ${esc(cfg.system)}</span>`, body, 'cnwizard');
}
async function startConn() {
  const errs = [];
  if (!/^https:\/\//.test(drafts.cnUrl || '')) errs.push(['cnUrl', 'Enter the system address starting with https://']);
  if (!/^kv:\/\/[\w-]+\/[\w-]+$/.test(drafts.cnCred || '')) errs.push(['cnCred', 'Point to a Key Vault secret, for example kv://tmhna-eil/keystone-dms-reader.']);
  if ((drafts.cnScopes || []).includes('write')) errs.push(['cnScopes', 'New connections start read-only.']);
  if (!(drafts.cnScopes || []).length) errs.push(['cnScopes', 'Choose what the connection may read.']);
  if (!showErrors('cnStart', errs)) return;
  bDisc = null; bMap = null;
  await boardAct('board/start', {template: drafts.cnTemplate, base_url: drafts.cnUrl, credential: drafts.cnCred, scopes: drafts.cnScopes}, 'Connection started. Reading a sample from the system.', 'cnStart');
}

/* the business owner's decision (service manager) */
function connectorApprovals() {
  const list = S.connector_requests || [];
  if (!list.length) return '';
  return list.map(r => card(`New system connection: ${esc(r.name)}`, `<p class="muted">${esc(r.system)} · built by ${esc(r.built_by)} · read-only (${esc(r.scopes.join(', '))})</p>
    <div class="shadow"><div><strong>${r.shadow.would_add_trucks}</strong><span>trucks join your region</span></div>
      <div><strong>${r.shadow.would_add_customers.length}</strong><span>customers</span></div>
      <div><strong>${r.tests.conflict + r.tests.quarantine}</strong><span>records held back</span></div><div><strong>0</strong><span>writes to SAP</span></div></div>
    <ul class="checks">${r.checks.map(x => `<li class="${x.ok ? 'ok' : x.outcome === 'blocks' ? 'no' : 'held'}">${ico(x.ok ? 'check' : x.outcome === 'blocks' ? 'x' : 'shieldalert')}<span>${esc(x.name)}<small class="muted">${esc(x.detail)}</small></span></li>`).join('')}</ul>
    <form id="cnDec${r.id}" novalidate onsubmit="return false">${errBox('cnDec' + r.id)}
      <label for="cnNote">Note ${'(required to send back)'}</label>${fe('cnNote')}<input id="cnNote" type="text" value="${dv('cnNote')}" oninput="keep(this)">
      <div class="row" style="margin-top:10px">${btn(ico('check') + '<span>Approve go-live</span>', `decideConn(${r.id},true)`, 'primary', !S.online)}${btn('Send back', `decideConn(${r.id},false)`, '', !S.online)}</div></form>`, 'request-card pending')).join('');
}
async function decideConn(id, approve) {
  const note = (drafts.cnNote || '').trim();
  if (!approve && note.length < 10 && !showErrors('cnDec' + id, [['cnNote', 'Say why you are sending it back (at least 10 characters).']])) return;
  try { await api('board/decide', {id, approve, note}); delete drafts.cnNote; await refresh(); toast(approve ? 'Approved. The trucks are now in your Fleet view.' : 'Sent back to the integration team.'); }
  catch (e) { serverErrors('cnDec' + id, e); }
}
