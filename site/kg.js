// Knowledge graph view: a small force-directed layout drawn as SVG. No external libraries.
// Three color groups (validated categorical slots 1-3); every node is also labeled, so color is never the only cue.
const KG_GROUPS = {
  truck: {name: 'The truck or machine and its parts', light: '#f26a21', dark: '#f47a35'},   // Toyota forklift orange
  fault: {name: 'Faults and repair knowledge', light: '#cc0a1c', dark: '#e8323f'},           // Toyota / Raymond red
  people: {name: 'People, places and stock', light: '#3b4652', dark: '#8a96a3'},             // Raymond charcoal
};
const KG = {};   // per view: {data, pos, view box, selected, showRel}

function kgLayout(data) {
  const n = data.nodes.length, idx = {};
  data.nodes.forEach((v, i) => idx[v.id] = i);
  const E = data.edges.filter(e => idx[e.src] !== undefined && idx[e.dst] !== undefined).map(e => [idx[e.src], idx[e.dst]]);
  // deterministic start: rings by distance from the center node (or by group when there is no center)
  const depth = new Array(n).fill(-1), adj = data.nodes.map(() => []);
  E.forEach(([a, b]) => { adj[a].push(b); adj[b].push(a); });
  const c0 = data.center ? idx[data.center] : -1;
  if (c0 >= 0) {
    depth[c0] = 0; const q = [c0];
    while (q.length) { const v = q.shift(); for (const w of adj[v]) if (depth[w] < 0) { depth[w] = depth[v] + 1; q.push(w); } }
  }
  const rings = {};
  data.nodes.forEach((v, i) => { const d = depth[i] < 0 ? (c0 >= 0 ? 4 : ({truck: 1, fault: 2, people: 3}[v.group])) : depth[i]; (rings[d] ||= []).push(i); });
  const P = new Array(n);
  for (const [d, list] of Object.entries(rings)) list.forEach((i, k) => {
    const a = (2 * Math.PI * k) / list.length + d * 0.7;
    P[i] = d == 0 ? [0, 0] : [Math.cos(a) * 90 * d, Math.sin(a) * 90 * d];
  });
  const K = c0 >= 0 ? 62 : 78, pull = c0 >= 0 ? 0.06 : 0.025;
  let temp = 60;
  for (let it = 0; it < 420; it++) {
    const D = P.map(() => [0, 0]);
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) {
      let dx = P[i][0] - P[j][0], dy = P[i][1] - P[j][1], d2 = dx * dx + dy * dy || 0.01, d = Math.sqrt(d2);
      const f = (K * K) / d;
      D[i][0] += dx / d * f; D[i][1] += dy / d * f; D[j][0] -= dx / d * f; D[j][1] -= dy / d * f;
    }
    for (const [a, b] of E) {
      const dx = P[a][0] - P[b][0], dy = P[a][1] - P[b][1], d = Math.sqrt(dx * dx + dy * dy) || 0.01, f = (d * d) / K;
      D[a][0] -= dx / d * f; D[a][1] -= dy / d * f; D[b][0] += dx / d * f; D[b][1] += dy / d * f;
    }
    for (let i = 0; i < n; i++) {
      if (i === c0) continue;
      D[i][0] -= P[i][0] * pull; D[i][1] -= P[i][1] * pull;   // pull to the middle keeps the picture compact
      const l = Math.sqrt(D[i][0] ** 2 + D[i][1] ** 2) || 1;
      P[i][0] += D[i][0] / l * Math.min(l, temp); P[i][1] += D[i][1] / l * Math.min(l, temp);
    }
    temp = Math.max(2, temp * 0.985);
  }
  const xs = P.map(p => p[0]), ys = P.map(p => p[1]);
  const box = [Math.min(...xs) - 80, Math.min(...ys) - 40, Math.max(...xs) - Math.min(...xs) + 160, Math.max(...ys) - Math.min(...ys) + 90];
  return {P, idx, E, box};
}

