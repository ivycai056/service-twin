"""Rec 2 and Rec 3 pieces added in v25.

- Line checkpoint (Rec 2): an edge vision station at the Frame Paint exit runs in shadow mode next to the
  inspector. The camera's call and the inspector's call are stored side by side; the line lead decides.
  Camera results are simulated in this demo; the station would run on an edge computer at the line and send
  results only (no video) into the EIL.
- Impact-to-incident (Rec 2): an impact or a failed pre-shift checklist from the merged telematics feed locks
  the truck out until a technician inspects it and a supervisor clears it in person.
- Pilot review (Rec 3): each pilot shows its KPIs against targets at its milestone; a person decides to
  expand, hold or stop. Overrides of AI recommendations are kept with a reason, and agents move up the L0-L3
  scale only through a reviewed request.
Numbers marked 'example' are illustrative targets and baselines, not TMHNA data.
"""
import json
from datetime import datetime, timedelta, timezone

SCHEMA = '''
CREATE TABLE IF NOT EXISTS checkpoint(id INTEGER PRIMARY KEY, ts TEXT, serial TEXT, camera TEXT, camera_defect TEXT,
                                      confidence REAL, inspector TEXT, inspector_defect TEXT, kind TEXT,
                                      decision TEXT DEFAULT '', decided_by TEXT DEFAULT '', note TEXT DEFAULT '',
                                      history INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS incidents(id INTEGER PRIMARY KEY, truck TEXT, ts TEXT, source TEXT, kind TEXT, detail TEXT,
                                     status TEXT, inspected_by TEXT DEFAULT '', inspection TEXT DEFAULT '',
                                     result TEXT DEFAULT '', inspected_ts TEXT DEFAULT '', cleared_by TEXT DEFAULT '',
                                     cleared_ts TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS overrides(id INTEGER PRIMARY KEY, ts TEXT, user TEXT, agent TEXT, subject TEXT,
                                     recommendation TEXT, decision TEXT, reason TEXT, pilot TEXT);
CREATE TABLE IF NOT EXISTS pilots(id TEXT PRIMARY KEY, status TEXT, decided_by TEXT DEFAULT '', decided_ts TEXT DEFAULT '',
                                  note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS level_requests(id INTEGER PRIMARY KEY, agent TEXT, from_level TEXT, to_level TEXT, change TEXT,
                                          evidence TEXT, pilot TEXT, reviewer TEXT, status TEXT, decided_by TEXT DEFAULT '',
                                          decided_ts TEXT DEFAULT '', note TEXT DEFAULT '');
'''
TABLES = ('checkpoint', 'incidents', 'overrides', 'pilots', 'level_requests')

STATION = dict(id='CP-FP', name='Frame Paint exit checkpoint', plant='C100', area='C100-PAINT', mode='shadow',
               since='2026-12-01', sensors='Two area-scan cameras, fixed lighting', compute='Edge computer at the station',
               three_d='Not installed: add a 3D sensor (lidar or laser scanner) only if fit and size defects show up')
SHADOW_TARGET = 300        # units to compare before the shadow-mode review (example)
AGREE_TARGET = 95.0        # agreement with inspectors needed to move past shadow mode (example)

# Units that arrive at the station next in the demo (camera, inspector). Serials are Plant 5 units in the MES export.
QUEUE = [
    dict(serial='P5-61181', camera='pass', camera_defect='', confidence=0.97, inspector='pass', inspector_defect='', kind='visual'),
    dict(serial='P5-61182', camera='flag', camera_defect='Thin dry film on the left frame rail', confidence=0.91,
         inspector='flag', inspector_defect='Thin film, left rail, about 52 µm', kind='visual'),
    dict(serial='P5-61183', camera='pass', camera_defect='', confidence=0.96, inspector='pass', inspector_defect='', kind='visual'),
    dict(serial='P5-61184', camera='flag', camera_defect='Possible paint run on the counterweight face', confidence=0.64,
         inspector='pass', inspector_defect='', kind='visual'),
    dict(serial='P5-61185', camera='pass', camera_defect='', confidence=0.95, inspector='flag',
         inspector_defect='Rear bracket gap 2.6 mm, over the 2.0 mm limit', kind='fit'),
]
INSPECTOR = 'Lakshmi Narayan (CP-FP inspector)'

INCIDENTS = [
    dict(truck='R-2088', ts='2026-12-08T09:12:00Z', source='iWAREHOUSE impact sensor', kind='impact',
         detail='High impact, 3.4 g, rear left, at 4.1 mph. The truck limited itself to crawl speed.'),
    dict(truck='T-1042', ts='2026-12-08T11:40:00Z', source='MyInsights pre-shift checklist', kind='checklist',
         detail='Failed pre-shift checklist: horn does not sound. Operator marked the truck unsafe to use.'),
]

