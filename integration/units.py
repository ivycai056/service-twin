"""Rec 2 · Plant 5 unit build record: one record per unit, built from the MES, the andon system and the 4M change
ledgers, plus skills coverage, dealer findings and the Cause Finder agent (suggests, a person decides).

Read-only toward the plant: nothing here writes to the MES, the schedule or machine controls.
"""
import hashlib
import json
import os
import urllib.error
import urllib.request
from datetime import datetime, timedelta

from . import mes as MES

STEP_ORDER = ['FW', 'FP', 'MW', 'MP', 'MA', 'TA', 'CVI', 'TD', 'SHIP']
DEPS = {'FW': [], 'FP': ['FW'], 'MW': [], 'MP': ['MW'], 'MA': ['MP'], 'TA': ['FP', 'MA'], 'CVI': ['TA'],
        'TD': ['CVI'], 'SHIP': ['TD']}
KINDS = ('Man', 'Method', 'Material', 'Machine')
AREAS = {'C100-FRAME-WELD': ('FW', 'Frame weld'), 'C100-PAINT': ('FP', 'Frame paint'),
         'C100-MAST-WELD': ('MW', 'Mast weld'), 'C100-MAST-PAINT': ('MP', 'Mast paint'),
         'C100-MAST-ASSY': ('MA', 'Mast assembly'), 'C100-ASSY': ('TA', 'Truck assembly'),
         'C100-CVI': ('CVI', 'CVI'), 'C100-TD': ('TD', 'Touch-up and decal')}
ADVANCE_MINUTES = 25
SCHEMA = '''
CREATE TABLE IF NOT EXISTS units(serial TEXT PRIMARY KEY, brand TEXT, model TEXT, ord TEXT, plant TEXT, dealer TEXT,
                                 decal TEXT, status TEXT, ship_to TEXT, steps TEXT);
CREATE TABLE IF NOT EXISTS unit_stops(id INTEGER PRIMARY KEY, area TEXT, start TEXT, seconds INTEGER, reason TEXT);
CREATE TABLE IF NOT EXISTS changes(id INTEGER PRIMARY KEY, kind TEXT, area TEXT, step TEXT, ts TEXT, by_user TEXT,
                                   description TEXT);
CREATE TABLE IF NOT EXISTS change_checks(change_id INTEGER, serial TEXT, result TEXT, note TEXT, by_user TEXT, ts TEXT,
                                         PRIMARY KEY(change_id, serial));
CREATE TABLE IF NOT EXISTS absences(id INTEGER PRIMARY KEY, associate TEXT, date TEXT, kind TEXT, shift TEXT,
                                    by_user TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS findings(id TEXT PRIMARY KEY, serial TEXT, dealer TEXT, source TEXT, reported TEXT,
                                    hours INTEGER, reported_by TEXT, title TEXT, detail TEXT, area_hint TEXT);
CREATE TABLE IF NOT EXISTS watch_items(id INTEGER PRIMARY KEY, area TEXT, text TEXT, source TEXT, by_user TEXT,
                                       ts TEXT, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS defects(id INTEGER PRIMARY KEY, serial TEXT, area TEXT, text TEXT, source TEXT, ref TEXT,
                                   ts TEXT, by_user TEXT, status TEXT DEFAULT 'open', cause TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS suggestions(id INTEGER PRIMARY KEY, defect_id INTEGER, ts TEXT, source TEXT, model TEXT,
                                       candidates TEXT, note TEXT DEFAULT '', decided_by TEXT DEFAULT '',
                                       decision TEXT DEFAULT '', chosen TEXT DEFAULT '', decided_ts TEXT DEFAULT '');
'''
TABLES = ('units', 'unit_stops', 'changes', 'change_checks', 'absences', 'findings', 'watch_items', 'defects',
          'suggestions')


class UnitError(Exception):
    """Field errors: {field id: message}."""
    def __init__(self, fields):
        super().__init__('Some required items are missing.')
        self.fields = fields


def _cfg(c, k, default=''):
    r = c.execute('SELECT value FROM config WHERE key=?', (k,)).fetchone()
    return r[0] if r else default


