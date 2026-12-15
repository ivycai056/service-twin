"""The agent thread (Rec 1 + Rec 2): one fault in the field, traced back to the plant step that built the truck.

Each agent starts from what the one before it produced, and a person decides at every hand-off:
  Fault Triage (telematics -> job) -> Service Companion (job -> procedure and part) -> Parts agent (part -> reservation)
  -> the technician reports what else he saw -> Build Trace (fleet ID -> equipment serial -> plant serial -> build record,
  then calls the line lead who owns that step) -> the line lead decides -> the plant agent on that step watches for it
  -> what the plant changed goes back to the technician's job.
Every read and write goes through the EIL with the person's identity and the agent's ID. All data is fictional.
"""
import csv
import json
from datetime import datetime, timezone
from pathlib import Path

SRC = Path(__file__).parent / 'sources'

# where on the truck -> the plant area, its plant agent and the plant call station
AREAS = {
    'paint': dict(area='C100-PAINT', step='FP', station='paint', agent='paintcheck', agent_name='Paint check',
                  label='Paint or finish on the frame', line='Frame Paint line'),
    'weld': dict(area='C100-FRAME-WELD', step='FW', station='weld', agent='weldscan', agent_name='Weld scan',
                 label='Frame welds', line='Frame weld cells'),
    'mast': dict(area='C100-MAST-WELD', step='MW', station='mast', agent='mastfit', agent_name='Mast fit check',
                 label='Mast welds or fit', line='Mast line'),
}
FOLLOW_CALL = {'paint': 'PC-1187'}   # the queued plant call the watch catches next, per area
THREAD_ASSET = 'T-1042'


class ThreadError(Exception):
    def __init__(self, fields):
        super().__init__('; '.join(fields.values()))
        self.fields = fields


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def xref():
    with open(SRC / 'mes' / 'serial_xref.csv', newline='') as f:
        return {r['fleet_asset']: r for r in csv.DictReader(f)}


def build_link(c, asset):
    """Fleet ID (Dynamics customer asset) -> equipment serial (SAP EQUI) -> plant serial (MES unit record)."""
    x = xref().get(asset)
    if not x:
        return None
    r = c.execute('SELECT * FROM units WHERE serial=?', (x['plant_serial'],)).fetchone()
    if not r:
        return None
    u = dict(r)
    steps = json.loads(u['steps'])
    ship = next((s for s in steps if s['code'] == 'SHIP'), {})
    return dict(fleet=asset, equipment=x['equipment_serial'], serial=x['plant_serial'], plant=x['plant'],
                model=u['model'], ship_to=u['ship_to'], shipped=ship.get('start', ''), steps=steps)


def step_record(link, area_key):
    a = AREAS[area_key]
    s = next((s for s in link['steps'] if s['code'] == a['step']), None)
    if not s:
        return None
    rd = []
    for r in s['readings']:
        v, lo, hi = r['value'], r.get('low'), r.get('high')
        out = isinstance(v, (int, float)) and ((lo is not None and v < lo) or (hi is not None and v > hi))
        limit = (f'{lo} to {hi}' if lo is not None and hi is not None else f'at least {lo}' if lo is not None
                 else f'at most {hi}' if hi is not None else '')
        rd.append(dict(name=r['name'], value=v, unit=r.get('unit', ''), limit=limit, out=bool(out)))
    return dict(code=s['code'], name=s['name'], station=s['station'], start=s['start'], shift=s.get('shift', ''), readings=rd)


def _finding(c, asset):
    return c.execute("SELECT * FROM findings WHERE source LIKE ? ORDER BY reported DESC LIMIT 1", (f'%{asset}%',)).fetchone()


def _trace_call(c, fid):
    return c.execute("SELECT * FROM plant_calls WHERE agent='buildtrace' AND unit IN (SELECT substr(serial,4) FROM findings WHERE id=?) "
                     "ORDER BY opened DESC LIMIT 1", (fid,)).fetchone() if fid else None


