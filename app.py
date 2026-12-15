
"""TMHNA Service Twin.

Python standard library only (http.server + sqlite3). Settings come from environment variables (see .env.example):
APP_ENV pilot|production, AUTH_MODE sandbox|entra, HOST, PORT, DB_PATH, TRUST_PROXY.
Local run: python app.py  (Windows: py app.py)  then open http://127.0.0.1:8000
Container: see Dockerfile and docs/DEPLOY.md.
"""
import hashlib
import hmac
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import secrets
import sqlite3
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import integration.eil as EIL
import integration.graph as G
import integration.units as UN
import integration.thread as TH
import integration.connectors as CN
import integration.sentry as SENTRY
import integration.rollout as RO
import integration.plant as PL
import integration.assist as AS

ROOT = Path(__file__).parent
DB = Path(os.environ.get('DB_PATH') or ROOT / 'demo.sqlite')

# ---------- environment ----------
ENV = os.environ.get('APP_ENV', 'pilot').lower()                      # pilot | production
ENV_LABEL = os.environ.get('ENV_LABEL') or ('Production' if ENV == 'production' else 'Pilot · sandbox integrations')
AUTH_MODE = os.environ.get('AUTH_MODE', 'sandbox').lower()            # sandbox | entra
PRESENTER = ENV != 'production' and os.environ.get('PRESENTER', '1') == '1'
TRUST_PROXY = os.environ.get('TRUST_PROXY', '0') == '1'               # behind Azure Container Apps / Front Door ingress
HOST, PORT = os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', '8000'))
PUBLIC_URL = os.environ.get('PUBLIC_URL', f'http://{HOST}:{PORT}').rstrip('/')
OIDC = dict(tenant=os.environ.get('ENTRA_TENANT_ID', ''), client=os.environ.get('ENTRA_CLIENT_ID', ''),
            secret=os.environ.get('ENTRA_CLIENT_SECRET', ''),
            authority=os.environ.get('ENTRA_AUTHORITY', 'https://login.microsoftonline.com').rstrip('/'))
if AUTH_MODE == 'entra' and not (OIDC['tenant'] and OIDC['client'] and OIDC['secret']):
    raise SystemExit('AUTH_MODE=entra needs ENTRA_TENANT_ID, ENTRA_CLIENT_ID and ENTRA_CLIENT_SECRET.')
if ENV == 'production' and AUTH_MODE != 'entra':
    raise SystemExit('APP_ENV=production needs AUTH_MODE=entra: the sandbox identity provider is for pilots only.')
LOCK = threading.RLock()

DEMO_PASSWORD = 'ServiceTwin!26'   # shared demo password, shown on the sign-in page
SESSION_SECONDS = 8 * 60 * 60   # absolute session limit (a work shift)
IDLE_SECONDS = 15 * 60          # signed out after 15 minutes without activity
STEPUP_SECONDS = 5 * 60         # a step-up verification covers high-risk actions for 5 minutes
MAX_BODY_BYTES = 64 * 1024      # requests larger than this are refused (413)
RATE_LIMITS = {'sso': (60, 60), 'api': (600, 60)}   # requests per window (seconds), per client address
HIGH_RISK = {'/api/approve': 'Approve a parts request (L2)', '/api/board/decide': 'Approve a new system connection going live', '/api/adapter': 'Switch the ERP adapter',
             '/api/outage': 'Change system availability', '/api/rebuild': 'Rebuild the knowledge graph',
             '/api/audit/tamper': 'Alter an audit record (security drill)'}
_SENTRY_ORIGIN = (__import__('integration.sentry', fromlist=['parts']).parts() or {}).get('origin', '')
SECURITY_HEADERS = {
    # The page uses inline event handlers, so script-src keeps 'unsafe-inline'; everything else is locked to this origin.
    'Content-Security-Policy': "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                               "img-src 'self' data:; connect-src 'self'" + (' ' + _SENTRY_ORIGIN if _SENTRY_ORIGIN else '') + "; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY', 'Referrer-Policy': 'no-referrer',
    'Permissions-Policy': 'camera=(), microphone=(), geolocation=(), payment=()',
    'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Resource-Policy': 'same-origin'}
FLOW_SECONDS = 5 * 60
MAX_PASSWORD_TRIES = 5
LOCKOUT_SECONDS = 60

# Users, roles and scopes come from the Microsoft Entra ID export (groups mapped to roles).
USERS = G.load_identity()
BY_EMAIL = {u['email']: k for k, u in USERS.items()}


def hash_password(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 60_000)


CREDENTIALS = {}  # user id -> (salt, hash). Only hashes are kept in memory.
for _uid in USERS:
    _salt = secrets.token_bytes(16)
    CREDENTIALS[_uid] = (_salt, hash_password(DEMO_PASSWORD, _salt))

SESS = {}      # token -> dict(user, expiry, seen, ua, stepup)
FLOWS = {}     # flow id -> dict(user, stage, code, expiry, tries)
OIDC_STATE = {}   # state -> dict(verifier, nonce, expiry): Entra sign-ins in progress
ONETIME = {}      # one-time sign-in code -> dict(user, expiry): handed back to the page after Entra
FAILS = {}     # user id -> (count, locked_until)
HITS = {}      # (client, bucket) -> list of request times, for rate limiting
STEPUPS = {}   # token -> dict(code, expiry, tries, action)
SECSTATS = {'rate_limited': 0, 'too_large': 0, 'stepup_ok': 0, 'stepup_fail': 0, 'idle_signouts': 0}

# ------------------------------------------------------------------------------------------------
# Data comes from the TMHNA knowledge graph (integration/graph.py), which is built from source-system
# extracts in integration/sources. Operational state (requests, tips under review, audit, outbox) lives here.
# ------------------------------------------------------------------------------------------------
SCHEMA_VERSION = 14
APP_VERSION = '31'   # bump with the front end (static/app.js) so stale browser copies are detected


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


@contextmanager
def connect():
    """One connection per request: commit on success, roll back on error, always close."""
    c = sqlite3.connect(DB)
    c.row_factory = sqlite3.Row
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()


