"""Columbus main assembly: sensor stations, units on the line, and agent calls (Rec 2 and Rec 3).

Shown as the plant after the rollout: every step has a sensor station, each added once the one before it met its
targets. Agents watch a station and call a person. They never stop, start or move anything. A person decides,
and only a person restarts the line. All data is fictional sample data shaped like the plant tour.
"""
import json
from datetime import datetime, timedelta, timezone

SCHEMA = '''
CREATE TABLE IF NOT EXISTS plant_calls(id TEXT PRIMARY KEY, station TEXT, unit TEXT, agent TEXT, notify TEXT,
    title TEXT, detail TEXT, image TEXT, evidence TEXT, suggestion TEXT, options TEXT, suggested TEXT,
    status TEXT, opened TEXT DEFAULT '', decision TEXT DEFAULT '', note TEXT DEFAULT '', decided_by TEXT DEFAULT '',
    decided TEXT DEFAULT '', queue INTEGER DEFAULT 0, history INTEGER DEFAULT 0, place TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS plant_state(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS plant_requests(id INTEGER PRIMARY KEY, ts TEXT, who TEXT, action TEXT, detail TEXT, to_whom TEXT);
CREATE TABLE IF NOT EXISTS qa_checks(unit TEXT, item TEXT, result TEXT, by_user TEXT, ts TEXT, PRIMARY KEY(unit, item));
'''
TABLES = ('plant_calls', 'plant_state', 'plant_requests', 'qa_checks')

PITCHES = 24
STATIONS = [
    dict(id='weld', name='Frame weld', kind='feeder', sensor='3D laser scan', agent='weldscan', live='May 2027'),
    dict(id='paint', name='Frame paint', kind='feeder', sensor='Cameras and film gauge', agent='paintcheck', live='Dec 2026',
         note='First pilot'),
    dict(id='mast', name='Mast line', kind='feeder', sensor='3D scan of rails', agent='mastfit', live='Jul 2027', joins=12),
    dict(id='kit', name='Kitting', kind='feeder', sensor='Camera over each kit cart', agent='kitcheck', live='Apr 2027'),
    dict(id='storage', name='Parts storage', kind='feeder', sensor='', agent='', live=''),
    dict(id='order', name='Order match', kind='line', sensor='Cameras at pitch 20', agent='ordermatch', live='Sep 2027', pitch=20),
    dict(id='final', name='Final inspection', kind='end', sensor='Cameras and lidar', agent='qahelper', live='Mar 2027'),
]

MODELS = ['8FGCU25', '8FBE20U', '8FGCU30', '8FBCU25', '8FGU15', '8FBE18U']
CUSTOMERS = ['Midwest Grocers DC', 'Hoosier Engine Works', 'Buckeye Lift (dealer stock)', 'Plainfield Retail DC',
             'Lafayette Auto Assembly', 'Ohio Valley Cold Storage', 'Great Lakes Paper', 'Tri-State Beverage']
OPTIONS = [['Side shift', 'LED lights'], ['Cold storage package'], ['Side shift', 'Fork positioner'], ['LED lights'],
           ['Side shift'], ['Cold storage package', 'LED lights', 'Side shift']]

# Where each unit is: final inspection, main line pitches, then the feeder steps.
FINAL_UNIT = '61158'
LINE_FIRST = 61159   # 61159 at pitch 24 ... 61182 at pitch 1
FEEDERS = {'61183': 'paint', '61184': 'paint', '61185': 'weld', '61186': 'weld'}
KIT_UNITS = ['61190']


def _now():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.isoformat(timespec='seconds')


KEY_UNITS = {
    '61190': dict(model='8FBE20U', customer='Ohio Valley Cold Storage', options=['LED lights', 'Side shift']),
    '61184': dict(model='8FGCU25', customer='Midwest Grocers DC', options=['Side shift', 'LED lights', 'Cold storage package']),
    '61158': dict(model='8FGCU25', customer='Hoosier Engine Works', options=['Side shift', 'LED lights', 'Cold storage package', 'Fork positioner']),
    '60972': dict(model='8FBA20U', customer='Northwind Logistics, Indianapolis', options=[], order='1328840'),   # T-1042 in the field
}


def unit_info(serial):
    n = int(serial)
    i = n - 61150
    d = dict(serial=serial, model=MODELS[i % len(MODELS)], order=f'SO-448{100 + i * 7}',
             customer=CUSTOMERS[i % len(CUSTOMERS)], options=OPTIONS[i % len(OPTIONS)])
    return d | KEY_UNITS.get(serial, {})