def file_finding(c, uid, user, truck, d, plant_now):
    """The technician says what else he saw. The Build Trace agent links it to the build record and calls the line lead."""
    asset = truck['id']
    link = build_link(c, asset)
    area_key, text = str(d.get('area', '')), str(d.get('text', '')).strip()
    errs = {}
    if not link:
        errs['ffText'] = 'This truck has no build record at a TMHNA plant in the knowledge graph.'
    if area_key not in AREAS:
        errs['ffArea'] = 'Choose where on the truck you saw it.'
    if len(text) < 20:
        errs['ffText'] = 'Describe what you saw in a sentence or two (at least 20 characters).'
    if d.get('photo') is not True:
        errs['ffPhoto'] = 'Attach the photo from your walk-around.'
    if errs:
        raise ThreadError(errs)
    if _finding(c, asset):
        raise ThreadError({'ffText': 'You already sent a finding for this truck. The plant has it.'})
    a, rec = AREAS[area_key], step_record(link, area_key)
    n = c.execute('SELECT COUNT(*) FROM findings').fetchone()[0]
    fid = f'FF-{2611 + n}'
    title = f"{a['label']}: {text[:70].rstrip('. ')}{'…' if len(text) > 70 else ''}"
    c.execute('INSERT INTO findings VALUES (?,?,?,?,?,?,?,?,?,?)',
              (fid, link['serial'], truck['dealer'], f'Squint service report on {asset}', _now(), truck.get('hours') or 0,
               f"{user['name']}, {user['title']}", title, text, a['area']))
    c.execute("INSERT INTO defects(serial,area,text,source,ref,ts,by_user) VALUES (?,?,?,?,?,?,?)",
              (link['serial'], a['area'], title, 'dealer', fid, plant_now, 'squint'))
    out = [r for r in (rec['readings'] if rec else []) if r['out']]
    why = '; '.join(f"{r['name'].lower()} {r['value']} {r['unit']} (limit {r['limit']})" for r in out)
    cid = f"BT-{fid[3:]}"
    unit = link['serial'].split('-')[1]
    built = rec['start'][:16].replace('T', ' ') if rec else ''
    evidence = dict(kind='field', finding=fid, reporter=user['name'], reporter_title=user['title'], truck=asset,
                    hours=truck.get('hours'), site=truck.get('site', ''), text=text, area=a['label'],
                    chain=[['Fleet ID', asset, 'Dynamics 365 · customer asset'],
                           ['Equipment serial', link['equipment'], 'SAP ECC · EQUI'],
                           ['Plant serial', link['serial'], 'MES · unit record, Columbus Plant 5']],
                    step=rec, out=len(out), ship_to=link['ship_to'], model=link['model'],
                    leaves=f"The finding came in from {truck.get('site', 'the field')} through Squint.")
    detail = (f"{user['name']} found this on {asset} at {truck.get('site', 'the customer site')}. Build Trace matched the truck to "
              f"unit {link['serial']}, built on the {a['line']} on {built}." + (f" Out of spec that day: {why}." if why else
                                                                               ' Every reading that day was in spec.'))
    sug = (f"Have {a['agent_name']} watch every frame for this and call you when it sees it again."
           if area_key == 'paint' else f"Have {a['agent_name']} watch for this and call you when it sees it again.")
    opts = [dict(key='watch', label=f"Have {a['agent_name']} watch for this", effect='watch'),
            dict(key='quality', label='Send it to quality only, no watch', effect='quality')]
    c.execute('INSERT INTO plant_calls(id,station,unit,agent,notify,title,detail,image,evidence,suggestion,options,'
              'suggested,status,opened,queue,place) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
              (cid, a['station'], unit, 'buildtrace', 'lead', f'Field finding on a truck built here ({link["serial"]})',
               detail, '', json.dumps(evidence), sug, json.dumps(opts), 'watch', 'open', _now(), 0,
               f"From the field: {truck.get('site', '')}"))
    return dict(id=fid, call=cid, serial=link['serial'], out=len(out), why=why)


def after_decision(c, call, uid, plant_now):
    """What a line lead's decision on a Build Trace call sets off."""
    if call['agent'] != 'buildtrace':
        return {}
    ev = call['evidence']
    area_key = next((k for k, a in AREAS.items() if a['station'] == call['station']), 'paint')
    a = AREAS[area_key]
    if call['decision'] != 'watch':
        return dict(watch=False)
    step = ev.get('step') or {}
    lows = [r for r in step.get('readings', []) if r['out']]
    rule = (f"Since {ev['finding']}: check every frame on the {a['line']}; call the line lead below 60 µm film or above 65% booth humidity"
            if area_key == 'paint' else f"Since {ev['finding']}: watch for {ev['text'][:80]}")
    c.execute('INSERT INTO watch_items(area,text,source,by_user,ts) VALUES (?,?,?,?,?)',
              (a['area'], rule, ev['finding'], uid, plant_now))
    released = ''
    nxt = FOLLOW_CALL.get(area_key)
    r = c.execute("SELECT * FROM plant_calls WHERE id=?", (nxt,)).fetchone() if nxt else None
    if r and r['status'] == 'queued':
        e2 = json.loads(r['evidence'])
        e2['because'] = dict(finding=ev['finding'], truck=ev['truck'], serial=ev['chain'][2][1], reporter=ev['reporter'],
                             decided_by=call['decided_by'], rule=rule,
                             then='; '.join(f"{x['name'].lower()} {x['value']} {x['unit']}" for x in lows))
        c.execute("UPDATE plant_calls SET status='open', opened=?, evidence=?, detail=? WHERE id=?",
                  (_now(), json.dumps(e2), r['detail'] + f" Paint check is watching for this since {ev['finding']}, "
                   f"the chipping {ev['reporter']} found on {ev['truck']}.", nxt))
        released = nxt
    return dict(watch=True, rule=rule, released=released)


