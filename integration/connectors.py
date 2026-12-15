"""Integration board: every system connected once, through one contract, and new systems plugged in by a governed path.

Plugging in a system (for example the dealer system of an acquired dealer) runs the same steps every time:
template -> connection (credential by reference only) -> discover -> mapping (AI drafts, a person approves)
-> contract tests -> shadow run -> go-live approved by a named business owner who did not build it.
Published records go into the knowledge graph with their source, so every screen that reads the graph sees them.
"""
import csv
import json
import os
import re
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import graph as G

SOURCES = Path(__file__).parent / 'sources'

DDL = '''
CREATE TABLE IF NOT EXISTS connector(id TEXT PRIMARY KEY, name TEXT, system TEXT, domain TEXT, protocol TEXT, direction TEXT,
    contract TEXT, owner TEXT, status TEXT, health TEXT, last_test TEXT, records INTEGER, auth TEXT, notes TEXT, built_in INTEGER);
CREATE TABLE IF NOT EXISTS onboarding(id INTEGER PRIMARY KEY, connector TEXT, template TEXT, step TEXT, created_by TEXT,
    created TEXT, config TEXT, mapping TEXT, mapping_source TEXT, tests TEXT, shadow TEXT, approver TEXT, decided_by TEXT,
    decided TEXT, decision_note TEXT);
CREATE TABLE IF NOT EXISTS conn_record(connector TEXT, record_key TEXT, payload TEXT, PRIMARY KEY(connector, record_key));
'''
TABLES = ('connector', 'onboarding', 'conn_record')
PRESET = None   # (text, model) handed in by the hosted page, which asks Claude itself


class ConnError(Exception):
    def __init__(self, fields):
        super().__init__('Some required items are missing.')
        self.fields = fields


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


# ---------- what is already connected ----------
BUILT_IN = [
    # id, name, system, domain, protocol, direction, contract, owner, auth, notes
    ('sap-ecc', 'SAP ECC', 'SAP ECC 6.0 (today)', 'ERP', 'BAPI / IDoc through SAP Cloud Connector', 'read + write',
     'parts.reservation v1, material v1', 'Enterprise IT, SAP team', 'Technical user via Cloud Connector, principal propagation',
     'System of record until cutover'),
    ('sap-s4', 'SAP S/4HANA', 'SAP S/4HANA (target)', 'ERP', 'Released OData APIs through SAP BTP Integration Suite',
     'read + write', 'parts.reservation v1, material v1', 'Enterprise IT, SAP team', 'OAuth 2.0 on-behalf-of (person + agent)',
     'Same contract as ECC: routing by company on the EIL page'),
    ('dyn-fs', 'Dealer service (Dynamics 365 Field Service)', 'Microsoft Dynamics 365 Field Service', 'Dealer systems',
     'Dataverse Web API', 'read + write', 'asset v1, workorder v1, inventory v1', 'Dealer operations',
     'Entra ID app registration, per-dealer scope', 'Dealers D1 to D6'),
    ('iseries', 'As-built records (iSeries)', 'IBM i (AS/400) ASBLTP', 'Manufacturing', 'Nightly file drop to the EIL',
     'read', 'asbuilt v1', 'Plant IT', 'SFTP key in Key Vault', 'Read only'),
    ('mdm', 'Master data (MDM)', 'Golden records: dealers, plants, fault codes', 'Master data', 'REST', 'read',
     'dealer v1, faultcode v1', 'Data governance', 'Managed identity', 'Golden IDs used to join every source'),
    ('myinsights', 'Toyota MyInsights telematics', 'MyInsights / MyToyota', 'Telematics', 'Webhook events into the merged Kafka topic',
     'events in', 'truck.event v1', 'Connected solutions', 'Signed webhook (HMAC)', 'Faults open jobs; impacts and failed checklists lock the truck out'),
    ('iwarehouse', 'Raymond iWAREHOUSE telematics', 'iWAREHOUSE Gateway', 'Telematics', 'Webhook events into the merged Kafka topic',
     'events in', 'truck.event v1', 'Connected solutions', 'Signed webhook (HMAC)', 'Faults open jobs; impacts and failed checklists lock the truck out'),
    ('squint', 'Squint', 'Squint industrial AI', 'Frontline AI', 'REST (Squint API) through the EIL', 'read',
     'procedure v1, knowledge v1', 'Service quality', 'OAuth client credentials', 'Reads truck and part IDs; never writes to SAP'),
    ('mes-c100', 'Plant 5 MES', 'Columbus plant MES', 'Manufacturing', 'REST (units export)', 'read',
     'unit.genealogy v1', 'Plant 5 quality', 'API key in Key Vault', 'MES_MODE switches SANDBOX and LIVE'),
    ('opcua', 'Plant OPC UA gateway', 'Line controllers through the plant DMZ', 'Plant floor', 'OPC UA (read only)',
     'events in', 'line.signal v1, alarm v1', 'Plant engineering', 'Certificates, ISA/IEC 62443 zones', 'Agents can never write to it'),
    ('entra', 'Microsoft Entra ID', 'Identity provider', 'Identity', 'OpenID Connect, Microsoft Graph export', 'read',
     'person v1, group v1', 'Identity and access', 'App registration', 'Roles come from groups'),
]