function kgView(st) {
  if (st.all || !st.full.nodes.some(v => v.core)) return st.full;
  const keep = new Set(st.full.nodes.filter(v => v.core).map(v => v.id));
  const edges = st.full.edges.filter(e => keep.has(e.src) && keep.has(e.dst));
  const linked = new Set([st.full.center, ...edges.flatMap(e => [e.src, e.dst])]);   // drop anything left unconnected
  return {center: st.full.center, nodes: st.full.nodes.filter(v => keep.has(v.id) && linked.has(v.id)), edges};
}
function kgPrepare(st) {
  st.data = kgView(st);
  const key = st.all ? 'all' : 'core';
  st.lays ||= {};
  st.lay = st.lays[key] ||= kgLayout(st.data);
}
function kgMount(name, full, opts = {}) {
  let st = KG[name];
  if (!st || st.full !== full) {
    st = KG[name] = {full, all: opts.all ?? false, sel: null, showRel: opts.showRel ?? true, zoom: 1, pan: [0, 0], hidden: {}};
    kgPrepare(st);
  }
  const data = st.data, hasCore = full.nodes.some(v => v.core);
  return `<div class="kg" id="kg-${name}">
    <div class="kgbar" role="toolbar" aria-label="Graph controls">
      ${Object.entries(KG_GROUPS).map(([g, v]) => `<label class="kglegend"><input type="checkbox" ${st.hidden[g] ? '' : 'checked'} onchange="kgToggle('${name}','${g}',this.checked)"><span class="kgdot g-${g}"></span>${v.name}</label>`).join('')}
      <label class="kglegend"><input type="checkbox" ${st.showRel ? 'checked' : ''} onchange="KG['${name}'].showRel=this.checked;kgDraw('${name}')"> Relationship names</label>
      ${hasCore ? `<label class="kglegend"><input type="checkbox" ${st.all ? 'checked' : ''} onchange="kgAll('${name}',this.checked)"> Show all connections</label>` : ''}
      <span class="kgzoom"><button type="button" class="btn" aria-label="Zoom in" onclick="kgZoom('${name}',1.25)">+</button><button type="button" class="btn" aria-label="Zoom out" onclick="kgZoom('${name}',0.8)">−</button><button type="button" class="btn" onclick="kgZoom('${name}',0)">Fit</button><button type="button" class="btn" onclick="kgRelayout('${name}')" title="Put every circle back where the layout placed it">Reset layout</button>
      ${opts.expand ? `<button type="button" class="btn" onclick="kgFull('${name}')">Full screen</button>` : ''}</span>
    </div>
    <p class="kghint muted">${ico('nodes')} Drag a circle to move it · drag the background to pan · scroll to zoom · select a circle for details</p>
    <div class="kgwrap"><svg id="kgsvg-${name}" role="img" aria-label="${esc(opts.label || 'Knowledge graph')}: ${data.nodes.length} records and ${data.edges.length} relationships shown${hasCore && !st.all ? ' (key path)' : ''}. Use the list below for the same information."></svg>
      <aside class="kgside" id="kgside-${name}" aria-live="polite"></aside></div>
    <details class="kglist"><summary>Relationships as a list (${full.edges.length})</summary>${table(['From', 'Relationship', 'To', 'Note'],
      full.edges.map(e => [kgLabel(full, e.src), e.rel, kgLabel(full, e.dst), e.note || '']))}</details>
  </div>`;
}
const kgLabel = (data, id) => { const v = data.nodes.find(x => x.id === id); return v ? `${v.label}${v.sub ? ' · ' + v.sub : ''}` : id; };