def _set(c, k, v):
    c.execute('INSERT OR REPLACE INTO config VALUES (?,?)', (k, str(v)))


def plant_now(c):
    return datetime.fromisoformat(_cfg(c, 'plant_now'))


def _iso(d):
    return d.isoformat(timespec='seconds')


def _shift(d):
    m = d.hour * 60 + d.minute
    return 'A' if 360 <= m < 870 else 'B' if 870 <= m < 1380 else 'C'


# ---------- load ----------
def create(c):
    c.executescript(SCHEMA)


def load(c, reset=False):
    """(Re)load the MES export and the seeded ledgers. On a normal start, existing demo data is kept."""
    if reset:
        for t in TABLES:
            c.execute(f'DELETE FROM {t}')
    if c.execute('SELECT 1 FROM units').fetchone():
        return
    try:
        export, rejected, source = MES.fetch('C100')
    except MES.MesError as e:   # a live MES problem must not stop the demo: load the sandbox export and say why
        os.environ['MES_MODE'] = 'SANDBOX'
        export, rejected, source = MES.fetch('C100')
        source += f' · live MES failed: {e}'
    for u in export['units']:
        c.execute('INSERT INTO units VALUES (?,?,?,?,?,?,?,?,?,?)',
                  (u['serial'], u['brand'], u['model'], u['order'], u['plant'], u.get('dealer', ''), u.get('decal', ''),
                   u.get('status', 'in_plant'), u.get('ship_to', ''), json.dumps(u['steps'], ensure_ascii=False)))
    for s in export.get('stops', []):
        c.execute('INSERT INTO unit_stops(area,start,seconds,reason) VALUES (?,?,?,?)',
                  (s['area'], s['start'], s['seconds'], s['reason']))
    _set(c, 'plant_now', export.get('exported', '2026-12-08T10:45:00-05:00'))
    _set(c, 'mes_source', source)
    _set(c, 'mes_rejected', len(rejected))
    cp = MES.seed('change_points.json')
    _set(c, 'flag_next_units', cp['flag_next_units'])
    for ch in cp['changes']:
        cur = c.execute('INSERT INTO changes(kind,area,step,ts,by_user,description) VALUES (?,?,?,?,?,?)',
                        (ch['kind'], ch['area'], ch['step'], ch['ts'], ch['by'], ch['description']))
        if ch.get('checks') == 'pass':
            for serial in [f['serial'] for f in flagged(c, dict(id=cur.lastrowid, **ch, by_user=ch['by']))]:
                c.execute('INSERT INTO change_checks VALUES (?,?,?,?,?,?)',
                          (cur.lastrowid, serial, 'pass', 'Extra CVI 3 check done; no findings', 'lead-q', ch['ts']))
    sk = MES.seed('skills.json')
    for a in sk['absences']:
        c.execute('INSERT INTO absences(associate,date,kind,shift,by_user,ts) VALUES (?,?,?,?,?,?)',
                  (a['associate'], a['date'], a['kind'], a['shift'], 'lead-q', a['date'] + 'T05:52'))
    for f in MES.seed('field_findings.json')['findings']:
        c.execute('INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?)',
                  (f['id'], f['serial'], f['dealer'], f['source'], f['reported'], f['hours'], f['reported_by'],
                   f['title'], f['detail'], f['area_hint']))
        c.execute("INSERT INTO defects(serial,area,text,source,ref,ts,by_user) VALUES (?,?,?,?,?,?,?)",
                  (f['serial'], f['area_hint'], f['title'], 'dealer', f['id'], f['reported'], 'squint'))


# ---------- reads ----------
def _unit(row):
    u = dict(row)
    u['steps'] = json.loads(u['steps'])
    return u


def units(c):
    return [_unit(r) for r in c.execute('SELECT * FROM units ORDER BY serial')]


def unit(c, serial):
    r = c.execute('SELECT * FROM units WHERE serial=?', (serial,)).fetchone()
    return _unit(r) if r else None


def where(u):
    if u['status'] == 'shipped':
        return 'Shipped'
    cur = [s['station'] for s in u['steps'] if s['status'] == 'in_progress']
    if cur:
        return ' + '.join(cur)
    nxt = next((s for s in u['steps'] if s['status'] == 'pending'), None)
    return 'Finished goods, ready to ship' if nxt and nxt['code'] == 'SHIP' else 'Done'


