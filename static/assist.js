/* Ask Service Twin: a Claude-powered chat panel for every role. It keeps the conversation, looks things up through
   tools that only return what this person can see, names its sources, and can propose one action, which the person
   approves. It never changes anything by itself. */
const ASK = {open: false, wide: false, msgs: [], busy: false, sugg: [], live: false, provider: '', ctxKey: '', owner: ''};
// a conversation belongs to one signed-in person: signing in as someone else, signing out or resetting starts a new one
function askOwner() {
  const who = S && S.user ? S.user.email : '';
  if (ASK.owner === who) return;
  ASK.owner = who; ASK.msgs = []; ASK.sugg = []; ASK.ctxKey = ''; ASK.busy = false; ASK.seq = (ASK.seq || 0) + 1;
  ASK.open = false; document.body.classList.remove('askopen');
}

function askContext() {
  const c = {view};
  if (typeof callSel !== 'undefined' && callSel) c.call = callSel;
  if (S && S.user.role === 'quality' && view === 'inspection') c.call = 'QA-0331';
  if (typeof punitSel !== 'undefined' && punitSel) c.unit = punitSel;
  if (S && S.user.role === 'tech' && typeof selected !== 'undefined' && selected) c.truck = selected;
  return c;
}
async function askSuggest(force) {
  askOwner();
  const ctx = askContext(), key = JSON.stringify(ctx), seq = ASK.seq;
  if (key === ASK.ctxKey && !force) return;
  ASK.ctxKey = key;
  try { const r = await api('assistant/suggest', ctx); if (seq !== ASK.seq) return; ASK.sugg = r.suggestions; ASK.live = r.live; ASK.provider = r.provider || ''; } catch (e) { ASK.sugg = []; }
  renderAsk();
}
function toggleAsk(open) {
  ASK.open = open;
  document.body.classList.toggle('askopen', open);
  renderAsk();
  if (open) { askSuggest(); setTimeout(() => { const i = $('askIn'); if (i) i.focus(); }, 0); }
  else { const b = $('askBtn'); if (b) b.focus(); }
}
function askNew() { ASK.msgs = []; renderAsk(); const i = $('askIn'); if (i) i.focus(); }
const askHistory = () => ASK.msgs.filter(m => m.q || (m.a && m.a.by !== 'error')).map(m => m.q ? {role: 'user', text: m.q} : {role: 'assistant', text: m.a.answer});