function kgDraw(name) {
  const st = KG[name], svg = document.getElementById('kgsvg-' + name);
  if (!st || !svg) return;
  const {data, lay} = st, {P, idx, box} = lay;
  const dark = ['tech', 'admin'].includes(document.body.dataset.theme);
  const vis = v => !st.hidden[v.group];
  const w = box[2] / st.zoom, h = box[3] / st.zoom;
  const cx = box[0] + box[2] / 2 + st.pan[0], cy = box[1] + box[3] / 2 + st.pan[1];
  svg.setAttribute('viewBox', `${cx - w / 2} ${cy - h / 2} ${w} ${h}`);
  const ppu = Math.min(svg.clientWidth / w, svg.clientHeight / h) || 1;      // screen pixels per layout unit
  const fs = Math.min(Math.max(11 / ppu, 9), 20), R = Math.min(Math.max(9 / ppu, 11), 18);
  svg.style.setProperty('--kgfs', fs + 'px'); svg.style.setProperty('--kgfs2', fs * 0.82 + 'px'); svg.style.setProperty('--kgfs3', fs * 0.72 + 'px');
  const nb = new Set();
  if (st.sel) data.edges.forEach(e => { if (e.src === st.sel) nb.add(e.dst); if (e.dst === st.sel) nb.add(e.src); });
  const col = g => dark ? KG_GROUPS[g].dark : KG_GROUPS[g].light;
  let out = `<defs><marker id="arr-${name}" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="kgarrow"/></marker></defs>`;
  for (const e of data.edges) {
    const a = data.nodes[idx[e.src]], b = data.nodes[idx[e.dst]];
    if (!a || !b || !vis(a) || !vis(b)) continue;
    const [x1, y1] = P[idx[e.src]], [x2, y2] = P[idx[e.dst]];
    const r2 = b.id === data.center ? R * 1.6 : R, d = Math.hypot(x2 - x1, y2 - y1) || 1;
    const ex = x2 - (x2 - x1) / d * (r2 + 3), ey = y2 - (y2 - y1) / d * (r2 + 3);
    const on = st.sel && (e.src === st.sel || e.dst === st.sel);
    out += `<line x1="${x1}" y1="${y1}" x2="${ex}" y2="${ey}" class="kgedge ${on ? 'on' : ''} ${st.sel && !on ? 'dim' : ''}" marker-end="url(#arr-${name})"/>`;
    if (st.showRel) {
      const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
      let ang = Math.atan2(y2 - y1, x2 - x1) * 180 / Math.PI; if (ang > 90 || ang < -90) ang += 180;
      out += `<text x="${mx}" y="${my - 3}" transform="rotate(${ang} ${mx} ${my})" class="kgrel ${st.sel && !on ? 'dim' : ''}">${esc(e.rel)}</text>`;
    }
  }
  data.nodes.forEach((v, i) => {
    if (!vis(v)) return;
    const [x, y] = P[i], r = v.id === data.center ? R * 1.6 : R;
    const dim = st.sel && v.id !== st.sel && !nb.has(v.id);
    out += `<g class="kgnode ${dim ? 'dim' : ''} ${v.id === st.sel ? 'sel' : ''} ${st.dragI === i ? 'dragging' : ''}" data-i="${i}" tabindex="0" role="button" aria-label="${esc(v.type)} ${esc(v.label)}${v.sub ? ', ' + esc(v.sub) : ''}"
        onkeydown="if(event.key==='Enter'||event.key===' '){event.preventDefault();kgSelect('${name}','${esc(v.id)}')}">
      <circle cx="${x}" cy="${y}" r="${r + 6}" fill="${col(v.group)}" class="kghalo"/>
      <circle cx="${x}" cy="${y}" r="${r}" fill="${col(v.group)}" class="kgdisc"/>
      ${v.id === data.center ? `<circle cx="${x}" cy="${y}" r="${r + 5}" class="kgring"/>` : ''}
      <text x="${x}" y="${y + r + fs}" class="kglabel">${esc(v.label)}</text>
      ${v.sub && (ppu > 0.75 || v.id === st.sel) ? `<text x="${x}" y="${y + r + fs * 1.95}" class="kgsub">${esc(v.sub.length > 32 ? v.sub.slice(0, 31) + '…' : v.sub)}</text>` : ''}</g>`;
  });
  svg.innerHTML = out;
  kgSide(name);
}

function kgSide(name) {
  const st = KG[name], side = document.getElementById('kgside-' + name);
  if (!side) return;
  const v = st.sel && st.data.nodes.find(x => x.id === st.sel);
  if (!v) { side.innerHTML = `<p class="muted">Select a circle to see its details and where the data comes from.</p>`; return; }
  const rels = st.data.edges.filter(e => e.src === v.id || e.dst === v.id)
    .map(e => e.src === v.id ? `${e.rel} → ${kgLabel(st.data, e.dst)}` : `${kgLabel(st.data, e.src)} → ${e.rel}`);
  const props = Object.entries(v.props || {}).filter(([k, x]) => !['id', 'type', 'source'].includes(k) && x !== null && x !== '');
  side.innerHTML = `<p class="kgtype"><span class="kgdot g-${v.group}"></span>${esc(v.type)}</p>
    <h3>${esc(v.label)}</h3>${v.sub ? `<p>${esc(v.sub)}</p>` : ''}
    ${props.length ? `<dl class="facts">${props.slice(0, 10).map(([k, x]) => `<dt>${esc(k)}</dt><dd>${esc(x)}</dd>`).join('')}</dl>` : ''}
    <p class="src">Source: ${esc(v.source || 'derived in the graph')}</p>
    <p><strong>Connections (${rels.length})</strong></p><ul class="kgrels">${rels.map(r => `<li>${esc(r)}</li>`).join('')}</ul>
    ${btn('Clear selection', `kgSelect('${name}',null)`, 'link')}`;
}
function kgAll(name, on) {
  const st = KG[name]; st.all = on; st.sel = null; st.zoom = 1; st.pan = [0, 0]; kgPrepare(st);
  const holder = document.getElementById('kg-' + name);
  holder.outerHTML = kgMount(name, st.full, {});
  kgDraw(name);
}
function kgSelect(name, id) { KG[name].sel = KG[name].sel === id ? null : id; kgDraw(name); }
function kgToggle(name, g, on) { KG[name].hidden[g] = !on; kgDraw(name); }
function kgFitBox(lay) {
  const xs = lay.P.map(p => p[0]), ys = lay.P.map(p => p[1]);
  lay.box = [Math.min(...xs) - 80, Math.min(...ys) - 40, Math.max(...xs) - Math.min(...xs) + 160, Math.max(...ys) - Math.min(...ys) + 90];
}
function kgZoom(name, f, at) {
  const st = KG[name];
  if (!f) { st.zoom = 1; st.pan = [0, 0]; kgFitBox(st.lay); kgDraw(name); return; }
  const z = Math.min(6, Math.max(0.4, st.zoom * f));
  if (at) {   // keep the point under the cursor still
    const b = st.lay.box, cx = b[0] + b[2] / 2 + st.pan[0], cy = b[1] + b[3] / 2 + st.pan[1], k = st.zoom / z;
    st.pan = [st.pan[0] + (at[0] - cx) * (1 - k), st.pan[1] + (at[1] - cy) * (1 - k)];
  }
  st.zoom = z; kgDraw(name);
}
function kgRelayout(name) {
  const st = KG[name]; st.lays = {}; st.zoom = 1; st.pan = [0, 0]; kgPrepare(st); kgDraw(name);
}
// client (screen) coordinates to layout coordinates
function kgPoint(svg, x, y) {
  const m = svg.getScreenCTM(); if (!m) return [0, 0];
  const p = new DOMPoint(x, y).matrixTransform(m.inverse()); return [p.x, p.y];
}