def step_of(u, code):
    return next(s for s in u['steps'] if s['code'] == code)


def flagged(c, ch, n=None):
    """Units affected by a change point: the first N units to work through that step from the change on.
    Units already in that step when the change was made count first; units not there yet show as due."""
    n = n or int(_cfg(c, 'flag_next_units', '3'))
    ts = ch['ts']
    cand = []
    for u in units(c):
        s = step_of(u, ch['step'])
        if s['status'] == 'done' and s['end'] and s['end'] <= ts:
            continue
        cand.append((s['start'] or '9999', u['serial'], s['status']))
    cand.sort()
    return [dict(serial=x[1], step_status=x[2]) for x in cand[:n]]


def stops_for(c, u):
    out = []
    for s in u['steps']:
        if not s['start']:
            continue
        end = s['end'] or '9999'
        for st in c.execute('SELECT * FROM unit_stops WHERE area=? AND start>=? AND start<?', (s['area'], s['start'], end)):
            out.append(dict(st) | {'step': s['code']})
    return out


def out_of_spec(u):
    out = []
    for s in u['steps']:
        for i, r in enumerate(s['readings']):
            v = r['value']
            if isinstance(v, (int, float)) and ((r['low'] is not None and v < r['low']) or (r['high'] is not None and v > r['high'])):
                out.append(dict(step=s['code'], area=s['area'], idx=i, **r))
    return out


def changes_for(c, serial):
    out = []
    for ch in c.execute('SELECT * FROM changes ORDER BY ts'):
        ch = dict(ch)
        if serial in [f['serial'] for f in flagged(c, ch)]:
            chk = c.execute('SELECT * FROM change_checks WHERE change_id=? AND serial=?', (ch['id'], serial)).fetchone()
            out.append(ch | {'check': dict(chk) if chk else None})
    return out


def watch_for(c, u):
    cvi = step_of(u, 'CVI')
    if cvi['status'] == 'done' or u['status'] == 'shipped':
        return []
    return [dict(w) for w in c.execute('SELECT * FROM watch_items WHERE active=1 ORDER BY id DESC')]


def coverage(c, names):
    sk = MES.seed('skills.json')
    rule, today = sk['rule'], plant_now(c).date().isoformat()
    absent = {r['associate']: dict(r) for r in c.execute('SELECT * FROM absences WHERE date=?', (today,))}
    rows = []
    for p in sk['processes']:
        prof = [a for a in sk['associates'] if a['levels'][p['id']] >= rule['proficient_level']]
        present = [a for a in prof if a['id'] not in absent]
        level = 'ok'
        if p['safety_critical'] and len(present) < rule['safety_critical_min_present']:
            level = 'warning'
        elif len(present) < rule['plant_target_present']:
            level = 'note'
        rows.append(dict(p, proficient=len(prof), present=len(present), level=level,
                         cover=[a['name'] for a in present]))
    people = [dict(a, absent=absent.get(a['id'])) for a in sk['associates']]
    return dict(date=today, shift=_shift(plant_now(c)), rule=rule, processes=rows, people=people,
                levels=sk['levels'], warnings=sum(r['level'] == 'warning' for r in rows))


