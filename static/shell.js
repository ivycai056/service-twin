/* Service Twin application shell: surfaces, sign-in, environment banner and the presenter tools.
   Loaded after app.js. Functions declared here are used by app.js and units.js at render time. */

/* ---------- surfaces: one design system, three layouts (field app, operations console, customer portal) ---------- */
function setSurface(role, extra = '') {
  const b = document.body;
  b.dataset.theme = role === 'login' ? 'login' : 'app';
  b.dataset.role = role;
  b.className = extra + (typeof ASK !== 'undefined' && ASK.open ? ' askopen' : '');
}

function applyConfig() {
  const env = document.getElementById('envbadge');
  if (env) {
    env.innerHTML = CFG.env_label ? `<span class="env-full">${esc(CFG.env_label)}</span><span class="env-short">${esc(CFG.env_label.split(' · ')[0])}</span>` : '';
    env.hidden = !CFG.env_label || CFG.env === 'production';
    env.title = CFG.env === 'production' ? '' : `Integrations: ${CFG.integrations}. Sign-in: ${CFG.auth === 'entra' ? 'Microsoft Entra ID' : 'sandbox identity provider'}.`;
  }
  if (CFG.presenter && /(^|#)presenter$/.test(location.hash)) PRESENTER.on = PRESENTER.open = true;
}

/* ---------- sign-in ---------- */
let loginRealm = '';
const LOGIN_SLIDES = [
  {img: 'yard', caption: 'Toyota electric counterbalance trucks at the rail yard', pos: '60% center'},
  {img: 'aisle', caption: 'Toyota order picking in the warehouse aisle', pos: '58% center'},
  {img: 'weld', caption: 'Frame welding on the plant floor', pos: 'center 30%'},
  {img: 'agv', caption: 'Automated tuggers and pallet movers in the parts warehouse'},
  {img: 'raymond-pallet', caption: 'Raymond pallet truck on the dock'}];
let loginSlide = 0;
setInterval(() => {
  if (document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const slides = document.querySelectorAll('.sg-slide');
  if (!slides.length) return;
  loginSlide = (loginSlide + 1) % LOGIN_SLIDES.length;
  slides.forEach((el, i) => el.classList.toggle('on', i === loginSlide));
  document.querySelectorAll('.sg-dots i').forEach((el, i) => el.classList.toggle('on', i === loginSlide));
  const t = document.querySelector('.sg-text'); if (t) t.textContent = LOGIN_SLIDES[loginSlide].caption;
}, 6500);   // '', 'workforce' or 'customer': which door the person chose
function chooseRealm(r) {
  if (r === 'workforce' && CFG.auth === 'entra') { location.href = '/auth/login'; return; }
  loginRealm = r; L.error = ''; render(); const f = $('email'); if (f) f.focus();
}
function authNotice(code, kind = 'authenticator', approveJs = '', title = '') {
  const mail = kind === 'email';
  const act = approveJs || "($('otp')||{}).value='" + esc(String(code)) + "';ssoVerify()";
  const d = new Date(), hm = d.toLocaleTimeString([], {hour: 'numeric', minute: '2-digit'}).replace(/\s?[AP]M/i, '');
  return `<aside class="authnote phone" role="status" aria-label="${mail ? 'Phone: sign-in code email' : 'Phone: authenticator request'}">
    <div class="ph-bar"><span>${esc(hm)}</span><span class="ph-notch" aria-hidden="true"></span><span class="ph-sig" aria-hidden="true">${ico('signal')}</span></div>
    <div class="ph-clock" aria-hidden="true">${esc(hm)}</div><div class="ph-date" aria-hidden="true">${esc(d.toLocaleDateString([], {weekday: 'long', month: 'long', day: 'numeric'}))}</div>
    <div class="ph-note"><div class="an-app">${ico(mail ? 'send' : 'shield')}<span>${mail ? 'Mail' : 'Authenticator'}</span><small>now</small></div>
      <strong>${esc(title) || (mail ? 'Your Service Twin sign-in code' : 'Approve sign-in to Service Twin?')}</strong>
      <div class="an-code mono">${esc(String(code).slice(0, 3))} ${esc(String(code).slice(3))}</div>
      ${mail ? '' : `<div class="an-act">${btn('Deny', "toast('Denied on the phone. Nothing was approved.')", 'small')}${btn('Approve', act, 'primary small')}</div>`}</div>
    <small class="ph-foot">The person's own phone. Sandbox: with Microsoft Entra ID this arrives in Microsoft Authenticator.</small></aside>`;
}

const lastAccount = () => { try { return localStorage.getItem('st.lastAccount') || ''; } catch (e) { return ''; } };
const rememberAccount = email => { try { localStorage.setItem('st.lastAccount', email); } catch (e) {} };
const acctOptions = (sel, all = false) => `<option value="">Choose an account</option>
  <optgroup label="${all ? 'Demo path' : 'The agent thread, in order'}">${DEMO_ACCOUNTS.filter(a => a.main).map((a, i) => `<option value="${esc(a.email)}" ${sel === a.email ? 'selected' : ''}>${i + 1}. ${esc(a.name)} · ${esc(a.label.replace(/^\d · /, ''))}</option>`).join('')}</optgroup>
  ${all ? `<optgroup label="Other roles">${DEMO_ACCOUNTS.filter(a => !a.main).map(a => `<option value="${esc(a.email)}" ${sel === a.email ? 'selected' : ''}>${esc(a.name)} · ${esc(a.label)}</option>`).join('')}</optgroup>` : ''}`;
function useSaved() {
  const email = ($('savedAcct') || {}).value || '';
  if (!email) { L.error = 'Choose a saved account, or sign in with Microsoft.'; render(); return; }
  const a = DEMO_ACCOUNTS.find(x => x.email === email);
  loginRealm = a && a.role === 'customer' ? 'customer' : 'workforce'; L.saved = true; rememberAccount(email); ssoStart(email);
}
function presenterSignIn() { const e = ($('ptAcct') || {}).value; if (e) { rememberAccount(e); quickSignIn(e); } }
const acctButtons = list => list.map(a => `<button type="button" class="pt-acct ${S && S.user.email === a.email ? 'cur' : ''}" onclick="quickSignIn('${esc(a.email)}')">
  <span class="avatar role-${esc(a.role)}">${esc(initials(a.name || a.label))}</span><span><strong>${esc(a.name || '')}</strong><small>${esc(a.label)}</small></span></button>`).join('');
function renderLogin() {
  setSurface('login');
  const customer = (L.realm || loginRealm) === 'customer';
  const idpName = customer ? 'Customer and dealer sign-in' : 'Microsoft Entra ID · TMHNA';
  const who = L.step !== 'email' ? `<div class="who"><span class="avatar" aria-hidden="true">${esc(initials(L.name))}</span><span>${esc(L.email)}</span></div>` : '';
  let body = '';
  if (L.step === 'email' && !loginRealm) body = `
    <h1 id="heading" tabindex="-1">Sign in to Service Twin</h1>
    <p class="muted">Service, parts and plant quality for Toyota Material Handling and Raymond.</p>
    <button type="button" class="btn primary block mslogin" onclick="chooseRealm('workforce')">${msLogo()}<span>Sign in with Microsoft</span></button>
    <p class="hint">TMHNA employees and dealer technicians use their work account.</p>
    <div class="or"><span>Customer or fleet manager?</span></div>
    <button type="button" class="btn block" onclick="chooseRealm('customer')">${ico('truck')}<span>Sign in to the customer portal</span></button>
    ${DEMO_ACCOUNTS.length ? `<section class="saved" aria-labelledby="savedH"><h2 id="savedH">Saved accounts on this device</h2>
      <form onsubmit="useSaved();return false" novalidate><label for="savedAcct" class="sr-only">Saved account</label>
        <div class="savedrow"><select id="savedAcct" class="field">${acctOptions(lastAccount())}</select>
        <button class="btn primary" ${L.busy ? 'disabled' : ''}>Continue</button></div></form>
      <p class="hint">Pilot environment with sandbox accounts.${CFG.hosted ? ' Your changes are saved to your own workspace.' : ''}</p></section>` : ''}`;
  else if (L.step === 'email') body = `
    <h1 id="heading" tabindex="-1">${customer ? 'Customer portal' : 'Sign in'}</h1>
    <p class="muted">${customer ? 'Use the email your fleet account is registered to.' : 'Use your TMHNA or dealer work email.'}</p>
    <form onsubmit="ssoStart();return false" novalidate>
      <label for="email">Email</label>
      <input id="email" type="email" autocomplete="username" value="${esc(L.email)}" aria-describedby="err" placeholder="${customer ? 'name@yourcompany.com' : 'first.last@tmhna.com'}">
      <button class="btn primary block" ${L.busy ? 'disabled' : ''}>Next</button>
    </form>
    <p>${btn('Back', "loginRealm='';L.error='';render()", 'link')}</p>`;
  if (L.step === 'password') body = `
    ${who}<h1 id="heading" tabindex="-1">Enter password</h1>
    <form onsubmit="ssoPassword();return false" novalidate>
      <label for="password">Password</label>
      <input id="password" type="password" autocomplete="current-password" aria-describedby="err" value="${L.saved ? esc(DEMO_PASSWORD) : ''}">
      ${L.saved ? '<p class="hint">Filled from saved accounts on this device.</p>' : ''}
      <button class="btn primary block" ${L.busy ? 'disabled' : ''}>Sign in</button>
    </form>
    <p>${btn('Use a different account', 'ssoBack()', 'link')}</p>`;
  if (L.step === 'mfa') body = `
    ${who}<h1 id="heading" tabindex="-1">Verify it's you</h1>
    <p class="muted">${L.method === 'authenticator' ? 'Enter the 6-digit code from your Authenticator app.' : `We emailed a 6-digit code to ${esc(L.masked)}.`}</p>
    <form onsubmit="ssoVerify();return false" novalidate>
      <label for="otp">Verification code</label>
      <input id="otp" type="text" inputmode="numeric" autocomplete="one-time-code" maxlength="6" aria-describedby="err">
      <button class="btn primary block" ${L.busy ? 'disabled' : ''}>Verify</button>
    </form>
    <p>${btn('Start over', 'ssoBack()', 'link')}</p>`;
  const sl = LOGIN_SLIDES[loginSlide % LOGIN_SLIDES.length];
  $('app').innerHTML = `<div class="signin2">
    <div class="sg-bg" aria-hidden="true">${LOGIN_SLIDES.map((x, i) => `<div class="sg-slide ${i === loginSlide % LOGIN_SLIDES.length ? 'on' : ''}" style="background-image:url(assets/login/${x.img}.jpg);background-position:${x.pos || 'center'}"></div>`).join('')}
      <div class="sg-shade"></div></div>
    <main class="sg-center">
      <div class="sg-card">
        <div class="sg-stripe" aria-hidden="true"><i></i><i></i><i></i></div>
        <div class="sg-logos"><img class="tmh" src="assets/toyota-material-handling.png" alt="Toyota Material Handling"><span aria-hidden="true"></span><img class="ray" src="assets/raymond-white.png" alt="Raymond"></div>
        <div class="idp">
          ${loginRealm || L.step !== 'email' ? `<div class="realm">${esc(idpName)}</div>` : ''}
          ${body}
          ${staleVersion ? `<p class="err" role="alert">A newer version is available. Reload the page to update.</p>` : ''}
          <p id="err" class="err" role="alert">${esc(L.error)}</p>
        </div>
      </div>
      <div class="sg-caption" aria-hidden="true"><span class="sg-dots">${LOGIN_SLIDES.map((x, i) => `<i class="${i === loginSlide % LOGIN_SLIDES.length ? 'on' : ''}"></i>`).join('')}</span><span class="sg-text">${esc(sl.caption)}</span></div>
      <p class="sg-foot">${ico('lock')}Authorized users only. Activity is recorded for security and audit.</p>
    </main>
    ${L.step === 'mfa' && CFG.auth !== 'entra' ? authNotice(L.code, L.method === 'authenticator' ? 'authenticator' : 'email') : ''}
  </div>`;
}
const msLogo = () => `<svg class="ms" viewBox="0 0 21 21" aria-hidden="true"><path fill="#f25022" d="M1 1h9v9H1z"/><path fill="#7fba00" d="M11 1h9v9h-9z"/><path fill="#00a4ef" d="M1 11h9v9H1z"/><path fill="#ffb900" d="M11 11h9v9h-9z"/></svg>`;

// Entra ID returns here with a one-time code; swap it for a session
(async () => {
  const bad = location.search.match(/[?&]signin_error=(\w+)/);
  if (bad) {
    history.replaceState(null, '', location.pathname + location.hash);
    L.error = {norole: 'Your Microsoft account is signed in, but it has no Service Twin role yet. Ask your administrator to add you to a Service Twin group.',
      expired: 'The sign-in took too long. Try again.'}[bad[1]] || 'Sign-in with Microsoft did not complete. Try again.';
  }
  const m = location.search.match(/[?&]signin=([\w-]+)/);
  if (!m) return;
  history.replaceState(null, '', location.pathname + location.hash);
  try {
    const r = await api('sso/exchange', {code: m[1]});
    token = r.token; sessionStorage.setItem('st_token', token); await refresh();
  } catch (e) { L.error = e.message; render(); }
})();

/* ---------- presenter tools: pilot environments only, opened with Ctrl+Alt+P or #presenter ---------- */
addEventListener('keydown', e => {
  if (!CFG.presenter) return;
  if (e.ctrlKey && e.altKey && (e.key === 'p' || e.key === 'P' || e.code === 'KeyP')) {
    e.preventDefault(); PRESENTER.on = true; PRESENTER.open = !PRESENTER.open; renderPresenter();
  }
  if (e.key === 'Escape' && PRESENTER.open) { PRESENTER.open = false; renderPresenter(); }
});
addEventListener('hashchange', () => { applyConfig(); renderPresenter(); });

async function quickSignIn(email) {
  try {
    if (token) { try { await api('logout', {}); } catch (e) {} token = ''; sessionStorage.removeItem('st_token'); S = null; }
    const a = await api('sso/start', {email});
    const b = await api('sso/password', {flow: a.flow, password: DEMO_PASSWORD});
    const c = await api('sso/verify', {flow: a.flow, code: b.demo_code});
    token = c.token; sessionStorage.setItem('st_token', token);
    loginRealm = ''; view = ''; selected = ''; squint = null; evidence = null; checks = {}; verified = {}; secInfo = null;
    if (typeof U !== 'undefined') { U = null; unitSel = ''; }
    await refresh(); toast(`Signed in as ${S.user.name}.`);
  } catch (e) { toast(e.message); }
}
async function presenterAct(kind) {
  try {
    if (kind === 'line') { await lineAct('line/observe', {}, ''); }
    if (kind === 'mes') {
      const r = await api('units/advance', {unit: unitSel});
      toast(r.started.length ? 'MES event: ' + r.started.join(', ') + ' started.' : 'MES event recorded.');
      await loadUnits(true); UD = await api('units/detail', {unit: unitSel}); render();
    }
    if (kind === 'reset') { PRESENTER.confirmReset = false; await resetDemo(); loginRealm = ''; }
  } catch (e) { toast(e.message); }
  renderPresenter();
}
function recMapDialog() {
  document.getElementById('recMap')?.remove();
  const d = document.createElement('dialog'); d.id = 'recMap'; d.className = 'action-dialog wide';
  d.innerHTML = `<div class="row" style="justify-content:space-between"><h2 style="margin:0">Where each recommendation shows</h2>${btn('Close', "document.getElementById('recMap').close()")}</div>${capMap()}`;
  document.body.appendChild(d); d.addEventListener('close', () => d.remove()); d.showModal();
}
function renderPresenter() {
  let el = document.getElementById('presenter');
  if (!CFG.presenter || !PRESENTER.on) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement('aside'); el.id = 'presenter'; document.body.appendChild(el); }
  el.className = PRESENTER.open ? 'open' : '';
  el.setAttribute('aria-label', 'Presenter tools');
  if (!PRESENTER.open) { el.innerHTML = `<button type="button" class="pt-tab" onclick="PRESENTER.open=true;renderPresenter()" title="Presenter tools (Ctrl+Alt+P)">${ico('eye')}</button>`; return; }
  const role = S && S.user.role;
  const accounts = DEMO_ACCOUNTS.length ? `<label for="ptAcct" class="sr-only">Account</label><div class="savedrow"><select id="ptAcct" class="field">${acctOptions(S ? S.user.email : lastAccount(), true)}</select>${btn('Sign in', 'presenterSignIn()', 'primary small')}</div>` : '';
  const events = [];
  if (['lead', 'quality'].includes(role)) events.push(btn(ico('bell') + '<span>Plant: next agent call arrives</span>', 'plantNextCall()', 'block small'));
  if (role === 'lead' && view === 'checkpoint') events.push(btn(ico('camera') + '<span>Checkpoint: next unit arrives</span>', "cpNext()", 'block small'));
  if (role === 'lead' && view === 'line') events.push(btn(ico('eye') + '<span>Line Watch: next sensor event</span>', "presenterAct('line')", 'block small'));
  if ((role === 'quality' || role === 'admin') && typeof unitSel !== 'undefined' && unitSel && UD && UD.status !== 'shipped')
    events.push(btn(ico('play') + `<span>MES: next step for ${esc(unitSel)}</span>`, "presenterAct('mes')", 'block small'));
  el.innerHTML = `<div class="pt-head"><strong>Presenter tools</strong><span class="muted">${esc(CFG.env_label)}</span>
      <button type="button" class="btn small" onclick="PRESENTER.open=false;renderPresenter()" aria-label="Close presenter tools">${ico('x')}</button></div>
    <section><h3>Sign in as</h3><div class="pt-accts">${accounts || '<p class="muted">Loading accounts…</p>'}</div></section>
    <section><h3>Plant events</h3>${events.join('') || '<p class="muted">Open the line checkpoint or the Frame Paint line as Rosa, or a unit record as Teresa, to send the next event. In a plant these arrive from the MES and sensors.</p>'}</section>
    <section><h3>Recommendations</h3>
      <label class="checkrow"><input type="checkbox" ${PRESENTER.recs ? 'checked' : ''} onchange="PRESENTER.recs=this.checked;render()"> <span>Show recommendation labels on screens</span></label>
      <label class="checkrow"><input type="checkbox" ${showBackend ? 'checked' : ''} onchange="toggleBackend(this.checked)"> <span>Show the integration layer (data sources, lineage, administrator)</span></label>
      ${btn(ico('map') + '<span>Recommendation map</span>', 'recMapDialog()', 'block small')}</section>
    <section><h3>Environment</h3>
      ${PRESENTER.confirmReset ? `<p><strong>Reset all pilot data?</strong> Requests, tips, reports, unit records and sessions go back to the starting state.</p>
        <div class="row">${btn('Yes, reset', "presenterAct('reset')", 'danger small')}${btn('Cancel', 'PRESENTER.confirmReset=false;renderPresenter()', 'small')}</div>`
        : btn(ico('refresh') + '<span>Reset pilot data</span>', 'PRESENTER.confirmReset=true;renderPresenter()', 'block small')}
      <p class="muted pt-small">Password for sandbox accounts: <span class="mono">${esc(DEMO_PASSWORD)}</span></p></section>`;
}

/* ---------- start ---------- */
render();
api('config').then(r => { CFG = r; applyConfig(); render(); }).catch(() => {});
api('accounts').then(r => { DEMO_ACCOUNTS = r.accounts; if (!S) render(); }).catch(() => {});
api('version').then(r => { if (r.version !== APP_VERSION) { staleVersion = r.version; render(); } }).catch(() => {});
if (token) refresh().catch(() => endSession(''));

/* ---------- error monitoring (Sentry envelope API, no third-party script) ---------- */
const sentryCfg = () => {
  if (!CFG.sentry_dsn) return null;
  const u = new URL(CFG.sentry_dsn);
  return {url: `${u.protocol}//${u.host}/api${u.pathname}/envelope/?sentry_key=${u.username}&sentry_version=7`, dsn: CFG.sentry_dsn};
};
let sentrySent = 0;
function reportError(type, value, stack) {
  const s = sentryCfg();
  if (!s || sentrySent >= 20) return;   // at most 20 reports per page load
  sentrySent++;
  const id = crypto.randomUUID().replace(/-/g, ''), ts = new Date().toISOString();
  const frames = String(stack || '').split('\n').slice(0, 20).reverse().map(l => {
    const m = l.match(/(?:at )?(?:(.*?) \()?(?:https?:\/\/[^/]+)?\/?([^/():]+):(\d+):(\d+)\)?/);
    return m ? {function: m[1] || '?', filename: m[2], lineno: +m[3], colno: +m[4], in_app: true} : null;
  }).filter(Boolean);
  const event = {event_id: id, timestamp: ts, platform: 'javascript', level: 'error', environment: CFG.env, release: CFG.release,
    tags: {role: S && S.user ? S.user.role : 'signed-out', view: view || 'home'}, request: {url: location.origin + location.pathname},
    exception: {values: [{type, value: String(value).slice(0, 500), stacktrace: frames.length ? {frames} : undefined}]}};
  const body = JSON.stringify({event_id: id, sent_at: ts, dsn: s.dsn}) + '\n' + JSON.stringify({type: 'event'}) + '\n' + JSON.stringify(event);
  try { fetch(s.url, {method: 'POST', body, keepalive: true}).catch(() => {}); } catch (e) { /* monitoring never breaks the page */ }
}
addEventListener('error', e => reportError(e.error ? e.error.name : 'Error', e.message, e.error && e.error.stack));
addEventListener('unhandledrejection', e => reportError(e.reason && e.reason.name || 'UnhandledRejection', e.reason && e.reason.message || e.reason, e.reason && e.reason.stack));