TEMPLATES = {
    'dealer-dms': dict(name='Dealer system (assets and work orders)', protocol='REST or CSV drop', direction='read',
                       contract='asset v1', domain='Dealer systems',
                       target=['serial', 'brand', 'model', 'hours', 'customer_id', 'customer_name', 'site', 'lat', 'lon',
                               'last_service', 'open_work_orders']),
    'erp-odata': dict(name='ERP (SAP OData)', protocol='OData v4 through SAP BTP', direction='read + write',
                      contract='material v1', domain='ERP', target=[]),
    'telematics-webhook': dict(name='Telematics events', protocol='Signed webhook', direction='events in',
                               contract='fault.event v1', domain='Telematics', target=[]),
    'mes-rest': dict(name='Plant MES', protocol='REST', direction='read', contract='unit.genealogy v1',
                     domain='Manufacturing', target=[]),
}
REQUIRED = ['serial', 'brand', 'model', 'customer_id', 'customer_name', 'site']
LABELS = dict(serial='Serial number', brand='Brand', model='Model', hours='Hour meter', customer_id='Customer ID',
              customer_name='Customer name', site='Site', lat='Latitude', lon='Longitude', last_service='Last service date',
              open_work_orders='Open work orders')

# the demo: the dealer system of an acquired dealer
DEMO = dict(id='keystone-dms', name='Keystone Lift dealer system', system='Keystone Lift & Equipment dealer system (acquired 2026)',
            dealer='D7', dealer_name='Keystone Lift & Equipment', file='acquired/keystone_assets.csv',
            base_url='https://dms.keystonelift.example/api/v2', credential='kv://tmhna-eil/keystone-dms-reader',
            business_owner='manager')


def create(c):
    c.executescript(DDL)


def load(c, reset=False):
    if reset:
        for t in TABLES:
            c.execute(f'DELETE FROM {t}')
    if c.execute('SELECT 1 FROM connector').fetchone():
        return
    counts = {r[0]: r[1] for r in c.execute('SELECT system, SUM(records) FROM source_run GROUP BY system')}
    sysmap = {'sap-ecc': 'SAP_ECC', 'dyn-fs': 'DYN_FS', 'iseries': 'ISERIES', 'mdm': 'MDM', 'myinsights': 'MYINSIGHTS',
              'iwarehouse': 'IWAREHOUSE', 'squint': 'SQUINT', 'opcua': 'PLANT_OT'}
    for (cid, name, system, domain, protocol, direction, contract, owner, auth, notes) in BUILT_IN:
        status = 'standby' if cid == 'sap-s4' else 'sandbox'
        c.execute('INSERT INTO connector VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,1)',
                  (cid, name, system, domain, protocol, direction, contract, owner, status, 'passing', _now(),
                   int(counts.get(sysmap.get(cid, ''), 0) or 0), auth, notes))


def connectors(c):
    out = [dict(r) for r in c.execute('SELECT * FROM connector ORDER BY built_in DESC, domain, name')]
    return out


def onboarding(c, oid=None):
    q = 'SELECT * FROM onboarding' + (' WHERE id=?' if oid else ' ORDER BY id DESC')
    rows = [dict(r) for r in c.execute(q, (oid,) if oid else ())]
    for r in rows:
        for k in ('config', 'mapping', 'tests', 'shadow'):
            r[k] = json.loads(r[k]) if r[k] else None
    return rows[0] if oid and rows else (None if oid else rows)