def summary(c, names):
    us = units(c)
    chs = [dict(ch) for ch in c.execute('SELECT * FROM changes ORDER BY ts DESC')]
    flags = {}
    for ch in chs:
        ch['flagged'] = flagged(c, ch)
        ch['by_name'] = names(ch['by_user'])
        for f in ch['flagged']:
            chk = c.execute('SELECT * FROM change_checks WHERE change_id=? AND serial=?', (ch['id'], f['serial'])).fetchone()
            f['check'] = dict(chk) if chk else None
            if not chk:
                flags[f['serial']] = flags.get(f['serial'], 0) + 1
    open_defects = {r['serial']: r['n'] for r in c.execute(
        "SELECT serial, COUNT(*) n FROM defects WHERE status='open' GROUP BY serial")}
    for u in us:
        u['at'] = where(u)
        u['open_checks'] = flags.get(u['serial'], 0)
        u['open_defects'] = open_defects.get(u['serial'], 0)
        u['oos'] = len(out_of_spec(u))
        u['here'] = [st['code'] for st in u['steps'] if st['status'] == 'in_progress']
        u['ready'] = u['at'].startswith('Finished')
        del u['steps']
    finds = [dict(f) for f in c.execute('SELECT * FROM findings ORDER BY reported DESC')]
    for f in finds:
        d = c.execute("SELECT * FROM defects WHERE source='dealer' AND ref=?", (f['id'],)).fetchone()
        f['defect'] = dict(d) if d else None
    watch = [dict(w) | {'by_name': names(w['by_user'])} for w in c.execute('SELECT * FROM watch_items ORDER BY id DESC')]
    return dict(units=us, changes=chs, findings=finds, watch=watch, coverage=coverage(c, names),
                plant_now=_cfg(c, 'plant_now'), source=_cfg(c, 'mes_source'), mode=MES.mode(),
                rejected=int(_cfg(c, 'mes_rejected', '0')), areas=[dict(id=k, name=v[1]) for k, v in AREAS.items()],
                ai=ai_status())


def detail(c, serial, names):
    u = unit(c, serial)
    if not u:
        return None
    u['at'] = where(u)
    u['stops'] = stops_for(c, u)
    u['oos'] = out_of_spec(u)
    u['changes'] = changes_for(c, serial)
    u['watch'] = watch_for(c, u)
    u['findings'] = [dict(f) for f in c.execute('SELECT * FROM findings WHERE serial=?', (serial,))]
    ds = [dict(d) for d in c.execute('SELECT * FROM defects WHERE serial=? ORDER BY id DESC', (serial,))]
    for d in ds:
        d['by_name'] = names(d['by_user'])
        s = c.execute('SELECT * FROM suggestions WHERE defect_id=? ORDER BY id DESC LIMIT 1', (d['id'],)).fetchone()
        if s:
            s = dict(s)
            s['candidates'] = json.loads(s['candidates'])
            s['decided_name'] = names(s['decided_by']) if s['decided_by'] else ''
        d['suggestion'] = s
    u['defects'] = ds
    u['can_check_cvi'] = step_of(u, 'CVI')['status'] in ('in_progress', 'done')
    return u


# ---------- writes (plant data only; never the MES or machine controls) ----------
def log_change(c, uid, d, allowed_areas):
    kind, area, desc = str(d.get('kind', '')), str(d.get('area', '')), str(d.get('description', '')).strip()
    errs = {}
    if kind not in KINDS:
        errs['cpKind'] = 'Choose what changed: man, method, material or machine.'
    if area not in AREAS:
        errs['cpArea'] = 'Choose the area where it changed.'
    elif allowed_areas is not None and area not in allowed_areas:
        errs['cpArea'] = 'You can log changes for your own line only.'
    if len(desc) < 15:
        errs['cpDesc'] = 'Describe the change (at least 15 characters), for example "New supplier lot 26-1192 loaded".'
    elif len(desc) > 400:
        errs['cpDesc'] = 'Keep the description under 400 characters.'
    if errs:
        raise UnitError(errs)
    ts = _iso(plant_now(c))
    cur = c.execute('INSERT INTO changes(kind,area,step,ts,by_user,description) VALUES (?,?,?,?,?,?)',
                    (kind, area, AREAS[area][0], ts, uid, desc))
    ch = dict(c.execute('SELECT * FROM changes WHERE id=?', (cur.lastrowid,)).fetchone())
    return ch | {'flagged': flagged(c, ch)}


