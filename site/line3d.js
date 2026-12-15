// Live 3D view of the Frame Paint line (Three.js, bundled offline in static/vendor).
// Carriers move from the line's real run time; they stop when the line lead holds the line. The Line Watch agent's
// sensors are drawn where they sit, and the sensor and carrier behind an open recommendation light up.
import * as THREE from './vendor/three.module.min.js';
import {OrbitControls} from './vendor/OrbitControls.js';

const RED = 0xd7261e, DARK = 0x1c1f24, STEEL = 0x9aa3ad, YELLOW = 0xf5c400, ALERT = 0xff7a00, OK = 0x22c55e;

function label(text, {bg = 'rgba(15,20,28,.85)', fg = '#fff', size = 28, w = 512} = {}) {
  const cv = document.createElement('canvas'); cv.width = w; cv.height = 64;
  const g = cv.getContext('2d');
  g.font = `600 ${size}px Segoe UI, Arial, sans-serif`;
  const tw = Math.min(w - 20, g.measureText(text).width + 28);
  g.fillStyle = bg; g.beginPath(); g.roundRect((w - tw) / 2, 6, tw, 52, 12); g.fill();
  g.fillStyle = fg; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(text, w / 2, 33);
  const tex = new THREE.CanvasTexture(cv); tex.colorSpace = THREE.SRGBColorSpace;
  const sp = new THREE.Sprite(new THREE.SpriteMaterial({map: tex, depthTest: false, transparent: true}));
  sp.scale.set(w / 64 * 1.4, 1.4, 1); sp.renderOrder = 10;
  sp.userData.set = (t, o = {}) => {   // redraw in place
    g.clearRect(0, 0, w, 64); g.font = `600 ${o.size || size}px Segoe UI, Arial, sans-serif`;
    const tw2 = Math.min(w - 20, g.measureText(t).width + 28);
    g.fillStyle = o.bg || bg; g.beginPath(); g.roundRect((w - tw2) / 2, 6, tw2, 52, 12); g.fill();
    g.fillStyle = o.fg || fg; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(t, w / 2, 33); tex.needsUpdate = true;
  };
  return sp;
}

function frameMesh() {   // a lift-truck frame like the ones on the line: red body, black base, open operator bay
  const g = new THREE.Group();
  const red = new THREE.MeshStandardMaterial({color: RED, roughness: .45, metalness: .2});
  const black = new THREE.MeshStandardMaterial({color: DARK, roughness: .7});
  const top = new THREE.Mesh(new THREE.BoxGeometry(1.7, .9, 1.2), red); top.position.y = .55; g.add(top);
  const base = new THREE.Mesh(new THREE.BoxGeometry(1.7, .5, 1.2), black); base.position.y = -.15; g.add(base);
  const bay = new THREE.Mesh(new THREE.BoxGeometry(.6, .9, 1.25), new THREE.MeshStandardMaterial({color: 0x0d0f12}));
  bay.position.set(.1, .35, 0); g.add(bay);
  g.userData.paint = red;
  return g;
}