# ---------------------------------------------------------------- the thread, hop by hop
def chain(c, truck, loc_name=None, tech_names=None):
    """Every hop of the thread for one truck, with what each step used, what it produced and who decided."""
    asset = truck['id'] if truck else THREAD_ASSET
    tel = (truck or {}).get('telematics') or {}
    link = build_link(c, asset)
    audit = [dict(r) for r in c.execute('SELECT * FROM audit ORDER BY id')]

    def aud(pred):
        return next((x for x in audit if pred(x)), None)
    comp = aud(lambda x: x['action'] in ('squint', 'ask') and asset in x['detail']) or \
        aud(lambda x: x['action'] == 'identify' and link and link['equipment'] in x['detail'])
    report = c.execute('SELECT * FROM reports WHERE truck=? ORDER BY id DESC LIMIT 1', (asset,)).fetchone()
    f = _finding(c, asset)
    tc = _trace_call(c, f['id']) if f else None
    tcd = json.loads(tc['evidence']) if tc else {}
    pc = c.execute("SELECT * FROM plant_calls WHERE id='PC-1187'").fetchone()
    pce = json.loads(pc['evidence']) if pc else {}
    watched = bool(pce.get('because'))
    marcus, rosa = 'Marcus Lee', (tc['decided_by'] if tc and tc['decided_by'] else 'Rosa Delgado')
    hops = []

    def hop(key, kind, name, level, who, status, took, gave, eil, ts=''):
        hops.append(dict(key=key, kind=kind, name=name, level=level, who=who, status=status, took=took, gave=gave, eil=eil, ts=ts))

    hop('triage', 'agent', 'Fault Triage agent', 'L0', '', 'done',
        f"{tel.get('platform', 'MyInsights')} event {tel.get('platform_code', '')} on {asset}".strip(),
        f"Opened the {tel.get('fault', 'E-27')} job for {marcus} and showed the {tel.get('hazard_level', 'CAUTION').lower()} before work",
        'Read the merged telematics feed and matched the truck in the knowledge graph. No write.', tel.get('ts', ''))
    order = c.execute('SELECT * FROM orders WHERE truck=? ORDER BY id DESC LIMIT 1', (asset,)).fetchone()
    hop('companion', 'agent', 'Service Companion', 'L0', marcus, 'done' if comp or order else 'waiting',
        f"The job Fault Triage opened: {tel.get('fault', 'E-27')} on an EC-30",
        'Procedure RP-512 and the failing part: 100-2345, replaced by 100-2345B',
        'Read Squint procedures and the part chain from SAP through the graph. No write.', comp['ts'] if comp else order['created'] if order else '')
    where_ = (loc_name or {}).get(order['location'], order['location']) if order else ''
    l3 = order and order['tier'] == 2
    if order and l3:
        st, gave = 'done', f"Reserved {order['part']} × {order['qty']} from {where_} alone, within its limits (L3)"
    elif order:
        st, gave = 'done', f"Drafted {order['part']} × {order['qty']} from {where_}. Over its limits, so it went to a manager: {order['tier_reason'].lower()}"
    else:
        st, gave = 'waiting', 'Finds the current part and every place it is in stock, then reserves it or drafts it for a manager'
    hop('parts', 'agent', 'Parts agent', 'L3', marcus, st, 'The part Service Companion named: 100-2345B', gave,
        'Wrote the reservation to SAP through the EIL under Marcus Lee\'s identity with the agent\'s ID' if l3 else
        'Drafted only. Nothing goes to SAP until a manager approves.', order['created'] if order else '')
    dana = order['approved_by'] if order and order['status'] == 'approved' and not l3 else 'Dana Brooks'
    if not order:
        ast, agave = 'waiting', 'Approves or declines anything over the agent\'s limits, and picks the technician'
    elif l3:
        ast, agave = 'skipped', 'Not needed: the part was within the agent\'s limits'
    elif order['status'] == 'draft':
        ast, agave = 'now', 'Waiting for the service manager on Today → Needs your decision'
    elif order['status'] == 'approved':
        ast, agave = 'done', f"Approved and assigned {tech_names.get(order['assigned'], order['assigned']) if tech_names else order['assigned']}; the reservation posted to SAP under her identity"
    else:
        ast, agave = 'done', f"Declined: {order['reason']}"
    hop('approval', 'person', dana, '', 'Dual-brand service manager', ast, "The Parts agent's draft and why it needed a person", agave,
        'Four eyes: no one approves their own request; her approval needs a fresh authenticator check',
        order['updated_at'] if order and ast == 'done' and 'updated_at' in order.keys() else '')
    hop('finding', 'person', marcus, '', 'Toyota field technician, dealer D1', 'done' if f else 'waiting',
        'His walk-around while the part went in' + (' (service report submitted)' if report else ''),
        f"Finding {f['id']}: {f['detail']}" if f else 'Says what else he saw that the factory should know',
        'Filed in Squint; reaches the EIL as a field finding event', f['reported'] if f else '')
    if link:
        rec = tcd.get('step') or step_record(link, 'paint')
        outs = [r for r in (rec or {}).get('readings', []) if r['out']]
        gave = (f"Matched {asset} → {link['equipment']} → {link['serial']}; {rec['name'].lower()} on {rec['start'][:10]}: "
                + ('; '.join(f"{r['name'].lower()} {r['value']} {r['unit']}" for r in outs) + ' out of spec' if outs else 'all in spec')
                + f". Called {rosa}") if tc else f"Follows {asset} → {link['equipment']} → {link['serial']} to the step that built it"
    else:
        gave = 'No build record for this truck'
    hop('trace', 'agent', 'Build Trace agent', 'L1', '', 'done' if tc else 'waiting',
        f"{marcus}'s finding and the truck Fault Triage matched ({asset})", gave,
        'Read Dynamics (fleet ID), SAP EQUI (equipment serial) and the MES unit record through the EIL. No write; it calls a person.',
        tc['opened'] if tc else '')
    dec = 'waiting'
    if tc:
        dec = 'done' if tc['status'] == 'decided' else 'now'
    hop('decision', 'person', rosa, '', 'Line lead, Frame Paint', dec,
        "Build Trace's call with the build record",
        ('Started a watch on the Frame Paint line' if tc and tc['decision'] == 'watch' else 'Sent it to quality, no watch')
        if tc and tc['status'] == 'decided' else 'Decides whether a plant agent watches for it',
        'Decision recorded under her name in the event log', tc['decided'] if tc and tc['status'] == 'decided' else '')
    skipped = tc and tc['status'] == 'decided' and tc['decision'] != 'watch'
    pst = 'skipped' if skipped else ('done' if watched and pc['status'] == 'decided' else 'now' if watched and pc['status'] == 'open' else 'waiting')
    pgave = 'Watches every frame for film under 60 µm and booth humidity over 65%'
    if watched:
        pgave = f"Caught unit 61184 at 52 µm on the left rail and called {rosa}"
        if pc['status'] == 'decided':
            pgave += f"; {'sent to touch-up' if pc['decision'] == 'touchup' else 'line stopped'} by {pc['decided_by']}"
    hop('paintcheck', 'agent', 'Paint check agent', 'L1', '', pst, f"{rosa}'s watch, from the readings Build Trace found", pgave,
        'Camera and film gauge results to the unit build record. It calls a person; it never stops the line.',
        pc['decided'] if pst == 'done' else pc['opened'] if watched else '')
    hop('loop', 'system', 'Back to the field', '', '', 'done' if pst == 'done' else 'waiting',
        "The plant's decision",
        f"{marcus}'s job shows what the plant changed because of his finding",
        'Plant decision linked to the finding in the knowledge graph', pc['decided'] if pst == 'done' else '')
    first = next((h for h in hops if h['status'] in ('now', 'waiting')), None)
    if first and first['status'] == 'waiting':
        first['status'] = 'now'

    return dict(asset=asset, link={k: v for k, v in (link or {}).items() if k != 'steps'} or None, hops=hops,
                finding=dict(f) if f else None, trace_call=tc['id'] if tc else '', watch=watched,
                plant=dict(decision=tc['decision'] if tc else '', decided_by=tc['decided_by'] if tc else '',
                           follow=pc['status'] if pc and watched else '', follow_decision=pc['decision'] if pc and watched else '',
                           follow_by=pc['decided_by'] if pc and watched else ''),
                done=sum(h['status'] in ('done', 'skipped') for h in hops), total=len(hops),
                approval=dict(order=order['id'] if order else None, status=order['status'] if order else '', l3=bool(l3)),
                graph=graph(asset, tel, link, hops, f, tc, tcd, order, watched, pc))


