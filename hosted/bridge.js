/* Hosted pilot: runs the same Service Twin Python service inside the page (Pyodide), so the hosted link needs no server.
   Every /api/ call from the front end goes to that service. Each viewer's workspace is saved to the artifact database
   under their own private path, so it is there when they come back. Live Cause Finder answers come from Claude through
   the viewer's own account. */
(() => {
  const PYODIDE = 'https://cdn.jsdelivr.net/pyodide/v0.27.2/full/';
  const realFetch = window.fetch.bind(window);
  let resolveReady, rejectReady;
  const ready = new Promise((a, b) => { resolveReady = a; rejectReady = b; });
  let py = null, dispatch = null, promptFor = null, setPreset = null, mapPromptFor = null, setMapPreset = null;
  let db = null, uid = null, sample = null, lastSaved = '', saveTimer = null, saving = false;

  const boot = document.createElement('div');
  boot.id = 'boot';
  boot.innerHTML = '<div class="boot-card"><strong>Starting Service Twin</strong><span id="bootmsg">Loading the application runtime…</span><div class="boot-bar"><i id="bootbar"></i></div></div>';
  const style = document.createElement('style');
  style.textContent = '#boot{position:fixed;inset:48px 0 0 0;z-index:90;background:#f2f3f5;display:grid;place-items:center}' +
    '.boot-card{width:min(380px,90vw);background:#fff;border:1px solid #dcdfe4;border-radius:10px;padding:22px;display:flex;flex-direction:column;gap:8px;font-family:"IBM Plex Sans",system-ui,sans-serif}' +
    '.boot-card span{color:#5d6671;font-size:14px}.boot-bar{height:4px;background:#eceef1;border-radius:2px;overflow:hidden}' +
    '.boot-bar i{display:block;height:100%;width:5%;background:#0d5c8f;transition:width .4s}';
  document.head.appendChild(style);
  addEventListener('DOMContentLoaded', () => document.body.appendChild(boot));
  const step = (msg, pct) => { const m = document.getElementById('bootmsg'), b = document.getElementById('bootbar'); if (m) m.textContent = msg; if (b) b.style.width = pct + '%'; };

  const b64 = buf => { let s = ''; const u = new Uint8Array(buf); for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); };
  const unb64 = str => Uint8Array.from(atob(str), c => c.charCodeAt(0));
  const gzip = async bytes => new Response(new Blob([bytes]).stream().pipeThrough(new CompressionStream('gzip'))).arrayBuffer();
  const gunzip = async bytes => new Uint8Array(await new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
  const wsPath = () => `data/users/${uid}/workspace`;

  async function save() {
    if (!db || !uid || saving) return;
    saving = true;
    try {
      const data = b64(await gzip(py.FS.readFile('/data/servicetwin.sqlite')));
      if (data !== lastSaved) { await db.doc(wsPath()).set({v: 24, saved: Date.now(), sqlite_gz_b64: data}); lastSaved = data; }
    } catch (e) { console.warn('Workspace not saved', e); }
    saving = false;
  }
  const scheduleSave = () => { clearTimeout(saveTimer); saveTimer = setTimeout(save, 1500); };
  addEventListener('pagehide', () => { if (saveTimer) save(); });

  async function start() {
    step('Loading the application runtime…', 10);
    await new Promise((ok, bad) => { const s = document.createElement('script'); s.src = PYODIDE + 'pyodide.js'; s.onload = ok; s.onerror = () => bad(Error('runtime')); document.head.appendChild(s); });
    py = await loadPyodide({indexURL: PYODIDE});
    step('Loading the database engine…', 45);
    await py.loadPackage(['sqlite3', 'hashlib']);
    step('Loading Service Twin…', 65);
    const bundle = await (await realFetch('pybundle.json')).json();
    for (const [path, text] of Object.entries(bundle)) {
      const dir = '/app/' + path.split('/').slice(0, -1).join('/');
      py.FS.mkdirTree(dir);
      py.FS.writeFile('/app/' + path, text);
    }
    py.FS.mkdirTree('/data');
    // the viewer's saved workspace, if any
    try {
      db = await Promise.race([claude.use('db'), new Promise(r => setTimeout(() => r(null), 8000))]);
      const user = db ? await claude.use('user') : null;
      uid = user ? await user.id() : null;
      if (db && uid) {
        step('Opening your saved workspace…', 75);
        const snap = await Promise.race([db.doc(wsPath()).get(), new Promise(r => setTimeout(() => r(null), 8000))]);
        if (snap && snap.exists && snap.data().sqlite_gz_b64) {
          py.FS.writeFile('/data/servicetwin.sqlite', await gunzip(unb64(snap.data().sqlite_gz_b64)));
          lastSaved = snap.data().sqlite_gz_b64;
        }
      }
    } catch (e) { console.warn('Saved workspace not available', e); }
    claude.use('sample').then(s => { sample = s; }).catch(() => {});
    step('Starting the service…', 88);
    await py.runPythonAsync(`
import os, sys, io, json
os.environ.update(APP_ENV='pilot', PRESENTER='1', HOSTED='1', AI_BRIDGE='Claude', ENV_LABEL='Hosted pilot · sandbox integrations')
sys.path.insert(0, '/app')
from pathlib import Path
import app as A
import integration.units as UN
A.DB = Path('/data/servicetwin.sqlite')
A.init()

class Hdr(dict):
    def get(self, k, d=None):
        for key, v in self.items():
            if key.lower() == k.lower():
                return v
        return d
    def __getitem__(self, k):
        v = self.get(k)
        if v is None:
            raise KeyError(k)
        return v

def dispatch(method, path, body, auth, ua):
    h = A.Handler.__new__(A.Handler)
    raw = (body or '').encode()
    h.command, h.path, h.client_address = method, path, ('127.0.0.1', 0)
    h.headers = Hdr({'Authorization': auth, 'User-Agent': ua, 'Content-Length': str(len(raw))})
    h.rfile = io.BytesIO(raw)
    out = {}
    def sendj(status, obj):
        out['status'] = status
        out['body'] = json.dumps(obj)
    h.sendj = sendj
    h.api()
    return json.dumps(out)

def prompt_for(defect_id):
    with A.LOCK, A.connect() as c:
        return json.dumps(UN.prompt_for(c, defect_id))

def set_preset(text, model):
    UN.PRESET = (text, model)

import integration.connectors as CN
def map_prompt_for(oid):
    with A.LOCK, A.connect() as c:
        ob = CN.onboarding(c, oid)
        if not ob:
            return 'null'
        s, u = CN.map_prompt(ob['config'])
        return json.dumps(dict(system=s, user=u))

def set_map_preset(text, model):
    CN.PRESET = (text, model)
`);
    dispatch = py.globals.get('dispatch'); promptFor = py.globals.get('prompt_for'); setPreset = py.globals.get('set_preset');
    mapPromptFor = py.globals.get('map_prompt_for'); setMapPreset = py.globals.get('set_map_preset');
    step('Ready', 100);
    boot.remove();
    resolveReady();
  }

  window.fetch = async (url, opts = {}) => {
    const u = typeof url === 'string' ? url : url.url;
    if (!u.startsWith('/api/')) return realFetch(url, opts);
    await ready;
    const method = opts.method || 'GET', headers = opts.headers || {}, body = opts.body || '';
    if (u === '/api/units/suggest' && sample) {   // Cause Finder: ask Claude, then hand the answer to the service
      try {
        const id = JSON.parse(body).defect, p = JSON.parse(promptFor(id));
        if (p) {
          const r = await sample([{role: 'user', content: p.system + '\n\nEvidence and defect (JSON):\n' + p.user + '\n\nAnswer with the JSON only.'}], {modelTier: 'default'});
          if (r && r.text) setPreset(r.text, 'Claude');
        }
      } catch (e) { console.warn('Claude not available, rules used', e); }
    }
    if (u === '/api/board/map' && sample) {   // Mapping agent: ask Claude for the draft mapping
      try {
        const p = JSON.parse(mapPromptFor(JSON.parse(body).id));
        if (p) {
          const r = await sample([{role: 'user', content: p.system + '\n\n' + p.user + '\n\nAnswer with the JSON only.'}], {modelTier: 'default'});
          if (r && r.text) setMapPreset(r.text, 'Claude');
        }
      } catch (e) { console.warn('Claude not available, rules used', e); }
    }
    let sendBody = body;
    if (u === '/api/assistant' && sample) {   // Ask Service Twin: the viewer's own Claude writes the answer from the server's facts
      try {
        const pr = JSON.parse(dispatch('POST', '/api/assistant/prompt', body, headers.Authorization || '', navigator.userAgent));
        const p = JSON.parse(pr.body);
        if (p && p.messages) {   // the conversation so far, with this person's lookups packed into the last turn
          const r = await sample(p.messages, {modelTier: 'default'});
          if (r && r.text) sendBody = JSON.stringify(Object.assign(JSON.parse(body), {llm_text: r.text}));
        }
      } catch (e) { console.warn('Claude not available, saved answers used', e); }
    }
    const out = JSON.parse(dispatch(method, u, sendBody, headers.Authorization || '', navigator.userAgent));
    if (method === 'POST') scheduleSave();
    return new Response(out.body, {status: out.status, headers: {'Content-Type': 'application/json'}});
  };

  start().catch(e => {
    step('Service Twin could not start in this browser. Reload the page to try again.', 100);
    console.error(e); rejectReady(e);
  });
})();