PILOTS = [
    dict(id='eil', rec='Rec 1', name='EIL pilot: dealer quoting on released APIs only', scope='Toyota dealer D1, quoting',
         milestone='Day 90 review', due='2027-03-31', owner='manager', reviewer='Dana Brooks (pilot owner) with the TMH sponsor'),
    dict(id='f2f', rec='Rec 2', name='Fault to fix and impact to incident at pilot dealers', scope='Toyota D1 and Raymond D2',
         milestone='Week 12 review', due='2027-05-14', owner='manager', reviewer='Dana Brooks (pilot owner) with both brand sponsors'),
    dict(id='checkpoint', rec='Rec 2', name='Line checkpoint in shadow mode', scope='Columbus Plant 5, Frame Paint exit',
         milestone=f'Shadow-mode review after {SHADOW_TARGET} units', due='2027-01-29', owner='mgr-p',
         reviewer='Greg Holt (maintenance supervisor) with the plant manager'),
]

LEVEL_REQUESTS = [
    dict(agent='triage', from_level='L0', to_level='L1', pilot='f2f', reviewer='manager',
         change='Draft the service order for the technician to confirm, instead of only opening the job',
         evidence='In the fault-to-fix pilot the agent matched the right asset and fault on 212 of 223 jobs (95.1%). '
                  'Technicians overrode 11 matches, each with a reason.'),
]


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def create(c):
    c.executescript(SCHEMA)


def _history():
    """47 units already compared in shadow mode since Dec 1 (deterministic). Mix: 37 both pass, 5 both flag,
    3 camera only (1 confirmed on recheck, 2 false alarms from glare), 2 inspector only (fit defects)."""
    base = datetime(2026, 12, 1, 7, 10, tzinfo=timezone.utc)
    special = {
        4: ('flag', 'Thin dry film on the right rail', 0.88, 'flag', 'Thin film, right rail', 'visual'),
        9: ('flag', 'Glare on the carrier hook read as a paint run', 0.58, 'pass', '', 'visual'),
        13: ('flag', 'Missing serial plate label', 0.94, 'flag', 'Serial label missing', 'visual'),
        17: ('pass', '', 0.93, 'flag', 'Mounting hole misaligned by about 3 mm', 'fit'),
        21: ('flag', 'Run on the mast channel', 0.83, 'flag', 'Paint run, mast channel', 'visual'),
        26: ('flag', 'Overspray on the hydraulic fitting', 0.77, 'pass', '', 'visual'),
        30: ('flag', 'Thin dry film on the left rail', 0.9, 'flag', 'Thin film, left rail', 'visual'),
        34: ('flag', 'Glare on the carrier hook read as a paint run', 0.55, 'pass', '', 'visual'),
        38: ('pass', '', 0.92, 'flag', 'Step bracket gap over limit', 'fit'),
        42: ('flag', 'Thin dry film at the counterweight edge', 0.86, 'flag', 'Thin film, counterweight edge', 'visual'),
    }
    rows = []
    for i in range(47):
        ts = base + timedelta(hours=i * 3 + (i % 4) * 0.4)
        cam, cdef, conf, ins, idef, kind = special.get(i, ('pass', '', round(0.9 + (i * 7 % 9) / 100, 2), 'pass', '', 'visual'))
        decision = 'hold' if 'flag' in (ins,) else 'run'
        note = 'Recheck confirmed: overspray on the fitting was real' if i == 26 else ''
        both_pass = cam == ins == 'pass'
        rows.append((ts.isoformat(timespec='seconds'), f'P5-60{700 + i * 5}', cam, cdef, conf, ins, idef, kind, decision,
                     '' if both_pass else ('Rosa Delgado' if i % 2 else 'Tomás Herrera'), note, 1))
    return rows


def load(c, reset=False):
    if reset:
        for t in TABLES:
            c.execute(f'DELETE FROM {t}')
    if c.execute('SELECT 1 FROM pilots').fetchone():
        return
    c.executemany('INSERT INTO checkpoint(ts,serial,camera,camera_defect,confidence,inspector,inspector_defect,kind,'
                  'decision,decided_by,note,history) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)', _history())
    for x in INCIDENTS:
        c.execute("INSERT INTO incidents(truck,ts,source,kind,detail,status) VALUES (?,?,?,?,?,'locked')",
                  (x['truck'], x['ts'], x['source'], x['kind'], x['detail']))
    for pl in PILOTS:
        c.execute("INSERT INTO pilots(id,status) VALUES (?,'running')", (pl['id'],))
    for r in LEVEL_REQUESTS:
        c.execute("INSERT INTO level_requests(agent,from_level,to_level,change,evidence,pilot,reviewer,status) "
                  "VALUES (?,?,?,?,?,?,?,'pending')",
                  (r['agent'], r['from_level'], r['to_level'], r['change'], r['evidence'], r['pilot'], r['reviewer']))
    c.execute("INSERT OR REPLACE INTO config VALUES ('cp_next','0')")