def summary(c):
    ob = onboarding(c)
    return dict(connectors=connectors(c), onboarding=ob, templates={k: {x: v[x] for x in ('name', 'protocol', 'direction', 'contract')}
                                                                     for k, v in TEMPLATES.items()},
                labels=LABELS, required=REQUIRED, demo=dict(name=DEMO['name'], system=DEMO['system'],
                                                            base_url=DEMO['base_url'], credential=DEMO['credential']))


# ---------- step 1 and 2: template and connection ----------
def start(c, uid, d):
    errs = {}
    if d.get('template') != 'dealer-dms':
        errs['cnTemplate'] = 'Choose the dealer system template. The other templates are listed for reference in this pilot.'
    url = str(d.get('base_url', '')).strip()
    if not re.match(r'^https://[\w.-]+(/[\w./-]*)?$', url):
        errs['cnUrl'] = 'Enter the system address starting with https://'
    cred = str(d.get('credential', '')).strip()
    if not re.match(r'^kv://[\w-]+/[\w-]+$', cred):
        errs['cnCred'] = 'Point to a Key Vault secret, for example kv://tmhna-eil/keystone-dms-reader. Never paste a password here.'
    scopes = d.get('scopes') or []
    if 'write' in scopes:
        errs['cnScopes'] = 'New connections start read-only. Write access is a separate change after go-live.'
    if not scopes:
        errs['cnScopes'] = 'Choose what the connection may read.'
    if c.execute("SELECT 1 FROM onboarding WHERE connector=? AND step NOT IN ('live','rejected')", (DEMO['id'],)).fetchone():
        errs['cnTemplate'] = 'This system is already being connected. Continue it below.'
    if errs:
        raise ConnError(errs)
    cfg = dict(base_url=url, credential=cred, scopes=scopes, dealer=DEMO['dealer'], dealer_name=DEMO['dealer_name'],
               name=DEMO['name'], system=DEMO['system'], file=DEMO['file'])
    cur = c.execute('INSERT INTO onboarding(connector,template,step,created_by,created,config) VALUES (?,?,?,?,?,?)',
                    (DEMO['id'], 'dealer-dms', 'discovered', uid, _now(), json.dumps(cfg)))
    c.execute("INSERT OR REPLACE INTO connector VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)",
              (DEMO['id'], DEMO['name'], DEMO['system'], 'Dealer systems', 'REST (dealer system API v2)', 'read',
               'asset v1', DEMO['dealer_name'] + ' IT, with Dealer operations', 'draft', 'not tested', None, 0,
               'Key Vault reference ' + cred, 'Being connected'))
    return onboarding(c, cur.lastrowid)