def init():
    if DB.exists():
        with closing(sqlite3.connect(DB)) as c:
            version = c.execute('PRAGMA user_version').fetchone()[0]
        if version != SCHEMA_VERSION:
            DB.unlink()   # older demo database: start fresh with the new data model
    with connect() as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS positions(part TEXT, location TEXT, reserved INTEGER DEFAULT 0, PRIMARY KEY(part, location));
        CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, truck TEXT, part TEXT, qty INTEGER, location TEXT,
                                          status TEXT, owner TEXT, reason TEXT DEFAULT '', epoch INTEGER, created TEXT,
                                          assigned TEXT DEFAULT '', tier INTEGER DEFAULT 3, tier_reason TEXT DEFAULT '',
                                          approved_by TEXT DEFAULT '', updated_at TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS tips(id INTEGER PRIMARY KEY, fault TEXT, family TEXT, body TEXT, author TEXT,
                                        brand TEXT, dealer TEXT, status TEXT, reviewer TEXT DEFAULT '', created TEXT);
        CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts TEXT, user TEXT, agent TEXT, action TEXT, detail TEXT,
                                         prev TEXT DEFAULT '', hash TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, truck TEXT, body TEXT, ts TEXT);
        CREATE TABLE IF NOT EXISTS customer_updates(id INTEGER PRIMARY KEY, truck TEXT, owner TEXT, body TEXT,
                                                   status TEXT, created TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS improvement_requests(id INTEGER PRIMARY KEY, request_type TEXT, title TEXT,
                                                        details TEXT, proposed_change TEXT, benefit TEXT, location TEXT,
                                                        related_asset TEXT DEFAULT '', urgency TEXT, requester TEXT,
                                                        scope TEXT, status TEXT, response TEXT DEFAULT '',
                                                        responder TEXT DEFAULT '', created TEXT, updated TEXT);
        CREATE TABLE IF NOT EXISTS config(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS line_log(id INTEGER PRIMARY KEY, ts TEXT, obs TEXT, title TEXT, recommend TEXT,
                                            decision TEXT, who TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS briefings(id INTEGER PRIMARY KEY, asset TEXT, body TEXT, who TEXT, ts TEXT);
        CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, truck TEXT, owner TEXT, notes TEXT, status TEXT,
                                           minutes INTEGER DEFAULT 0, part_used TEXT DEFAULT '', checklist TEXT DEFAULT '',
                                           created TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, order_id INTEGER UNIQUE, topic TEXT, ts TEXT);
        ''')
        c.execute(f'PRAGMA user_version={SCHEMA_VERSION}')
        c.executemany('INSERT OR IGNORE INTO config VALUES (?,?)', [('online', '1'), ('erp', 'ECC'), ('epoch', '0')] +
                      [(f"erp_{e['id']}", e['current']) for e in EIL.ENTITIES])
        line_reset(c, only_missing=True)
        G.build(c)
        UN.create(c)
        RO.create(c)
        RO.load(c)
        PL.create(c)
        PL.load(c)
        UN.load(c)
        CN.create(c)
        CN.load(c)
        CN.republish(c, G.Loader)
        if not c.execute('SELECT 1 FROM tips').fetchone():   # reviewed knowledge items already in Squint
            for k in G.nodes(c, 'KnowledgeItem'):
                c.execute("INSERT INTO tips(fault,family,body,author,brand,dealer,status,reviewer,created) "
                          "VALUES (?,?,?,?,?,?,'approved',?,?)",
                          (k['fault'], k['family'], k['body'], k['author'], k['brand'], k['dealer'], k['reviewer'], now_iso()))


def reset_demo(c):
    """Clear everything people did in the demo and rebuild the graph from the source extracts."""
    for t in ('orders', 'tips', 'audit', 'notifications', 'customer_updates', 'improvement_requests',
              'reports', 'events', 'positions', 'outbox', 'line_log', 'briefings'):
        c.execute(f'DELETE FROM {t}')
    line_reset(c)
    UN.load(c, reset=True)
    RO.load(c, reset=True)
    PL.load(c, reset=True)
    for e in EIL.ENTITIES:
        c.execute('INSERT OR REPLACE INTO config VALUES (?,?)', (f"erp_{e['id']}", e['current']))
    c.execute("UPDATE config SET value='1' WHERE key='online'")
    c.execute("UPDATE config SET value='ECC' WHERE key='erp'")
    c.execute("UPDATE config SET value='0' WHERE key='epoch'")
    G.build(c)
    CN.load(c, reset=True)
    for k in G.nodes(c, 'KnowledgeItem'):
        c.execute("INSERT INTO tips(fault,family,body,author,brand,dealer,status,reviewer,created) "
                  "VALUES (?,?,?,?,?,?,'approved',?,?)",
                  (k['fault'], k['family'], k['body'], k['author'], k['brand'], k['dealer'], k['reviewer'], now_iso()))
    SESS.clear(); FLOWS.clear(); FAILS.clear()


def plain_words(text):
    """At least 4 real words: rejects keyboard mashing such as "k;g;brijgbpiorbgjobrijg" in a service report."""
    import re
    words = re.findall(r'[A-Za-z]{2,}', text)
    real = [w for w in words if re.search(r'[aeiouy]', w, re.I) and not re.search(r'[^aeiouy]{5,}', w, re.I)]
    return len(real) >= 4 and len(set(w.lower() for w in real)) >= 3 and len(real) >= 0.6 * len(words)


class FieldErrors(Exception):
    """Required fields missing or invalid: {field id: message}."""
    def __init__(self, fields):
        super().__init__('Some required items are missing.')
        self.fields = fields


def routing(c):
    """Each company's ERP today: TMH and Raymond on SAP ECC, THD on S/4HANA Public Cloud (confirmed by TMHNA)."""
    return {e['id']: cfg(c, f"erp_{e['id']}") for e in EIL.ENTITIES}


def erp_for(c, asset):
    """Which reservation format the EIL uses for this truck or machine: the owning company's ERP."""
    mode = routing(c).get(EIL.asset_entity(asset) or 'TMH', 'ECC')
    return 'S4' if mode in ('S4', 'S4PC') else 'ECC'


def cfg(c, k):
    return c.execute('SELECT value FROM config WHERE key=?', (k,)).fetchone()[0]


AGENT_ACTIONS = ('identify', 'ask', 'draft', 'notify', 'report', 'squint', 'cause-finder', 'trace')


def audit_hash(prev, ts, who, agent, action, detail):
    return hashlib.sha256('\x1f'.join((prev, ts, who, agent, action, detail)).encode()).hexdigest()


def log(c, user, action, detail):
    """Append to the audit trail. Each record carries the hash of the one before it (a hash chain), so any edit or
    deletion of an earlier record is detectable. Production: write-once storage (e.g. immutable Azure Blob / Sentinel)."""
    who = USERS[user]['email'] if user in USERS else user
    agent = EIL.AGENT_ID if action in AGENT_ACTIONS else '-'
    ts = now_iso()
    last = c.execute('SELECT hash FROM audit ORDER BY id DESC LIMIT 1').fetchone()
    prev = last['hash'] if last else 'GENESIS'
    c.execute('INSERT INTO audit(ts,user,agent,action,detail,prev,hash) VALUES (?,?,?,?,?,?,?)',
              (ts, who, agent, action, detail, prev, audit_hash(prev, ts, who, agent, action, str(detail))))


def verify_audit(c):
    prev, n = 'GENESIS', 0
    for r in c.execute('SELECT * FROM audit ORDER BY id'):
        n += 1
        if r['prev'] != prev or r['hash'] != audit_hash(prev, r['ts'], r['user'], r['agent'], r['action'], r['detail']):
            return dict(intact=False, checked=n, broken_at=r['id'], record=dict(r))
        prev = r['hash']
    return dict(intact=True, checked=n, broken_at=None, head=prev[:16])


def allowed(uid, t):
    u = USERS[uid]
    if u['role'] == 'admin':
        return True
    if t['brand'] not in u['brands']:
        return False
    if u['role'] in ('manager', 'lead'):
        return t['dealer'] in u['scope'].split(',')
    if u['role'] == 'tech':
        return t['dealer'] == u['scope']
    return t['customer'] == u['scope']


def component(c, pid):
    return G.node(c, f'Component:{pid}')


def resolve_current(c, pid):
    """Follow SUPERSEDED_BY (SAP MARC.NFMAT) to the part that should be ordered today."""
    p = component(c, pid)
    while True:
        nxt = G.out(c, p['node'], 'SUPERSEDED_BY')
        if not nxt:
            return p
        p = nxt[0][0]


def equivalents(c, pid):
    nid = f'Component:{pid}'
    return [dict(n, approved_by=e['approved_by']) for n, e in G.out(c, nid, 'EQUIVALENT_TO') + G.inn(c, nid, 'EQUIVALENT_TO')]


def latest_fault(c, asset_node):
    """Truck or machine HAS_DEVICE -> telematics device or PLC EMITTED -> fault event OF_TYPE -> normalized fault code."""
    best = None
    for dev, _ in G.out(c, asset_node, 'HAS_DEVICE'):
        for ev, _ in G.out(c, dev['node'], 'EMITTED'):
            code = G.out(c, ev['node'], 'OF_TYPE')[0][0]
            if not best or ev['ts'] > best['ts']:
                best = dict(platform=ev['platform'], platform_code=ev['platform_code'], device=dev['id'], ts=ev['ts'],
                            fault=code['id'], text=code['text'], likelihood=code['likelihood'], family=code['family'],
                            hazard_level=code.get('hazard_level', ''), hazard=code.get('hazard', ''))
    return best


def failing_part(c, asset_node, fault):
    """Fault code INDICATES components; the one this truck or machine actually INCLUDES (as built or installed) is the likely cause."""
    indicated = {n['node'] for n, _ in G.out(c, f'FaultCode:{fault}', 'INDICATES')}
    for comp, e in G.out(c, asset_node, 'INCLUDES'):
        if comp['node'] in indicated:
            return comp
    return None


def trucks_all(c):
    """Every asset a service job can be about: customer trucks (dealer service) and plant machines (plant maintenance)."""
    out = []
    for kind, typ, mtype, org in (('truck', 'Truck', 'TruckModel', 'Dealer'), ('machine', 'Machine', 'MachineModel', 'Plant')):
        for t in G.nodes(c, typ):
            t['kind'] = kind
            t['model_node'] = f"{mtype}:{t['model']}"
            t['model_name'] = G.node(c, t['model_node'])['name']
            t['org_node'] = f"{org}:{t['dealer']}"
            t['org_name'] = (G.node(c, t['org_node']) or {}).get('name', t['dealer'])
            t['telematics'] = latest_fault(c, t['node'])
            out.append(t)
    return out


def stock(c, part):
    out = []
    for pos, _ in G.inn(c, f'Component:{part}', 'OF_PART'):
        loc = G.out(c, pos['node'], 'HELD_AT')[0][0]
        r = c.execute('SELECT reserved FROM positions WHERE part=? AND location=?', (part, loc['id'])).fetchone()
        reserved = r['reserved'] if r else 0
        out.append(dict(location=loc['id'], name=loc['name'], kind=loc['kind'], dealer=loc['dealer'], tech=loc.get('tech'),
                        plant=loc.get('sap_plant'),
                        eta=loc['eta'], on_hand=pos['on_hand'], reserved=reserved, available=pos['on_hand'] - reserved,
                        source=pos['source']))
    order = {'van': 0, 'dealer': 1, 'storeroom': 1, 'dc': 2}
    return sorted(out, key=lambda x: (order[x['kind']], -x['available']))


def reserve(c, part, location, qty):
    pos = next((s for s in stock(c, part) if s['location'] == location), None)
    if not pos or pos['available'] < qty:
        return False
    c.execute('INSERT INTO positions(part,location,reserved) VALUES (?,?,?) '
              'ON CONFLICT(part,location) DO UPDATE SET reserved=reserved+excluded.reserved', (part, location, qty))
    return True


def unreserve(c, part, location, qty):
    """Release a reservation when a technician moves the same order to another supplier."""
    pos = c.execute('SELECT reserved FROM positions WHERE part=? AND location=?', (part, location)).fetchone()
    if not pos or pos['reserved'] < qty:
        return False
    c.execute('UPDATE positions SET reserved=reserved-? WHERE part=? AND location=?', (qty, part, location))
    return True


def suggest_techs(c, truck, part):
    """Certified, current technicians at the truck's dealer (or the machine's plant); part on their van first, then distance."""
    today = datetime.now(timezone.utc).date().isoformat()
    vans = {s['tech']: s['available'] for s in stock(c, part) if s['kind'] == 'van'}
    ok, excluded = [], []
    for tech, _ in G.inn(c, truck['org_node'], 'WORKS_AT'):
        certs = {m['id']: e['expires'] for m, e in G.out(c, tech['node'], 'CERTIFIED_ON')}
        if truck['model'] not in certs:
            excluded.append(dict(id=tech['id'], name=tech['name'], reason=f"Not certified on {truck['model']}"))
        elif certs[truck['model']] < today:
            excluded.append(dict(id=tech['id'], name=tech['name'],
                                 reason=f"{truck['model']} certification expired {certs[truck['model']]}"))
        else:
            ok.append(dict(id=tech['id'], name=tech['name'], expiry=certs[truck['model']],
                           miles=G.miles(tech['lat'], tech['lon'], truck['lat'], truck['lon']),
                           part_on_van=vans.get(tech['id'], 0) > 0))
    ok.sort(key=lambda x: (not x['part_on_van'], x['miles']))
    excluded.sort(key=lambda x: x['id'])
    return ok, excluded


class Forbidden(Exception):
    """The system of record refused the propagated identity (HTTP 403)."""


class BadRequest(Exception):
    """The request is invalid (HTTP 400)."""


# Explicit checks instead of `assert`: Python's -O flag strips asserts, which would silently remove access checks
# (and any work done inside them). These always run.
def need(cond, msg):
    if not cond:
        raise BadRequest(msg)


def permit(cond, msg):
    if not cond:
        raise Forbidden(f'Access denied (HTTP 403). {msg}')


def certified(c, tech_id, model):
    if not tech_id:
        return False
    today = datetime.now(timezone.utc).date().isoformat()
    return any(m['id'] == model and e['expires'] >= today for m, e in G.out(c, f'Technician:{tech_id}', 'CERTIFIED_ON'))


def tech_id_for(c, uid):
    upn = USERS[uid]['email']
    return next((t['id'] for t in G.nodes(c, 'Technician') if t.get('upn') == upn), None)


def service_status(orders_for_truck, kind='truck'):
    if not orders_for_truck:
        return ('Alarm from the machine controller, technician reviewing' if kind == 'machine'
                else 'Fault reported by telematics, technician reviewing')
    return {'draft': 'Parts requested, awaiting approval',
            'approved': 'Parts reserved, technician assigned',
            'rejected': 'Parts request declined, technician following up'}[orders_for_truck[0]['status']]


GROUP = {  # three color groups for the graph view: what is in the truck, what is wrong and how to fix it, who and where
    **{t: 'truck' for t in ('Truck', 'TruckModel', 'Machine', 'MachineModel', 'Assembly', 'Component', 'Brand')},
    **{t: 'fault' for t in ('FaultCode', 'FaultEvent', 'TelematicsDevice', 'Controller', 'RepairProcedure', 'KnowledgeItem',
                            'ServiceOrder', 'ServiceHistory')},
    **{t: 'people' for t in ('Dealer', 'Plant', 'Customer', 'Technician', 'Location', 'InventoryPosition')},
}


def gnode(n, label=None, sub=None):
    keep = {k: v for k, v in n.items() if k not in ('node', 'lat', 'lon', 'steps', 'assistant_sample', 'notes', 'platform_codes')
            and not isinstance(v, (list, dict))}
    if label is None and n['type'] == 'InventoryPosition':
        part, loc = n['id'].split('@')
        label, sub = f'Stock of {part}', f"{n['on_hand']} on hand at {loc}"
    if label is None and n['type'] in ('Location', 'Technician'):
        label, sub = n['name'], (sub if sub is not None else ({'van': 'Technician van', 'dealer': 'Dealer parts room',
                                                                 'dc': 'Parts distribution center',
                                                                 'storeroom': 'Plant maintenance storeroom'}.get(n.get('kind'))
                                                                if n['type'] == 'Location' else
                                                                (f"Maintenance technician, plant {n['dealer']}" if n.get('employer') == 'plant'
                                                                 else f"Technician, dealer {n['dealer']}")))
    return dict(id=n['node'], type=n['type'], group=GROUP.get(n['type'], 'people'), label=label or n['id'],
                sub=sub if sub is not None else (n.get('name') or n.get('title') or n.get('text') or ''),
                source=n.get('source', ''), props=keep)


def truck_graph(c, uid, t):
    """The neighbourhood of one truck, limited to what this user may see."""
    nodes, edges = {}, []
    scope = USERS[uid]['scope'].split(',')
    role = USERS[uid]['role']

    def add(n, **kw):
        if n['node'] not in nodes:
            nodes[n['node']] = gnode(n, **kw)

    def link(a, rel, b, note=''):
        edges.append(dict(src=a, rel=rel, dst=b, note=note))

    tn = G.node(c, t['node'])
    add(tn, sub=t['model_name'].split(' (')[0])
    for rel in ('INSTANCE_OF', 'SERVED_BY', 'MAINTAINED_BY', 'OWNED_BY', 'HAS_DEVICE'):
        for n, _ in G.out(c, tn['node'], rel):
            add(n)
            link(tn['node'], rel, n['node'])
    model = G.node(c, t['model_node'])
    for comp, e in G.out(c, tn['node'], 'INCLUDES'):
        add(comp)
        link(tn['node'], 'INCLUDES', comp['node'], f"{'installed' if t['kind'] == 'machine' else 'as built'}, assembly {e['assembly']}")
        if t['kind'] == 'machine':   # machines have no model BOM in SAP; show the maintenance assembly each part sits in
            asm = G.node(c, f"Assembly:{e['assembly']}")
            if asm:
                add(asm)
                link(comp['node'], 'PART_OF', asm['node'])
    for asm, _ in G.out(c, model['node'], 'HAS_BOM_ITEM'):
        add(asm)
        link(model['node'], 'HAS_BOM_ITEM', asm['node'])
    tel = t['telematics']
    if tel:
        dev = next(d for d, _ in G.out(c, tn['node'], 'HAS_DEVICE') if d['id'] == tel['device'])
        evs = sorted(G.out(c, dev['node'], 'EMITTED'), key=lambda x: x[0]['ts'], reverse=True)
        if evs:
            ev = evs[0][0]
            add(ev, label=ev['id'], sub=f"{ev['platform']} {ev['platform_code']}")
            link(dev['node'], 'EMITTED', ev['node'])
            fc = G.node(c, f"FaultCode:{tel['fault']}")
            add(fc)
            link(ev['node'], 'OF_TYPE', fc['node'], 'normalized')
            failing = failing_part(c, t['node'], tel['fault'])
            current = resolve_current(c, failing['id'])
            link(fc['node'], 'INDICATES', failing['node'], f"likelihood {fc['likelihood']}")
            if current['node'] != failing['node']:
                add(current)
                link(failing['node'], 'SUPERSEDED_BY', current['node'])
                for asm, _ in G.inn(c, current['node'], 'CONTAINS'):
                    if asm['node'] in nodes:
                        link(asm['node'], 'CONTAINS', current['node'], 'current BOM')
            for eq in equivalents(c, current['id']):
                add(eq)
                link(current['node'], 'EQUIVALENT_TO', eq['node'], f"approved by {eq['approved_by']}")
            for s_ in stock(c, current['id']):
                if role == 'admin' or s_['kind'] in ('dc', 'storeroom') or s_['dealer'] in scope:
                    loc = G.node(c, f"Location:{s_['location']}")
                    add(loc)
                    link(loc['node'], 'HOLDS', current['node'], f"{s_['available']} available")
            hist = G.inn(c, fc['node'], 'OF_FAULT')
            if hist:
                hid = 'ServiceHistory:' + tel['fault']
                where = len({h['dealer'] for h, _ in hist})
                nodes[hid] = dict(id=hid, type='ServiceHistory', group='fault', label=f"{len(hist)} past repairs",
                                  sub=f"{where} plants" if t['kind'] == 'machine' else f"{where} dealers, both brands",
                                  source=('SAP ECC · AFIH (closed maintenance orders)' if t['kind'] == 'machine'
                                          else 'Dealer systems: Dynamics 365 Field Service · msdyn_workorder'), props={})
                link(hid, 'OF_FAULT', fc['node'])
            for ki, _ in G.inn(c, fc['node'], 'ADDRESSES'):
                add(ki, label=ki['id'], sub=f"Tip by {ki['author']}")
                link(ki['node'], 'ADDRESSES', fc['node'])
    for rp, _ in G.inn(c, model['node'], 'FOR_MODEL'):
        if rp['type'] == 'RepairProcedure':
            add(rp)
            link(rp['node'], 'FOR_MODEL', model['node'])
            for asm, _ in G.out(c, rp['node'], 'COVERS'):
                if asm['node'] in nodes:
                    link(rp['node'], 'COVERS', asm['node'])
    for tech, e in G.inn(c, model['node'], 'CERTIFIED_ON'):
        if tech.get('dealer') == t['dealer']:
            add(tech)
            link(tech['node'], 'CERTIFIED_ON', model['node'], f"to {e['expires']}")
            link(tech['node'], 'WORKS_AT', t['org_node'])
    # the key path a technician needs first: fault -> part -> replacement -> equivalent -> where it is in stock
    core_types = {'Truck', 'TruckModel', 'Machine', 'MachineModel', 'TelematicsDevice', 'Controller', 'FaultEvent', 'FaultCode',
                  'ServiceHistory', 'KnowledgeItem', 'RepairProcedure'}
    core_ids = set()
    if tel:
        core_ids |= {failing['node'], current['node']} | {e['node'] for e in equivalents(c, current['id'])}
        core_ids |= {e_['src'] for e_ in edges if e_['rel'] == 'HOLDS' and not e_['note'].startswith('0 ')}
    for v in nodes.values():
        v['core'] = v['type'] in core_types or v['id'] in core_ids
    return dict(center=tn['node'], nodes=list(nodes.values()), edges=edges)


def full_graph(c):
    nodes = [gnode(G.node(c, r['id'])) for r in c.execute('SELECT id FROM node ORDER BY type, key')]
    edges = [dict(src=r['src'], rel=r['rel'], dst=r['dst'], note='') for r in c.execute('SELECT src, rel, dst FROM edge')]
    return dict(center=None, nodes=nodes, edges=edges)


PLANT_IDS = {r['WERKS'] for r in G._csv('mdm/plants.csv')}

# ------------------------------------------------------------------------------------------------
# Frame Paint line and the Line Watch agent. The agent reads line signals (camera, booth air, film thickness,
# carrier gaps, drive current) and RECOMMENDS hold or keep running. Only the line lead decides. A confirmed hold is a
# normal controlled stop sent through the line's own MES/HMI command channel under the lead's identity; emergency
# stops and guarding stay hardwired in the safety PLC and are never touched by an agent.
LINE = G._json('plant_ot/paint_line.json')
ANDON = G._json('plant_ot/andon.json')


def line_reset(c, only_missing=False):
    now = time.time()
    vals = {'line_status': 'running', 'line_run_base': '0', 'line_run_since': str(now), 'line_held_since': '',
            'line_held_total': '0', 'line_started': str(now), 'line_obs_idx': '0', 'line_alert': '', 'line_hold_reason': ''}
    for k, v in vals.items():
        c.execute(('INSERT OR IGNORE' if only_missing else 'INSERT OR REPLACE') + ' INTO config VALUES (?,?)', (k, v))


def line_state(c):
    now = time.time()
    g = lambda k: cfg(c, k)
    running = g('line_status') == 'running'
    run_s = float(g('line_run_base')) + (now - float(g('line_run_since')) if running else 0)
    held_s = float(g('line_held_total')) + (now - float(g('line_held_since')) if not running and g('line_held_since') else 0)
    spf = LINE['demo_seconds_per_frame']
    rows = []
    for r in ANDON['lines']:
        r = dict(r)
        if r.get('live'):
            m, s = map(int, r['st'].split(':'))
            st = m * 60 + s + int(held_s)
            r['pa'] += int(run_s // spf)
            r['pt'] += int((now - float(g('line_started'))) // spf)
            r['st'] = f"{st // 60}:{st % 60:02d}"
        rows.append(r)
    alert = json.loads(g('line_alert')) if g('line_alert') else None
    return dict(line=LINE, status=g('line_status'), run_seconds=run_s, held_seconds=int(held_s), server_time=now,
                hold_reason=g('line_hold_reason'), alert=alert, andon=rows,
                more_events=int(g('line_obs_idx')) < len(LINE['observations']),
                log=[dict(r) for r in c.execute('SELECT * FROM line_log ORDER BY id DESC LIMIT 20')])


def set_cfg(c, k, v):
    c.execute('INSERT OR REPLACE INTO config VALUES (?,?)', (k, str(v)))


def andon_for(area):
    return next((r for r in ANDON['lines'] if r.get('area') == area), None)


def briefing(c, t, u):
    """Breakdown Briefing agent: a manager-level summary of one broken machine or truck, built from the graph and
    the operational data. A draft: a person reviews and edits it before it is shared."""
    tel = t['telematics']
    failing = failing_part(c, t['node'], tel['fault'])
    current = resolve_current(c, failing['id'])
    hist = [so for so, _ in G.inn(c, f"FaultCode:{tel['fault']}", 'OF_FAULT') if so['model'] == t['model']] or \
           [so for so, _ in G.inn(c, f"FaultCode:{tel['fault']}", 'OF_FAULT')]
    matches = [h for h in hist if h['family'] == failing['family']]
    typical = round(sum(h['minutes'] for h in matches) / len(matches)) if matches else 120
    order = c.execute("SELECT * FROM orders WHERE truck=? AND status!='rejected' ORDER BY id DESC", (t['id'],)).fetchone()
    stock_ = sorted(stock(c, current['id']), key=lambda s_: (s_['available'] < 1, s_.get('plant') != t.get('plant')))
    src = next((s_ for s_ in stock_ if s_['available'] > 0), None)
    down_min = max(1, int((datetime.now(timezone.utc) - datetime.fromisoformat(tel['ts'].replace('Z', '+00:00'))).total_seconds() // 60))
    machine = t['kind'] == 'machine'
    if order:
        loc = G.node(c, f"Location:{order['location']}") or {}
        status = {'draft': 'Waiting for a manager to approve', 'approved': 'Part reserved, technician assigned'}[order['status']]
        eta = loc.get('eta', '')
    else:
        status = 'Diagnosis in progress; no part ordered yet'
        eta = src['eta'] if src else 'No stock found'
    impact, decisions, risks = [], [], []
    if machine:
        area = t.get('floc', '')[:t.get('floc', '').rfind('-')] if t.get('floc', '').count('-') >= 2 else ''
        line = andon_for(area)
        cost = ANDON['downtime_cost_per_min']
        if line:
            impact.append(f"{line['line']} line: {line['pa']} built against {line['pt']} planned so far today "
                          f"({str(line['pt'] - line['pa']) + ' behind' if line['pt'] > line['pa'] else 'on or ahead of plan'}) and {line['st']} stopped.")
        impact.append(f"Expected repair about {typical} minutes once the part is at the machine; "
                      f"at about ${cost}/min of line downtime that is roughly ${typical * cost:,} at risk (planning figure).")
        if 'next day' in (eta or ''):
            impact.append('The spare comes from the Greene plant next day: the line runs on buffer or the frame forming work moves to another shift.')
            decisions.append('Approve the plant-to-plant transfer of the spare, or authorize an urgent buy.')
            decisions.append('Decide whether to run downstream lines from buffer or schedule overtime once the machine is back.')
    else:
        impact.append(f"Customer truck down at {t['site']} for about {down_min // 60} h {down_min % 60} min.")
        impact.append(f"Typical repair {typical} minutes once the part is on site; part source: {eta or 'not chosen yet'}.")
        decisions.append('Confirm the customer is told the arrival window (the Update agent drafts it for the technician).')
    if order and order['status'] == 'draft':
        decisions.insert(0, f"Approve request #{order['id']} ({order['part']} × {order['qty']}): {order['tier_reason']}.")
    if tel.get('hazard_level'):
        risks.append(f"{tel['hazard_level']}: {tel['hazard']}")
    risks.append(f"Diagnosis confidence {round(tel['likelihood'] * 100)}%: {len(matches)} of {len(hist)} similar repairs replaced the "
                 f"{failing['name'].lower()}. The technician confirms on site before the part is used.")
    who = t.get('name') or t['id']
    headline = (f"{who} ({t['id']}) is down: {tel['text'].lower()}. Likely cause {failing['name'].lower()}"
                f"{' (order the newer ' + current['id'] + ')' if current['id'] != failing['id'] else ''}. {status}.")
    text = '\n'.join([headline, '', 'Impact:'] + [f'- {x}' for x in impact] +
                     (['', 'Decisions needed:'] + [f'- {x}' for x in decisions] if decisions else ['', 'No decision needed from you right now.']) +
                     ['', 'Risks:'] + [f'- {x}' for x in risks])
    return dict(asset=t['id'], name=who, kind=t['kind'], headline=headline, status=status, impact=impact,
                decisions=decisions, risks=risks, down_minutes=down_min, typical_minutes=typical, part=current['id'],
                eta=eta, text=text, agent='Breakdown Briefing agent',
                sources=['Fault: ' + ('plant OPC UA alarm' if machine else f"{tel['platform']} telematics"),
                         'History: ' + ('SAP PM maintenance orders' if machine else 'dealer work orders (Dynamics 365)'),
                         'Stock: SAP MARD' + ('' if machine else ' and Dynamics 365'), 'Line output: plant andon board'])


@contextmanager
def unlocked(c):
    """Release the server lock while a slow outside call runs (Claude thinking), so other people are not blocked.
    Commits first so this request holds no open write transaction while unlocked."""
    c.commit()
    n = 0
    while True:
        try:
            LOCK.release()
            n += 1
        except RuntimeError:
            break
    try:
        yield
    finally:
        for _ in range(n):
            LOCK.acquire()


def assistant_env(c, u, role, trucks, all_orders, ids, loc_name, tech_name):
    """Role-scoped lookups for Ask Service Twin. Each returns only what this person can already see in the app."""
    scope = USERS[u]['scope'].split(',')
    rows = lambda q, a=(): [dict(r) for r in c.execute(q, a)]
    plant_ok = role in ('lead', 'quality', 'admin')

    def jobs():
        out = []
        for t in trucks:
            tm = t.get('telematics') or {}
            out.append(dict(id=t['id'], kind=t['kind'], brand={'T': 'Toyota', 'R': 'Raymond'}.get(t.get('brand'), t.get('brand')), model=t.get('model_name') or t.get('model'),
                            site=t.get('site'), dealer=t.get('org_name') or t.get('dealer'), hours=t.get('hours'),
                            fault=f"{tm.get('fault', '')} {tm.get('text', '')}".strip() or None, hazard=tm.get('hazard_level'),
                            reported=tm.get('ts'), status=service_status([o for o in all_orders if o['truck'] == t['id']], t['kind'])))
        return {'jobs': out}

    def parts_stock(part=''):
        part = str(part).strip()[:30]
        if not G.node(c, f'Component:{part}'):
            return {'error': f'No part {part} in the knowledge graph.'}
        cur = resolve_current(c, part)
        st = [dict(name=s['name'], kind=s['kind'], on_hand=s['on_hand'], reserved=s['reserved'], available=s['available'],
                   eta=s['eta'], system=s['source']) for s in stock(c, part)
              if role in ('admin', 'tech') or s['dealer'] in scope or s['kind'] in ('dc', 'storeroom')]
        return {'part': part, 'name': component(c, part)['name'], 'current_revision': cur['id'] if cur else part, 'stock': st}

    def parts_requests():
        out = []
        for o in all_orders:
            if o['truck'] in ids and (role in ('manager', 'admin') or o['owner'] == u):
                out.append(dict(id=o['id'], truck=o['truck'], part=o['part'], qty=o['qty'], status=o['status'],
                                **{'from': loc_name.get(o['location'], o['location'])},
                                agent_alone=o['tier'] == 2, why=o['tier_reason'], requested_by=USERS[o['owner']]['name'],
                                assigned=tech_name.get(o['assigned'], ''), approved_by=o['approved_by'], declined_reason=o['reason']))
        return {'requests': out}

    def lockouts():
        return {'lockouts': [dict(truck=r['truck'], detail=r['detail'], source=r['source'], status=r['status'],
                                  inspection=r.get('inspection'), result=r.get('result')) for r in RO.incidents(c, ids)]}

    def plant_calls():
        v = PL.view(c, role)
        return {'line': v['line']['status'], 'stop_reason': v['line']['reason'],
                'calls': [dict(id=x['id'], agent=x['agent'], place=x['place'], title=x['title'], detail=x['detail'], status=x['status'],
                               suggestion=x['suggestion'], decision=x['decision_text'], decided_by=x['decided_by'], note=x['note'],
                               because=(x['evidence'] or {}).get('because')) for x in v['calls']]}

    def unit_record(serial=''):
        serial = str(serial).strip()[:20]
        if serial.isdigit():
            r = PL.unit_record(c, serial)
            return {k: r[k] for k in ('serial', 'model', 'customer', 'options', 'where', 'checks', 'done')}
        d = UN.detail(c, serial, lambda x: USERS[x]['name'] if x in USERS else x)
        if not d:
            return {'error': f'No unit {serial}.'}
        return dict(serial=d['serial'], model=d['model'], status=d['status'], ship_to=d.get('ship_to'), at=d['at'],
                    steps=[dict(step=st['name'], station=st['station'], start=st['start'], status=st['status'],
                                readings=st['readings']) for st in d['steps']],
                    out_of_spec=d['oos'], findings=d['findings'], defects=[dict(text=x['text'], status=x['status']) for x in d['defects']])

    def event_log(query='', limit=15):
        limit = max(1, min(int(limit or 15), 40))
        r = rows('SELECT ts, user, agent, action, detail FROM audit ORDER BY id DESC LIMIT 400')
        if query:
            ql = str(query).lower()[:60]
            r = [x for x in r if ql in (x['action'] + ' ' + x['detail'] + ' ' + x['user']).lower()]
        return {'entries': r[:limit], 'chain': 'intact' if verify_audit(c)['intact'] else 'broken'}

    def integration():
        con = CN.connectors(c)
        q = rows('SELECT system, object, rule FROM quarantine')
        alerts = [dict(kind='Record quarantined', message=f"{x['system']} {x['object']}: {x['rule']}") for x in q]
        if cfg(c, 'online') != '1':
            alerts.insert(0, dict(kind='Cloud unavailable', message='Writes are refused until service is restored'))
        return dict(connections=[dict(name=x.get('name'), system=x.get('system'), status=x.get('status'), direction=x.get('direction'),
                                      contract=x.get('contract')) for x in con],
                    live=sum(1 for x in con if x.get('status') == 'live'), sandbox=sum(1 for x in con if x.get('status') == 'sandbox'),
                    erp_by_company={e['id']: cfg(c, f"erp_{e['id']}") for e in EIL.ENTITIES}, alerts=alerts)

    def agents():
        lv = RO.agent_levels(c)
        return {'agents': [dict(name=a['name'], level=lv.get(a['id'], {}).get('level', a['level']), does=a['does'], alone=a['alone'],
                                person_decides=a['person'], never=a['never']) for a in EIL.AGENTS]}

    tools = {'list_agents': agents}
    if role in ('tech', 'manager', 'lead', 'quality', 'admin'):
        tools['get_agent_thread'] = lambda: {k: v for k, v in TH.chain(c, next((x for x in trucks_all(c) if x['id'] == TH.THREAD_ASSET), None),
                                                                         loc_name, tech_name).items() if k != 'graph'}
    if role in ('tech', 'manager', 'admin', 'customer'):
        tools['list_jobs'] = jobs
    if role in ('tech', 'manager', 'admin'):
        tools.update(get_parts_stock=parts_stock, list_parts_requests=parts_requests, list_safety_lockouts=lockouts)
    if plant_ok:
        tools.update(list_plant_calls=plant_calls, get_unit_record=unit_record)
    if role == 'admin':
        tools.update(search_event_log=event_log, get_integration_status=integration)
    return {'tools': tools}


def work_areas(c, uid):
    """Work areas a person can file an improvement request for, from the systems of record:
    plant lines from SAP functional locations (IFLOT); dealer shop, parts room, service vans and the customer
    sites the dealer serves from Dynamics 365. Admins see every area."""
    u = USERS[uid]
    scope = set(u['scope'].split(',')) if u['role'] != 'admin' else None
    out = []
    for p in G.nodes(c, 'Plant'):
        if scope is None or p['id'] in scope:
            short = p['name'].split(',')[0].split(' (')[0] + ' plant'
            for wa, _ in G.inn(c, p['node'], 'IN_PLANT'):
                out.append(dict(id=wa['id'], label=f"{wa['name']}", group=short))
    for dl in G.nodes(c, 'Dealer'):
        if scope is None or dl['id'] in scope:
            grp = dl['name'].replace(' (fictional)', '')
            out += [dict(id=f"{dl['id']}-SHOP", label='Service shop', group=grp),
                    dict(id=f"{dl['id']}-PARTS", label='Parts room', group=grp),
                    dict(id=f"{dl['id']}-VAN", label='Service vans', group=grp)]
            for site in sorted({t['site'] for t in G.nodes(c, 'Truck') if t['dealer'] == dl['id']}):
                out.append(dict(id=f"{dl['id']}-SITE-{site}", label=f'Customer site: {site}', group=grp))
    return sorted(out, key=lambda x: (x['group'], x['id']))


def public_profile(uid):
    u = USERS[uid]
    return {k: u[k] for k in ('email', 'name', 'title', 'role', 'brands', 'org')} | {'id': uid, 'plant': u['scope'] in PLANT_IDS}


class Handler(SimpleHTTPRequestHandler):
    timeout = 10   # seconds a client may stall while sending a request before its connection is dropped

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT / 'static'), **kw)

    def log_message(self, *args):
        pass

    def sendj(self, status, obj):
        raw = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def end_headers(self):
        if not self.path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-store')   # never let a browser keep an old copy of the page
        for k, v in SECURITY_HEADERS.items():
            self.send_header(k, v)
        super().end_headers()

    def ip(self):
        if TRUST_PROXY and self.headers.get('X-Forwarded-For'):
            return self.headers['X-Forwarded-For'].split(',')[0].strip()
        return self.client_address[0]

    def limited(self, bucket):
        """Sliding-window rate limit per client address. Production: the API management policies in front of the EIL."""
        n, window = RATE_LIMITS[bucket]
        now = time.time()
        key = (self.ip(), bucket)
        hits = [x for x in HITS.get(key, []) if x > now - window]
        hits.append(now)
        HITS[key] = hits
        return len(hits) > n

    def do_GET(self):
        p = self.path.split('?')[0]
        if self.path.startswith('/api/'):
            self.api()
        elif p == '/healthz':
            self.sendj(200, {'status': 'ok', 'version': APP_VERSION})
        elif p == '/readyz':
            try:
                with connect() as c:
                    c.execute('SELECT 1').fetchone()
                self.sendj(200, {'status': 'ready'})
            except Exception:
                self.sendj(503, {'status': 'database unavailable'})
        elif p == '/auth/login':
            self.entra_login()
        elif p == '/auth/callback':
            self.entra_callback()
        else:
            super().do_GET()

    # ---------- Microsoft Entra ID (OpenID Connect, authorization code flow with PKCE) ----------
    def redirect(self, url):
        self.send_response(302)
        self.send_header('Location', url)
        self.end_headers()

    def entra_login(self):
        if AUTH_MODE != 'entra':
            return self.redirect('/')
        import base64
        t = time.time()
        for k in [k for k, v in OIDC_STATE.items() if v['expiry'] < t]:
            del OIDC_STATE[k]
        state, nonce, verifier = (secrets.token_urlsafe(24) for _ in range(3))
        stepup = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)).get('stepup', '')
        OIDC_STATE[state] = dict(verifier=verifier, nonce=nonce, expiry=t + FLOW_SECONDS, stepup=stepup)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        q = urllib.parse.urlencode(dict(client_id=OIDC['client'], response_type='code', redirect_uri=PUBLIC_URL + '/auth/callback',
                                        response_mode='query', scope='openid profile email', state=state, nonce=nonce,
                                        code_challenge=challenge, code_challenge_method='S256')
                                   | ({'prompt': 'login'} if stepup else {}))
        self.redirect(f"{OIDC['authority']}/{OIDC['tenant']}/oauth2/v2.0/authorize?{q}")

    def entra_callback(self):
        import base64
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
        st = OIDC_STATE.pop(q.get('state', ''), None)
        if not st or st['expiry'] < time.time() or 'code' not in q:
            return self.redirect('/?signin_error=expired')
        form = urllib.parse.urlencode(dict(client_id=OIDC['client'], client_secret=OIDC['secret'], grant_type='authorization_code',
                                           code=q['code'], redirect_uri=PUBLIC_URL + '/auth/callback',
                                           code_verifier=st['verifier'])).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(
                    f"{OIDC['authority']}/{OIDC['tenant']}/oauth2/v2.0/token", data=form,
                    headers={'Content-Type': 'application/x-www-form-urlencoded'}), timeout=10) as r:
                tok = json.loads(r.read())
            # The ID token came straight from the token endpoint over TLS (OIDC Core 3.1.3.7), so its claims are
            # trusted without a signature check; issuer, audience, nonce and expiry are still checked.
            claims = json.loads(base64.urlsafe_b64decode(tok['id_token'].split('.')[1] + '=='))
            if not (claims['aud'] == OIDC['client'] and claims['nonce'] == st['nonce'] and claims['exp'] > time.time()
                    and claims['iss'].rstrip('/').endswith(OIDC['tenant'] + '/v2.0')):
                raise ValueError('ID token claims did not match')
        except Exception:
            return self.redirect('/?signin_error=failed')
        email = str(claims.get('preferred_username') or claims.get('email') or '').lower()
        uid = BY_EMAIL.get(email)
        if st.get('stepup'):   # fresh sign-in for a high-risk action: mark that session as verified, then close the pop-up
            ok = False
            for tk, su in list(STEPUPS.items()):
                if su.get('sid') == st['stepup'] and su['expiry'] > time.time() and tk in SESS and SESS[tk]['user'] == uid:
                    SESS[tk]['stepup'] = time.time() + STEPUP_SECONDS
                    SECSTATS['stepup_ok'] += 1
                    del STEPUPS[tk]
                    ok = True
            raw = (f'<!doctype html><title>Service Twin</title><p>{"Verified. You can close this window." if ok else "Verification failed."}</p>'
                   f'<script>new BroadcastChannel("stepup").postMessage({json.dumps("stepup-ok" if ok else "stepup-failed")});window.close()</script>').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            return self.wfile.write(raw)
        if not uid:
            with LOCK, connect() as c:
                log(c, 'system', 'denied', f'Entra sign-in for {email or "unknown"}: no Service Twin role assigned')
            return self.redirect('/?signin_error=norole')
        code = secrets.token_urlsafe(24)
        ONETIME[code] = dict(user=uid, expiry=time.time() + 60)
        self.redirect(f'/?signin={code}')

    def do_POST(self):
        self.api()

    # ---------- simulated single sign-on ----------
    def sso(self, c, p, d):
        t = time.time()
        for k in [k for k, f in FLOWS.items() if f['expiry'] < t]:
            del FLOWS[k]
        if p == '/api/sso/exchange':   # the one-time code Entra sign-in handed back to the page
            o = ONETIME.pop(str(d.get('code', '')), None)
            need(o and o['expiry'] > t, 'That sign-in link expired. Sign in again.')
            return self.open_session(c, o['user'], 'Microsoft Entra ID sign-in (OIDC)')
        if p == '/api/sso/start':
            email = str(d.get('email', '')).strip().lower()
            uid = BY_EMAIL.get(email)
            need(uid, 'We could not find that work or customer account.')
            if ENV == 'production':
                raise BadRequest('Sign in with Microsoft. Customer accounts sign in through the customer identity provider.')
            if AUTH_MODE == 'entra' and USERS[uid]['realm'] == 'workforce':
                raise BadRequest('Work accounts sign in with Microsoft. Use "Sign in with Microsoft".')
            flow = secrets.token_urlsafe(16)
            FLOWS[flow] = dict(user=uid, stage='password', expiry=t + FLOW_SECONDS, tries=0, code=None)
            u = USERS[uid]
            return self.sendj(200, dict(flow=flow, name=u['name'], email=u['email'], realm=u['realm']))
        f = FLOWS.get(d.get('flow'))
        need(f, 'Your sign-in session expired. Start again.')
        uid = f['user']
        if p == '/api/sso/password':
            need(f['stage'] == 'password', 'Unexpected sign-in step.')
            count, until = FAILS.get(uid, (0, 0))
            need(until < t, f'Account temporarily locked. Try again in {int(until - t) + 1} seconds.')
            salt, good = CREDENTIALS[uid]
            if not hmac.compare_digest(hash_password(str(d.get('password', '')), salt), good):
                count += 1
                FAILS[uid] = (0, t + LOCKOUT_SECONDS) if count >= MAX_PASSWORD_TRIES else (count, 0)
                self.note(uid, 'sso-fail', f'Incorrect password ({count}/{MAX_PASSWORD_TRIES})'
                          + (f'; account locked for {LOCKOUT_SECONDS} s' if count >= MAX_PASSWORD_TRIES else ''))
                left = MAX_PASSWORD_TRIES - count
                raise BadRequest('Incorrect password.' + (f' {left} attempts left.' if left > 0 else
                                                             f' Account locked for {LOCKOUT_SECONDS} seconds.'))
            FAILS.pop(uid, None)
            f['stage'] = 'mfa'
            f['code'] = f'{secrets.randbelow(10 ** 6):06d}'
            u = USERS[uid]
            method = 'authenticator' if u['realm'] == 'workforce' else 'email'
            user, domain = u['email'].split('@')
            # demo_code is returned only so the page can show a simulated authenticator / inbox.
            return self.sendj(200, dict(method=method, masked=f'{user[0]}***@{domain}', demo_code=f['code']))
        if p == '/api/sso/verify':
            need(f['stage'] == 'mfa', 'Unexpected sign-in step.')
            f['tries'] += 1
            if not hmac.compare_digest(str(d.get('code', '')).strip(), f['code']):
                if f['tries'] >= 3:
                    del FLOWS[d['flow']]
                    raise BadRequest('Too many incorrect codes. Start sign-in again.')
                raise BadRequest('That code is not correct.')
            del FLOWS[d['flow']]
            return self.open_session(c, uid, f'Sandbox identity provider + {"authenticator" if USERS[uid]["realm"] == "workforce" else "email code"} MFA')
        return self.sendj(404, {'error': 'Unknown endpoint'})

    def open_session(self, c, uid, how):
        t = time.time()
        token = secrets.token_urlsafe(24)
        SESS[token] = dict(user=uid, expiry=t + SESSION_SECONDS, seen=t, stepup=0,
                           ua=hashlib.sha256(self.headers.get('User-Agent', '').encode()).hexdigest())
        log(c, uid, 'login', how)
        return self.sendj(200, dict(token=token, user=public_profile(uid), idle_seconds=IDLE_SECONDS))

    def note(self, user, action, detail):
        """Record a refusal or error. Written after the request ends, so a rolled-back request still leaves a trace."""
        self.pending.append((user, action, detail))

    def api(self):
        self.pending = []
        try:
            self._api()
        finally:
            if self.pending:
                with LOCK, connect() as c:
                    for args in self.pending:
                        log(c, *args)

    def _api(self):
        # Everything about the request body happens BEFORE the global lock: a slow or broken client (dropped Wi-Fi,
        # a body shorter than its Content-Length) only ties up its own thread, never other users.
        p = self.path.split('?')[0]
        try:
            size = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            size = -1
        if size < 0:
            return self.sendj(400, {'error': 'Invalid Content-Length.'})
        if size > MAX_BODY_BYTES:
            SECSTATS['too_large'] += 1
            self.note('system', 'blocked', f'HTTP 413: {size} byte request to {p} refused')
            return self.sendj(413, {'error': 'Request too large.'})
        if self.limited('sso' if p.startswith('/api/sso/') else 'api'):
            SECSTATS['rate_limited'] += 1
            self.note('system', 'blocked', f'HTTP 429: rate limit on {p} from {self.ip()}')
            return self.sendj(429, {'error': 'Too many requests. Wait a minute and try again.'})
        try:
            body = self.rfile.read(size) if size else b''
        except (TimeoutError, OSError):   # client stalled past Handler.timeout or went away
            self.close_connection = True
            return
        if len(body) < size:
            return self.sendj(400, {'error': 'Request body ended early.'})
        try:
            d = json.loads(body or b'{}')
        except ValueError:
            return self.sendj(400, {'error': 'Request body must be JSON.'})
        if not isinstance(d, dict):
            return self.sendj(400, {'error': 'Request body must be a JSON object'})
        try:
            with LOCK, connect() as c:
                if p == '/api/accounts':   # sandbox accounts for the presenter tools (pilot environments only)
                    if not PRESENTER:
                        return self.sendj(200, {'accounts': []})
                    listed = G._json('entra/demo_accounts.json')['accounts']
                    return self.sendj(200, {'accounts': [x | {'name': USERS[BY_EMAIL[x['email']]]['name']}
                                                         for x in listed if x['email'] in BY_EMAIL]})
                if p == '/api/config':
                    return self.sendj(200, dict(env=ENV, env_label=ENV_LABEL, auth=AUTH_MODE, presenter=PRESENTER,
                                                hosted=os.environ.get('HOSTED') == '1', sentry_dsn=SENTRY.DSN, release=f'service-twin@{APP_VERSION}',
                                                integrations='sandbox' if UN.MES.mode() == 'SANDBOX' else 'live'))
                if p == '/api/version':
                    return self.sendj(200, {'version': APP_VERSION})
                if p == '/api/reset':
                    need(self.command == 'POST', 'Method not allowed')
                    if ENV == 'production' or (not PRESENTER and self.client_address[0] not in ('127.0.0.1', '::1')):
                        raise Forbidden('Reset is only available in pilot environments.')
                    reset_demo(c)
                    return self.sendj(200, {'ok': True})
                if p.startswith('/api/sso/'):
                    need(self.command == 'POST', 'Method not allowed')
                    return self.sso(c, p, d)
                token = self.headers.get('Authorization', '').removeprefix('Bearer ')
                sess = SESS.get(token)
                now = time.time()
                if sess and (sess['expiry'] < now or sess['seen'] + IDLE_SECONDS < now):
                    idle = sess['seen'] + IDLE_SECONDS < now
                    SECSTATS['idle_signouts'] += idle
                    self.note(sess['user'], 'logout', 'Signed out after 15 minutes without activity' if idle else 'Session reached its 8-hour limit')
                    del SESS[token]
                    return self.sendj(401, {'error': 'You were signed out after 15 minutes without activity. Sign in again.' if idle
                                            else 'Your session reached its time limit. Sign in again.'})
                if sess and not hmac.compare_digest(sess['ua'], hashlib.sha256(self.headers.get('User-Agent', '').encode()).hexdigest()):
                    self.note(sess['user'], 'denied', 'Session token used from a different browser; session ended')
                    del SESS[token]
                    sess = None
                if not sess:
                    return self.sendj(401, {'error': 'Your session ended. Sign in again.'})
                u = sess['user']
                if (p != '/api/ping' or d.get('active')) and 'bg=1' not in self.path:   # background polling is not activity
                    sess['seen'] = now                      # activity keeps the session alive; background polling does not
                if p == '/api/ping':
                    return self.sendj(200, {'ok': True, 'idle_left': int(sess['seen'] + IDLE_SECONDS - now)})
                if p == '/api/stepup/start' and AUTH_MODE == 'entra':   # re-authenticate with Microsoft in a pop-up
                    action = HIGH_RISK.get(str(d.get('for', '')), 'High-risk action')
                    sid = secrets.token_urlsafe(16)
                    STEPUPS[token] = dict(sid=sid, expiry=now + FLOW_SECONDS, action=action, tries=0, code=None)
                    return self.sendj(200, {'action': action, 'reauth_url': f'/auth/login?stepup={sid}'})
                if p == '/api/stepup/start':
                    action = HIGH_RISK.get(str(d.get('for', '')), 'High-risk action')
                    code = f'{secrets.randbelow(10 ** 6):06d}'
                    STEPUPS[token] = dict(code=code, expiry=now + FLOW_SECONDS, tries=0, action=action)
                    # demo_code is returned only so the page can show the simulated authenticator.
                    return self.sendj(200, {'action': action, 'demo_code': code})
                if p == '/api/stepup/verify':
                    st = STEPUPS.get(token)
                    need(st and st['expiry'] > now, 'Verification expired. Start again.')
                    st['tries'] += 1
                    if not hmac.compare_digest(str(d.get('code', '')).strip(), st['code']):
                        SECSTATS['stepup_fail'] += 1
                        if st['tries'] >= 3:
                            del STEPUPS[token]
                            self.note(u, 'denied', f"Step-up verification failed 3 times ({st['action']})")
                            raise BadRequest('Too many incorrect codes. Start again.')
                        raise BadRequest('That code is not correct.')
                    del STEPUPS[token]
                    sess['stepup'] = now + STEPUP_SECONDS
                    SECSTATS['stepup_ok'] += 1
                    log(c, u, 'step-up', f"Re-verified with authenticator for: {st['action']}")
                    return self.sendj(200, {'ok': True, 'valid_seconds': STEPUP_SECONDS})
                if p in HIGH_RISK and sess['stepup'] < now:
                    return self.sendj(401, {'error': 'Confirm it is you to continue.', 'stepup': p, 'action': HIGH_RISK[p]})
                if p == '/api/logout':
                    SESS.pop(token, None)
                    STEPUPS.pop(token, None)
                    log(c, u, 'logout', 'Session ended')
                    return self.sendj(200, {'ok': True})
                role = USERS[u]['role']
                rows = lambda q, args=(): [dict(x) for x in c.execute(q, args)]
                online = cfg(c, 'online') == '1'
                epoch = int(cfg(c, 'epoch'))
                trucks = [t for t in trucks_all(c) if allowed(u, t)]
                ids = {t['id'] for t in trucks}
                tmap = {t['id']: t for t in trucks}
                all_orders = rows('SELECT * FROM orders ORDER BY id DESC')
                loc_name = {l['id']: l['name'] for l in G.nodes(c, 'Location')}
                tech_name = {t['id']: t['name'] for t in G.nodes(c, 'Technician')}

                if p == '/api/state':
                    for t in trucks:
                        t['status'] = service_status([o for o in all_orders if o['truck'] == t['id']], t['kind'])
                    orders = [] if role == 'customer' else [
                        o for o in all_orders if o['truck'] in ids and (role in ('manager', 'admin') or o['owner'] == u)]
                    for o in orders:
                        o['part_name'] = component(c, o['part'])['name']
                        o['location_name'] = loc_name.get(o['location'], o['location'])
                        o['assigned_name'] = tech_name.get(o['assigned'], '')
                        o['owner_name'] = USERS[o['owner']]['name']
                        o['available'] = next((s['available'] for s in stock(c, o['part']) if s['location'] == o['location']), 0)
                        o['status_at'] = o['updated_at'] or o['created']
                        if o['status'] == 'draft' and role == 'manager':
                            o['suggested'], o['excluded'] = suggest_techs(c, tmap[o['truck']], o['part'])
                    my_dealers = USERS[u]['scope'].split(',')
                    # Continuous-improvement requests stay within the submitter's dealer/plant scope unless an admin views them.
                    request_rows = rows('SELECT * FROM improvement_requests ORDER BY id DESC')
                    if role == 'tech':
                        improvement_requests = [r for r in request_rows if r['requester'] == u]
                    elif role == 'manager':
                        manager_scope = set(USERS[u]['scope'].split(','))
                        improvement_requests = [r for r in request_rows
                                                if manager_scope.intersection(r['scope'].split(','))]
                    else:
                        improvement_requests = request_rows if role == 'admin' else []
                    for request in improvement_requests:
                        request['requester_name'] = USERS[request['requester']]['name']
                        request['responder_name'] = USERS[request['responder']]['name'] if request['responder'] in USERS else ''
                    tips = rows('SELECT * FROM tips ORDER BY id DESC')
                    if role == 'tech':
                        tips = [x for x in tips if x['status'] == 'approved' or x['author'] == USERS[u]['name']]
                    elif role == 'manager':
                        tips = [x for x in tips if x['status'] == 'approved' or x['dealer'] in my_dealers]
                    elif role in ('customer', 'lead', 'quality'):
                        tips = []
                    if role in ('tech', 'manager'):   # plant maintenance and dealer service share the platform, not their tips
                        plant_user = USERS[u]['scope'] in PLANT_IDS
                        tips = [x for x in tips if (x['dealer'] in PLANT_IDS) == plant_user]
                    kpis = None
                    if role in ('manager', 'admin'):
                        mine = [o for o in all_orders if o['truck'] in ids]
                        approved = [o for o in mine if o['status'] == 'approved']
                        kpis = dict(
                            confirmed=len({o['truck'] for o in approved}), jobs=len(trucks),
                            local=sum(1 for o in approved if not o['location'].startswith('DC')), approved=len(approved),
                            tips_shared=sum(1 for x in rows('SELECT * FROM tips') if x['status'] == 'approved' and
                                            (role == 'admin' or (x['dealer'] in PLANT_IDS) == (USERS[u]['scope'] in PLANT_IDS))),
                            tips_pending=sum(1 for x in tips if x['status'] == 'pending'),
                            tier2=sum(1 for o in approved if o['tier'] == 2), tier3=sum(1 for o in approved if o['tier'] == 3))
                    admin = role == 'admin'
                    eventlog, alerts = [], []
                    if admin:
                        sysname = {k: v['name'] for k, v in G.SYSTEMS.items()}
                        audit_rows = rows('SELECT * FROM audit ORDER BY id DESC LIMIT 500')
                        kinds = {'denied': ('warning', 'Access denied (403)'), 'refused': ('info', 'Refused: never open to agents'), 'api-policy': ('warning', 'Blocked by S/4HANA Public Cloud API rules'),
                                 'blocked': ('error', 'Write blocked by outage (503)'), 'error': ('error', 'Server error'),
                                 'sso-fail': ('warning', 'Failed sign-in')}
                        for a_ in audit_rows:
                            eventlog.append(dict(ts=a_['ts'], type='Audit', category=a_['action'], who=a_['user'],
                                                 agent=a_['agent'], summary=a_['detail']))
                            if a_['action'] in kinds:
                                sev, kind = kinds[a_['action']]
                                alerts.append(dict(ts=a_['ts'], severity=sev, kind=kind, source=a_['user'], message=a_['detail']))
                        for ev in rows('SELECT e.*, o.truck, o.part, o.qty, o.tier, o.location FROM events e '
                                       'LEFT JOIN orders o ON o.id=e.order_id ORDER BY e.id DESC'):
                            eventlog.append(dict(ts=ev['ts'], type='Reservation event', category=ev['topic'], who='Event Mesh',
                                                 agent='', summary=f"Order {ev['order_id']}: {ev['part']} x{ev['qty']} for {ev['truck']} "
                                                                   f"from {ev['location']} (Tier {ev['tier']})"))
                        for t_ in trucks:
                            f_ = t_['telematics']
                            if f_:
                                eventlog.append(dict(ts=f_['ts'].replace('Z', '+00:00'),
                                                 type='Machine alarm' if t_['kind'] == 'machine' else 'Telematics fault', category=f_['platform'],
                                                     who=f"Device {f_['device']}", agent='',
                                                     summary=f"{t_['id']}: {f_['platform']} code {f_['platform_code']} → {f_['fault']} {f_['text']}"))
                        for ob in rows('SELECT * FROM outbox ORDER BY id DESC LIMIT 200'):
                            eventlog.append(dict(ts=ob['ts'], type='Outbox write', category=ob['target'].split(' · ')[0], who='EIL',
                                                 agent='', summary=f"{ob['target']} · {ob['operation']} · {ob['ref']} ({ob['status']})"))
                        for q in rows('SELECT * FROM quarantine ORDER BY id DESC'):
                            eventlog.append(dict(ts=q['loaded_at'], type='Quarantine', category=sysname.get(q['system'], q['system']),
                                                 who='Graph loader', agent='', summary=f"{q['rule']}: {q['record']}"))
                            alerts.append(dict(ts=q['loaded_at'], severity='warning', kind='Record quarantined',
                                               source=f"{sysname.get(q['system'], q['system'])} · {q['object']}", message=q['rule']))
                        if not online:
                            alerts.append(dict(ts=now_iso(), severity='error', kind='Cloud unavailable (now)', source='EIL',
                                               message='Writes are refused until service is restored; pending requests need revalidation.'))
                    positions = []
                    if role in ('manager', 'admin'):
                        for comp in G.nodes(c, 'Component'):
                            for s_ in stock(c, comp['id']):
                                if role == 'admin' or s_['dealer'] in my_dealers or s_['kind'] in ('dc', 'storeroom'):
                                    positions.append(s_ | dict(part=comp['id'], part_name=comp['name']))
                    data = None
                    if role == 'admin':
                        data = dict(
                            systems=[dict(key=k) | v for k, v in G.SYSTEMS.items()],
                            runs=rows('SELECT * FROM source_run ORDER BY system, object'),
                            node_types=rows('SELECT type, COUNT(*) n FROM node GROUP BY type ORDER BY type'),
                            edge_types=rows('SELECT rel, COUNT(*) n FROM edge GROUP BY rel ORDER BY rel'),
                            quarantine=rows('SELECT * FROM quarantine ORDER BY id'),
                            outbox=rows('SELECT * FROM outbox ORDER BY id DESC LIMIT 200'),
                            stats=G.stats(c),
                            eil=dict(connections=EIL.CONNECTIONS, tools=[dict(name=n, tier=tr, tier_name=EIL.TIERS[tr], conn=cn, who=w)
                                                                         for n, tr, cn, w in EIL.TOOLS],
                                     tier2_limit=EIL.TIER2_LIMIT_USD, agent=EIL.AGENT_ID))
                    return self.sendj(200, dict(
                        eventlog=eventlog, alerts=alerts,
                        version=APP_VERSION, user=public_profile(u), trucks=trucks, orders=orders, online=online, erp=cfg(c, 'erp'),
                        epoch=epoch, tips=tips, kpis=kpis, positions=positions, data=data,
                        notifications=[n for n in rows('SELECT * FROM notifications ORDER BY id DESC') if n['truck'] in ids],
                        updates=[update for update in rows('SELECT * FROM customer_updates ORDER BY id DESC')
                                 if update['truck'] in ids and (role == 'customer' or role in ('manager', 'admin')
                                                               or update['owner'] == u)],
                        improvement_requests=improvement_requests,
                        connector_requests=[dict(id=o['id'], name=o['config']['name'], system=o['config']['system'],
                                                 built_by=USERS[o['created_by']]['name'], shadow=o['shadow'], tests=o['tests']['counts'],
                                                 checks=o['tests']['checks'], scopes=o['config']['scopes'])
                                            for o in CN.pending_for(c, u)] if role == 'manager' else [],
                        work_areas=work_areas(c, u) if role in ('tech', 'manager', 'admin') else [],
                        briefings=[dict(r) for r in c.execute('SELECT * FROM briefings ORDER BY id DESC') if r['asset'] in ids]
                                  if role in ('manager', 'lead', 'admin') else [],
                        agents=[a | RO.agent_levels(c).get(a['id'], {}) for a in EIL.AGENTS],
                        thread=TH.chain(c, next((x for x in trucks_all(c) if x['id'] == TH.THREAD_ASSET), None), loc_name, tech_name)
                        if role in ('tech', 'lead', 'admin', 'manager', 'quality') else None,
                        routing=routing(c), entities=EIL.ENTITIES,
                        s4ops=EIL.S4_OPERATIONS if admin else [],
                        incidents=[r | dict(inspected_name=USERS[r['inspected_by']]['name'] if r['inspected_by'] in USERS else '',
                                            cleared_name=USERS[r['cleared_by']]['name'] if r['cleared_by'] in USERS else '')
                                   for r in RO.incidents(c, ids)] if role in ('tech', 'manager', 'admin') else [],
                        reports=[r for r in rows('SELECT * FROM reports ORDER BY id DESC') if r['truck'] in ids and
                                 (role in ('manager', 'admin') or r['owner'] == u)] if role != 'customer' else [],
                        audit=rows('SELECT * FROM audit ORDER BY id DESC LIMIT 200') if admin else [],
                        events=rows('SELECT * FROM events ORDER BY id DESC') if admin else [],
                        telematics=[dict(truck=t['id'], **{k: t['telematics'][k] for k in ('platform', 'device', 'fault', 'ts', 'platform_code')})
                                    for t in trucks if t['telematics']] if admin else [],
                        techs=[dict(id=t['id'], name=t['name'], dealer=t['dealer'],
                                    models=', '.join(f"{m['id']} (to {e['expires']})" for m, e in G.out(c, t['node'], 'CERTIFIED_ON')))
                               for t in G.nodes(c, 'Technician')] if admin else [],
                        directory=[public_profile(k) | {'groups': USERS[k]['groups']} for k in USERS] if admin else []))

                if self.command != 'POST':
                    return self.sendj(405, {'error': 'Method not allowed'})

                # ---------- Rec 2 · Plant 5 unit build record (read-only toward the plant) ----------
                if p.startswith('/api/units'):
                    plant_role = role == 'quality' or role == 'admin' or (
                        role in ('lead', 'manager') and 'C100' in USERS[u]['scope'].split(','))
                    permit(plant_role, 'Unit build records are for Plant 5 quality, line leads and plant management')
                    names = lambda k: USERS[k]['name'] if k in USERS else ('Squint' if k == 'squint' else k)
                    try:
                        if p == '/api/units':
                            return self.sendj(200, UN.summary(c, names))
                        if p == '/api/units/detail':
                            x = UN.detail(c, str(d.get('unit', '')), names)
                            if not x:
                                return self.sendj(404, {'error': 'Unknown unit.'})
                            return self.sendj(200, x)
                        if p == '/api/units/change':
                            permit(role in ('quality', 'lead', 'manager'), 'Plant roles only')
                            mine = {'lead': ['C100-PAINT'], 'manager': None, 'quality': None}[role]
                            ch = UN.log_change(c, u, d, mine)
                            log(c, u, 'change-point', f"{ch['kind']} change logged for {ch['area']}: {ch['description']} "
                                                      f"(flags {', '.join(f['serial'] for f in ch['flagged']) or 'the next units'})")
                            return self.sendj(200, ch)
                        permit(role in ('quality', 'admin') if p == '/api/units/advance' else role == 'quality',
                               'Only the quality lead records CVI results and coverage')
                        if p == '/api/units/check':
                            r_ = UN.record_check(c, u, d)
                            log(c, u, 'cvi-check', f"Change point {d.get('change')} check on {d.get('serial')}: {d.get('result')}"
                                                   + (f"; defect {r_['defect']} opened" if r_['defect'] else ''))
                            return self.sendj(200, r_)
                        if p == '/api/units/absence':
                            UN.set_absence(c, u, d)
                            log(c, u, 'coverage', f"Shift coverage updated for associate {d.get('associate')} "
                                                  f"({'absent' if d.get('absent') else 'present'})")
                            return self.sendj(200, {'ok': True})
                        if p == '/api/units/watch':
                            UN.add_watch(c, u, d)
                            log(c, u, 'watch-item', f"CVI watch item added for {d.get('area')}")
                            return self.sendj(200, {'ok': True})
                        if p == '/api/units/watch/close':
                            UN.close_watch(c, d.get('id'))
                            return self.sendj(200, {'ok': True})
                        if p == '/api/units/suggest':
                            r_ = UN.suggest(c, u, d.get('defect'))
                            log(c, u, 'cause-finder', f"Cause Finder suggested {len(r_['candidates'])} causes for defect "
                                                      f"{d.get('defect')} ({'live model' if r_['source'] == 'live' else 'rules'})")
                            return self.sendj(200, r_)
                        if p == '/api/units/decide':
                            r_ = UN.decide(c, u, d)
                            log(c, u, 'cause-decision', f"Suggestion {d.get('suggestion')}: "
                                                        + (f"confirmed '{r_['confirmed']}'" if r_['confirmed'] else 'none fit'))
                            return self.sendj(200, r_)
                        if p == '/api/units/advance':
                            r_ = UN.advance(c, str(d.get('unit', '')))
                            return self.sendj(200, r_)
                    except UN.UnitError as e:
                        raise FieldErrors(e.fields)
                    return self.sendj(404, {'error': 'Unknown endpoint'})
                if p.startswith('/api/board'):
                    try:
                        if p == '/api/board/decide':
                            permit(role == 'manager', 'Only the named business owner can approve a go-live')
                            r_ = CN.decide(c, u, d.get('id'), bool(d.get('approve')), str(d.get('note', '')), G.Loader)
                            log(c, u, 'connector-golive' if r_['step'] == 'live' else 'connector-sentback',
                                f"{r_['config']['name']}: " + ('approved; records published to the knowledge graph' if r_['step'] == 'live'
                                                                 else 'sent back: ' + str(d.get('note', ''))[:200]))
                            return self.sendj(200, r_)
                        permit(role == 'admin', 'The integration board is for integration administrators')
                        if p == '/api/board':
                            return self.sendj(200, CN.summary(c) | {'approvers': [dict(id=k, name=v['name'], title=v['title'])
                                                                                   for k, v in USERS.items() if v['role'] == 'manager' and not v.get('plant')]})
                        if p == '/api/board/start':
                            r_ = CN.start(c, u, d)
                            log(c, u, 'connector-start', f"Started connecting {r_['config']['name']} (read-only, credential {r_['config']['credential']})")
                            return self.sendj(200, r_)
                        oid = d.get('id') if isinstance(d.get('id'), int) else None
                        ob = CN.onboarding(c, oid) if oid else None
                        need(ob, 'Unknown connection.')
                        if p == '/api/board/discover':
                            return self.sendj(200, CN.discover(ob['config']))
                        if p == '/api/board/map':
                            r_ = CN.draft_mapping(c, oid)
                            log(c, u, 'connector-map', f"Mapping drafted ({r_['mapping_source']}) for {r_['config']['name']}")
                            return self.sendj(200, r_)
                        if p == '/api/board/test':
                            r_ = CN.approve_mapping(c, oid, d.get('mapping'))
                            log(c, u, 'connector-test', f"Mapping approved and contract tests run for {r_['config']['name']}: {r_['tests']['counts']}")
                            return self.sendj(200, r_)
                        if p == '/api/board/shadow':
                            r_ = CN.shadow(c, oid)
                            return self.sendj(200, r_)
                        if p == '/api/board/request':
                            r_ = CN.request_live(c, u, oid, str(d.get('approver', '')))
                            log(c, u, 'connector-request', f"Go-live requested for {r_['config']['name']}; approver {USERS.get(r_['approver'], {}).get('name')}")
                            return self.sendj(200, r_)
                    except CN.ConnError as e:
                        raise FieldErrors(e.fields)
                    return self.sendj(404, {'error': 'Unknown endpoint'})
                if p == '/api/lockout/clear':
                    self.note(u, 'refused', 'Never: agent asked to clear a safety lockout; refused')
                    raise Forbidden('Refused. Clearing a safety lockout is never open to an agent. '
                                    'A technician inspects the truck and a supervisor clears it in person.')
                if p == '/api/graph' and d.get('all'):
                    permit(role == 'admin', 'Administrator only')
                    return self.sendj(200, full_graph(c))
                if p == '/api/line':
                    permit(role in ('lead', 'admin') or (role == 'manager' and 'C100' in USERS[u]['scope'].split(',')),
                           'Line view is for the line lead or plant management')
                    return self.sendj(200, line_state(c))
                if p == '/api/line/observe':   # demo control: the next signal the Line Watch agent picks up
                    permit(role in ('lead', 'admin'), 'Line lead only')
                    idx = int(cfg(c, 'line_obs_idx'))
                    need(idx < len(LINE['observations']), 'No more scripted sensor events. Reset demo data to replay them.')
                    need(not cfg(c, 'line_alert'), 'Decide on the current recommendation first.')
                    obs = dict(LINE['observations'][idx])
                    if obs['carrier']:   # the carrier actually approaching that sensor right now
                        st_ = line_state(c)
                        n, spf = LINE['carriers'], LINE['demo_seconds_per_frame']
                        base = (st_['run_seconds'] / (n * spf)) % 1
                        at = next(s_['at'] for s_ in LINE['stations'] if s_['id'] == obs['station']) + .035
                        gap = lambda i: (at - (base + i / n)) % 1
                        obs['carrier'] = min(range(n), key=lambda i: gap(i) if gap(i) > .03 else 9) + 1
                        prev = (obs['carrier'] - 2) % n + 1
                        fmt = lambda v: v.replace('{carrier}', str(obs['carrier'])).replace('{prev}', str(prev))
                        obs = {k: (fmt(v) if isinstance(v, str) else [fmt(e) for e in v] if isinstance(v, list) else v) for k, v in obs.items()}
                    set_cfg(c, 'line_obs_idx', idx + 1)
                    set_cfg(c, 'line_alert', json.dumps(obs | {'ts': now_iso()}))
                    log(c, u, 'line-watch', f"Line Watch agent: {obs['title']} (recommends {'HOLD' if obs['recommend'] == 'hold' else 'keep running'}, "
                                            f"{round(obs['confidence'] * 100)}% confidence)")
                    return self.sendj(200, line_state(c))
                if p == '/api/line/decide':
                    permit(role == 'lead', 'Only the line lead decides on the line')
                    alert = json.loads(cfg(c, 'line_alert') or 'null')
                    need(alert and alert['id'] == d.get('id'), 'That recommendation is no longer open.')
                    decision, note = str(d.get('decision', '')), str(d.get('note', '')).strip()
                    if decision not in ('hold', 'run'):
                        raise FieldErrors({'decision': 'Choose Hold the line or Keep running.'})
                    if decision != alert['recommend'] and len(note) < 10:
                        raise FieldErrors({'lineNote': 'You are overriding the agent: say why (at least 10 characters).'})
                    now = time.time()
                    if decision == 'hold' and cfg(c, 'line_status') == 'running':
                        set_cfg(c, 'line_run_base', float(cfg(c, 'line_run_base')) + now - float(cfg(c, 'line_run_since')))
                        set_cfg(c, 'line_status', 'held'); set_cfg(c, 'line_held_since', now)
                        set_cfg(c, 'line_hold_reason', alert['title'])
                        G.queue(c, 'Line MES / HMI · controlled hold (non-safety stop request)', 'Hold Frame Paint conveyor',
                                EIL.envelope(USERS[u]['email'], USERS[u]['email'], {
                                    'line': LINE['id'], 'command': 'HOLD', 'stop_type': 'controlled (IEC 60204-1 category 2), not a safety stop',
                                    'reason': alert['title'], 'evidence': alert['evidence'], 'agent_recommendation': alert['recommend'],
                                    'agent_confidence': alert['confidence']}), f"Line Watch {alert['id']}")
                    set_cfg(c, 'line_alert', '')
                    if decision != alert['recommend']:
                        RO.add_override(c, u, 'linewatch', f"Frame Paint line: {alert['title']}",
                                        'Hold' if alert['recommend'] == 'hold' else 'Keep running',
                                        'Held' if decision == 'hold' else 'Kept running', note, 'checkpoint')
                    c.execute('INSERT INTO line_log(ts,obs,title,recommend,decision,who,note) VALUES (?,?,?,?,?,?,?)',
                              (now_iso(), alert['id'], alert['title'], alert['recommend'], decision, USERS[u]['name'], note))
                    log(c, u, 'line-decision', f"{'HOLD' if decision == 'hold' else 'Keep running'} on {alert['id']} "
                                               f"(agent recommended {alert['recommend']}){': ' + note if note else ''}")
                    return self.sendj(200, line_state(c))
                if p == '/api/line/resume':
                    permit(role == 'lead', 'Only the line lead restarts the line')
                    need(cfg(c, 'line_status') == 'held', 'The line is already running.')
                    errs = {k: m for k, m in (('rsClear', 'Confirm the area is clear of people.'),
                                              ('rsFixed', 'Confirm the cause is fixed.'),
                                              ('rsGuards', 'Confirm guards and booth doors are closed.')) if d.get(k) is not True}
                    if errs:
                        raise FieldErrors(errs)
                    now = time.time()
                    set_cfg(c, 'line_held_total', float(cfg(c, 'line_held_total')) + now - float(cfg(c, 'line_held_since')))
                    set_cfg(c, 'line_status', 'running'); set_cfg(c, 'line_run_since', now); set_cfg(c, 'line_held_since', '')
                    reason = cfg(c, 'line_hold_reason'); set_cfg(c, 'line_hold_reason', '')
                    G.queue(c, 'Line MES / HMI · restart after controlled hold', 'Restart Frame Paint conveyor',
                            EIL.envelope(USERS[u]['email'], USERS[u]['email'], {'line': LINE['id'], 'command': 'RESUME',
                                         'checks': ['area clear', 'cause fixed', 'guards closed'], 'after_hold_for': reason}), 'Line restart')
                    c.execute('INSERT INTO line_log(ts,obs,title,recommend,decision,who,note) VALUES (?,?,?,?,?,?,?)',
                              (now_iso(), '', reason, '', 'restart', USERS[u]['name'], 'Area clear, cause fixed, guards closed'))
                    log(c, u, 'line-restart', f'Frame Paint restarted after hold: {reason}')
                    return self.sendj(200, line_state(c))
                if p == '/api/briefing/share':
                    permit(role in ('manager', 'lead', 'admin'), 'Managers and line leads only')
                    t_ = next((x for x in trucks if x['id'] == d.get('truck')), None)
                    permit(t_, 'This asset is outside your scope.')
                    body_ = str(d.get('text', '')).strip()
                    if len(body_) < 40:
                        raise FieldErrors({'briefText': 'Keep the briefing (at least 40 characters); edit it as needed.'})
                    c.execute('INSERT INTO briefings(asset,body,who,ts) VALUES (?,?,?,?)', (t_['id'], body_[:4000], USERS[u]['name'], now_iso()))
                    log(c, u, 'briefing-share', f"Breakdown briefing for {t_['id']} reviewed and shared")
                    return self.sendj(200, {'ok': True})
                if p == '/api/eil/test':
                    permit(role == 'admin', 'Administrator only')
                    who = USERS['tech-t']
                    log(c, u, 'propagation-test', f"Simulated: agent acting for {who['email']} requests truck R-2088")
                    return self.sendj(200, dict(
                        # Return plain-language action details so the UI can explain the authorization check without showing raw code.
                        request=dict(action='Read the truck record', tool='get_asset_record', truck='R-2088',
                                     truck_name='Raymond R-2088', acting_for=who['email'], agent=EIL.AGENT_ID,
                                     authorization=f"Bearer <Entra ID token for {who['email']}>"),
                        result=dict(status=403, message=f"{who['email']} is authorized for Toyota trucks at dealer D1 only. "
                                                        f"R-2088 is a Raymond truck at dealer D2, so the call is refused "
                                                        f"even though the agent itself could reach it.")))

                if p == '/api/security':
                    permit(role == 'admin', 'Administrator only')
                    hour_ago = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(timespec='seconds')
                    recent = rows("SELECT action, COUNT(*) n FROM audit WHERE ts>=? GROUP BY action", (hour_ago,))
                    counts = {r_['action']: r_['n'] for r_ in recent}
                    return self.sendj(200, dict(
                        audit=verify_audit(c), active_sessions=sum(1 for s_ in SESS.values() if s_['expiry'] > time.time()),
                        stats=SECSTATS, failed_signins=counts.get('sso-fail', 0), denied=counts.get('denied', 0),
                        idle_minutes=IDLE_SECONDS // 60, session_hours=SESSION_SECONDS // 3600, stepup_minutes=STEPUP_SECONDS // 60,
                        rate_limits={k: f'{n} per {w} s' for k, (n, w) in RATE_LIMITS.items()}, headers=SECURITY_HEADERS,
                        high_risk=list(HIGH_RISK.values()), max_body_kb=MAX_BODY_BYTES // 1024, auth_mode=AUTH_MODE,
                        tls=self.headers.get('X-Forwarded-Proto') == 'https' or PUBLIC_URL.startswith('https')))
                if p == '/api/audit/tamper':
                    permit(role == 'admin', 'Administrator only')
                    permit(ENV != 'production', 'The audit drill is only available in pilot environments.')
                    r_ = c.execute("SELECT id FROM audit WHERE action='login' ORDER BY id LIMIT 1").fetchone()
                    need(r_, 'No audit record to alter yet.')
                    c.execute("UPDATE audit SET detail=detail || ' (edited)' WHERE id=?", (r_['id'],))
                    self.note(u, 'security-drill', f"Altered audit record {r_['id']} to test tamper detection")
                    return self.sendj(200, verify_audit(c))
                if p == '/api/rebuild':
                    permit(role == 'admin', 'Administrator only')
                    st = G.build(c)
                    CN.republish(c, G.Loader)
                    log(c, u, 'rebuild', f"Graph rebuilt from source extracts: {st['nodes']} nodes, {st['edges']} edges, "
                                         f"{st['quarantined']} quarantined")
                    return self.sendj(200, st)

                if p in ('/api/outage', '/api/adapter'):
                    permit(role == 'admin', 'Administrator only')
                    if p.endswith('outage'):
                        c.execute("UPDATE config SET value=? WHERE key='online'", ('0' if online else '1',))
                        c.execute("UPDATE config SET value=? WHERE key='epoch'", (str(epoch + 1),))
                        log(c, u, 'availability', 'Offline' if online else 'Restored; revalidation required')
                    else:
                        ent = d.get('entity', 'TMH')
                        need(ent in EIL.ERP_NEXT, 'THD is already on S/4HANA Public Cloud, so it is not rerouted.')
                        new = EIL.ERP_NEXT[ent][cfg(c, f'erp_{ent}')]
                        c.execute('UPDATE config SET value=? WHERE key=?', (new, f'erp_{ent}'))
                        if ent == 'TMH':
                            c.execute("UPDATE config SET value=? WHERE key='erp'", ('S4' if new == 'S4' else 'ECC',))
                        log(c, u, 'adapter', f"{EIL.ENTITY_NAMES[ent]} now routed to {EIL.ERP_NAMES[new]}; "
                                             'other companies unchanged; EIL API v1 unchanged')
                    return self.sendj(200, {'ok': True})

                if p == '/api/s4check':   # S/4HANA Public Cloud API rules: try an operation the way an agent would
                    permit(role == 'admin', 'Administrator only')
                    op = next((o for o in EIL.S4_OPERATIONS if o['id'] == d.get('op')), None)
                    need(op is not None, 'Unknown operation')
                    if not op['allowed']:
                        self.note(u, 'api-policy', f"Refused for THD (S/4HANA Public Cloud): {op['name']} via {op['api']}. {op['why']}")
                    else:
                        log(c, u, 'api-policy-ok', f"Allowed for THD (S/4HANA Public Cloud): {op['name']} via {op['api']} ({op['kind']})")
                    return self.sendj(200 if op['allowed'] else 422, dict(op, error=None if op['allowed'] else op['why']))

                # ---------- the agent thread: a technician's finding goes back to the plant step that built the truck ----------
                if p == '/api/finding':
                    permit(role == 'tech', 'Field findings are filed by the technician on the job')
                    t_ = next((x for x in trucks_all(c) if x['id'] == str(d.get('truck', ''))), None)
                    permit(t_ is not None and allowed(u, t_), 'That truck is not one of your jobs')
                    try:
                        r_ = TH.file_finding(c, u, USERS[u], t_, d, UN._cfg(c, 'plant_now'))
                    except TH.ThreadError as e:
                        raise FieldErrors(e.fields)
                    log(c, u, 'finding', f"{r_['id']} on {t_['id']} filed through Squint")
                    log(c, u, 'trace', f"Build Trace: {t_['id']} -> {r_['serial']}; {r_['why'] or 'all readings in spec'}; called the line lead ({r_['call']})")
                    return self.sendj(200, r_)
                if p == '/api/thread':
                    permit(role in ('tech', 'lead', 'admin', 'manager', 'quality'), 'Not available for this role')
                    return self.sendj(200, TH.chain(c, next((x for x in trucks_all(c) if x['id'] == TH.THREAD_ASSET), None), loc_name, tech_name))

                # ---------- Rec 2 · Columbus main assembly: stations, units and agent calls (reads) ----------
                plant_ok = role in ('lead', 'quality', 'admin') or (role == 'manager' and 'C100' in USERS[u]['scope'].split(','))
                if p == '/api/plant':
                    permit(plant_ok, 'The plant view is for the line lead, quality and plant management')
                    return self.sendj(200, PL.view(c, role))
                if p == '/api/plant/unit':
                    permit(plant_ok, 'Unit records are for the line lead, quality and plant management')
                    try:
                        return self.sendj(200, PL.unit_record(c, str(d.get('serial', ''))))
                    except PL.PlantError as e:
                        raise FieldErrors(e.fields)
                if p in ('/api/assistant', '/api/assistant/prompt'):
                    q_ = str(d.get('q', '')).strip()[:1500]
                    need(q_, 'Type a question')
                    ctx_ = {k: str(d.get(k, ''))[:40] for k in ('view', 'call', 'unit', 'truck')}
                    hist_ = [dict(role=str(m.get('role', '')), text=str(m.get('text', ''))[:2000])
                             for m in (d.get('history') or [])[-AS.MAX_HISTORY:] if isinstance(m, dict)]
                    env_ = assistant_env(c, u, role, trucks, all_orders, ids, loc_name, tech_name)
                    today_ = datetime.now().strftime('%A, %B %d, %Y')
                    if p.endswith('prompt'):   # hosted pilot: the viewer's own Claude answers from this packed prompt
                        return self.sendj(200, AS.pack(env_, role, USERS[u], ctx_, hist_, q_, today_))
                    llm_ = str(d.get('llm_text', '')) or None
                    a_ = AS.answer(env_, role, USERS[u], ctx_, hist_, q_, today_, unlocked=lambda: unlocked(c), llm_text=llm_,
                                   packed=AS.pack(env_, role, USERS[u], ctx_, hist_, q_, today_) if llm_ else None)
                    log(c, u, 'assistant', f"Asked: {q_[:120]} ({a_['model'] if a_['by'] in ('claude', 'llm') else 'set rules'}"
                                           f"{'; looked up ' + ', '.join(a_['trace']) if a_.get('trace') else ''})")
                    return self.sendj(200, a_)
                if p == '/api/assistant/suggest':
                    call_ = str(d.get('call', ''))
                    key_ = (role, call_[:2]) if (role, call_[:2]) in AS.SUGGESTIONS else (role, '')
                    if role == 'tech' and TH.THREAD_ASSET not in ids:   # a technician outside the T-1042 thread (Raymond)
                        key_ = ('tech', 'R')
                    return self.sendj(200, dict(suggestions=AS.SUGGESTIONS.get(key_, []), live=AS.live() or os.environ.get('HOSTED') == '1',
                                                provider='Claude' if os.environ.get('HOSTED') == '1' and not AS.live() else AS.provider_label()))

                # ---------- Rec 2 · line checkpoint and Rec 3 · pilot review (reads) ----------
                if p == '/api/checkpoint':
                    permit(role in ('lead', 'quality', 'admin') or (role == 'manager' and 'C100' in USERS[u]['scope'].split(',')),
                           'The line checkpoint is for the line lead, quality and plant management')
                    return self.sendj(200, RO.checkpoint_state(c))
                if p == '/api/pilots':
                    permit(role in ('manager', 'admin'), 'Pilot reviews are for pilot owners and administrators')
                    names_ = lambda k: USERS[k]['name'] if k in USERS else k
                    pilot_trucks = {'T-1042', 'R-2088'}   # the pilot dealers' open jobs (Toyota D1, Raymond D2)
                    mine_ = [o for o in c.execute('SELECT * FROM orders') if o['truck'] in pilot_trucks]
                    ok_ = [o for o in mine_ if o['status'] == 'approved']
                    inc_ = [dict(r) for r in c.execute("SELECT * FROM incidents WHERE status='cleared'")]
                    live = dict(connected=sum(1 for _ in c.execute("SELECT 1 FROM onboarding WHERE step='live'")),
                                nonreleased=sum(1 for r in c.execute('SELECT target FROM outbox') if 'S/4HANA' in r['target'] and 'released' not in r['target']),
                                confirmed_pct=round(100 * len({o['truck'] for o in ok_}) / len(pilot_trucks), 1),
                                cleared_after_inspection=round(100 * sum(1 for r in inc_ if r['inspected_by']) / len(inc_), 1) if inc_ else None)
                    v = RO.pilot_view(c, names_, live)
                    me_ = u
                    for pl in v['pilots']:
                        pl['can_decide'] = pl['owner'] == me_ or (pl['owner'] == 'manager' and u == 'manager')
                    for r in v['level_requests']:
                        r['can_decide'] = r['reviewer'] == u and r['status'] == 'pending'
                        r['agent_name'] = next((a['name'] for a in EIL.AGENTS if a['id'] == r['agent']), r['agent'])
                    return self.sendj(200, v)

                if not online:
                    self.note(u, 'blocked', f'HTTP 503: {p} refused while the cloud was unavailable; nothing posted')
                    return self.sendj(503, {'error': 'Cloud unavailable. No transaction posted.'})

                if p in ('/api/plant/next', '/api/plant/decide', '/api/plant/restart', '/api/plant/qacheck', '/api/plant/action'):
                    try:
                        if p.endswith('next'):
                            permit(role in ('lead', 'quality', 'admin'), 'Only the plant team plays the next call')
                            x_ = PL.next_call(c)
                            log(c, u, 'agent-call', f"{x_['agent']} called {x_['notify']}: {x_['title']} ({x_['id']})")
                            return self.sendj(200, x_)
                        if p.endswith('decide'):
                            x_ = PL.decide(c, role, USERS[u]['name'], d)
                            x_['thread'] = TH.after_decision(c, x_, u, UN._cfg(c, 'plant_now'))
                            log(c, u, 'call-decision', f"{x_['decision_text']} on {x_['unit']} ({x_['id']})"
                                                       f"{'; went against the suggestion: ' + x_['note'] if x_['overriding'] else ''}")
                            if x_['overriding']:
                                RO.add_override(c, u, x_['agent'], x_['title'], x_['suggestion'], x_['decision_text'], x_['note'], 'checkpoint')
                            if x_['thread'].get('watch'):
                                log(c, u, 'watch', f"Paint check watch started from {x_['evidence']['finding']}: {x_['thread']['rule']}")
                            if x_['thread'].get('released'):
                                log(c, 'system', 'agent-call', f"paintcheck called lead: {x_['thread']['released']} (caught by the new watch)")
                            return self.sendj(200, x_)
                        if p.endswith('restart'):
                            permit(role == 'lead', 'Only the line lead restarts the line, in person')
                            PL.restart(c, d)
                            log(c, u, 'line-restart', 'Restarted the main line after the in-person checks')
                            return self.sendj(200, {'ok': True})
                        if p.endswith('qacheck'):
                            permit(role == 'quality', 'Only the QA inspector records checks')
                            PL.qa_check(c, USERS[u]['name'], d)
                            return self.sendj(200, {'ok': True})
                        a_ = PL.do_action(c, role, USERS[u]['name'], str(d.get('action', '')))
                        log(c, u, 'assistant-action', f"Approved: {a_['label']}")
                        return self.sendj(200, a_)
                    except PL.PlantError as e:
                        raise FieldErrors(e.fields)
                    except PermissionError as e:
                        return self.sendj(403, {'error': str(e)})

                if p in ('/api/checkpoint/next', '/api/checkpoint/decide'):
                    try:
                        if p.endswith('next'):
                            permit(role in ('lead', 'admin'), 'Only the line lead runs the checkpoint')
                            q = RO.checkpoint_next(c)
                            log(c, u, 'checkpoint', f"{q['serial']} at {RO.STATION['name']}: camera {q['camera']}"
                                                    f"{' (' + q['camera_defect'] + ')' if q['camera_defect'] else ''}, inspector {q['inspector']}"
                                                    f"{' (' + q['inspector_defect'] + ')' if q['inspector_defect'] else ''}")
                        else:
                            permit(role == 'lead', 'Only the line lead decides on a flagged unit')
                            r_ = RO.checkpoint_decide(c, u, USERS[u]['name'], d)
                            if r_['decision'] == 'hold' and UN.unit(c, r_['serial']):
                                text_ = r_['inspector_defect'] or r_['camera_defect']
                                c.execute("INSERT INTO defects(serial,area,text,source,ref,ts,by_user) VALUES (?,?,?,?,?,?,?)",
                                          (r_['serial'], RO.STATION['area'], text_, 'checkpoint', f"CP-{r_['id']}", now_iso(), u))
                            log(c, u, 'checkpoint-decision', f"{'HOLD' if r_['decision'] == 'hold' else 'Keep moving'} on {r_['serial']}"
                                                             f"{'; overrode the camera: ' + r_['note'] if r_['overriding'] else ''}")
                    except RO.CheckpointError as e:
                        raise FieldErrors(e.fields)
                    return self.sendj(200, RO.checkpoint_state(c))

                if p in ('/api/incident/inspect', '/api/incident/clear'):
                    inc = c.execute('SELECT * FROM incidents WHERE id=?', (d.get('id'),)).fetchone()
                    need(inc is not None, 'Unknown lockout')
                    permit(inc['truck'] in ids, 'That truck is outside your dealer scope')
                    need(inc['status'] != 'cleared', 'This lockout is already cleared.')
                    if p.endswith('inspect'):
                        permit(role == 'tech', 'A technician records the inspection')
                        note_, result_ = str(d.get('note', '')).strip(), d.get('result')
                        errs = {}
                        if result_ not in ('ok', 'repair'):
                            errs['incResult'] = 'Choose what the inspection found.'
                        if len(note_) < 10:
                            errs['incNote'] = 'Describe what you inspected (at least 10 characters).'
                        if errs:
                            raise FieldErrors(errs)
                        c.execute("UPDATE incidents SET status='inspected', inspected_by=?, inspection=?, result=?, inspected_ts=? WHERE id=?",
                                  (u, note_, result_, now_iso(), inc['id']))
                        log(c, u, 'incident-inspect', f"{inc['truck']}: inspection recorded ({'safe to clear' if result_ == 'ok' else 'needs repair'})")
                    else:
                        permit(role == 'manager', 'A service manager or supervisor clears a lockout')
                        need(inc['status'] == 'inspected', 'A technician must inspect the truck before the lockout can be cleared.')
                        need(inc['result'] == 'ok', 'The inspection found a problem. Repair it and inspect again before clearing.')
                        permit(inc['inspected_by'] != u, 'The person who inspected cannot also clear the lockout.')
                        need(d.get('in_person') is True, 'Confirm you checked the truck in person or by phone with the technician on site.')
                        c.execute("UPDATE incidents SET status='cleared', cleared_by=?, cleared_ts=? WHERE id=?", (u, now_iso(), inc['id']))
                        log(c, u, 'incident-clear', f"{inc['truck']}: lockout cleared after inspection by {USERS[inc['inspected_by']]['name']}")
                    return self.sendj(200, {'ok': True})

                if p == '/api/override':   # a person goes against an agent's answer and says why (Rec 3)
                    permit(role in ('tech', 'manager', 'lead', 'quality'), 'Only the person doing the work records an override')
                    agent_ = str(d.get('agent', ''))
                    need(agent_ in {a['id'] for a in EIL.AGENTS}, 'Unknown agent')
                    reason_ = str(d.get('reason', '')).strip()
                    if len(reason_) < 10:
                        raise FieldErrors({'ovReason': 'Say why the answer does not fit (at least 10 characters).'})
                    RO.add_override(c, u, agent_, str(d.get('subject', ''))[:200], str(d.get('recommendation', ''))[:200],
                                    str(d.get('decision', 'Did not follow the answer'))[:120], reason_[:600], 'f2f')
                    log(c, u, 'override', f"Overrode {agent_} on {str(d.get('subject', ''))[:80]}: {reason_[:120]}")
                    return self.sendj(200, {'ok': True})

                if p in ('/api/pilot/decide', '/api/level/decide'):
                    permit(role == 'manager', 'Pilot owners decide')
                    decision_, note_ = str(d.get('decision', '')), str(d.get('note', '')).strip()
                    if p.endswith('pilot/decide'):
                        pl = next((x for x in RO.PILOTS if x['id'] == d.get('id')), None)
                        need(pl is not None, 'Unknown pilot')
                        permit(pl['owner'] == u, f"This pilot is reviewed by {pl['reviewer']}")
                        if decision_ not in ('expand', 'hold', 'stop'):
                            raise FieldErrors({'plDecision': 'Choose expand, hold or stop.'})
                        if decision_ != 'expand' or d.get('unmet'):
                            if len(note_) < 10:
                                raise FieldErrors({'plNote': 'Say why (at least 10 characters). A note is needed unless every target is met and you expand.'})
                        c.execute('UPDATE pilots SET status=?, decided_by=?, decided_ts=?, note=? WHERE id=?',
                                  (decision_, u, now_iso(), note_, pl['id']))
                        log(c, u, 'pilot-decision', f"{pl['name']}: {decision_} at {pl['milestone']}{': ' + note_ if note_ else ''}")
                    else:
                        r_ = c.execute("SELECT * FROM level_requests WHERE id=? AND status='pending'", (d.get('id'),)).fetchone()
                        need(r_ is not None, 'That request is no longer open.')
                        permit(r_['reviewer'] == u, 'You are not the reviewer for this request')
                        if decision_ not in ('approved', 'declined'):
                            raise FieldErrors({'lrDecision': 'Approve or decline the request.'})
                        if decision_ == 'declined' and len(note_) < 10:
                            raise FieldErrors({'lrNote': 'Say why you are declining (at least 10 characters).'})
                        c.execute('UPDATE level_requests SET status=?, decided_by=?, decided_ts=?, note=? WHERE id=?',
                                  (decision_, u, now_iso(), note_, r_['id']))
                        log(c, u, 'level-decision', f"{r_['agent']} {r_['from_level']} to {r_['to_level']}: {decision_}")
                    return self.sendj(200, {'ok': True})

                if p == '/api/tip/review':
                    permit(role == 'manager', 'Reviewer only')
                    tip = c.execute('SELECT * FROM tips WHERE id=?', (d.get('id'),)).fetchone()
                    permit(tip and tip['dealer'] in USERS[u]['scope'].split(','), 'Tip access denied')
                    need(tip['status'] == 'pending', 'Tip already reviewed')
                    decision = 'approved' if d.get('approve') else 'rejected'
                    c.execute('UPDATE tips SET status=?, reviewer=? WHERE id=?', (decision, USERS[u]['name'], tip['id']))
                    if decision == 'approved':
                        G.publish_tip(c, dict(tip) | {'reviewer': USERS[u]['name'], 'reviewer_upn': USERS[u]['email']})
                    log(c, u, 'tip-review', f'Tip {tip["id"]} {decision}')
                    return self.sendj(200, {'ok': True})

                if p == '/api/improvement/create':
                    permit(role == 'tech', 'Floor technicians and operators only')
                    fields = {}
                    request_type = str(d.get('request_type', '')).strip()
                    title = str(d.get('title', '')).strip()
                    details = str(d.get('details', '')).strip()
                    proposed_change = str(d.get('proposed_change', '')).strip()
                    benefit = str(d.get('benefit', '')).strip()
                    location = str(d.get('location', '')).strip()
                    urgency = str(d.get('urgency', '')).strip()
                    if request_type not in ('New agent', 'Process improvement', 'Hazard notice', 'Other'):
                        fields['requestType'] = 'Choose the type of improvement request.'
                    if len(title) < 5:
                        fields['requestTitle'] = 'Give the request a short title (at least 5 characters).'
                    if len(details) < 20:
                        fields['requestDetails'] = 'Describe the current issue or opportunity (at least 20 characters).'
                    if len(proposed_change) < 20:
                        fields['requestChange'] = 'Describe the proposed change (at least 20 characters).'
                    if len(benefit) < 10:
                        fields['requestBenefit'] = 'Explain the expected benefit (at least 10 characters).'
                    area = next((w for w in work_areas(c, u) if w['id'] == location), None)
                    if not area:   # only work areas in the person's own scope, from the list the server sent
                        fields['requestLocation'] = 'Choose a work area from the list.'
                    else:
                        location = f"{area['group']} · {area['label']}"
                    if urgency not in ('Low', 'Medium', 'High', 'Safety-critical'):
                        fields['requestUrgency'] = 'Choose an urgency level.'
                    related = str(d.get('related_asset', '')).strip()
                    if related and not any(t_['id'] == related and allowed(u, t_) for t_ in trucks_all(c)):
                        fields['requestAsset'] = 'Choose one of your own jobs, or None.'
                    if fields:
                        raise FieldErrors(fields)
                    ts = now_iso()
                    c.execute("INSERT INTO improvement_requests(request_type,title,details,proposed_change,benefit,"
                              "location,related_asset,urgency,requester,scope,status,created,updated) "
                              "VALUES (?,?,?,?,?,?,?,?,?,?,'pending',?,?)",
                              (request_type, title, details, proposed_change, benefit, location,
                               related, urgency, u, USERS[u]['scope'], ts, ts))
                    log(c, u, 'improvement-submit', f"{request_type}: {title}")
                    return self.sendj(200, {'ok': True})

                if p == '/api/improvement/decision':
                    permit(role in ('manager', 'admin'), 'Manager or administrator only')
                    request = c.execute('SELECT * FROM improvement_requests WHERE id=?', (d.get('id'),)).fetchone()
                    if not request:
                        raise BadRequest('Improvement request not found.')
                    if role != 'admin' and request['scope'] not in USERS[u]['scope'].split(','):
                        self.note(u, 'denied', f"HTTP 403: {USERS[u]['email']} cannot decide request {request['id']}")
                        raise Forbidden('Access denied (HTTP 403). This request is outside your scope.')
                    if request['status'] != 'pending':
                        raise BadRequest('This improvement request has already been responded to.')
                    decision = str(d.get('decision', '')).strip()
                    response = str(d.get('response', '')).strip()
                    fields = {}
                    if decision not in ('approved', 'denied'):
                        fields[f"decision{request['id']}"] = 'Choose approve or deny.'
                    if len(response) < 10:
                        fields[f"response{request['id']}"] = 'Write an explanation of at least 10 characters.'
                    if fields:
                        raise FieldErrors(fields)
                    c.execute("UPDATE improvement_requests SET status=?,response=?,responder=?,updated=? WHERE id=?",
                              (decision, response, u, now_iso(), request['id']))
                    log(c, u, 'improvement-decision',
                        f"Request {request['id']} {decision}: {response}")
                    return self.sendj(200, {'ok': True})

                if p in ('/api/approve', '/api/reject', '/api/revalidate'):
                    o = c.execute('SELECT * FROM orders WHERE id=?', (d.get('id'),)).fetchone()
                    if not (o and o['truck'] in ids):
                        self.note(u, 'denied', f"HTTP 403: {USERS[u]['email']} not authorized for order {d.get('id')}")
                        raise Forbidden(f"Access denied (HTTP 403) for {USERS[u]['email']}.")
                    permit(role == 'manager', 'Service manager approval required')
                    if p.endswith('approve') and o['owner'] == u:   # segregation of duties: four eyes on every order a person approves (L2)
                        self.note(u, 'denied', f"Self-approval of order {o['id']} refused")
                        raise Forbidden('Access denied (HTTP 403). You cannot approve your own request; another manager must approve it.')
                    need(o['status'] == 'draft', 'Order already resolved')
                    if p.endswith('revalidate'):
                        c.execute('UPDATE orders SET epoch=? WHERE id=?', (epoch, o['id']))
                        log(c, u, 'revalidate', str(o['id']))
                    elif p.endswith('reject'):
                        reason = str(d.get('reason', '')).strip()
                        if len(reason) < 10:
                            raise FieldErrors({f"reason{o['id']}": 'Give the technician a reason (at least 10 characters).'})
                        c.execute("UPDATE orders SET status='rejected',reason=?,updated_at=? WHERE id=?",
                                  (reason, now_iso(), o['id']))
                        log(c, u, 'reject', str(o['id']))
                    else:
                        need(o['epoch'] == epoch, 'Revalidate after outage')
                        ok, _ = suggest_techs(c, tmap[o['truck']], o['part'])
                        tech = d.get('tech')
                        if tech not in {x['id'] for x in ok}:
                            raise FieldErrors({f"tech{o['id']}": 'Choose a certified technician to assign.'})
                        need(reserve(c, o['part'], o['location'], o['qty']), 'Not enough available at that location')
                        c.execute('UPDATE orders SET approved_by=?,updated_at=? WHERE id=?',
                                  (USERS[u]['name'], now_iso(), o['id']))
                        G.queue_reservation(c, dict(o), tmap[o['truck']], o['location'], tech, erp_for(c, tmap[o['truck']]),
                                            USERS[u]['email'], USERS[u]['name'], 3, requested_by=USERS[o['owner']]['email'])
                        c.execute("UPDATE orders SET status='approved',assigned=?,updated_at=? WHERE id=?",
                                  (tech, now_iso(), o['id']))
                        c.execute('INSERT INTO events(order_id,topic,ts) VALUES (?,?,?)', (o['id'], 'parts.reserved', now_iso()))
                        log(c, u, 'approve', f'Order {o["id"]}; {o["part"]} at {o["location"]}; assigned {tech}; event published')
                    return self.sendj(200, {'ok': True})

                if p == '/api/reassign':
                    # A technician can change suppliers until the repair is closed; approved reservations move with the order.
                    o = c.execute('SELECT * FROM orders WHERE id=?', (d.get('id'),)).fetchone()
                    if not (o and o['owner'] == u and o['truck'] in ids):
                        self.note(u, 'denied', f"HTTP 403: {USERS[u]['email']} cannot reassign order {d.get('id')}")
                        raise Forbidden(f"Access denied (HTTP 403). Only the technician who owns this request can reassign it.")
                    if c.execute('SELECT 1 FROM reports WHERE truck=?', (o['truck'],)).fetchone():
                        raise FieldErrors({'supplier': 'This job is closed, so its supplier cannot be changed.'})
                    # A manager's decision stands: a declined request cannot be revived, and a manager-approved one is
                    # locked (only orders the agent posted within set limits can still move to another supplier).
                    if o['status'] == 'rejected':
                        self.note(u, 'denied', f"Order {o['id']} was declined; reassignment refused")
                        raise FieldErrors({'supplier': 'Your manager declined this request, so it cannot be changed. Submit a new request instead.'})
                    if o['status'] == 'approved' and o['tier'] != 2:
                        self.note(u, 'denied', f"Order {o['id']} was approved by {o['approved_by']}; reassignment refused")
                        raise FieldErrors({'supplier': f"{o['approved_by'] or 'Your manager'} approved this request and assigned the job, "
                                                       "so the supplier is locked. Ask your manager to change it."})
                    loc = d.get('location')
                    qty = d.get('qty', o['qty'])
                    pos = next((s_ for s_ in stock(c, o['part']) if s_['location'] == loc), None)
                    if type(qty) != int or qty < 1:
                        raise FieldErrors({'qty': 'Choose a quantity.'})
                    if not pos or pos['available'] < qty:
                        raise FieldErrors({'supplier': 'Choose a supplier with enough parts available.'})
                    if loc == o['location']:
                        if qty == o['qty']:
                            return self.sendj(200, {'ok': True, 'tier': o['tier'], 'reason': o['tier_reason']})
                        # The selected supplier is unchanged, but the user changed the quantity.
                        pos = next((s_ for s_ in stock(c, o['part']) if s_['location'] == loc), None)

                    old_status = o['status']
                    if old_status == 'approved' and not unreserve(c, o['part'], o['location'], o['qty']):
                        raise BadRequest('The original reservation could not be released.')

                    me = tech_id_for(c, u)
                    tier, why = EIL.classify(qty, qty * component(c, o['part'])['price'], pos, me,
                                             certified(c, me, tmap[o['truck']]['model']),
                                             home_plant=tmap[o['truck']]['plant'] if o['truck'].startswith('M-') else None,
                                             owner=EIL.asset_entity(tmap[o['truck']]))
                    if tier == 2:
                        need(reserve(c, o['part'], loc, qty), 'Not enough available at that location')
                        c.execute("UPDATE orders SET location=?,qty=?,status='approved',tier=?,tier_reason=?,assigned=?,approved_by=?,updated_at=? WHERE id=?",
                                  (loc, qty, tier, why, me, 'Within set limits (no approval needed)', now_iso(), o['id']))
                        order = dict(c.execute('SELECT * FROM orders WHERE id=?', (o['id'],)).fetchone())
                        G.queue_reservation(c, order, tmap[o['truck']], loc, me, erp_for(c, tmap[o['truck']]), USERS[u]['email'],
                                            'Within set limits (L3)', 2)
                        c.execute('INSERT OR REPLACE INTO events(order_id,topic,ts) VALUES (?,?,?)',   # one event per order
                                  (o['id'], 'parts.reserved', now_iso()))
                    else:
                        c.execute("UPDATE orders SET location=?,qty=?,status='draft',tier=?,tier_reason=?,assigned='',approved_by='',reason='',updated_at=? WHERE id=?",
                                  (loc, qty, tier, why, now_iso(), o['id']))
                    log(c, u, 'reassign', f"Order {o['id']} moved from {o['location']} to {loc}; {EIL.TIERS[tier]}")
                    return self.sendj(200, {'ok': True, 'tier': tier, 'reason': why})

                t = tmap.get(d.get('truck'))
                if not t:
                    self.note(u, 'denied', f"HTTP 403: {USERS[u]['email']} not authorized for {d.get('truck')} ({p})")
                    raise Forbidden(f"Access denied (HTTP 403). The request carried {USERS[u]['email']}'s identity, "
                                    f"and that user is not authorized for {d.get('truck')}.")
                permit(role in ('tech', 'manager', 'lead'), 'Technician or manager required')
                permit(role != 'lead' or p in ('/api/briefing', '/api/identify', '/api/ask', '/api/squint', '/api/graph'),
                       'Line leads can read job details and briefings, but not order parts or file reports')
                tel = t['telematics']
                failing = failing_part(c, t['node'], tel['fault'])
                current = resolve_current(c, failing['id'])
                machine = t['kind'] == 'machine'
                noun = 'machine' if machine else 'truck'

                if p == '/api/briefing':
                    permit(role in ('manager', 'lead'), 'Managers and line leads only')
                    log(c, u, 'briefing', f"Breakdown Briefing agent drafted a summary of {t['id']}")
                    return self.sendj(200, briefing(c, t, u))

                if p == '/api/identify':
                    log(c, u, 'identify', f"{'Equipment record' if machine else 'Data plate'} {t['serial']} read")
                    assemblies = {}
                    for comp, e in G.out(c, t['node'], 'INCLUDES'):
                        assemblies.setdefault(e['assembly'], []).append(comp)
                    sup = G.out(c, failing['node'], 'SUPERSEDED_BY')
                    lineage = [
                        ['Machine identity', f"SAP ECC · EQUI equipment {t['sap_equnr']}, functional location {t.get('floc')} (IFLOT)"],
                        ['Installed parts', f"SAP ECC · EQST equipment BOM for {t['sap_equnr']}"],
                        ['Alarm', f"PLC {tel['device']} via the plant OPC UA gateway: {tel['platform_code']} normalized to {tel['fault']} (TMHNA MDM)"],
                    ] if machine else [
                        ['Truck identity', f"Matched by serial across {G.SYSTEMS['DYN_FS']['name']}, SAP EQUI {t['sap_equnr']} and the iSeries"],
                        ['As-built parts', f"{G.SYSTEMS['ISERIES']['name']} · ASBLTP, built {t['built']} at {t['plant']} (nightly, up to 24 h old)"],
                        ['Fault', f"{tel['platform']} code {tel['platform_code']} normalized to {tel['fault']} (TMHNA MDM)"]]
                    eqs = equivalents(c, current['id'])
                    lineage.append(['Supersession', f"SAP ECC · MARC.NFMAT {failing['id']} → {current['id']}" if sup else 'No supersession'])
                    if eqs:
                        lineage.append(['Equivalent', 'TMHNA MDM · approved by ' + ', '.join(e['approved_by'] for e in eqs)])
                    return self.sendj(200, dict(
                        kind=t['kind'], truck=t['id'], serial=t['serial'], model=t['model'], model_name=t['model_name'],
                        config=t['config'], ec=t['ec'], plant=t['plant'], name=t.get('name', ''), maker=t.get('maker', ''),
                        site=t['site'], floc=t.get('floc', ''), equnr=t['sap_equnr'], hours=t['hours'],
                        assemblies=[dict(id=k, name=G.node(c, f'Assembly:{k}')['name'], parts=v) for k, v in assemblies.items()],
                        fault=tel, likelihood=tel['likelihood'], failing=failing, order_part=current,
                        equivalents=eqs, lineage=lineage))
                if p == '/api/graph':
                    return self.sendj(200, truck_graph(c, u, t))
                if p == '/api/squint':
                    log(c, u, 'squint', t['id'])
                    rp = G.inn(c, t['model_node'], 'FOR_MODEL')
                    rp = next(n for n, _ in rp if n['type'] == 'RepairProcedure')
                    return self.sendj(200, dict(truck=t['id'], procedure_id=rp['id'], procedure=rp['title'], doc=rp['doc'],
                                                steps=rp['steps'], copilot=rp['assistant_sample'], notes=rp['notes'],
                                                diag_label=rp['diag_label'], diag_example=rp['diag_example']))
                if p == '/api/ask':
                    log(c, u, 'ask', t['id'])
                    fam = tel['family']
                    hist = []
                    for so, _ in G.inn(c, f"FaultCode:{tel['fault']}", 'OF_FAULT'):
                        hist.append(dict(model=so['model'], brand=so['brand'], dealer=so['dealer'], fault=tel['fault'],
                                         part=so['part'], family=so['family'], minutes=so['minutes'], record=so['id'], date=so['closed']))
                    hist.sort(key=lambda x: x['date'], reverse=True)
                    matches = [h for h in hist if h['family'] == fam]
                    tips = [dict(x) for x in c.execute("SELECT * FROM tips WHERE status='approved' AND fault=? AND family=? "
                                                       "ORDER BY id DESC", (tel['fault'], fam))]
                    return self.sendj(200, dict(
                        kind=t['kind'], family_name=failing['name'],
                        truck=t['id'], fault=tel['fault'], family=fam, history=hist, matches=len(matches),
                        dealers=len({h['dealer'] for h in hist}), brands=len({h['brand'] for h in hist}),
                        minutes=round(sum(h['minutes'] for h in matches) / max(len(matches), 1)),
                        tips=tips, part=current, stock=[s_ | dict(zip(('tier', 'tier_reason'), EIL.classify(
                            1, current['price'], s_, tech_id_for(c, u), certified(c, tech_id_for(c, u), t['model']),
                            home_plant=t['plant'] if machine else None, owner=EIL.asset_entity(t))))
                            for s_ in sorted(stock(c, current['id']), key=lambda s_: machine and s_.get('plant') != t['plant'])],
                        erp=erp_for(c, t), contract='v1', my_van=tech_id_for(c, u), tier2_limit=EIL.TIER2_LIMIT_USD,
                        lineage=dict(history=('SAP ECC · AFIH closed maintenance orders from both plants' if machine else
                                              'Dynamics 365 Field Service · closed msdyn_workorder records from each dealer'),
                                     tips='Squint knowledge items, reviewed',
                                     stock=('SAP ECC · MARD (plant maintenance storerooms, one SAP instance for both plants)' if machine else
                                            'SAP ECC · MARD (DC) and Dynamics 365 · msdyn_productinventory (dealer, vans)'))))
                if p == '/api/draft':
                    qty, loc = d.get('qty'), d.get('location')
                    pos = next((s_ for s_ in stock(c, current['id']) if s_['location'] == loc), None)
                    errs = {}
                    if not pos or pos['available'] < 1:
                        errs['stockloc'] = 'Choose where the part comes from.'
                    if type(qty) != int or qty < 1:
                        errs['qty'] = 'Choose a quantity.'
                    elif pos and qty > pos['available']:
                        errs['qty'] = f"Only {pos['available']} available at {pos['name']}."
                    if d.get('step3') is not True:
                        rp_ = next(n for n, _ in G.inn(c, t['model_node'], 'FOR_MODEL') if n['type'] == 'RepairProcedure')
                        errs['st2'] = f"Tick procedure step 3 ({rp_['diag_label']}) to show the diagnosis was done."
                    if d.get('diag_confirmed') is not True:
                        errs['diagConfirm'] = f'Confirm that you verified the fault on the {noun}.'
                    if len(str(d.get('diag_note', '')).strip()) < 10:
                        errs['diagNote'] = 'Enter the diagnostic reading (at least 10 characters).'
                    if errs:
                        raise FieldErrors(errs)
                    need(not c.execute("SELECT 1 FROM orders WHERE truck=? AND status='draft'", (t['id'],)).fetchone(),
                         'Existing request awaiting review')
                    me = tech_id_for(c, u)
                    tier, why = EIL.classify(qty, qty * current['price'], pos, me, certified(c, me, t['model']),
                                             home_plant=t['plant'] if machine else None, owner=EIL.asset_entity(t))
                    cur = c.execute("INSERT INTO orders(truck,part,qty,location,status,owner,epoch,created,tier,tier_reason) "
                                    "VALUES (?,?,?,?,'draft',?,?,?,?,?)",
                                    (t['id'], current['id'], qty, loc, u, epoch, now_iso(), tier, why))
                    log(c, u, 'draft', f"{t['id']}: {current['id']} x{qty} from {loc}; {EIL.TIERS[tier]}")
                    if tier == 2:   # bounded write: posts now under the requester's own identity
                        need(reserve(c, current['id'], loc, qty), 'Not enough available at that location')
                        oid = cur.lastrowid
                        c.execute("UPDATE orders SET status='approved',assigned=?,approved_by=?,updated_at=? WHERE id=?",
                                  (me, 'Within set limits (no approval needed)', now_iso(), oid))
                        order = dict(c.execute('SELECT * FROM orders WHERE id=?', (oid,)).fetchone())
                        c.execute('INSERT INTO events(order_id,topic,ts) VALUES (?,?,?)', (oid, 'parts.reserved', now_iso()))
                        G.queue_reservation(c, order, t, loc, me, erp_for(c, t), USERS[u]['email'], 'Within set limits (L3)', 2)
                        log(c, u, 'reserve', f'Order {oid} posted by the Parts agent within set limits (L3)')
                    return self.sendj(200, {'ok': True, 'tier': tier, 'reason': why})
                elif p == '/api/tip':
                    body = str(d.get('body', '')).strip()
                    errs = {}
                    if len(body) < 20:
                        errs['tipText'] = 'Write the tip in a sentence or two (at least 20 characters).'
                    if d.get('safe') is not True:
                        errs['tipSafe'] = 'Confirm the tip follows the manufacturer procedure and safety rules.'
                    if errs:
                        raise FieldErrors(errs)
                    c.execute("INSERT INTO tips(fault,family,body,author,brand,dealer,status,created) "
                              "VALUES (?,?,?,?,?,?,'pending',?)",
                              (tel['fault'], failing['family'], body, USERS[u]['name'], t['brand'], t['dealer'], now_iso()))
                    log(c, u, 'tip', f'{tel["fault"]} / {failing["family"]} submitted for review')
                elif p == '/api/notify':
                    report = c.execute('SELECT * FROM reports WHERE truck=? ORDER BY id DESC LIMIT 1', (t['id'],)).fetchone()
                    if report:
                        # Build the customer/production message from the submitted report, rather than a generic status sentence.
                        part = report['part_used'].split('#')[0] if report['part_used'] != 'none' else 'no replacement part'
                        draft = (f'{t["name"]} ({t["id"]}) has been repaired and is ready to return to production. '
                                 f'Work completed in {report["minutes"]} minutes using {part}. '
                                 f'{report["notes"]}') if machine else (
                                 f'Truck {t["id"]} has been repaired and the fault has been cleared. '
                                 f'Work completed in {report["minutes"]} minutes using {part}. '
                                 f'{report["notes"]} The truck is ready to return to service.')
                    else:
                        if machine:
                            draft = (f'{t["name"]} ({t["id"]}) is down: {tel["text"].lower()}. Maintenance has identified the likely '
                                     f'part and is arranging the repair; the technician will confirm the return-to-production time.')
                        else:
                            draft = (f'Your truck {t["id"]} reported a fault: {tel["text"].lower()}. Your service team has identified '
                                     f'the likely part and is arranging the repair; the technician will confirm on site.')
                    log(c, u, 'notify', t['id'])
                    return self.sendj(200, {'ok': True, 'draft': draft})
                elif p == '/api/update/save':
                    body = str(d.get('body', '')).strip()
                    if len(body) < 20:
                        raise FieldErrors({'customerUpdate': 'Write at least 20 characters before sending the update.'})
                    ts = now_iso()
                    existing = c.execute('SELECT id FROM customer_updates WHERE truck=? AND owner=?', (t['id'], u)).fetchone()
                    if existing:
                        c.execute("UPDATE customer_updates SET body=?,status='sent',updated=? WHERE id=?",
                                  (body, ts, existing['id']))
                    else:
                        c.execute("INSERT INTO customer_updates(truck,owner,body,status,created,updated) VALUES (?,?,?,?,?,?)",
                                  (t['id'], u, body, 'sent', ts, ts))
                    log(c, u, 'update-send', f"{t['id']} customer update sent")
                    return self.sendj(200, {'ok': True, 'body': body})
                elif p == '/api/update/delete':
                    c.execute('DELETE FROM customer_updates WHERE truck=? AND owner=?', (t['id'], u))
                    log(c, u, 'update-delete', f"{t['id']} customer update draft deleted")
                elif p == '/api/report':
                    notes = str(d.get('notes', '')).strip()
                    done_orders = [o for o in all_orders if o['truck'] == t['id'] and o['status'] == 'approved']
                    part_ok = {f"{o['part']}#{o['id']}" for o in done_orders} | {'none'}
                    errs = {}
                    if any(o['truck'] == t['id'] and o['status'] == 'draft' for o in all_orders):
                        errs['partUsed'] = 'The part request for this job is still waiting for approval. Submit the report after it is approved.'
                    if not d.get('steps_total') or d.get('steps_done') != d.get('steps_total'):
                        errs['stepsStatus'] = f'Complete every procedure step for this {noun} in the Job workspace.'
                    if d.get('photo_check') is not True:
                        errs['photoStatus'] = 'Run the AI photo check on procedure step 4.'
                    if d.get('part_used') not in part_ok:
                        errs['partUsed'] = 'Choose the part you used, or "No part used".'
                    m_ = d.get('minutes')
                    if type(m_) != int or not 1 <= m_ <= 600:
                        errs['laborMin'] = 'Enter labor time in minutes (1 to 600).'
                    if len(notes) < 20:
                        errs['workNotes'] = 'Describe the work performed (at least 20 characters).'
                    elif not plain_words(notes):
                        errs['workNotes'] = ('Describe the work in plain words (at least 4 real words), for example '
                                             '"Replaced pump motor, current back to 18 A".')
                    for k_, msg in ((('cfCleared', 'Confirm the alarm is cleared and a test cycle ran.'),
                                     ('cfLockout', 'Confirm lockout/tagout is removed and the machine is back in production.'),
                                     ('cfCustomer', 'Confirm the production supervisor was told the machine is ready.'))
                                    if machine else
                                    (('cfCleared', 'Confirm the fault code is cleared and the lift test passed.'),
                                     ('cfLockout', 'Confirm lockout/tagout is removed and the truck is back in service.'),
                                     ('cfCustomer', "Confirm the customer's site contact was told the truck is ready."))):
                        if d.get(k_) is not True:
                            errs[k_] = msg
                    if errs:
                        raise FieldErrors(errs)
                    c.execute("INSERT INTO reports(truck,owner,notes,status,minutes,part_used,checklist,created) "
                              "VALUES (?,?,?,'submitted',?,?,?,?)",
                              (t['id'], u, notes, m_, d['part_used'], json.dumps({'steps': d['steps_done'], 'photo': True}), now_iso()))
                    log(c, u, 'report', f"{t['id']} service report submitted")
                else:
                    return self.sendj(404, {'error': 'Unknown endpoint'})
                return self.sendj(200, {'ok': True})
        except FieldErrors as e:
            self.sendj(400, {'error': str(e), 'fields': e.fields})
        except Forbidden as e:
            self.sendj(403, {'error': str(e)})
        except (BadRequest, AssertionError, ValueError, TypeError) as e:
            self.sendj(400, {'error': str(e) or 'Invalid request'})
        except Exception as e:
            self.sendj(500, {'error': 'Something went wrong on the server. The error was logged.'})
            SENTRY.capture(e, self.path.split('?')[0], env=ENV, release=f'service-twin@{APP_VERSION}')
            self.note('system', 'error', f'HTTP 500 on {self.path}: {type(e).__name__}')
            import traceback; traceback.print_exc()


if __name__ == '__main__':
    init()
    print(f'Service Twin {APP_VERSION} ({ENV_LABEL}) listening on http://{HOST}:{PORT}  (Ctrl+C to stop)')
    if AUTH_MODE == 'sandbox':
        print(f'Sandbox identity provider: every account uses the password {DEMO_PASSWORD}')
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