def where(serial):
    if serial == FINAL_UNIT:
        return dict(step='final', label='Final inspection', pitch=None)
    n = int(serial)
    if LINE_FIRST <= n < LINE_FIRST + PITCHES:
        pitch = PITCHES - (n - LINE_FIRST)
        return dict(step='line', label=f'Main line, pitch {pitch}', pitch=pitch)
    if serial in FEEDERS:
        st = FEEDERS[serial]
        return dict(step=st, label='Frame paint' if st == 'paint' else 'Frame weld', pitch=None)
    if n < 61158:
        return dict(step='shipped', label='Ready to ship', pitch=None)
    return dict(step='scheduled', label='Scheduled', pitch=None)


CALLS = [
    dict(id='KC-0412', station='kit', unit='61190', agent='kitcheck', notify='lead', place='Kitting, cart K-14',
         title='Kit for unit 61190 is one part short',
         detail='The kit for unit 61190 is missing the LED light kit its order calls for.',
         image='assets/cam-kit.jpg',
         evidence=dict(kind='kit', cart='K-14', leaves='The cart leaves for pitch 9 in about 6 minutes.',
                       items=[['Hardware set, 8FBE20U', 1, 1], ['Hydraulic hoses, mast', 2, 2], ['Steering wheel', 1, 1],
                              ['Wiring harness, cab', 1, 1], ['LED light kit (option on the order)', 1, 0]],
                       boxes=[[136, 45, 92, 105, 'ok'], [242, 45, 106, 105, 'ok'], [364, 45, 120, 105, 'ok'],
                              [136, 167, 152, 130, 'ok'], [303, 167, 182, 130, 'ok'], [500, 60, 88, 230, 'miss']],
                       label='LED light kit missing'),
         suggestion='Hold the cart until the light kit is added. It takes about 3 minutes from storage A-12-03.',
         options=[dict(key='hold', label='Hold the cart, add the light kit', effect='kit-hold'),
                  dict(key='send', label='Send the cart, add it at pitch 9', effect='kit-send')],
         suggested='hold', status='queued', queue=2),   # v29: the thread starts from the field, so the kit call waits
    dict(id='PC-1187', station='paint', unit='61184', agent='paintcheck', notify='lead', place='Frame paint, left side camera',
         title='Thin paint on unit 61184',
         detail='The left side camera saw thin paint on the left frame rail. The film gauge read 52 µm, target 70 to 90.',
         image='assets/cam-paint.jpg',
         evidence=dict(kind='paint', leaves='The unit is 4 carriers from the cure oven.',
                       readings=[['61184', '52 µm', '78 µm'], ['61183', '74 µm', '80 µm'], ['61182', '76 µm', '79 µm']],
                       target='70 to 90 µm', reading_note='Only this unit is low, so it looks like a single miss at the left gun, not a booth problem.',
                       boxes=[[150, 200, 330, 60, 'miss']], label='Thin paint, 91% sure'),
         suggestion='Send the unit to touch-up and keep the line running.',
         options=[dict(key='touchup', label='Keep running, send 61184 to touch-up', effect='touchup'),
                  dict(key='stop', label='Stop the line', effect='stop')],
         suggested='touchup', status='queued', queue=1),
    dict(id='QA-0331', station='final', unit='61158', agent='qahelper', notify='quality', place='Final inspection bay 2',
         title='Final inspection, unit 61158',
         detail='Lidar measured forward mast tilt at 6.6°. The limit is 6.0°.',
         image='assets/cam-final.jpg',
         evidence=dict(kind='qa', points=1042, measured=386,
                       checks=[['Overall dimensions', 'Within limits', 'ok', 'Lidar'], ['Mast tilt, forward', '6.6°, limit 6.0°', 'bad', 'Lidar'],
                               ['Options match the order', 'All present', 'ok', 'Camera'], ['Decals and labels', 'All present', 'ok', 'Camera']],
                       manual=['Horn, lights and alarms', 'Test drive and lift'],
                       boxes=[[262, 86, 250, 36, 'label']], label='Mast tilt 6.6°, limit 6.0°'),
         suggestion='Send the unit to rework for mast tilt before sign-off.',
         options=[dict(key='rework', label='Send to rework: mast tilt', effect='rework'),
                  dict(key='signoff', label='Sign off', effect='signoff')],
         suggested='rework', status='queued', queue=3),   # v30: the QA inspector is outside the three-account path
]
HISTORY = [
    ('PC-1179', 'paint', '61171', 'paintcheck', 'Frame paint', 'Thin paint on the left rail of unit 61171', 'touchup', 'Rosa Delgado', 136),
    ('OM-0208', 'order', '61164', 'ordermatch', 'Pitch 20', 'Side shift missing on unit 61164', 'fixed', 'Marcus Hale', 280),
    ('QA-0327', 'final', '61150', 'qahelper', 'Final inspection', 'Mast tilt 0.6° over the limit on unit 61150', 'stop', 'Rosa Delgado', 414),
]
DECISION_WORDS = {'hold': 'Held the cart', 'send': 'Sent the cart', 'touchup': 'Sent to touch-up', 'stop': 'Stopped the line',
                  'rework': 'Sent to rework', 'signoff': 'Signed off', 'fixed': 'Fixed at the pitch',
                  'watch': 'Started a watch', 'quality': 'Sent to quality'}