# ---------- step 3: discover ----------
def source_rows(cfg):
    with open(SOURCES / cfg['file'], newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def discover(cfg):
    rows = source_rows(cfg)
    return dict(fields=list(rows[0].keys()) if rows else [], sample=rows[:5], count=len(rows))


# ---------- step 4: mapping (AI drafts, a person approves) ----------
SYN = dict(serial=['serial', 'serialnbr', 'serialno', 'sn'], brand=['mfr', 'make', 'brand', 'manufacturer'],
           model=['modelcode', 'model'], hours=['hourmtr', 'hours', 'hourmeter', 'hrs'], customer_id=['custno', 'customerid', 'acct'],
           customer_name=['custname', 'customer', 'customername'], site=['shiptosite', 'site', 'location'],
           lat=['latitude', 'lat'], lon=['longitude', 'lon', 'lng'], last_service=['lastsvcdt', 'lastservice'],
           open_work_orders=['openwos', 'openworkorders', 'openwo'])


def rules_mapping(fields):
    norm = {f: re.sub(r'[^a-z]', '', f.lower()) for f in fields}
    out = []
    for t in TEMPLATES['dealer-dms']['target']:
        best, conf = '', 0.0
        for f, n in norm.items():
            if n in SYN[t]:
                best, conf = f, 0.95
                break
            if any(s in n or n in s for s in SYN[t]) and conf < 0.7:
                best, conf = f, 0.7
        out.append(dict(target=t, source=best, confidence=conf,
                        why='Field name matches a known name for this field' if conf >= 0.9 else
                        'Partial name match: check it' if best else 'No match found'))
    return out


def map_prompt(cfg):
    disc = discover(cfg)
    system = ('You map fields from a dealer system export to a fixed target model for a forklift service platform. '
              'Answer with JSON only: {"mapping":[{"target":str,"source":str or "","confidence":0..1,"why":str}]}, '
              'one entry per target field, using only the source field names given.')
    user = json.dumps(dict(target_fields={t: LABELS[t] for t in TEMPLATES['dealer-dms']['target']},
                           source_fields=disc['fields'], sample_rows=disc['sample'][:3]))
    return system, user


def _parse_mapping(text, fields):
    text = text[text.find('{'):text.rfind('}') + 1]
    m = json.loads(text)['mapping']
    by = {x.get('target'): x for x in m}
    out = []
    for t in TEMPLATES['dealer-dms']['target']:
        x = by.get(t, {})
        src = x.get('source') if x.get('source') in fields else ''
        out.append(dict(target=t, source=src, confidence=max(0.0, min(1.0, float(x.get('confidence', 0) or 0))) if src else 0.0,
                        why=str(x.get('why', ''))[:200]))
    return out


def draft_mapping(c, oid):
    global PRESET
    ob = onboarding(c, oid)
    if not ob or ob['step'] not in ('discovered', 'mapped'):
        raise ConnError({'cnMap': 'Start or reopen this connection first.'})
    fields = discover(ob['config'])['fields']
    source, model = 'rules', ''
    try:
        if PRESET:
            (text, model), PRESET = PRESET, None
        else:
            key = os.environ.get('ANTHROPIC_API_KEY')
            if not key:
                raise RuntimeError('no key')
            model = os.environ.get('ANTHROPIC_MODEL', 'claude-sonnet-5-5')
            system, user = map_prompt(ob['config'])
            body = json.dumps(dict(model=model, max_tokens=900, system=system, messages=[dict(role='user', content=user)])).encode()
            req = urllib.request.Request('https://api.anthropic.com/v1/messages', data=body, method='POST', headers={
                'x-api-key': key, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
            with urllib.request.urlopen(req, timeout=15) as r:
                resp = json.loads(r.read())
            text = ''.join(b.get('text', '') for b in resp.get('content', []) if b.get('type') == 'text')
        mapping = _parse_mapping(text, fields)
        source = 'live'
    except Exception:
        mapping = rules_mapping(fields)
    c.execute("UPDATE onboarding SET mapping=?, mapping_source=?, step='mapped' WHERE id=?",
              (json.dumps(mapping), f'{source}:{model}' if model else source, oid))
    return onboarding(c, oid)


def approve_mapping(c, oid, mapping):
    ob = onboarding(c, oid)
    fields = discover(ob['config'])['fields']
    by = {m.get('target'): m.get('source', '') for m in (mapping or []) if isinstance(m, dict)}
    errs = {}
    missing = [LABELS[t] for t in REQUIRED if not by.get(t)]
    if missing:
        errs['cnMap'] = 'Map every required field before testing: ' + ', '.join(missing) + '.'
    bad = [s for s in by.values() if s and s not in fields]
    if bad:
        errs['cnMap'] = 'These are not fields in the source system: ' + ', '.join(bad)
    if errs:
        raise ConnError(errs)
    cur = {m['target']: m for m in ob['mapping'] or []}
    final = [dict(target=t, source=by.get(t, ''), confidence=(cur.get(t, {}).get('confidence', 0) if cur.get(t, {}).get('source') == by.get(t, '') else 1.0),
                  why=(cur.get(t, {}).get('why', '') if cur.get(t, {}).get('source') == by.get(t, '') else 'Set by a person'),
                  approved=True) for t in TEMPLATES['dealer-dms']['target']]
    c.execute("UPDATE onboarding SET mapping=?, step='tested', tests=? WHERE id=?",
              (json.dumps(final), json.dumps(run_tests(c, ob['config'], final)), oid))
    c.execute("UPDATE connector SET status='testing', last_test=?, health=? WHERE id=?",
              (_now(), 'see contract tests', ob['connector']))
    return onboarding(c, oid)


# ---------- step 5: contract tests ----------
MODEL_XWALK = {'EC30': 'EC-30', 'RR50': 'RR-50'}
BRANDS = {'TOYOTA': 'T', 'RAYMOND': 'R'}


def transform(rows, mapping):
    m = {x['target']: x['source'] for x in mapping}
    out = []
    for r in rows:
        out.append({t: (r.get(s, '') if s else '') for t, s in m.items()} | {'_raw': r})
    return out


def run_tests(c, cfg, mapping):
    recs = transform(source_rows(cfg), mapping)
    known_models = {r[0] for r in c.execute("SELECT key FROM node WHERE type='TruckModel'")}
    existing = {json.loads(p)['serial']: k for k, p in c.execute("SELECT key, props FROM node WHERE type='Truck'")}
    results, per = [], []
    for rec in recs:
        issues = []
        brand = BRANDS.get(str(rec['brand']).upper())
        model = MODEL_XWALK.get(str(rec['model']).upper(), rec['model'])
        if not brand:
            issues.append(('quarantine', 'Not a Toyota or Raymond truck (mixed fleet). Kept in the dealer system, not added to the graph.'))
        elif model not in known_models:
            issues.append(('quarantine', f'Model code "{rec["model"]}" is not in the SAP material master.'))
        serial = str(rec['serial'])
        if brand and model in known_models and not re.match(r'^' + re.escape(model.replace('-', '')) + r'-\d{5}$', serial):
            issues.append(('quarantine', f'Serial "{serial}" does not match the {model} serial pattern.'))
        if serial in existing:
            issues.append(('conflict', f'Serial already in the graph as {existing[serial]} (dealer D1). Owner differs, so a person decides; nothing is overwritten.'))
        h = str(rec['hours']).strip()
        if not h:
            issues.append(('warning', 'Hour meter missing. Loaded with hours unknown.'))
        elif not h.isdigit():
            issues.append(('quarantine', 'Hour meter is not a number.'))
        try:
            ok_geo = -90 <= float(rec['lat']) <= 90 and -180 <= float(rec['lon']) <= 180
        except (TypeError, ValueError):
            ok_geo = False
        if not ok_geo:
            issues.append(('warning', 'Location missing or out of range.'))
        level = 'quarantine' if any(i[0] == 'quarantine' for i in issues) else 'conflict' if any(i[0] == 'conflict' for i in issues) \
            else 'warning' if issues else 'pass'
        per.append(dict(key=rec['_raw'].get('UnitNo') or serial, serial=serial, level=level, issues=[i[1] for i in issues]))
    def held(words):
        return sum(1 for p in per if any(w in i for i in p['issues'] for w in words))
    n = len(per)
    checks = [('Required fields are mapped', 0 if all(any(x['target'] == t and x['source'] for x in mapping) for t in REQUIRED) else n, 'blocks'),
              ('Brand is Toyota or Raymond', held(['Not a Toyota or Raymond']), 'held back'),
              ('Model exists in the SAP material master', held(['not in the SAP material master']), 'held back'),
              ('Serial matches the model pattern', held(['serial pattern']), 'held back'),
              ('Serial not already owned elsewhere in the graph', held(['already in the graph']), 'sent to a person'),
              ('Hour meter present and a number', held(['Hour meter']), 'loaded with a warning'),
              ('Connection is read-only', 0 if 'write' not in cfg['scopes'] else n, 'blocks')]
    results = [dict(name=nm, ok=f == 0, failed=f, outcome=oc, detail=f'{n - f} of {n} records' + (f'; {f} {oc}' if f else ''))
               for nm, f, oc in checks]
    counts = {k: sum(1 for p in per if p['level'] == k) for k in ('pass', 'warning', 'conflict', 'quarantine')}
    return dict(checks=results, records=per, counts=counts, total=len(per), ran=_now())


# ---------- step 6: shadow run ----------
def shadow(c, oid):
    ob = onboarding(c, oid)
    if not ob or ob['step'] != 'tested':
        raise ConnError({'cnShadow': 'Run the contract tests first.'})
    t = ob['tests']
    loadable = [p for p in t['records'] if p['level'] in ('pass', 'warning')]
    recs = {r['serial']: r for r in transform(source_rows(ob['config']), ob['mapping'])}
    customers = sorted({recs[p['serial']]['customer_name'] for p in loadable})
    sh = dict(would_add_trucks=len(loadable), would_add_customers=customers, would_add_dealer=ob['config']['dealer_name'],
              held_back=[p for p in t['records'] if p['level'] in ('conflict', 'quarantine')],
              writes_to_sap=0, ran=_now(), visible_to='Service managers for region D3 after go-live')
    c.execute("UPDATE onboarding SET shadow=?, step='shadow' WHERE id=?", (json.dumps(sh), oid))
    c.execute("UPDATE connector SET status='shadow', health='shadow run clean' WHERE id=?", (ob['connector'],))
    return onboarding(c, oid)


def request_live(c, uid, oid, approver):
    ob = onboarding(c, oid)
    if not ob or ob['step'] != 'shadow':
        raise ConnError({'cnLive': 'Finish the shadow run first.'})
    if not approver or approver == uid:
        raise ConnError({'cnApprover': 'Choose the business owner who approves go-live. It cannot be the person who built the connection.'})
    c.execute("UPDATE onboarding SET step='awaiting approval', approver=? WHERE id=?", (approver, oid))
    c.execute("UPDATE connector SET status='awaiting approval' WHERE id=?", (ob['connector'],))
    return onboarding(c, oid)


def pending_for(c, uid):
    return [o for o in onboarding(c) if o['step'] == 'awaiting approval' and o['approver'] == uid]


def decide(c, uid, oid, approve, note, Loader):
    ob = onboarding(c, oid)
    if not ob or ob['step'] != 'awaiting approval':
        raise ConnError({'cnDecide': 'This go-live request is no longer waiting.'})
    if ob['approver'] != uid:
        raise ConnError({'cnDecide': 'Only the named approver can decide this go-live.'})
    if not approve and len(note.strip()) < 10:
        raise ConnError({'cnNote': 'Say why you are sending it back (at least 10 characters).'})
    if not approve:
        c.execute("UPDATE onboarding SET step='tested', decided_by=?, decided=?, decision_note=? WHERE id=?", (uid, _now(), note, oid))
        c.execute("UPDATE connector SET status='testing', health='sent back by owner' WHERE id=?", (ob['connector'],))
        return onboarding(c, oid)
    n = publish(c, ob)
    c.execute("UPDATE onboarding SET step='live', decided_by=?, decided=?, decision_note=? WHERE id=?", (uid, _now(), note, oid))
    c.execute("UPDATE connector SET status='live', health='passing', last_test=?, records=?, notes=? WHERE id=?",
              (_now(), n, 'Connected through the integration board', ob['connector']))
    republish(c, Loader)
    return onboarding(c, oid)


def publish(c, ob):
    recs = {r['serial']: r for r in transform(source_rows(ob['config']), ob['mapping'])}
    n = 0
    for p in ob['tests']['records']:
        if p['level'] not in ('pass', 'warning'):
            continue
        r = recs[p['serial']]
        r.pop('_raw', None)
        r['model'] = MODEL_XWALK.get(str(r['model']).upper(), r['model'])
        r['brand'] = BRANDS[str(r['brand']).upper()]
        c.execute('INSERT OR REPLACE INTO conn_record VALUES (?,?,?)', (ob['connector'], p['key'], json.dumps(r)))
        n += 1
    return n


def republish(c, Loader):
    """Put records from connected systems back into the graph (also after every graph rebuild)."""
    L = Loader(c)
    rows = list(c.execute('SELECT connector, record_key, payload FROM conn_record'))
    if not rows:
        return 0
    cfgs = {o['connector']: o['config'] for o in onboarding(c) if o['step'] == 'live'}
    for conn, key, payload in rows:
        cfg = cfgs.get(conn)
        if not cfg:
            continue
        sysk = conn.upper().replace('-', '_')
        G.SYSTEMS.setdefault(sysk, dict(name=cfg['system'], prod='Connected through the integration board (EIL, read-only)',
                                        refresh='Every 15 minutes'))
        r = json.loads(payload)
        L.node('Dealer', cfg['dealer'], {'name': cfg['dealer_name'], 'ownership': 'TMHNA-owned (acquired)', 'brands': 'TM,RY'},
               sysk, 'dealer')
        L.node('Customer', r['customer_id'], {'name': r['customer_name']}, sysk, 'customer')
        t = L.node('Truck', key, {
            'serial': r['serial'], 'brand': r['brand'], 'model': r['model'],
            'hours': int(r['hours']) if str(r['hours']).isdigit() else None, 'site': r['site'],
            'lat': float(r['lat'] or 0), 'lon': float(r['lon'] or 0), 'customer': r['customer_id'], 'dealer': cfg['dealer'],
            'config': 'As-built not linked yet (no iSeries record for this dealer)', 'last_service': r['last_service'],
            'open_work_orders': int(r['open_work_orders'] or 0)}, sysk, 'asset')
        L.edge(t, 'INSTANCE_OF', f"TruckModel:{r['model']}", {}, sysk, 'asset')
        L.edge(t, 'OWNED_BY', f"Customer:{r['customer_id']}", {}, sysk, 'asset')
        L.edge(t, 'SERVED_BY', f"Dealer:{cfg['dealer']}", {}, sysk, 'asset')
        L.run(sysk, 'asset', 'connected through the integration board', len(rows))
    return len(rows)