export function mountLine3D(host) {
  const W = () => host.clientWidth, H = () => host.clientHeight;
  const renderer = new THREE.WebGLRenderer({antialias: true});
  renderer.setPixelRatio(Math.min(2, devicePixelRatio)); renderer.setSize(W(), H());
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.domElement.setAttribute('role', 'img');
  renderer.domElement.setAttribute('aria-label', '3D view of the Frame Paint line: overhead conveyor carrying red truck frames through wash, two paint booths, flash-off and the cure oven.');
  host.appendChild(renderer.domElement);
  const scene = new THREE.Scene(); scene.background = new THREE.Color(0xeef1f4);
  scene.fog = new THREE.Fog(0xeef1f4, 45, 90);
  const camera = new THREE.PerspectiveCamera(42, W() / H(), .1, 200);
  const HOME = new THREE.Vector3(-2, 18, 30);
  camera.position.copy(HOME);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 2.5, 0); controls.enableDamping = true; controls.maxPolarAngle = Math.PI * .48;
  controls.minDistance = 8; controls.maxDistance = 55;

  scene.add(new THREE.HemisphereLight(0xdfe8ff, 0x3a3f46, 1.1));
  const sun = new THREE.DirectionalLight(0xffffff, 1.6); sun.position.set(8, 20, 12); scene.add(sun);

  // floor with yellow walkway lines
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(70, 40), new THREE.MeshStandardMaterial({color: 0xc4c9cf, roughness: .95}));
  floor.rotation.x = -Math.PI / 2; scene.add(floor);
  for (const z of [-9.5, 9.5]) {
    const s = new THREE.Mesh(new THREE.PlaneGeometry(52, .25), new THREE.MeshBasicMaterial({color: YELLOW}));
    s.rotation.x = -Math.PI / 2; s.position.set(0, .01, z); scene.add(s);
  }

  // overhead conveyor loop
  const Y = 5.2;
  const path = new THREE.CatmullRomCurve3([
    [-18, Y, -5], [-6, Y, -5], [6, Y, -5], [18, Y, -5], [21, Y, -2.5], [21, Y, 2.5], [18, Y, 5],
    [6, Y, 5], [-6, Y, 5], [-18, Y, 5], [-21, Y, 2.5], [-21, Y, -2.5]].map(p => new THREE.Vector3(...p)), true, 'centripetal');
  const rail = new THREE.Mesh(new THREE.TubeGeometry(path, 300, .16, 8, true), new THREE.MeshStandardMaterial({color: STEEL, metalness: .6, roughness: .4}));
  scene.add(rail);
  for (let i = 0; i < 16; i++) {   // support posts
    const p = path.getPointAt(i / 16);
    const post = new THREE.Mesh(new THREE.BoxGeometry(.25, Y + 1.2, .25), new THREE.MeshStandardMaterial({color: 0xd9d4c3}));
    post.position.set(p.x * 1.08, (Y + 1.2) / 2, p.z * 1.25); scene.add(post);
  }

  // stations along the loop (positions from the line configuration)
  const stationObjs = {};
  const booth = (u, len, color, name, opaque = false) => {
    const p = path.getPointAt(u), t = path.getTangentAt(u);
    const geo = new THREE.BoxGeometry(len, 4.2, 3.2);
    const mat = new THREE.MeshStandardMaterial({color, transparent: !opaque, opacity: opaque ? 1 : .22, roughness: .3, depthWrite: opaque});
    const m = new THREE.Mesh(geo, mat); m.position.set(p.x, 2.1, p.z); m.rotation.y = Math.atan2(-t.z, t.x);
    const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineBasicMaterial({color: 0xcfd8e3}));
    m.add(edges); scene.add(m);
    const l = label(name, {size: 26}); l.position.set(p.x, 5.0 + 1.2, p.z + (p.z > 0 ? 2.3 : -2.3)); scene.add(l);
    return m;
  };

  let line = null, sensors = {}, carriers = [], built = false, alertSprite = null, statusSprite = null, andonTex = null, andonCtx = null;
  function build(cfg) {
    line = cfg;
    const st = Object.fromEntries(cfg.stations.map(s => [s.id, s]));
    booth(st.WASH.at + .04, 6, 0x7fb4d9, 'Pretreat wash');
    stationObjs.B1 = booth(st.B1.at + .03, 5, 0x9ad0ff, 'Booth 1 · primer');
    stationObjs.B2 = booth(st.B2.at + .03, 5, 0x9ad0ff, 'Booth 2 · top coat');
    booth(st.FLASH.at + .03, 4, 0xb7c4d1, 'Flash-off');
    stationObjs.OVEN = booth(st.OVEN.at + .05, 9, 0x3b2a22, 'Cure oven', true);
    const glow = new THREE.PointLight(0xff8a3d, 6, 10); const op = path.getPointAt(st.OVEN.at + .05); glow.position.set(op.x, 1.5, op.z); scene.add(glow);
    const ld = label('Load', {size: 26}); const lp = path.getPointAt(.97); ld.position.set(lp.x, 6.2, lp.z - 2.3); scene.add(ld);
    const ul = label('Unload and inspect', {size: 26}); const up = path.getPointAt(st.UNLOAD.at); ul.position.set(up.x, 6.2, up.z + 2.3); scene.add(ul);
    // safety fence at the load and unload area
    const fence = new THREE.Group();
    for (let i = 0; i < 9; i++) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(.12, 2.2, .12), new THREE.MeshStandardMaterial({color: YELLOW}));
      post.position.set(-20 + i * 1.6, 1.1, 8.2); fence.add(post);
    }
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(12.8, 2), new THREE.MeshBasicMaterial({color: 0x222, wireframe: true, transparent: true, opacity: .5}));
    mesh.position.set(-13.6, 1.1, 8.2); fence.add(mesh); scene.add(fence);
    // the Line Watch agent's sensors
    for (const s of cfg.sensors) {
      const u = (st[s.station] || st.LOAD).at + .035;
      const p = path.getPointAt(u);
      const out = p.z > 0 ? 1 : -1;
      const grp = new THREE.Group(); grp.position.set(p.x, Y + 1.0, p.z + out * 2.2);
      const body = new THREE.Mesh(s.kind === 'Vision camera' ? new THREE.BoxGeometry(.6, .4, .4) : new THREE.SphereGeometry(.28, 16, 12),
        new THREE.MeshStandardMaterial({color: OK, emissive: OK, emissiveIntensity: .6}));
      grp.add(body);
      if (s.kind === 'Vision camera') {
        const cone = new THREE.Mesh(new THREE.ConeGeometry(1.4, 3.2, 24, 1, true), new THREE.MeshBasicMaterial({color: OK, transparent: true, opacity: .14, side: THREE.DoubleSide, depthWrite: false}));
        cone.rotation.x = out > 0 ? Math.PI / 2.6 : -Math.PI / 2.6; cone.position.set(0, -1, -out * 1.2); grp.add(cone); grp.userData.cone = cone;
      }
      const l = label(s.id, {size: 22, w: 256}); l.position.y = .8; l.scale.multiplyScalar(.75); grp.add(l);
      grp.userData.body = body; scene.add(grp); sensors[s.id] = grp;
    }
    // carriers
    for (let i = 0; i < cfg.carriers; i++) {
      const g = new THREE.Group();
      const hook = new THREE.Mesh(new THREE.CylinderGeometry(.05, .05, 1.6), new THREE.MeshStandardMaterial({color: 0x30343a}));
      hook.position.y = -.8; g.add(hook);
      const bar = new THREE.Mesh(new THREE.BoxGeometry(1.9, .12, .12), new THREE.MeshStandardMaterial({color: 0x30343a})); bar.position.y = -1.6; g.add(bar);
      const f = frameMesh(); f.position.y = -2.7; g.add(f);
      const num = label(String(i + 1), {size: 34, w: 128}); num.scale.set(1.6, .8, 1); num.position.y = -1.2; g.add(num);
      g.userData = {frame: f, n: i + 1};
      scene.add(g); carriers.push(g);
    }
    // andon board, like the one beside the line
    const cv = document.createElement('canvas'); cv.width = 1024; cv.height = 512; andonCtx = cv.getContext('2d');
    andonTex = new THREE.CanvasTexture(cv); andonTex.colorSpace = THREE.SRGBColorSpace;
    const board = new THREE.Mesh(new THREE.PlaneGeometry(8, 4), new THREE.MeshBasicMaterial({map: andonTex}));
    board.position.set(4, 3.6, -11.5); scene.add(board);
    const stand = new THREE.Mesh(new THREE.BoxGeometry(.3, 2, .3), new THREE.MeshStandardMaterial({color: 0x222})); stand.position.set(4, 1, -11.5); scene.add(stand);
    alertSprite = label('', {size: 30, w: 1024}); alertSprite.scale.multiplyScalar(.75); alertSprite.visible = false; scene.add(alertSprite);
    statusSprite = label('Running', {bg: 'rgba(22,163,74,.92)', size: 34, w: 512}); statusSprite.position.set(0, 10, 0); statusSprite.scale.multiplyScalar(1.3); scene.add(statusSprite);
    built = true;
  }

  function drawAndon(rows) {
    const g = andonCtx; if (!g) return;
    g.fillStyle = '#0a0f0a'; g.fillRect(0, 0, 1024, 512);
    g.fillStyle = '#16a34a'; g.fillRect(0, 0, 1024, 56);
    g.fillStyle = '#04140a'; g.font = '700 30px Consolas, monospace'; g.fillText('Plant 5 Wide Andon', 330, 38);
    g.font = '700 28px Consolas, monospace';
    const cols = [[24, 'Line'], [560, 'T.T.'], [690, 'P.T.'], [820, 'P.A.'], [930, 'S.T.']];
    g.fillStyle = '#9ae6b4'; cols.forEach(([x, t]) => g.fillText(t, x, 92));
    rows.slice(0, 8).forEach((r, i) => {
      const y = 140 + i * 46;
      g.fillStyle = r.live ? '#fde047' : '#4ade80'; g.fillText(r.line, 24, y);
      g.fillStyle = '#4ade80'; g.fillText(String(r.tt), 560, y); g.fillText(String(r.pt), 690, y);
      g.fillStyle = r.pa < r.pt ? '#f87171' : '#4ade80'; g.fillText(String(r.pa), 820, y);
      g.fillStyle = '#f87171'; g.fillText(r.st, 930, y);
    });
    andonTex.needsUpdate = true;
  }

  let state = null, recvAt = 0, lastAndon = '';
  function update(s) {
    if (!built) build(s.line);
    state = s; recvAt = performance.now() / 1000;
    const key = JSON.stringify(s.andon); if (key !== lastAndon) { lastAndon = key; drawAndon(s.andon); }
    const held = s.status === 'held';
    statusSprite.userData.set(held ? 'Held by the line lead' : 'Running', {bg: held ? 'rgba(217,119,6,.95)' : 'rgba(22,163,74,.92)'});
    for (const [id, grp] of Object.entries(sensors)) {
      const hot = s.alert && s.alert.sensor === id;
      const col = hot ? ALERT : OK;
      grp.userData.body.material.color.setHex(col); grp.userData.body.material.emissive.setHex(col);
      if (grp.userData.cone) grp.userData.cone.material.color.setHex(col);
      grp.userData.hot = hot;
    }
    carriers.forEach(c => {
      const hot = s.alert && s.alert.carrier === c.userData.n;
      c.userData.frame.userData.paint.emissive = new THREE.Color(hot ? ALERT : 0x000000);
      c.userData.frame.userData.paint.emissiveIntensity = hot ? .7 : 0;
      c.userData.hot = hot;
    });
    if (s.alert) { alertSprite.userData.set(`Line Watch agent: ${s.alert.title}`, {bg: 'rgba(234,88,12,.95)'}); alertSprite.visible = true; }
    else alertSprite.visible = false;
  }

  function place(t) {
    if (!state) return;
    const n = carriers.length, spf = line.demo_seconds_per_frame;
    const run = state.run_seconds + (state.status === 'running' ? t - recvAt : 0);
    const base = (run / (n * spf)) % 1;
    carriers.forEach((c, i) => {
      const u = (base + i / n) % 1;
      const p = path.getPointAt(u), tg = path.getTangentAt(u);
      c.position.copy(p); c.rotation.y = Math.atan2(-tg.z, tg.x);
      if (c.userData.hot) {
        c.userData.frame.rotation.z = THREE.MathUtils.degToRad(9);   // the off-level hang the camera saw
        alertSprite.position.set(p.x, p.y + 2.2, p.z);
      } else c.userData.frame.rotation.z = 0;
    });
    const pulse = .5 + .5 * Math.sin(t * 6);
    for (const grp of Object.values(sensors)) if (grp.userData.hot) grp.userData.body.material.emissiveIntensity = .4 + pulse;
    for (const c of carriers) if (c.userData.hot) c.userData.frame.userData.paint.emissiveIntensity = .3 + .6 * pulse;
  }

  let raf = 0, alive = true;
  const loop = () => {
    if (!alive) return;
    raf = requestAnimationFrame(loop);
    if (document.hidden || !host.isConnected) return;
    place(performance.now() / 1000); controls.update(); renderer.render(scene, camera);
  };
  loop();
  const ro = new ResizeObserver(() => { renderer.setSize(W(), H()); camera.aspect = W() / Math.max(1, H()); camera.updateProjectionMatrix(); });
  ro.observe(host);
  return {
    update,
    home() { camera.position.copy(HOME); controls.target.set(0, 2.5, 0); },
    focusAlert() { if (state && state.alert) { const s = sensors[state.alert.sensor]; if (s) { controls.target.copy(s.position).setY(3); camera.position.set(s.position.x + 6, 9, s.position.z * 2.2); } } },
    dispose() { alive = false; cancelAnimationFrame(raf); ro.disconnect(); renderer.dispose(); host.innerHTML = ''; },
  };
}