class PlantError(Exception):
    def __init__(self, fields):
        super().__init__('; '.join(fields.values()))
        self.fields = fields


def create(c):
    c.executescript(SCHEMA)


def load(c, reset=False):
    if reset:
        for t in TABLES:
            c.execute(f'DELETE FROM {t}')
    if c.execute('SELECT 1 FROM plant_calls').fetchone():
        return
    now = _now()
    for x in CALLS:
        opened = _iso(now - timedelta(minutes=x.get('opened_min', 0))) if x['status'] == 'open' else ''
        c.execute('INSERT INTO plant_calls(id,station,unit,agent,notify,title,detail,image,evidence,suggestion,options,'
                  'suggested,status,opened,queue,place) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                  (x['id'], x['station'], x['unit'], x['agent'], x['notify'], x['title'], x['detail'], x['image'],
                   json.dumps(x['evidence']), x['suggestion'], json.dumps(x['options']), x['suggested'], x['status'],
                   opened, x.get('queue', 0), x['place']))
    for (cid, st, unit, agent, place, title, dec, who, mins) in HISTORY:
        t = _iso(now - timedelta(minutes=mins))
        c.execute("INSERT INTO plant_calls(id,station,unit,agent,notify,title,detail,image,evidence,suggestion,options,"
                  "suggested,status,opened,decision,decided_by,decided,history,place) VALUES "
                  "(?,?,?,?,'lead',?,'','','{}','','[]','',?,?,?,?,?,1,?)",
                  (cid, st, unit, agent, title, 'decided', t, dec, who, t, place))
    c.executemany('INSERT OR REPLACE INTO plant_state VALUES (?,?)', [('line', 'running'), ('stop_reason', ''), ('stopped_at', '')])


def _state(c, k, d=''):
    r = c.execute('SELECT value FROM plant_state WHERE key=?', (k,)).fetchone()
    return r[0] if r else d


def _call(r):
    d = dict(r)
    d['evidence'] = json.loads(d['evidence'] or '{}')
    d['options'] = json.loads(d['options'] or '[]')
    d['unit_info'] = unit_info(d['unit']) | {'where': where(d['unit'])}
    d['decision_text'] = DECISION_WORDS.get(d['decision'], '')
    return d


def stations(c):
    open_ = {r['station'] for r in c.execute("SELECT station FROM plant_calls WHERE status='open'")}
    out = []
    for s in STATIONS:
        status = 'call' if s['id'] in open_ else 'run'
        out.append(dict(s, status=status))
    return out


def line_units():
    out = []
    for p in range(1, PITCHES + 1):
        serial = str(LINE_FIRST + PITCHES - p)
        out.append(dict(pitch=p, **unit_info(serial)))
    return out