def record_check(c, uid, d):
    cid, serial, result, note = d.get('change'), str(d.get('serial', '')), d.get('result'), str(d.get('note', '')).strip()
    ch = c.execute('SELECT * FROM changes WHERE id=?', (cid,)).fetchone() if isinstance(cid, int) else None
    if not ch:
        raise UnitError({'check': 'That change point no longer exists. Refresh the page.'})
    if serial not in [f['serial'] for f in flagged(c, dict(ch))]:
        raise UnitError({'check': f'{serial} is not flagged by this change point.'})
    u = unit(c, serial)
    if step_of(u, 'CVI')['status'] == 'pending':
        raise UnitError({'check': f'{serial} has not reached CVI yet. Record the check when it does.'})
    if c.execute('SELECT 1 FROM change_checks WHERE change_id=? AND serial=?', (cid, serial)).fetchone():
        raise UnitError({'check': 'This check is already recorded.'})
    errs = {}
    if result not in ('pass', 'fail'):
        errs['checkResult'] = 'Choose pass or fail.'
    if result == 'fail' and len(note) < 10:
        errs['checkNote'] = 'Describe what you found (at least 10 characters).'
    if errs:
        raise UnitError(errs)
    ts = _cfg(c, 'plant_now')
    c.execute('INSERT INTO change_checks VALUES (?,?,?,?,?,?)', (cid, serial, result, note, uid, ts))
    defect = None
    if result == 'fail':
        cur = c.execute("INSERT INTO defects(serial,area,text,source,ref,ts,by_user) VALUES (?,?,?,?,?,?,?)",
                        (serial, ch['area'], note, 'cvi', f'change {cid}', ts, uid))
        defect = cur.lastrowid
    return dict(defect=defect)


def set_absence(c, uid, d):
    sk = MES.seed('skills.json')
    aid = str(d.get('associate', ''))
    if aid not in {a['id'] for a in sk['associates']}:
        raise UnitError({'absence': 'Unknown associate.'})
    today = plant_now(c).date().isoformat()
    c.execute('DELETE FROM absences WHERE associate=? AND date=?', (aid, today))
    if d.get('absent'):
        kind = d.get('kind') if d.get('kind') in ('planned', 'sudden') else 'sudden'
        c.execute('INSERT INTO absences(associate,date,kind,shift,by_user,ts) VALUES (?,?,?,?,?,?)',
                  (aid, today, kind, _shift(plant_now(c)), uid, _cfg(c, 'plant_now')))


def add_watch(c, uid, d):
    area, text = str(d.get('area', '')), str(d.get('text', '')).strip()
    errs = {}
    if area not in AREAS:
        errs['watchArea'] = 'Choose the area to watch.'
    if len(text) < 15:
        errs['watchText'] = 'Say what CVI should check (at least 15 characters).'
    if errs:
        raise UnitError(errs)
    c.execute('INSERT INTO watch_items(area,text,source,by_user,ts) VALUES (?,?,?,?,?)',
              (area, text, str(d.get('source', ''))[:60], uid, _cfg(c, 'plant_now')))


def close_watch(c, wid):
    c.execute('UPDATE watch_items SET active=0 WHERE id=?', (wid,))