# ---------------- line checkpoint ----------------
def _cfg(c, k, d='0'):
    r = c.execute('SELECT value FROM config WHERE key=?', (k,)).fetchone()
    return r[0] if r else d


def checkpoint_stats(c):
    rows = [dict(r) for r in c.execute('SELECT * FROM checkpoint ORDER BY id')]
    done = [r for r in rows if r['decision'] or r['camera'] == r['inspector'] == 'pass']
    both = sum(1 for r in rows if r['camera'] == 'flag' and r['inspector'] == 'flag')
    cam_only = sum(1 for r in rows if r['camera'] == 'flag' and r['inspector'] == 'pass')
    ins_only = sum(1 for r in rows if r['camera'] == 'pass' and r['inspector'] == 'flag')
    agree = len(rows) - cam_only - ins_only
    return dict(checked=len(rows), both=both, camera_only=cam_only, inspector_only=ins_only,
                fit_missed=sum(1 for r in rows if r['camera'] == 'pass' and r['inspector'] == 'flag' and r['kind'] == 'fit'),
                agreement=round(100 * agree / len(rows), 1) if rows else 0.0, decided=len(done),
                confirmed_camera_only=sum(1 for r in rows if r['camera'] == 'flag' and r['inspector'] == 'pass' and 'confirmed' in r['note'].lower()))


def checkpoint_state(c):
    rows = [dict(r) for r in c.execute('SELECT * FROM checkpoint ORDER BY id DESC LIMIT 8')]
    pending = next((r for r in rows if not r['decision'] and 'flag' in (r['camera'], r['inspector'])), None)
    nxt = int(_cfg(c, 'cp_next'))
    return dict(station=STATION, stats=checkpoint_stats(c), recent=rows, pending=pending,
                queued=len(QUEUE) - nxt, next_serial=QUEUE[nxt]['serial'] if nxt < len(QUEUE) else '',
                shadow_target=SHADOW_TARGET, agree_target=AGREE_TARGET, inspector=INSPECTOR)


class CheckpointError(Exception):
    def __init__(self, fields):
        super().__init__('Check the highlighted items.')
        self.fields = fields


def checkpoint_next(c):
    """The next unit reaches the station: the camera result (simulated) and the inspector's call are recorded."""
    if c.execute("SELECT 1 FROM checkpoint WHERE decision='' AND (camera='flag' OR inspector='flag')").fetchone():
        raise CheckpointError({'cpNext': 'Decide on the flagged unit first.'})
    nxt = int(_cfg(c, 'cp_next'))
    if nxt >= len(QUEUE):
        raise CheckpointError({'cpNext': 'No more units are queued in this demo. Reset the demo to replay.'})
    q = QUEUE[nxt]
    flagged = 'flag' in (q['camera'], q['inspector'])
    c.execute('INSERT INTO checkpoint(ts,serial,camera,camera_defect,confidence,inspector,inspector_defect,kind,decision,decided_by) '
              'VALUES (?,?,?,?,?,?,?,?,?,?)',
              (_now(), q['serial'], q['camera'], q['camera_defect'], q['confidence'], q['inspector'], q['inspector_defect'],
               q['kind'], '' if flagged else 'run', ''))
    c.execute("INSERT OR REPLACE INTO config VALUES ('cp_next',?)", (str(nxt + 1),))
    return q


def checkpoint_decide(c, uid, name, d):
    row = c.execute("SELECT * FROM checkpoint WHERE id=? AND decision=''", (d.get('id'),)).fetchone()
    if not row:
        raise CheckpointError({'cpDecide': 'That unit is no longer waiting for a decision.'})
    row = dict(row)
    decision, note = str(d.get('decision', '')), str(d.get('note', '')).strip()
    if decision not in ('hold', 'run'):
        raise CheckpointError({'cpDecide': 'Choose Hold the unit or Keep it moving.'})
    camera_says = 'hold' if row['camera'] == 'flag' else 'run'
    overriding = decision != camera_says
    if overriding and len(note) < 10:
        raise CheckpointError({'cpNote': "You are going against the camera's call: say why (at least 10 characters)."})
    c.execute('UPDATE checkpoint SET decision=?, decided_by=?, note=? WHERE id=?', (decision, name, note, row['id']))
    if overriding:
        add_override(c, uid, 'vision', f"Unit {row['serial']} at {STATION['name']}",
                     'Hold' if camera_says == 'hold' else 'Keep moving', 'Hold' if decision == 'hold' else 'Kept moving', note, 'checkpoint')
    return dict(row, decision=decision, overriding=overriding)