def graph(asset, tel, link, hops, f, tc, tcd, order, watched, pc):
    """The thread as a small knowledge graph: it grows as each hop happens."""
    N, E = [], []

    def n(i, label, sub, group, typ, src, props=None):
        N.append(dict(id=i, label=label, sub=sub, group=group, type=typ, source=src, props=props or {}))

    def e(a, rel, b, note=''):
        E.append(dict(src=a, dst=b, rel=rel, note=note))
    n('ev', tel.get('platform_code', 'Event'), f"{tel.get('platform', '')} event", 'fault', 'Telematics event', 'MyInsights telematics')
    n('fault', tel.get('fault', 'E-27'), tel.get('text', ''), 'fault', 'Fault code', 'MDM · fault codes')
    n('truck', asset, 'EC-30 · Northwind DC Indianapolis', 'truck', 'Truck', 'Dynamics 365 · customer asset')
    n('marcus', 'Marcus Lee', 'Toyota field technician', 'people', 'Technician', 'Microsoft Entra ID')
    e('ev', 'OF_TYPE', 'fault'); e('truck', 'EMITTED', 'ev', 'Fault Triage'); e('marcus', 'ASSIGNED', 'truck', 'Fault Triage')
    if hops[1]['status'] == 'done':
        n('proc', 'RP-512', 'Main hydraulic pump check', 'fault', 'Repair procedure', 'Squint')
        n('part', '100-2345B', 'Hydraulic pump motor, rev B', 'truck', 'Part', 'SAP ECC · MARA')
        e('proc', 'COVERS', 'fault', 'Service Companion'); e('proc', 'REPLACES_WITH', 'part', 'Service Companion')
    if order:
        n('res', f"Order {order['id']}", f"{order['part']} × {order['qty']} · {order['status']}", 'people', 'Parts request', 'SAP ECC · reservation via EIL')
        e('res', 'FOR', 'part', 'Parts agent'); e('res', 'FOR_JOB', 'truck', 'Parts agent')
        if order['tier'] != 2:
            n('dana', 'Dana Brooks', 'Service manager', 'people', 'Manager', 'Microsoft Entra ID')
            if order['status'] == 'approved':
                e('dana', 'APPROVED', 'res', 'four eyes')
            elif order['status'] == 'rejected':
                e('dana', 'DECLINED', 'res')
            else:
                e('res', 'WAITS_FOR', 'dana')
    if link:
        n('equi', link['equipment'], 'Equipment serial', 'truck', 'Equipment', 'SAP ECC · EQUI')
        e('truck', 'HAS_SERIAL', 'equi')
    if f:
        n('ff', f['id'], f['title'][:40], 'fault', 'Field finding', 'Squint service report')
        e('marcus', 'REPORTED', 'ff'); e('ff', 'ON', 'truck')
    if tc and link:
        st = tcd.get('step') or {}
        n('unit', link['serial'], f"Built {(st.get('start') or '')[:10]} · shipped to Northwind", 'truck', 'Plant unit', 'MES · unit record')
        n('step', st.get('name', 'Frame paint'), st.get('station', ''), 'people', 'Plant step', 'MES · route step')
        e('equi', 'BUILT_AS', 'unit', 'Build Trace'); e('unit', 'WENT_THROUGH', 'step', 'Build Trace'); e('ff', 'TRACED_TO', 'step', 'Build Trace')
        for i, r in enumerate([r for r in st.get('readings', []) if r['out']]):
            n(f'rd{i}', f"{r['value']} {r['unit']}", f"{r['name']} · limit {r['limit']}", 'fault', 'Reading out of spec', 'MES · step readings')
            e('step', 'READ', f'rd{i}', 'Build Trace')
        n('rosa', 'Rosa Delgado', 'Line lead, Frame Paint', 'people', 'Line lead', 'Microsoft Entra ID')
        e('ff', 'CALLED', 'rosa', 'Build Trace')
    if watched:
        n('watch', 'Watch', 'Film < 60 µm or humidity > 65%', 'fault', 'Watch rule', 'Paint check agent')
        n('u61184', '61184', 'Thin paint, 52 µm', 'truck', 'Plant unit', 'Paint check camera and film gauge')
        e('rosa', 'STARTED', 'watch'); e('watch', 'CAUGHT', 'u61184', 'Paint check')
        if pc['status'] == 'decided':
            e('rosa', 'SENT_TO_TOUCH_UP' if pc['decision'] == 'touchup' else 'STOPPED_LINE_FOR', 'u61184')
    return dict(center='truck', nodes=N, edges=E)