def checks_for(c, serial):
    """The checks a unit goes through, in order, with each one's result so far."""
    w = where(serial)
    order_ = ['weld', 'kit', 'paint', 'mast', 'order', 'final']
    reached = {'scheduled': 0, 'weld': 0, 'paint': 2, 'line': 3, 'final': 5, 'shipped': 6}[w['step']]
    if w['step'] == 'line':
        reached = 3 + (w['pitch'] >= 12) + (w['pitch'] >= 20)
    calls = {r['station']: dict(r) for r in c.execute('SELECT * FROM plant_calls WHERE unit=? AND status!=? ORDER BY opened',
                                                      (serial, 'queued'))}
    names = dict(weld='Frame weld', kit='Kitting', paint='Frame paint', mast='Mast fit, pitch 12', order='Order match, pitch 20',
                 final='Final inspection')
    passed = dict(weld='3D laser scan. Frame within 0.4 mm of the drawing, 22 welds checked.',
                  kit='Camera matched every item on the order before the cart left.',
                  paint='Cameras and film gauge. Film 70 to 90 µm on every face.',
                  mast='3D scan. Bracket and rail gaps within 1.5 mm.',
                  order='Cameras confirmed every option on the order.',
                  final='QA signed off after the full checklist.')
    todo = dict(weld='3D laser scan of the frame and welds', kit='Camera checks the kit against the order',
                paint='Cameras and film gauge', mast='3D scan of bracket and rail gaps',
                order='Cameras check the options against the order', final='Cameras and lidar fill in the QA checklist. The inspector signs it off.')
    out = []
    for i, k in enumerate(order_):
        call = calls.get(k)
        if call and call['status'] == 'open':
            out.append(dict(key=k, name=names[k], state='open', text=call['detail'], call=call['id']))
        elif call and call['status'] == 'decided':
            out.append(dict(key=k, name=names[k], state='done', text=f"{call['title']}. {DECISION_WORDS.get(call['decision'], '')} by {call['decided_by']}.", call=call['id']))
        elif i < reached:
            out.append(dict(key=k, name=names[k], state='done', text=passed[k]))
        else:
            out.append(dict(key=k, name=names[k], state='next' if i == reached else 'later', text=todo[k]))
    return out


def unit_record(c, serial):
    need_ = serial and serial.isdigit()
    if not need_:
        raise PlantError({'unit': 'Unknown unit'})
    w = where(serial)
    checks = checks_for(c, serial)
    built = dict(frame=True, body=w['step'] in ('line', 'final', 'shipped'),
                 mast=w['step'] in ('final', 'shipped') or (w['step'] == 'line' and w['pitch'] >= 12),
                 wheels=w['step'] in ('final', 'shipped') or (w['step'] == 'line' and w['pitch'] >= 6),
                 guard=w['step'] in ('final', 'shipped') or (w['step'] == 'line' and w['pitch'] >= 16))
    return dict(unit_info(serial), where=w, checks=checks, built=built,
                done=sum(1 for x in checks if x['state'] == 'done'), open=[x for x in checks if x['state'] == 'open'])


def view(c, role):
    calls = [_call(r) for r in c.execute("SELECT * FROM plant_calls WHERE status!='queued' ORDER BY "
                                         "CASE status WHEN 'open' THEN 0 ELSE 1 END, COALESCE(NULLIF(decided,''), opened) DESC")]
    qa = c.execute("SELECT item, result, by_user, ts FROM qa_checks").fetchall()
    return dict(line=dict(status=_state(c, 'line', 'running'), reason=_state(c, 'stop_reason'), since=_state(c, 'stopped_at'),
                          pitches=PITCHES, pitch_minutes=3, kit_minutes=37),
                stations=stations(c), units=line_units(), final_unit=unit_info(FINAL_UNIT),
                feeders=[dict(unit_info(s), step=st) for s, st in FEEDERS.items()],
                calls=calls, queued=c.execute("SELECT COUNT(*) FROM plant_calls WHERE status='queued'").fetchone()[0],
                qa_manual={r['item']: dict(result=r['result'], by=r['by_user'], ts=r['ts']) for r in qa},
                requests=[dict(r) for r in c.execute('SELECT * FROM plant_requests ORDER BY id DESC LIMIT 10')])


def next_call(c):
    r = c.execute("SELECT * FROM plant_calls WHERE status='queued' ORDER BY queue LIMIT 1").fetchone()
    if not r:
        raise PlantError({'call': 'No more calls are waiting in this demo. Reset to play them again.'})
    c.execute("UPDATE plant_calls SET status='open', opened=? WHERE id=?", (_iso(_now()), r['id']))
    return _call(c.execute('SELECT * FROM plant_calls WHERE id=?', (r['id'],)).fetchone())