def _reading(serial, code, i, lo, hi, nd=1):
    h = int(hashlib.sha256(f'{serial}{code}{i}'.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return round(lo + (hi - lo) * h, nd)


def new_readings(serial, code, decal):
    if code in ('FW', 'MW'):
        return [dict(name='Weld current', value=_reading(serial, code, 0, 236, 257), unit='A', low=230, high=260),
                dict(name='Wire feed', value=_reading(serial, code, 1, 9.3, 10.2), unit='m/min', low=9.2, high=10.4)]
    if code in ('FP', 'MP'):
        return [dict(name='Booth 2 humidity', value=_reading(serial, code, 0, 47, 61, 0), unit='% RH', low=40, high=65),
                dict(name='Dry film thickness', value=_reading(serial, code, 1, 63, 78, 0), unit='µm', low=60, high=None),
                dict(name='Cure oven temperature', value=_reading(serial, code, 2, 179, 191, 0), unit='°C', low=175, high=195)]
    if code == 'MA':
        return [dict(name='Mast bolt torque check', value='Pass', unit='', low=None, high=None)]
    if code == 'TA':
        return [dict(name='Counterweight lifter position', value=_reading(serial, code, 0, 1178.6, 1182.9), unit='mm', low=1175, high=1185),
                dict(name='Counterweight rotate position', value=_reading(serial, code, 1, 50.9, 51.9), unit='deg', low=50.5, high=52.5),
                dict(name='Decal language', value=decal, unit='', low=None, high=None),
                dict(name='Steer cable', value='18AR05', unit='', low=None, high=None)]
    if code == 'CVI':
        return [dict(name='CVI checklist', value='Pass', unit='', low=None, high=None)]
    return []


def advance(c, serial):
    """Demo control: the MES reports the next step events for one unit, as it would during the shift."""
    u = unit(c, serial)
    if not u:
        raise UnitError({'advance': 'Unknown unit.'})
    if u['status'] == 'shipped':
        raise UnitError({'advance': f'{serial} has shipped.'})
    now = plant_now(c) + timedelta(minutes=ADVANCE_MINUTES)
    stamp = _iso(now)
    _set(c, 'plant_now', stamp)
    for s in u['steps']:
        if s['status'] == 'in_progress':
            s['status'], s['end'] = 'done', stamp
            s['readings'] = new_readings(serial, s['code'], u['decal'])
    done = {s['code'] for s in u['steps'] if s['status'] == 'done'}
    started = []
    for s in u['steps']:
        if s['status'] == 'pending' and all(x in done for x in DEPS[s['code']]):
            if s['code'] == 'SHIP' and not d_ok_to_ship(c, serial):
                continue
            s['status'], s['start'], s['shift'] = 'in_progress', stamp, _shift(now)
            started.append(s['name'])
            if s['code'] == 'SHIP':
                s['status'], s['end'] = 'done', stamp
                u['status'] = 'shipped'
    c.execute('UPDATE units SET steps=?, status=? WHERE serial=?', (json.dumps(u['steps'], ensure_ascii=False),
                                                                     u['status'], serial))
    return dict(started=started, plant_now=stamp)


def d_ok_to_ship(c, serial):
    """A unit with an open defect or an unchecked change point does not ship."""
    if c.execute("SELECT 1 FROM defects WHERE serial=? AND status='open'", (serial,)).fetchone():
        return False
    for ch in c.execute('SELECT * FROM changes'):
        if serial in [f['serial'] for f in flagged(c, dict(ch))] and not c.execute(
                'SELECT 1 FROM change_checks WHERE change_id=? AND serial=?', (ch['id'], serial)).fetchone():
            return False
    return True


# ---------- Cause Finder agent ----------
def evidence(c, defect, u):
    """Everything on this unit's record that could explain the defect, each with a stable id the agent must cite."""
    ev = []
    area = defect['area']
    for r in out_of_spec(u):
        lim = f"min {r['low']}" if r['high'] is None else f"{r['low']} to {r['high']}"
        ev.append(dict(id=f"R-{r['step']}-{r['idx']}", kind='Reading out of spec', area=r['area'],
                       text=f"{step_of(u, r['step'])['name']}: {r['name']} {r['value']} {r['unit']} (spec {lim} {r['unit']})",
                       same_area=r['area'] == area))
    for s in stops_for(c, u):
        m, sec = divmod(s['seconds'], 60)
        ev.append(dict(id=f"S-{s['id']}", kind='Andon stop', area=s['area'],
                       text=f"{step_of(u, s['step'])['name']} stopped {m} min {sec:02d} s while this unit was there: {s['reason']}",
                       same_area=s['area'] == area))
    for ch in changes_for(c, u['serial']):
        ev.append(dict(id=f"C-{ch['id']}", kind=f"{ch['kind']} change", area=ch['area'],
                       text=f"{AREAS[ch['area']][1]}: {ch['description']} ({ch['ts'][:16].replace('T', ' ')})",
                       same_area=ch['area'] == area))
    return ev


WHAT_TO_CHECK = {
    'Reading out of spec': 'Check why the reading left its limit on that shift and whether other units in the same window show it.',
    'Andon stop': 'Check what happened to units held in the station during the stop.',
    'Man change': 'Check the standard work for that process with the team leader; this is about the process, not the person.',
    'Method change': 'Compare the new method with the old one on the affected units.',
    'Material change': 'Check the material lot against the specification and pull a sample from the same lot.',
    'Machine change': 'Check the machine settings after the change against the setup sheet.',
}


RELEVANT = [(('paint', 'coat', 'chip', 'peel', 'flake', 'run', 'sag', 'blister'), ('film', 'humidity', 'oven', 'paint')),
            (('weld', 'spatter', 'porosity', 'crack', 'seam'), ('weld', 'wire')),
            (('torque', 'bolt', 'loose'), ('torque',)),
            (('counterweight',), ('counterweight',))]


def relevance(defect_text, e):
    t, x = defect_text.lower(), e['text'].lower()
    return sum(1 for keys, hits in RELEVANT if any(k in t for k in keys) and any(h in x for h in hits))


def rules_rank(defect, ev):
    """Deterministic fallback: same area first, then evidence that matches the kind of defect, then readings out of
    spec before stops before change points."""
    weight = {'Reading out of spec': 3, 'Andon stop': 2}
    ranked = sorted(ev, key=lambda e: (not e['same_area'], -relevance(defect['text'], e), -weight.get(e['kind'], 1), e['id']))
    out = []
    for e in ranked[:3]:
        rel = relevance(defect['text'], e)
        strength = 'strong' if e['same_area'] and rel else 'medium' if e['same_area'] else 'weak'
        if e['kind'] == 'Reading out of spec':
            step, rest = e['text'].split(': ', 1)
            cause = f"{rest.split(' (spec')[0]} at {step.lower()}, outside its limit"
        else:
            cause = e['text'].split(': ', 1)[-1]
        out.append(dict(cause=cause, evidence=[e['id']], strength=strength,
                        why=f"{e['kind']} {'in the same area as the defect' if e['same_area'] else 'in another area on this unit'}"
                            + (', and it matches the kind of defect.' if rel else '.'),
                        check=WHAT_TO_CHECK.get(e['kind'], 'Check this item on the floor.')))
    return out


PRESET = None   # (text, model) handed in by the hosted page, which asks Claude itself; used for one call


def ai_status():
    if os.environ.get('AI_BRIDGE'):
        return dict(live=True, model=os.environ['AI_BRIDGE'])
    key = bool(os.environ.get('ANTHROPIC_API_KEY'))
    return dict(live=key, model=os.environ.get('ANTHROPIC_MODEL', 'claude-sonnet-5-5') if key else '')


def llm_messages(defect, u, ev):
    system = ('You help a quality lead at a forklift plant find where a defect most likely came from. Use ONLY the '
              'evidence list you are given and cite evidence ids exactly. Never blame a person; a staffing change is '
              'about the process. Answer with JSON only: {"candidates":[{"cause":str,"evidence":[ids],'
              '"strength":"strong"|"medium"|"weak","why":str,"check":str}]} with at most 3 candidates, most likely first.')
    user = json.dumps(dict(defect=dict(text=defect['text'], area=AREAS.get(defect['area'], ('', defect['area']))[1]),
                           unit=dict(serial=u['serial'], model=u['model']),
                           evidence=[{k: e[k] for k in ('id', 'kind', 'text', 'same_area')} for e in ev]))
    return system, user


def prompt_for(c, defect_id):
    """The model request for a defect, for a host that calls the model itself (the hosted page). None if not needed."""
    d = c.execute("SELECT * FROM defects WHERE id=? AND status='open'", (defect_id,)).fetchone() if isinstance(defect_id, int) else None
    if not d:
        return None
    d = dict(d)
    u = unit(c, d['serial'])
    ev = evidence(c, d, u)
    if not ev:
        return None
    system, user = llm_messages(d, u, ev)
    return dict(system=system, user=user)


def llm_rank(defect, u, ev):
    """Live path: a real model call with a strict JSON answer. Raises on any problem; the caller falls back."""
    global PRESET
    if PRESET:
        (text, model), PRESET = PRESET, None
        return parse_candidates(text, ev), model
    key = os.environ.get('ANTHROPIC_API_KEY')
    if not key:
        raise RuntimeError('no key')
    model = os.environ.get('ANTHROPIC_MODEL', 'claude-sonnet-5-5')
    system, user = llm_messages(defect, u, ev)
    body = json.dumps(dict(model=model, max_tokens=900, system=system,
                           messages=[dict(role='user', content=user)])).encode()
    req = urllib.request.Request('https://api.anthropic.com/v1/messages', data=body, method='POST', headers={
        'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    with urllib.request.urlopen(req, timeout=15) as r:
        resp = json.loads(r.read())
    text = ''.join(b.get('text', '') for b in resp.get('content', []) if b.get('type') == 'text')
    return parse_candidates(text, ev), model


def parse_candidates(text, ev):
    text = text[text.find('{'):text.rfind('}') + 1]
    cands = json.loads(text)['candidates']
    ids = {e['id'] for e in ev}
    clean = []
    for x in cands[:3]:   # keep only candidates whose citations exist on this unit's record
        cited = [i for i in x.get('evidence', []) if i in ids]
        if cited and x.get('strength') in ('strong', 'medium', 'weak'):
            clean.append(dict(cause=str(x['cause'])[:300], evidence=cited, strength=x['strength'],
                              why=str(x.get('why', ''))[:300], check=str(x.get('check', ''))[:300]))
    if not clean:
        raise ValueError('no valid candidates')
    return clean


def suggest(c, uid, defect_id):
    d = c.execute('SELECT * FROM defects WHERE id=?', (defect_id,)).fetchone() if isinstance(defect_id, int) else None
    if not d:
        raise UnitError({'suggest': 'Unknown defect.'})
    d = dict(d)
    if d['status'] != 'open':
        raise UnitError({'suggest': 'A cause is already confirmed for this defect.'})
    u = unit(c, d['serial'])
    ev = evidence(c, d, u)
    note = ''
    if not ev:
        cands, source, model = [], 'rules', ''
        note = 'Nothing on this unit\'s record points to a cause. Check the unit on the floor.'
    else:
        try:
            cands, model = llm_rank(d, u, ev)
            source = 'live'
        except Exception as e:   # offline, no key, timeout, bad JSON: the demo keeps working on the rules
            cands, source, model = rules_rank(d, ev), 'rules', ''
            note = '' if not (os.environ.get('ANTHROPIC_API_KEY') or os.environ.get('AI_BRIDGE')) else f'Live model unavailable ({type(e).__name__}); rules used.'
    evmap = {e['id']: e for e in ev}
    for x in cands:
        x['evidence'] = [evmap[i] for i in x['evidence']]
    cur = c.execute('INSERT INTO suggestions(defect_id,ts,source,model,candidates,note) VALUES (?,?,?,?,?,?)',
                    (defect_id, _cfg(c, 'plant_now'), source, model, json.dumps(cands, ensure_ascii=False), note))
    return dict(id=cur.lastrowid, source=source, model=model, candidates=cands, note=note)


def decide(c, uid, d):
    sid = d.get('suggestion')
    s = c.execute('SELECT * FROM suggestions WHERE id=?', (sid,)).fetchone() if isinstance(sid, int) else None
    if not s:
        raise UnitError({'decide': 'That suggestion no longer exists. Ask the agent again.'})
    if s['decision']:
        raise UnitError({'decide': 'This suggestion was already decided.'})
    cands = json.loads(s['candidates'])
    choice = d.get('choice')
    note = str(d.get('note', '')).strip()
    if choice == 'none':
        if len(note) < 10:
            raise UnitError({'decideNote': 'Say why none of these fit (at least 10 characters).'})
        c.execute("UPDATE suggestions SET decided_by=?, decision='rejected', chosen=?, decided_ts=? WHERE id=?",
                  (uid, note, _cfg(c, 'plant_now'), sid))
        return dict(confirmed=None)
    if not isinstance(choice, int) or not 0 <= choice < len(cands):
        raise UnitError({'decide': 'Choose one of the suggested causes, or "None of these".'})
    cause = cands[choice]['cause'] + (f' · {note}' if note else '')
    c.execute("UPDATE suggestions SET decided_by=?, decision='confirmed', chosen=?, decided_ts=? WHERE id=?",
              (uid, cause, _cfg(c, 'plant_now'), sid))
    c.execute("UPDATE defects SET status='cause confirmed', cause=? WHERE id=?", (cause, s['defect_id']))
    return dict(confirmed=cause)