// drag a circle to move it; drag the background to pan; a tap without movement selects
document.addEventListener('pointerdown', ev => {
  const svg = ev.target.closest && ev.target.closest('svg[id^="kgsvg-"]');
  if (!svg || ev.button > 0) return;
  const name = svg.id.slice(6), st = KG[name];
  if (!st) return;
  const g = ev.target.closest('.kgnode'), start = [ev.clientX, ev.clientY];
  let moved = false, raf = 0;
  const redraw = () => { if (!raf) raf = requestAnimationFrame(() => { raf = 0; kgDraw(name); }); };
  let move;
  if (g) {
    const i = +g.dataset.i, P = st.lay.P, p0 = kgPoint(svg, ev.clientX, ev.clientY), off = [P[i][0] - p0[0], P[i][1] - p0[1]];
    move = e => {
      if (!moved && Math.hypot(e.clientX - start[0], e.clientY - start[1]) < 4) return;
      if (!moved) { moved = true; st.dragI = i; svg.classList.add('dragging'); }
      const p = kgPoint(svg, e.clientX, e.clientY); P[i] = [p[0] + off[0], p[1] + off[1]]; redraw();
    };
  } else {
    const r = svg.getBoundingClientRect(), vb = svg.viewBox.baseVal, sx = vb.width / r.width, p0 = [...st.pan];
    move = e => {
      if (!moved && Math.hypot(e.clientX - start[0], e.clientY - start[1]) < 4) return;
      if (!moved) { moved = true; svg.classList.add('dragging'); }
      st.pan = [p0[0] - (e.clientX - start[0]) * sx, p0[1] - (e.clientY - start[1]) * sx]; redraw();
    };
  }
  const up = () => {
    document.removeEventListener('pointermove', move); document.removeEventListener('pointerup', up); document.removeEventListener('pointercancel', up);
    svg.classList.remove('dragging'); st.dragI = null;
    if (!moved && g) kgSelect(name, st.data.nodes[+g.dataset.i].id);
    else if (moved) kgDraw(name);
  };
  ev.preventDefault();
  document.addEventListener('pointermove', move); document.addEventListener('pointerup', up); document.addEventListener('pointercancel', up);
});
// scroll to zoom around the cursor
document.addEventListener('wheel', ev => {
  const svg = ev.target.closest && ev.target.closest('svg[id^="kgsvg-"]');
  if (!svg || !KG[svg.id.slice(6)]) return;
  ev.preventDefault();
  kgZoom(svg.id.slice(6), ev.deltaY < 0 ? 1.15 : 1 / 1.15, kgPoint(svg, ev.clientX, ev.clientY));
}, {passive: false});

// full-screen view
let kgFullFrom = null;
function kgFull(name) {
  const st = KG[name];
  kgFullFrom = document.activeElement;
  const box = document.createElement('div');
  box.className = 'kgmodal'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', 'Knowledge graph, full screen');
  delete KG[name + '-full'];
  box.innerHTML = `<div class="kgmodalbar"><strong>Knowledge graph</strong>${btn('Close', 'kgCloseFull()')}</div>${kgMount(name + '-full', st.full, {showRel: st.showRel, all: st.all})}`;
  document.body.appendChild(box);
  kgDraw(name + '-full');
  box.querySelector('button').focus();

}
function kgCloseFull() {
  const m = document.querySelector('.kgmodal'); if (m) m.remove();
  if (kgFullFrom) kgFullFrom.focus();
}

document.addEventListener('keydown', e => {
  if (e.key !== 'Escape') return;
  else if (document.querySelector('.kgmodal')) kgCloseFull();
});