# ---------------- impact to incident ----------------
def incidents(c, truck_ids):
    return [dict(r) for r in c.execute('SELECT * FROM incidents ORDER BY id') if r['truck'] in truck_ids]


def locked(c, truck):
    return bool(c.execute("SELECT 1 FROM incidents WHERE truck=? AND status!='cleared'", (truck,)).fetchone())


# ---------------- overrides and pilots ----------------
def add_override(c, uid, agent, subject, recommendation, decision, reason, pilot):
    c.execute('INSERT INTO overrides(ts,user,agent,subject,recommendation,decision,reason,pilot) VALUES (?,?,?,?,?,?,?,?)',
              (_now(), uid, agent, subject, recommendation, decision, reason, pilot))


def _kpi(name, unit, baseline, target, current, better='up', source='example'):
    met = None
    if isinstance(current, (int, float)) and isinstance(target, (int, float)):
        met = current >= target if better == 'up' else current <= target
    return dict(name=name, unit=unit, baseline=baseline, target=target, current=current, better=better, source=source, met=met)


def pilot_view(c, names, live):
    """live: dict of numbers the app computes (orders, onboarding, incidents)."""
    st = checkpoint_stats(c)
    ov = [dict(r) for r in c.execute('SELECT * FROM overrides ORDER BY id DESC')]
    for o in ov:
        o['user_name'] = names(o['user'])
    out = []
    for pl in PILOTS:
        row = dict(c.execute('SELECT * FROM pilots WHERE id=?', (pl['id'],)).fetchone())
        mine = [o for o in ov if o['pilot'] == pl['id']]
        if pl['id'] == 'eil':
            kpis = [_kpi('Time to build a dealer quote', 'min', 18.4, 12, 11.6, 'down'),
                    _kpi('New systems connected through onboarding', '', 0, 1, live['connected'], 'up', 'live'),
                    _kpi('Writes posted outside SAP-released APIs', '', 0, 0, live['nonreleased'], 'down', 'live')]
            people = [_kpi('Quoting staff trained before go-live', '%', 0, 100, 100, 'up'),
                      _kpi('Satisfaction with the new quoting screen', 'of 5', 3.2, 4.0, 4.1, 'up')]
        elif pl['id'] == 'f2f':
            kpis = [_kpi('First-time fix rate', '%', 71.0, 80, 78.6, 'up'),
                    _kpi('Downtime from fault to fix', 'hours', 31.5, 24, 26.2, 'down'),
                    _kpi('Jobs with the right part confirmed before the visit', '%', 54, 75, live['confirmed_pct'], 'up', 'live'),
                    _kpi('Lockouts cleared only after an inspection', '%', None, 100, live['cleared_after_inspection'], 'up', 'live')]
            people = [_kpi('Technicians trained on site before go-live', '%', 0, 100, 92, 'up'),
                      _kpi('Service managers coached as coaches', '', 0, 2, 2, 'up'),
                      _kpi('Agent suggestions accepted without edits', '%', None, 85, 88.3, 'up')]
        else:
            kpis = [_kpi('Units compared with inspectors', 'units', 0, SHADOW_TARGET, st['checked'], 'up', 'live'),
                    _kpi('Agreement with inspectors', '%', None, AGREE_TARGET, st['agreement'], 'up', 'live'),
                    _kpi('Defects the camera caught that inspectors missed', '', None, None, st['confirmed_camera_only'], 'up', 'live'),
                    _kpi('Fit or size defects the camera cannot see', '', None, None, st['fit_missed'], 'down', 'live')]
            people = [_kpi('Line leads who set the thresholds on the floor', '', 0, 3, 2, 'up'),
                      _kpi('Inspectors briefed before shadow mode', '%', 0, 100, 100, 'up')]
        scored = [k for k in kpis + people if k['met'] is not None]
        out.append(dict(pl, **row, kpis=kpis, people=people, overrides=mine,
                        met=sum(1 for k in scored if k['met']), scored=len(scored),
                        decided_name=names(row['decided_by']) if row['decided_by'] else ''))
    reqs = [dict(r) for r in c.execute('SELECT * FROM level_requests ORDER BY id')]
    for r in reqs:
        r['decided_name'] = names(r['decided_by']) if r['decided_by'] else ''
    return dict(pilots=out, level_requests=reqs, overrides=ov)


def agent_levels(c):
    """Levels changed through approved requests override the starting level on the agent cards."""
    return {r['agent']: dict(level=r['to_level'], note=f"Moved from {r['from_level']} to {r['to_level']} on "
                             f"{r['decided_ts'][:10]} after the pilot review: {r['change'].lower()}.")
            for r in c.execute("SELECT * FROM level_requests WHERE status='approved' ORDER BY id")}