def decide(c, role, name, d):
    r = c.execute('SELECT * FROM plant_calls WHERE id=?', (str(d.get('id', '')),)).fetchone()
    if not r:
        raise PlantError({'call': 'Unknown call'})
    if r['status'] != 'open':
        raise PlantError({'call': 'This call was already decided.'})
    if (r['notify'] == 'lead' and role != 'lead') or (r['notify'] == 'quality' and role != 'quality'):
        raise PermissionError('Only the person this call went to can decide it')
    opts = {o['key']: o for o in json.loads(r['options'])}
    key = str(d.get('option', ''))
    if key not in opts:
        raise PlantError({'option': 'Choose one of the options.'})
    note = str(d.get('note', '')).strip()[:300]
    if key != r['suggested'] and len(note) < 10:
        raise PlantError({'note': 'You are going against the suggestion. Write what you saw, at least 10 characters.'})
    if key == 'signoff':
        done = {x['item'] for x in c.execute("SELECT item FROM qa_checks WHERE unit=? AND result='ok'", (r['unit'],))}
        missing = [m for m in json.loads(r['evidence'])['manual'] if m not in done]
        if missing:
            raise PlantError({'option': f"Check these first: {', '.join(missing)}."})
    now = _iso(_now())
    c.execute("UPDATE plant_calls SET status='decided', decision=?, note=?, decided_by=?, decided=? WHERE id=?",
              (key, note, name, now, r['id']))
    if opts[key]['effect'] == 'stop':
        c.executemany('INSERT OR REPLACE INTO plant_state VALUES (?,?)',
                      [('line', 'stopped'), ('stop_reason', f"{r['title']} ({r['id']})"), ('stopped_at', now)])
    return dict(_call(c.execute('SELECT * FROM plant_calls WHERE id=?', (r['id'],)).fetchone()), overriding=key != r['suggested'])


def restart(c, d):
    if _state(c, 'line') != 'stopped':
        raise PlantError({'line': 'The line is already running.'})
    errs = {k: 'Confirm this in person before restarting.' for k in ('rsClear', 'rsFixed', 'rsGuards') if not d.get(k)}
    if errs:
        raise PlantError(errs)
    c.executemany('INSERT OR REPLACE INTO plant_state VALUES (?,?)', [('line', 'running'), ('stop_reason', ''), ('stopped_at', '')])


def qa_check(c, user, d):
    r = c.execute("SELECT * FROM plant_calls WHERE station='final' AND unit=?", (str(d.get('unit', '')),)).fetchone()
    if not r:
        raise PlantError({'unit': 'Unknown unit'})
    item = str(d.get('item', ''))
    if item not in json.loads(r['evidence'])['manual']:
        raise PlantError({'item': 'Unknown check'})
    if d.get('result') not in ('ok', ''):
        raise PlantError({'item': 'Mark it checked or clear it.'})
    if d.get('result'):
        c.execute('INSERT OR REPLACE INTO qa_checks VALUES (?,?,?,?,?)', (r['unit'], item, 'ok', user, _iso(_now())))
    else:
        c.execute('DELETE FROM qa_checks WHERE unit=? AND item=?', (r['unit'], item))


# ---------------- actions an assistant may propose (a person approves each one) ----------------
ACTIONS = {
    'tugger': dict(role='lead', label='Ask the tugger driver to bring a light kit to cart K-14',
                   detail='Sends a request to Jamal Reyes, tugger route 3.', to='Jamal Reyes, tugger route 3'),
    'paint_gun': dict(role='lead', label='Ask maintenance to check the left paint gun at frame paint',
                      detail='Opens a maintenance request with the film gauge readings.', to='Paint maintenance'),
    'mast_lead': dict(role='quality', label='Call the mast line lead about batch M-2211',
                      detail='Opens a call with units 61131, 61144 and 61158 and their scans.', to='Mast line lead'),
    'remind_tech': dict(role='manager', label='Remind Luis Ortega to send the customer update for T-1042',
                        detail='Sends a reminder in the job.', to='Luis Ortega'),
    'draft_update': dict(role='tech', label='Draft the customer update for this job',
                         detail='Opens the update with a draft for you to edit and send.', to='You'),
}


def do_action(c, role, name, key):
    a = ACTIONS.get(key)
    if not a:
        raise PlantError({'action': 'Unknown action'})
    if a['role'] != role:
        raise PermissionError('That action is for another role')
    c.execute('INSERT INTO plant_requests(ts,who,action,detail,to_whom) VALUES (?,?,?,?,?)',
              (_iso(_now()), name, a['label'], a['detail'], a['to']))
    return dict(a, key=key)