async function askSend(q) {
  const inp = $('askIn');
  q = (q || (inp ? inp.value : '')).trim();
  if (!q || ASK.busy) return;
  askOwner();
  const history = askHistory(), seq = ASK.seq;
  ASK.msgs.push({q}); ASK.busy = true; if (inp) inp.value = ''; renderAsk(); askScroll();
  try {
    const a = await api('assistant', {q, history, ...askContext()});
    if (seq !== ASK.seq) return;   // the person changed while this answer was on its way: drop it
    a.shown = 0; ASK.msgs.push({a}); ASK.busy = false; renderAsk(); askReveal(ASK.msgs.length - 1);
  } catch (e) { if (seq !== ASK.seq) return; ASK.msgs.push({a: {answer: e.message, sources: [], by: 'error', shown: Infinity}}); ASK.busy = false; renderAsk(); }
  askScroll();
}
function askScroll() { const m = $('askMsgs'); if (m) m.scrollTop = m.scrollHeight; }
// reveal the answer a few words at a time, like a streamed reply (skipped when the person prefers reduced motion)
function askReveal(i) {
  const a = ASK.msgs[i].a, words = a.answer.split(/(\s+)/), seq = ASK.seq;
  if (matchMedia('(prefers-reduced-motion: reduce)').matches || words.length < 8) { a.shown = Infinity; renderAsk(); askScroll(); return; }
  let n = 0;
  const tick = () => {
    if (seq !== ASK.seq) return;
    n = Math.min(words.length, n + 6); a.shown = n;
    const el = document.getElementById('askA' + i);
    if (el) el.innerHTML = askMd(words.slice(0, n).join('')) + (n < words.length ? '<span class="caret" aria-hidden="true"></span>' : '');
    askScroll();
    if (n < words.length) setTimeout(tick, 28); else { a.shown = Infinity; renderAsk(); askScroll(); }
  };
  tick();
}
// a safe subset of Markdown: paragraphs, bullet and numbered lists, **bold**, `code`
function askMd(text) {
  const inline = s => nbIds(esc(s)).replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>').replace(/`([^`]+)`/g, '<code>$1</code>');
  const out = []; let list = null;
  for (const line of String(text).split('\n')) {
    const b = line.match(/^\s*[-*•]\s+(.*)$/), n = line.match(/^\s*\d+[.)]\s+(.*)$/), h = line.match(/^\s*#{1,4}\s+(.*)$/);
    if (b || n) {
      const tag = b ? 'ul' : 'ol';
      if (!list || list.tag !== tag) { if (list) out.push(`</${list.tag}>`); list = {tag}; out.push(`<${tag}>`); }
      out.push(`<li>${inline((b || n)[1])}</li>`); continue;
    }
    if (list) { out.push(`</${list.tag}>`); list = null; }
    if (h) out.push(`<p><strong>${inline(h[1])}</strong></p>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push(`</${list.tag}>`);
  return out.join('');
}
async function askApprove(i) {
  const a = ASK.msgs[i].a;
  try { await api('plant/action', {action: a.action.key}); a.actionDone = 'approved'; toast(`Approved: ${a.action.label}. Recorded under your name.`); }
  catch (e) { a.actionDone = 'failed'; toast(e.message); }
  renderAsk();
}
function askDecline(i) { ASK.msgs[i].a.actionDone = 'declined'; renderAsk(); }
function askKey(e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); askSend(); } }

function renderAsk() {
  askOwner();
  let root = $('askRoot');
  if (!S) { if (root) root.remove(); return; }
  if (!root) { root = document.createElement('div'); root.id = 'askRoot'; document.body.appendChild(root); }
  if (!ASK.open) { root.innerHTML = `<button type="button" id="askBtn" class="btn dark askbtn" onclick="toggleAsk(true)" aria-expanded="false">${ico('chat')}<span>Ask Service Twin</span></button>`; return; }
  const by = a => a.by === 'claude' ? `Answered by Claude${a.model ? ' · ' + esc(a.model) : ''}` : a.by === 'llm' ? `Answered by ${esc(a.model)} (not Claude)`
    : a.by === 'rules' ? 'Set answer from live data (no AI model connected)' : '';
  const keep = $('askIn') ? $('askIn').value : '';
  const badge = ASK.live ? `<span class="askbadge on ${ASK.provider === 'Claude' ? '' : 'alt'}">${ico('bot')}${esc(ASK.provider || 'AI')}</span>`
    : `<span class="askbadge" title="Set ANTHROPIC_API_KEY for Claude, or a free GROQ_API_KEY or GEMINI_API_KEY">Offline answers</span>`;
  root.innerHTML = `<section class="chat ${ASK.wide ? 'wide' : ''}" role="dialog" aria-label="Ask Service Twin" aria-modal="false">
    <header><span class="askmark" aria-hidden="true">${ico('chat')}</span><div class="asktitle" title="It sees what you can see in Service Twin, nothing more"><b>Ask Service Twin</b></div>${badge}
      <button type="button" class="btn small ghost" onclick="askNew()" title="Start a new conversation" ${ASK.msgs.length ? '' : 'disabled'}>New</button>
      <button type="button" class="btn small ghost askwide" onclick="ASK.wide=!ASK.wide;renderAsk()" aria-pressed="${ASK.wide}" aria-label="${ASK.wide ? 'Narrower' : 'Wider'} panel" title="${ASK.wide ? 'Narrower' : 'Wider'} panel">${ico(ASK.wide ? 'shrink' : 'expand')}</button>
      <button type="button" class="btn small ghost" onclick="toggleAsk(false)" aria-label="Close the assistant">${ico('x')}</button></header>
    <div class="msgs" id="askMsgs" aria-live="polite">${ASK.msgs.length ? '' : `<div class="askhello"><p><strong>Hi ${esc(S.user.name.split(' ')[0])}.</strong> Ask anything about your work here: the agent thread, jobs, parts, plant calls, approvals, the agents.</p>
        <p class="muted small">${ASK.live ? `${esc(ASK.provider || 'The model')} looks things up with your access only and names its sources.` : 'No AI model is connected here, so set questions are answered from live data.'} If it suggests an action, nothing happens until you approve it.</p></div>`}
      ${ASK.msgs.map((m, i) => m.q ? `<div class="q">${esc(m.q)}</div>` : `<div class="a ${m.a.by === 'error' ? 'err' : ''}">
        ${m.a.trace && m.a.trace.length ? `<p class="trace">${ico('search')}Looked up ${esc(m.a.trace.join(', '))}</p>` : ''}
        <div class="md" id="askA${i}">${m.a.shown === Infinity || m.a.shown === undefined ? askMd(m.a.answer) : ''}</div>
        ${m.a.shown === Infinity || m.a.shown === undefined ? `
        ${m.a.sources && m.a.sources.length ? `<p class="asksrc">${ico('db')}<span>Sources: ${esc(m.a.sources.join(' · '))}</span></p>` : ''}
        ${m.a.note ? `<p class="asksrc">${esc(m.a.note)}</p>` : ''}
        ${m.a.action ? `<div class="prop"><b>${esc(m.a.action.label)}</b><span class="muted small">${esc(m.a.action.detail)} Nothing happens until you approve.</span>
          ${m.a.actionDone ? `<p class="small strong ${m.a.actionDone === 'approved' ? 'run' : 'muted'}">${m.a.actionDone === 'approved' ? 'Approved and sent' : m.a.actionDone === 'declined' ? 'Not sent' : 'Could not send'}</p>`
            : `<div class="row gap">${btn('Approve and send', `askApprove(${i})`, 'dark small', !S.online)}${btn('Not now', `askDecline(${i})`, 'small')}</div>`}</div>` : ''}
        ${by(m.a) ? `<p class="by">${by(m.a)}</p>` : ''}` : ''}</div>`).join('')}
      ${ASK.busy ? `<div class="a thinking" role="status"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span>${ASK.live ? 'Thinking and looking things up…' : 'Looking it up…'}</div>` : ''}</div>
    ${ASK.sugg.length && !ASK.busy ? `<div class="sugg">${ASK.sugg.map(s => `<button type="button" onclick="askSend(${esc(JSON.stringify(s))})">${esc(s)}</button>`).join('')}</div>` : ''}
    <form class="in" onsubmit="askSend();return false"><label for="askIn" class="sr-only">Your message</label>
      <textarea id="askIn" rows="1" placeholder="${ASK.msgs.length ? 'Ask a follow-up…' : 'Ask Service Twin…'}" onkeydown="askKey(event)" oninput="this.style.height='auto';this.style.height=Math.min(this.scrollHeight,120)+'px'" ${ASK.busy ? 'disabled' : ''}>${esc(keep)}</textarea>
      <button type="submit" class="btn dark asksend" aria-label="Send" ${ASK.busy ? 'disabled' : ''}>${ico('send')}</button></form>
    <p class="askfoot">Answers can be wrong. Check anything important in the source system.</p></section>`;
}
document.addEventListener('keydown', e => { if (e.key === 'Escape' && ASK.open) toggleAsk(false); });
