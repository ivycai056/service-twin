"""Isolated API tests for the Service Twin demo. Run: python test_demo.py"""
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import app


class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.DB = Path(self.tmp.name) / 'test.sqlite'
        app.init()
        app.SESS.clear(); app.FLOWS.clear(); app.FAILS.clear(); app.HITS.clear(); app.STEPUPS.clear()
        self.server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.tmp.cleanup()

    def call(self, path, data=None, token='', stepup=True):
        st, r = self.raw(path, data, token)
        if st == 401 and r.get('stepup') and stepup:     # high-risk action: re-verify with the authenticator, then retry
            code = self.raw('stepup/start', {'for': r['stepup']}, token)[1]['demo_code']
            self.assertEqual(self.raw('stepup/verify', {'code': code}, token)[0], 200)
            st, r = self.raw(path, data, token)
        return st, r

    def raw(self, path, data=None, token='', headers=None):
        req = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}/api/{path}',
                                     data=None if data is None else json.dumps(data).encode(),
                                     headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'} | (headers or {}))
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def login(self, uid, password=app.DEMO_PASSWORD):
        if uid not in app.USERS:   # condensed edition: this account is not included
            raise unittest.SkipTest(f'{uid} is not in this edition')
        flow = self.call('sso/start', {'email': app.USERS[uid]['email']})[1]['flow']
        st, r = self.call('sso/password', {'flow': flow, 'password': password})
        self.assertEqual(st, 200)
        st, r = self.call('sso/verify', {'flow': flow, 'code': r['demo_code']})
        self.assertEqual(st, 200)
        return r['token']

    def test_sso_steps(self):
        self.assertEqual(self.call('state')[0], 401)
        self.assertEqual(self.call('sso/start', {'email': 'nobody@example.com'})[0], 400)
        start = self.call('sso/start', {'email': 'AVERY.PATEL@northwind-demo.example'})[1]
        self.assertEqual(start['realm'], 'customer')
        self.assertEqual(self.call('sso/verify', {'flow': start['flow'], 'code': '000000'})[0], 400)  # skip password: refused
        self.assertEqual(self.call('sso/password', {'flow': start['flow'], 'password': 'wrong'})[0], 400)
        r = self.call('sso/password', {'flow': start['flow'], 'password': app.DEMO_PASSWORD})[1]
        self.assertEqual(r['method'], 'email')
        bad = '000000' if r['demo_code'] != '000000' else '111111'
        self.assertEqual(self.call('sso/verify', {'flow': start['flow'], 'code': bad})[0], 400)
        st, v = self.call('sso/verify', {'flow': start['flow'], 'code': r['demo_code']})
        self.assertEqual(st, 200)
        self.assertEqual(v['user']['role'], 'customer')
        self.assertEqual(self.call('sso/verify', {'flow': start['flow'], 'code': r['demo_code']})[0], 400)  # one-time
        self.assertEqual(self.call('logout', {}, v['token'])[0], 200)
        self.assertEqual(self.call('state', token=v['token'])[0], 401)

    def test_security_controls(self):
        m = self.login('manager'); a = self.login('admin'); tech = self.login('tech-t'); p = self.login('tech-p')
        # headers on pages and API
        req = urllib.request.urlopen(f'http://127.0.0.1:{self.server.server_port}/')
        for h in ('Content-Security-Policy', 'X-Frame-Options', 'X-Content-Type-Options', 'Referrer-Policy'):
            self.assertTrue(req.headers.get(h), h)
        req.close()
        # high-risk actions need a fresh authenticator check (step-up)
        st, r = self.call('adapter', {}, a, stepup=False)
        self.assertEqual((st, r['stepup']), (401, '/api/adapter'))
        code = self.raw('stepup/start', {'for': '/api/adapter'}, a)[1]['demo_code']
        self.assertEqual(self.raw('stepup/verify', {'code': '000000' if code != '000000' else '111111'}, a)[0], 400)
        self.assertEqual(self.raw('stepup/verify', {'code': code}, a)[0], 200)
        self.assertEqual(self.call('adapter', {}, a, stepup=False)[0], 200)     # now allowed for 5 minutes
        # token stolen into another browser stops working
        self.assertEqual(self.raw('state', None, tech, {'User-Agent': 'Other browser'})[0], 401)
        self.assertEqual(self.raw('state', None, tech)[0], 401)                  # and the session is gone
        # idle sign-out
        app.SESS[m]['seen'] -= app.IDLE_SECONDS + 1
        st, r = self.raw('state', None, m)
        self.assertEqual(st, 401); self.assertIn('15 minutes', r['error'])
        # oversized and malformed requests, rate limit
        self.assertEqual(self.raw('state', {'x': 'y' * (app.MAX_BODY_BYTES + 10)}, a)[0], 413)
        self.assertEqual(self.raw('state', [1, 2], a)[0], 400)
        app.HITS[('127.0.0.1', 'sso')] = [__import__('time').time()] * app.RATE_LIMITS['sso'][0]
        self.assertEqual(self.raw('sso/start', {'email': 'x'})[0], 429)
        # tamper-evident audit: intact, then a drill edits a record and the chain breaks at it
        sec = self.call('security', {}, a)[1]
        self.assertTrue(sec['audit']['intact'])
        self.assertGreaterEqual(sec['stats']['rate_limited'], 1)
        drill = self.call('audit/tamper', {}, a)[1]
        self.assertFalse(drill['intact'])
        self.assertFalse(self.call('security', {}, a)[1]['audit']['intact'])
        self.assertEqual(self.call('security', {}, p)[0], 403)   # admin only

    def test_review_findings_stay_fixed(self):
        import ast, socket, time
        t = self.login('tech-t'); m = self.login('manager')
        diag = {'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}
        # 1. a declined request cannot be revived through "Change supplier"
        self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS'} | diag, t)
        oid = self.call('state', token=t)[1]['orders'][0]['id']
        self.assertEqual(self.call('reject', {'id': oid, 'reason': 'Use the DC stock instead please'}, m)[0], 200)
        st, r = self.call('reassign', {'id': oid, 'location': 'DC-C100-0001', 'qty': 1}, t)
        self.assertEqual(st, 400); self.assertIn('declined', r['fields']['supplier'])
        self.assertEqual(self.call('state', token=t)[1]['orders'][0]['status'], 'rejected')
        # 2. no self-approval, even after step-up
        self.call('draft', {'truck': 'R-2088', 'qty': 2, 'location': 'DC-C100-0001'} | diag, m)
        own = next(o for o in self.call('state', token=m)[1]['orders'] if o['owner'] == 'manager' and o['status'] == 'draft')
        st, r = self.call('approve', {'id': own['id'], 'tech': 'T-SOFIA'}, m)
        self.assertEqual(st, 403); self.assertIn('your own request', r['error'])
        # 4. manager-approved orders are locked; Tier 2 orders can move back and forth without a server error
        self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS'} | diag, t)
        o = next(x for x in self.call('state', token=m)[1]['orders'] if x['truck'] == 'T-1042' and x['status'] == 'draft')
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': o['suggested'][0]['id']}, m)[0], 200)
        st, r = self.call('reassign', {'id': o['id'], 'location': 'DC-C100-0001', 'qty': 1}, t)
        self.assertEqual(st, 400); self.assertIn('locked', r['fields']['supplier'])
        p = self.login('tech-p')
        w = {'step3': True, 'diag_confirmed': True, 'diag_note': 'Feed motor 6.8 A vs 4.5 A spec'}
        self.assertEqual(self.call('draft', {'truck': 'M-1107', 'qty': 1, 'location': 'MRO-C100'} | w, p)[1]['tier'], 2)
        mo = next(x for x in self.call('state', token=p)[1]['orders'] if x['truck'] == 'M-1107')
        for loc in ('MRO-G200', 'MRO-C100', 'MRO-C100'):
            self.assertIn(self.call('reassign', {'id': mo['id'], 'location': loc, 'qty': 1}, p)[0], (200, 400))
        # 3. a stalled client or a negative Content-Length never blocks other users
        port = self.server.server_port
        for header, body in (('100', '{'), ('-1', '')):
            s = socket.create_connection(('127.0.0.1', port))
            s.sendall(f'POST /api/state HTTP/1.1\r\nHost: x\r\nContent-Length: {header}\r\nAuthorization: Bearer {t}\r\n\r\n{body}'.encode())
            time.sleep(0.2); t0 = time.time()
            self.assertEqual(self.raw('version')[0], 200)
            self.assertLess(time.time() - t0, 1.0)
            s.close()
        # 5. no assert statements in the server, so python -O cannot remove an access check
        tree = ast.parse(Path(app.__file__).read_text())
        self.assertFalse([n.lineno for n in ast.walk(tree) if isinstance(n, ast.Assert)])

    def test_line_watch_and_briefing(self):
        lead = self.login('lead-p'); tech = self.login('tech-t'); m = self.login('manager'); p = self.login('tech-p')
        st = self.call('line', {}, lead)[1]
        self.assertEqual((st['status'], st['alert']), ('running', None))
        self.assertEqual(self.call('line', {}, tech)[0], 403)                          # dealer technician: no line view
        self.assertEqual(self.call('line/observe', {}, p)[0], 403)
        # agent recommends; the line lead decides
        a1 = self.call('line/observe', {}, lead)[1]['alert']
        self.assertEqual((a1['id'], a1['recommend']), ('OBS-1', 'hold'))
        self.assertEqual(self.call('line/observe', {}, lead)[0], 400)                 # one open recommendation at a time
        self.assertEqual(self.call('line/decide', {'id': 'OBS-1', 'decision': 'hold'}, p)[0], 403)   # not the lead
        self.assertEqual(self.call('line/decide', {'id': 'OBS-1', 'decision': 'run'}, lead)[1]['fields'].keys(), {'lineNote'})
        held = self.call('line/decide', {'id': 'OBS-1', 'decision': 'hold'}, lead)[1]
        self.assertEqual((held['status'], held['alert']), ('held', None))
        out = self.call('state', token=self.login('admin'))[1]['data']['outbox']
        hold = next(o for o in out if 'controlled hold' in o['target'])
        self.assertIn('not a safety stop', hold['payload']); self.assertIn('rosa.delgado', hold['payload'])
        self.assertEqual(self.call('line/resume', {'rsClear': True}, lead)[1]['fields'].keys(), {'rsFixed', 'rsGuards'})
        self.assertEqual(self.call('line/resume', {'rsClear': True, 'rsFixed': True, 'rsGuards': True}, lead)[1]['status'], 'running')
        # the agent can also recommend NOT stopping; overriding it needs a reason
        self.call('line/observe', {}, lead)
        a3 = self.call('line/observe', {}, lead)
        self.assertEqual(a3[0], 400)
        self.call('line/decide', {'id': 'OBS-2', 'decision': 'run', 'note': 'Booth air unit already reset by maintenance'}, lead)
        a3 = self.call('line/observe', {}, lead)[1]['alert']
        self.assertEqual(a3['recommend'], 'run')
        log = self.call('line', {}, lead)[1]['log']
        self.assertEqual([x['decision'] for x in log][:3], ['run', 'restart', 'hold'])
        # breakdown briefing: managers and line leads, scoped, reviewed before sharing
        b = self.call('briefing', {'truck': 'M-2203'}, lead)[1]
        self.assertIn('Press brake 2', b['headline']); self.assertTrue(b['impact'] and b['risks'])
        self.assertEqual(self.call('briefing', {'truck': 'M-2203'}, m)[0], 403)        # Dana: dealer scope only
        tb = self.call('briefing', {'truck': 'T-1042'}, m)[1]
        self.assertIn('Customer truck down', ' '.join(tb['impact']))
        self.assertEqual(self.call('briefing', {'truck': 'T-1042'}, tech)[0], 403)     # technicians: not a manager tool
        self.assertEqual(self.call('briefing/share', {'truck': 'M-2203', 'text': 'short'}, lead)[0], 400)
        self.assertEqual(self.call('briefing/share', {'truck': 'M-2203', 'text': b['text']}, lead)[0], 200)
        self.assertEqual(len(self.call('state', token=lead)[1]['briefings']), 1)
        self.assertEqual(self.call('draft', {'truck': 'M-1107', 'qty': 1, 'location': 'MRO-C100'}, lead)[0], 403)  # leads do not order
        self.assertEqual(len(self.call('state', token=lead)[1]['agents']), 13)

    def test_lockout(self):
        flow = self.call('sso/start', {'email': app.USERS['tech-t']['email']})[1]['flow']
        for _ in range(app.MAX_PASSWORD_TRIES):
            self.call('sso/password', {'flow': flow, 'password': 'nope'})
        st, r = self.call('sso/password', {'flow': flow, 'password': app.DEMO_PASSWORD})
        self.assertEqual(st, 400)
        self.assertIn('locked', r['error'])

    def test_flow(self):
        t = self.login('tech-t'); m = self.login('manager'); a = self.login('admin'); c = self.login('customer-r')
        r = self.login('tech-r')
        cs = self.call('state', token=c)[1]
        self.assertEqual([x['id'] for x in cs['trucks']], ['R-2088'])
        self.assertEqual(cs['orders'], [])
        # principal propagation: the agent acts with Marcus's identity, so another brand's truck is refused
        self.assertEqual(self.call('identify', {'truck': 'R-2088'}, t)[0], 403)
        self.assertEqual(self.call('eil/test', {}, a)[1]['result']['status'], 403)
        self.assertEqual(self.call('eil/test', {}, a)[1]['request']['action'], 'Read the truck record')
        self.assertEqual(self.call('lockout/clear', {}, m)[0], 403)            # Tier 4: never through an agent
        # Rec 2 capability 1: data plate lookup
        sc = self.call('identify', {'truck': 'T-1042'}, t)[1]
        self.assertEqual((sc['failing']['id'], sc['order_part']['id']), ('100-2345', '100-2345B'))
        self.assertEqual([e['id'] for e in sc['equivalents']], ['R-778'])
        self.assertEqual(sc['fault']['platform'], 'MyInsights')
        self.assertEqual(self.call('squint', {'truck': 'T-1042'}, t)[1]['procedure_id'], 'RP-118')
        ask = self.call('ask', {'truck': 'T-1042'}, t)[1]
        self.assertEqual((ask['matches'], len(ask['history']), ask['brands']), (7, 9, 2))
        self.assertEqual(len(ask['tips']), 1)
        tiers = {s['location']: s['tier'] for s in ask['stock']}
        self.assertEqual((tiers['VAN-LUIS'], tiers['DC-C100-0001']), (3, 2))   # other tech's van needs approval
        bare = self.call('draft', {'truck': 'T-1042'}, t)
        self.assertEqual(set(bare[1]['fields']), {'stockloc', 'qty', 'st2', 'diagConfirm', 'diagNote'})
        self.assertEqual(set(self.call('tip', {'truck': 'T-1042', 'body': 'too short'}, t)[1]['fields']), {'tipText', 'tipSafe'})
        self.assertEqual(self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'D1-STOCK', 'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}, t)[0], 400)
        self.assertEqual(self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS', 'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}, t)[1]['tier'], 3)
        o = self.call('state', token=m)[1]['orders'][0]
        self.assertEqual([x['id'] for x in o['suggested']], ['T-LUIS', 'T-MARCUS'])
        self.assertEqual([x['id'] for x in o['excluded']], ['T-PRIYA'])
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-LUIS'}, t)[0], 403)
        self.call('outage', {}, a)
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-LUIS'}, m)[0], 503)
        self.call('outage', {}, a)
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-LUIS'}, m)[0], 400)   # revalidate first
        self.call('revalidate', {'id': o['id']}, m)
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-PRIYA'}, m)[0], 400)  # not certified
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-LUIS'}, m)[0], 200)
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'T-LUIS'}, m)[0], 400)
        state = self.call('state', token=a)[1]
        self.assertEqual(next(x for x in state['positions'] if x['location'] == 'VAN-LUIS')['available'], 0)
        # Tier 2: one Raymond part from Sofia's own dealer posts at once, under her identity
        d2 = self.call('draft', {'truck': 'R-2088', 'qty': 1, 'location': 'D2-STOCK', 'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}, r)[1]
        self.assertEqual(d2['tier'], 2)
        ro = next(x for x in self.call('state', token=r)[1]['orders'] if x['truck'] == 'R-2088')
        self.assertEqual((ro['status'], ro['assigned']), ('approved', 'T-SOFIA'))
        # Tier 3 again: two parts from the DC; expired certification is excluded; ECC payload
        self.assertEqual(self.call('draft', {'truck': 'R-2088', 'qty': 2, 'location': 'DC-C100-0001', 'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}, r)[1]['tier'], 3)
        ro = next(x for x in self.call('state', token=m)[1]['orders'] if x['truck'] == 'R-2088' and x['status'] == 'draft')
        self.assertEqual([x['id'] for x in ro['suggested']], ['T-SOFIA'])
        self.assertIn('expired', ro['excluded'][0]['reason'])
        self.assertEqual(self.call('approve', {'id': ro['id'], 'tech': 'T-SOFIA'}, m)[0], 200)
        # after the S/4HANA cutover the same EIL request goes to the released OData API
        self.call('adapter', {}, a)
        self.assertEqual(self.call('draft', {'truck': 'T-1042', 'qty': 2, 'location': 'DC-C100-0001', 'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}, t)[1]['tier'], 3)
        o2 = next(x for x in self.call('state', token=m)[1]['orders'] if x['status'] == 'draft')
        self.assertEqual(self.call('approve', {'id': o2['id'], 'tech': 'T-MARCUS'}, m)[0], 200)
        self.assertEqual(self.call('ask', {'truck': 'T-1042'}, t)[1]['contract'], 'v1')
        # field tip: Toyota tech submits, manager approves, Raymond tech sees it
        self.assertEqual(self.call('tip', {'truck': 'T-1042', 'body': 'Replace the terminal boot when you swap the motor.', 'safe': True}, t)[0], 200)
        self.assertEqual(len(self.call('ask', {'truck': 'R-2088'}, r)[1]['tips']), 1)
        tip = next(x for x in self.call('state', token=m)[1]['tips'] if x['status'] == 'pending')
        self.assertEqual(self.call('tip/review', {'id': tip['id'], 'approve': True}, t)[0], 403)
        self.assertEqual(self.call('tip/review', {'id': tip['id'], 'approve': True}, m)[0], 200)
        self.assertEqual(len(self.call('ask', {'truck': 'R-2088'}, r)[1]['tips']), 2)
        k = self.call('state', token=m)[1]['kpis']
        self.assertEqual((k['confirmed'], k['approved'], k['tier2'], k['tier3']), (2, 4, 1, 3))
        # outbox: both identities on every write; ECC then S/4HANA formats; dealer system; Squint
        data = self.call('state', token=a)[1]['data']
        self.assertEqual(len(data['quarantine']), 2)
        ob = data['outbox']
        targets = [x['target'] for x in ob]
        self.assertTrue(any('BAPI_RESERVATION_CREATE1' in x for x in targets))
        self.assertTrue(any('API_RESERVATION_DOCUMENT_SRV' in x for x in targets))
        self.assertTrue(any('msdyn_inventoryjournals' in x for x in targets))
        self.assertTrue(any('Squint REST API' in x for x in targets))
        s4 = json.loads(next(x for x in ob if 'API_RESERVATION_DOCUMENT_SRV' in x['target'])['payload'])
        self.assertEqual(s4['audit']['human_user'], app.USERS['manager']['email'])
        self.assertEqual(s4['audit']['requested_by'], app.USERS['tech-t']['email'])
        self.assertTrue(s4['audit']['agent'].startswith('agent:'))
        t2 = json.loads(next(x for x in ob if 'L3' in x['ref'] and 'inventoryjournals' in x['target'])['payload'])
        self.assertEqual(t2['audit']['human_user'], app.USERS['tech-r']['email'])
        self.assertEqual(len(data['eil']['connections']), 9)
        st_a = self.call('state', token=a)[1]
        kinds = {x['kind'] for x in st_a['alerts']}
        self.assertTrue({'Access denied (403)', 'Refused: never open to agents', 'Write blocked by outage (503)', 'Record quarantined'} <= kinds)
        types = {x['type'] for x in st_a['eventlog']}
        self.assertEqual(types, {'Audit', 'Reservation event', 'Telematics fault', 'Machine alarm', 'Outbox write', 'Quarantine'})
        self.assertEqual(self.call('rebuild', {}, t)[0], 403)
        self.assertEqual(self.call('rebuild', {}, a)[1]['quarantined'], 2)
        self.assertEqual(self.call('notify', {'truck': 'T-1042'}, t)[0], 200)
        # required fields: a bare report is refused field by field, a complete one is accepted
        st, rep_ = self.call('report', {'truck': 'T-1042', 'notes': 'short'}, t)
        self.assertEqual(st, 400)
        self.assertEqual(set(rep_['fields']), {'stepsStatus', 'photoStatus', 'partUsed', 'laborMin', 'workNotes',
                                               'cfCleared', 'cfLockout', 'cfCustomer'})
        used = next(f"{x['part']}#{x['id']}" for x in self.call('state', token=t)[1]['orders'] if x['status'] == 'approved')
        full = {'truck': 'T-1042', 'notes': 'Replaced pump motor, cleared E-27, lift test passed under load.',
                'minutes': 45, 'part_used': used, 'steps_done': 6, 'steps_total': 6, 'photo_check': True,
                'cfCleared': True, 'cfLockout': True, 'cfCustomer': True}
        self.assertEqual(self.call('report', full, t)[0], 200)
        self.assertEqual(self.call('report', full | {'part_used': 'R-778#999'}, t)[1]['fields'], {'partUsed': 'Choose the part you used, or "No part used".'})
        mixed = self.call('state', token=self.login('customer-m'))[1]
        self.assertEqual(sorted(x['id'] for x in mixed['trucks']), ['R-2088', 'T-1042'])
        self.assertIn('reserved', next(x for x in mixed['trucks'] if x['id'] == 'T-1042')['status'])

    def test_core_walkthrough_with_essential_accounts(self):
        """The run-through using only the accounts both editions keep: Marcus, Sofia, Dana, Avery, Morgan, Andre."""
        t = self.login('tech-t'); m = self.login('manager'); c = self.login('customer-m'); a = self.login('admin')
        p = self.login('tech-p'); r = self.login('tech-r')
        self.assertEqual(self.call('identify', {'truck': 'T-1042'}, t)[1]['order_part']['id'], '100-2345B')
        self.assertEqual(self.call('identify', {'truck': 'R-2088'}, t)[0], 403)              # other brand: refused
        self.assertEqual(self.call('lockout/clear', {}, t)[0], 403)                           # Tier 4: always refused
        diag = {'step3': True, 'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'}
        self.assertEqual(self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS'} | diag, t)[1]['tier'], 3)
        o = next(x for x in self.call('state', token=m)[1]['orders'] if x['truck'] == 'T-1042')
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': o['suggested'][0]['id']}, m)[0], 200)
        self.assertIn('T-1042', {x['id'] for x in self.call('state', token=c)[1]['trucks']})
        self.assertEqual(self.call('eil/test', {}, a)[1]['result']['status'], 403)          # principal propagation
        # Sofia (Raymond) posts the cross-brand equivalent at once, and Marcus (Toyota) sees the Raymond technician's tip
        self.assertEqual(self.call('draft', {'truck': 'R-2088', 'qty': 1, 'location': 'D2-STOCK'} | diag, r)[1]['tier'], 2)
        self.assertTrue(any(x['brand'] == 'R' for x in self.call('ask', {'truck': 'T-1042'}, t)[1]['tips']))
        w = {'step3': True, 'diag_confirmed': True, 'diag_note': 'Feed motor 6.8 A vs 4.5 A spec'}
        self.assertEqual(self.call('draft', {'truck': 'M-1107', 'qty': 1, 'location': 'MRO-C100'} | w, p)[1]['tier'], 2)
        self.assertEqual(self.call('draft', {'truck': 'M-2203', 'qty': 1, 'location': 'MRO-G200'} | w, p)[1]['tier'], 3)
        self.assertEqual(self.call('approve', {'id': 999, 'tech': 'PM-50017'}, m)[0], 403)   # Dana cannot reach plant orders
        names = {x['email'] for x in self.call('accounts')[1]['accounts']}
        self.assertTrue({app.USERS[u]['email'] for u in ('tech-t', 'tech-r', 'manager', 'customer-m', 'admin', 'tech-p')} <= names)
        self.assertEqual(names, {u['email'] for u in app.USERS.values()})                     # sign-in page lists every account

    def test_reset_version_and_no_cache(self):
        self.assertEqual(self.call('version')[1]['version'], app.APP_VERSION)
        tok = self.login('tech-t')
        flow = self.call('sso/start', {'email': app.USERS['tech-p']['email']})[1]['flow']
        for _ in range(app.MAX_PASSWORD_TRIES):
            self.call('sso/password', {'flow': flow, 'password': 'nope'})
        self.assertEqual(self.call('reset', {})[0], 200)
        self.assertEqual(self.call('state', token=tok)[0], 401)          # sessions cleared
        self.login('tech-p')                                              # lockout cleared
        with urllib.request.urlopen(f'http://127.0.0.1:{self.server.server_port}/app.js') as r:
            self.assertEqual(r.headers['Cache-Control'], 'no-store')

    def test_graph_scope(self):
        t = self.login('tech-t'); a = self.login('admin'); c = self.login('customer-m')
        g = self.call('graph', {'truck': 'T-1042'}, t)[1]
        ids = {n['id'] for n in g['nodes']}
        self.assertEqual(g['center'], 'Truck:T-1042')
        self.assertTrue({'Component:100-2345', 'Component:100-2345B', 'Component:R-778', 'FaultCode:E-27'} <= ids)
        self.assertFalse(any(n['id'] in ('Location:D2-STOCK', 'Location:VAN-SOFIA', 'Truck:R-2088') for n in g['nodes']))
        self.assertTrue(all(e['src'] in ids and e['dst'] in ids for e in g['edges']))
        self.assertEqual(self.call('graph', {'truck': 'R-2088'}, t)[0], 403)
        self.assertEqual(self.call('graph', {'truck': 'M-1107'}, t)[0], 403)      # dealer technicians never see plant machines
        self.assertEqual(self.call('graph', {'truck': 'T-1042'}, c)[0], 403)      # customers get status, not the graph
        self.assertEqual(self.call('graph', {'all': True}, t)[0], 403)
        full = self.call('graph', {'all': True}, a)[1]
        self.assertTrue(all(any(n['type'] == ty for n in full['nodes']) for ty in ('Machine', 'Controller', 'Plant')))
        for gone in ('plates', 'plate', 'site'):                                   # QR and truck-site features removed
            self.assertIn(self.call(gone, {}, t)[0], (400, 403, 404))

    def test_factory_machines(self):
        p = self.login('tech-p'); s = self.login('mgr-p'); t = self.login('tech-t'); m = self.login('manager')
        st = self.call('state', token=p)[1]
        self.assertEqual(sorted(x['id'] for x in st['trucks']), ['M-1107', 'M-2203'])   # Columbus machines only
        self.assertTrue(all(x['kind'] == 'machine' for x in st['trucks']))
        self.assertEqual({x['id'] for x in self.call('state', token=m)[1]['trucks']} & {'M-1107', 'M-2203'}, set())
        self.assertEqual(self.call('identify', {'truck': 'M-3301'}, p)[0], 403)         # Greene machine: other plant
        # weld cell: PLC alarm -> installed part -> superseded spare -> own storeroom posts at Tier 2
        r = self.call('identify', {'truck': 'M-1107'}, p)[1]
        self.assertEqual((r['kind'], r['failing']['id'], r['order_part']['id']), ('machine', 'MRO-5521', 'MRO-5521A'))
        self.assertEqual((r['fault']['platform'], r['fault']['hazard_level']), ('OPC UA', 'WARNING'))
        sq = self.call('squint', {'truck': 'M-1107'}, p)[1]
        self.assertEqual((sq['procedure_id'], sq['diag_label']), ('RP-410', 'measure feed motor current'))
        ask = self.call('ask', {'truck': 'M-1107'}, p)[1]
        self.assertEqual((ask['matches'], len(ask['history']), len(ask['tips'])), (3, 5, 1))
        tiers = {x['location']: (x['tier'], x['available']) for x in ask['stock']}
        self.assertEqual(tiers, {'MRO-C100': (2, 1), 'MRO-G200': (3, 2)})
        bare = self.call('draft', {'truck': 'M-1107', 'qty': 1, 'location': 'MRO-C100'}, p)[1]['fields']
        self.assertIn('feed motor current', bare['st2'])
        self.assertIn('machine', bare['diagConfirm'])
        ok = self.call('draft', {'truck': 'M-1107', 'qty': 1, 'location': 'MRO-C100', 'step3': True, 'diag_confirmed': True,
                                 'diag_note': 'Feed motor 6.8 A vs 4.5 A spec'}, p)[1]
        self.assertEqual(ok['tier'], 2)
        out = self.call('state', token=self.login('admin'))[1]['data']['outbox']
        targets = [o['target'] for o in out]
        self.assertIn('SAP ECC · BAPI_ALM_ORDER_MAINTAIN (RFC via SAP Cloud Connector)', targets)
        self.assertFalse(any('Dynamics' in x for x in targets))                         # plants run on SAP PM, not Dynamics
        self.assertIn('PM', next(o for o in out if 'RESERVATION' in o['target']).get('payload'))
        # press brake: $1,850 pump, only Greene has one -> Tier 3, the supervisor assigns a qualified technician
        ask2 = self.call('ask', {'truck': 'M-2203'}, p)[1]
        self.assertEqual({x['location']: x['tier'] for x in ask2['stock']}, {'MRO-C100': 3, 'MRO-G200': 3})
        self.assertEqual(self.call('draft', {'truck': 'M-2203', 'qty': 1, 'location': 'MRO-G200', 'step3': True, 'diag_confirmed': True,
                                             'diag_note': '145 bar at test port vs 210 bar'}, p)[1]['tier'], 3)
        o = next(x for x in self.call('state', token=s)[1]['orders'] if x['truck'] == 'M-2203')
        self.assertEqual([x['id'] for x in o['suggested']], ['PM-50017'])
        self.assertEqual([x['id'] for x in o['excluded']], ['PM-50023', 'PM-50031'])   # expired; not qualified on PB-220
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'PM-50017'}, s)[0], 200)
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': 'PM-50017'}, m)[0], 403)  # dealer manager: out of scope
        rep = self.call('report', {'truck': 'M-1107'}, p)[1]['fields']
        self.assertIn('production', rep['cfCustomer'])
        self.call('notify', {'truck': 'M-1107'}, p)
        self.assertEqual(self.call('graph', {'truck': 'M-1107'}, p)[1]['center'], 'Machine:M-1107')

    def test_supplier_reassignment_and_report_draft(self):
        tech = self.login('tech-t')
        self.call('identify', {'truck': 'T-1042'}, tech)
        self.call('draft', {
            'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS', 'step3': True,
            'diag_confirmed': True, 'diag_note': 'Motor current 210 A vs 150 A spec'
        }, tech)
        order = next(x for x in self.call('state', token=tech)[1]['orders'] if x['truck'] == 'T-1042')
        moved = self.call('reassign', {'id': order['id'], 'location': 'DC-C100-0001', 'qty': 6}, tech)
        self.assertEqual(moved[0], 200)
        self.assertEqual(moved[1]['tier'], 3)
        moved_order = next(x for x in self.call('state', token=tech)[1]['orders'] if x['id'] == order['id'])
        self.assertEqual((moved_order['location'], moved_order['qty'], moved_order['status']),
                         ('DC-C100-0001', 6, 'draft'))
        moved = self.call('reassign', {'id': order['id'], 'location': 'DC-C100-0001', 'qty': 1}, tech)
        self.assertEqual(moved[1]['tier'], 2)
        moved_order = next(x for x in self.call('state', token=tech)[1]['orders'] if x['id'] == order['id'])
        self.assertEqual(moved_order['status'], 'approved')

        full = {
            'truck': 'T-1042', 'notes': 'Replaced the motor and confirmed the lift test passed.',
            'minutes': 45, 'part_used': f"{moved_order['part']}#{moved_order['id']}",
            'steps_done': 6, 'steps_total': 6, 'photo_check': True,
            'cfCleared': True, 'cfLockout': True, 'cfCustomer': True
        }
        self.assertEqual(self.call('report', full, tech)[0], 200)
        update = self.call('notify', {'truck': 'T-1042'}, tech)
        self.assertEqual(update[0], 200)
        self.assertIn('Replaced the motor', update[1]['draft'])
        self.assertIn('45 minutes', update[1]['draft'])
        edited = update[1]['draft'] + ' The customer has been notified.'
        saved = self.call('update/save', {'truck': 'T-1042', 'body': edited}, tech)
        self.assertEqual(saved[0], 200)
        saved_state = self.call('state', token=tech)[1]
        self.assertEqual(saved_state['updates'][0]['body'], edited)
        customer_state = self.call('state', token=self.login('customer-m'))[1]
        self.assertEqual(customer_state['updates'][0]['body'], edited)
        self.assertEqual(self.call('update/delete', {'truck': 'T-1042'}, tech)[0], 200)
        self.assertEqual(self.call('state', token=tech)[1]['updates'], [])
        closed = self.call('reassign', {'id': order['id'], 'location': 'VAN-LUIS'}, tech)
        self.assertEqual(closed[0], 400)
        self.assertIn('supplier', closed[1]['fields'])

    def test_continuous_improvement_requests(self):
        tech = self.login('tech-t')
        manager = self.login('manager')
        plant_manager = self.login('mgr-p')
        admin = self.login('admin')
        customer = self.login('customer-m')

        missing = self.call('improvement/create', {}, tech)
        self.assertEqual(missing[0], 400)
        self.assertEqual(set(missing[1]['fields']), {
            'requestType', 'requestTitle', 'requestDetails', 'requestChange',
            'requestBenefit', 'requestLocation', 'requestUrgency'
        })

        payload = {
            'request_type': 'Process improvement',
            'title': 'Reduce parts handoff delays',
            'details': 'The technician and parts counter repeat the same stock check at every handoff.',
            'proposed_change': 'Add one shared stock-confirmation screen before the technician leaves the counter.',
            'benefit': 'Reduce repeated calls and shorten repair time.',
            'location': 'D1-PARTS',
            'related_asset': 'T-1042',
            'urgency': 'Medium'
        }
        areas = {w['id'] for w in self.call('state', token=tech)[1]['work_areas']}
        self.assertTrue({'D1-SHOP', 'D1-PARTS', 'D1-VAN'} <= areas and not any(a.startswith(('D2', 'C100')) for a in areas))
        plant_areas = {w['id'] for w in self.call('state', token=self.login('tech-p'))[1]['work_areas']}
        self.assertTrue({'C100-MAST', 'C100-FRAME', 'C100-MRO'} <= plant_areas and 'G200-ASSY' not in plant_areas)
        for bad in ({'location': 'Anywhere I like'}, {'location': 'D2-SHOP'}, {'related_asset': 'R-2088'}):
            r = self.call('improvement/create', payload | bad, tech)
            self.assertEqual(r[0], 400, bad)                                   # free text, other dealer, other's truck
        self.assertEqual(self.call('improvement/create', payload, tech)[0], 200)
        submitted = self.call('state', token=tech)[1]['improvement_requests'][0]
        self.assertEqual((submitted['status'], submitted['requester_name']), ('pending', 'Marcus Lee'))
        self.assertEqual(submitted['location'], 'Toyota dealer D1 · Parts room')
        self.assertEqual(self.call('state', token=manager)[1]['improvement_requests'][0]['id'], submitted['id'])
        self.assertEqual(self.call('state', token=plant_manager)[1]['improvement_requests'], [])
        self.assertEqual(self.call('state', token=customer)[1]['improvement_requests'], [])

        self.assertEqual(self.call('improvement/decision', {
            'id': submitted['id'], 'decision': 'approved', 'response': 'short'
        }, manager)[0], 400)
        self.assertEqual(self.call('improvement/decision', {
            'id': submitted['id'], 'decision': 'approved',
            'response': 'Approved for a pilot at dealer D1 with a weekly review.'
        }, tech)[0], 403)
        self.assertEqual(self.call('improvement/decision', {
            'id': submitted['id'], 'decision': 'approved',
            'response': 'Approved for a pilot at dealer D1 with a weekly review.'
        }, manager)[0], 200)
        approved = self.call('state', token=admin)[1]['improvement_requests'][0]
        self.assertEqual((approved['status'], approved['responder_name']), ('approved', 'Dana Brooks'))

        payload['title'] = 'Add a hazard warning label'
        payload['request_type'] = 'Hazard notice'
        payload['details'] = 'The pressure-relief location is not visible from the normal technician position.'
        payload['proposed_change'] = 'Add a high-visibility label beside the pressure-relief valve.'
        payload['benefit'] = 'Reduce the chance of an unsafe hydraulic connection.'
        payload['urgency'] = 'Safety-critical'
        self.assertEqual(self.call('improvement/create', payload, tech)[0], 200)
        denied = self.call('state', token=manager)[1]['improvement_requests'][0]
        self.assertEqual(self.call('improvement/decision', {
            'id': denied['id'], 'decision': 'denied',
            'response': 'Denied until the safety team validates the proposed label placement.'
        }, admin)[0], 200)
        denied = self.call('state', token=tech)[1]['improvement_requests'][0]
        self.assertEqual(denied['status'], 'denied')

    def test_unit_build_record(self):
        """Rec 3: Plant 5 unit build record, change points, coverage and the Cause Finder (rules fallback, no key)."""
        import os
        os.environ.pop('ANTHROPIC_API_KEY', None)
        q = self.login('lead-q')
        st, s = self.call('units', {}, q)
        self.assertEqual(st, 200)
        self.assertEqual(len(s['units']), 12)
        self.assertIn('sandbox', s['source'])
        # access: a field technician and a customer cannot see plant unit records
        for uid in ('tech-t', 'customer-m', 'manager'):
            if uid in app.USERS:
                self.assertEqual(self.call('units', {}, self.login(uid))[0], 403)
        self.assertEqual(self.call('units/detail', {'unit': 'P5-00000'}, q)[0], 404)
        # v30: the dealer finding is filed live by the technician (Build Trace links T-1042 to P5-60972)
        self.assertEqual(self.call('finding', {'truck': 'T-1042', 'area': 'paint', 'photo': True,
                                               'text': 'Top coat chipping along the overhead guard weld seam, both sides.'}, self.login('tech-t'))[0], 200)
        d = self.call('units/detail', {'unit': 'P5-60972'}, q)[1]
        self.assertGreaterEqual(sum(1 for st_ in d['steps'] for r in st_['readings']
                                    if isinstance(r['value'], (int, float)) and ((r['low'] is not None and r['value'] < r['low']) or (r['high'] is not None and r['value'] > r['high']))), 2)
        self.assertTrue(d['stops'])
        # change point validation, then a valid one flags the next 3 units
        bad = self.call('units/change', {'kind': 'Weather', 'area': 'nowhere', 'description': 'short'}, q)
        self.assertEqual(bad[0], 400)
        self.assertEqual(set(bad[1]['fields']), {'cpKind', 'cpArea', 'cpDesc'})
        st, r = self.call('units/change', {'kind': 'Method', 'area': 'C100-ASSY', 'description': 'New torque sequence on the drive axle bolts'}, q)
        self.assertEqual(st, 200)
        self.assertEqual(len(r['flagged']), 3)
        # Cause Finder: rules fallback with cited evidence; the person decides
        defect = next(x for x in d['defects'] if x['status'] == 'open')
        st, sg = self.call('units/suggest', {'defect': defect['id']}, q)
        self.assertEqual(st, 200)
        self.assertEqual(sg['source'], 'rules')
        self.assertTrue(sg['candidates'] and all(c['evidence'] for c in sg['candidates']))
        self.assertEqual(self.call('units/decide', {'suggestion': sg['id'], 'choice': 'none', 'note': 'no'}, q)[0], 400)
        st, dec = self.call('units/decide', {'suggestion': sg['id'], 'choice': 0, 'note': ''}, q)
        self.assertEqual(st, 200)
        self.assertTrue(dec['confirmed'])
        # coverage: one more absence on a safety-critical process gives a warning
        before = self.call('units', {}, q)[1]['coverage']['warnings']
        self.assertEqual(self.call('units/absence', {'associate': 'A6', 'absent': True, 'kind': 'sudden'}, q)[0], 200)
        self.assertGreater(self.call('units', {}, q)[1]['coverage']['warnings'], before)
        # line lead can log a change only for Frame Paint; cannot record checks or run the Cause Finder
        self.assertEqual(self.call('units', {}, self.login('mgr-p'))[0], 200)
        if 'lead-p' in app.USERS:
            ld = self.login('lead-p')
            self.assertEqual(self.call('units/change', {'kind': 'Machine', 'area': 'C100-ASSY', 'description': 'Swapped nutrunner on station 4'}, ld)[0], 400)
            self.assertEqual(self.call('units/change', {'kind': 'Material', 'area': 'C100-PAINT', 'description': 'New primer lot 26-1201 loaded on Booth 2'}, ld)[0], 200)
            self.assertEqual(self.call('units/suggest', {'defect': defect['id']}, ld)[0], 403)
        # persists across a restart
        app.init()
        d2 = self.call('units/detail', {'unit': 'P5-60972'}, q)[1]
        self.assertEqual(next(x for x in d2['defects'] if x['id'] == defect['id'])['status'], 'cause confirmed')
        self.assertGreater(self.call('units', {}, q)[1]['coverage']['warnings'], before)

    def test_report_rejects_keyboard_mashing(self):
        self.assertFalse(app.plain_words('k;g;brijgbpiorbgjobrijg;brjgbjkrbnjgbrjgbjorbgojrbgnr'))
        self.assertFalse(app.plain_words('asdf asdf asdf asdf asdf'))
        self.assertTrue(app.plain_words('Replaced pump motor, current back to 18 A after test'))

    def test_deployment_endpoints(self):
        base = f'http://127.0.0.1:{self.server.server_port}'
        with urllib.request.urlopen(base + '/healthz') as r:
            self.assertEqual(json.load(r)['status'], 'ok')
        with urllib.request.urlopen(base + '/readyz') as r:
            self.assertEqual(json.load(r)['status'], 'ready')
        st, cfg = self.raw('config')
        self.assertEqual(st, 200)
        self.assertEqual(cfg['env'], 'pilot')
        self.assertTrue(all('name' in a for a in self.raw('accounts')[1]['accounts']))
        import subprocess, sys, os
        env = dict(os.environ, APP_ENV='production', AUTH_MODE='sandbox')
        r = subprocess.run([sys.executable, '-c', 'import app'], env=env, capture_output=True, text=True, cwd=str(Path(app.__file__).parent))
        self.assertNotEqual(r.returncode, 0)   # production refuses the sandbox identity provider

    def test_integration_board_onboards_acquired_dealer(self):
        a, m = self.login('admin'), self.login('manager')
        board = self.call('board', {}, a)[1]
        self.assertTrue(any(x['id'] == 'sap-s4' for x in board['connectors']))
        self.assertEqual(self.call('board', {}, m)[0], 403)
        bad = self.call('board/start', {'template': 'dealer-dms', 'base_url': 'http://x', 'credential': 'hunter2', 'scopes': ['read-assets', 'write']}, a)
        self.assertEqual(bad[0], 400)
        self.assertEqual(set(bad[1]['fields']), {'cnUrl', 'cnCred', 'cnScopes'})
        st, ob = self.call('board/start', {'template': 'dealer-dms', 'base_url': 'https://dms.keystonelift.example/api/v2',
                                           'credential': 'kv://tmhna-eil/keystone-dms-reader', 'scopes': ['read-assets']}, a)
        self.assertEqual(st, 200)
        oid = ob['id']
        self.assertEqual(self.call('board/discover', {'id': oid}, a)[1]['count'], 9)
        ob = self.call('board/map', {'id': oid}, a)[1]
        self.assertEqual(ob['mapping_source'], 'rules')
        mapping = ob['mapping']
        self.assertTrue(all(x['source'] for x in mapping if x['target'] in ('serial', 'brand', 'model', 'customer_id', 'customer_name', 'site')))
        st, ob = self.call('board/test', {'id': oid, 'mapping': mapping}, a)
        self.assertEqual(st, 200)
        self.assertEqual(ob['tests']['counts'], {'pass': 5, 'warning': 1, 'conflict': 1, 'quarantine': 2})
        ob = self.call('board/shadow', {'id': oid}, a)[1]
        self.assertEqual(ob['shadow']['would_add_trucks'], 6)
        self.assertEqual(self.call('board/request', {'id': oid, 'approver': 'admin'}, a)[0], 400)   # never yourself
        self.assertEqual(self.call('board/request', {'id': oid, 'approver': 'manager'}, a)[0], 200)
        before = len(self.call('state', token=m)[1]['trucks'])
        self.assertEqual(len(self.call('state', token=m)[1]['connector_requests']), 1)
        self.assertEqual(self.call('board/decide', {'id': oid, 'approve': True, 'note': ''}, a)[0], 403)
        st, r = self.call('board/decide', {'id': oid, 'approve': True, 'note': ''}, m)
        self.assertEqual(st, 200)
        self.assertEqual(r['step'], 'live')
        self.assertEqual(len(self.call('state', token=m)[1]['trucks']), before + 6)
        self.assertEqual(self.call('rebuild', {}, a)[0], 200)   # a graph rebuild keeps connected records
        self.assertEqual(len(self.call('state', token=m)[1]['trucks']), before + 6)

    def test_v25_routing_and_api_rules(self):
        a, m = self.login('admin'), self.login('manager')
        st = self.call('state', token=a)[1]
        self.assertEqual(st['routing'], {'TMH': 'ECC', 'RAY': 'ECC', 'THD': 'S4PC', 'NEW': 'OWN'})
        self.assertEqual(self.call('adapter', {'entity': 'THD'}, a)[0], 400)            # THD is already on Public Cloud
        self.assertEqual(self.call('adapter', {'entity': 'RAY'}, a)[0], 200)
        self.assertEqual(self.call('state', token=a)[1]['routing']['RAY'], 'S4')
        self.assertEqual(self.call('state', token=a)[1]['routing']['TMH'], 'ECC')         # other companies unchanged
        self.assertEqual(self.call('s4check', {'op': 'reserve'}, a)[0], 200)
        st, r = self.call('s4check', {'op': 'cds_write'}, a)
        self.assertEqual(st, 422)
        self.assertIn('custom APIs', r['error'])
        self.assertEqual(self.call('s4check', {'op': 'reserve'}, m)[0], 403)
        kinds = {x['kind'] for x in self.call('state', token=a)[1]['alerts']}
        self.assertIn('Blocked by S/4HANA Public Cloud API rules', kinds)
        levels = {x['id']: x['level'] for x in self.call('state', token=m)[1]['agents']}
        self.assertEqual((levels['triage'], levels['parts'], levels['vision']), ('L0', 'L3', 'L1'))

    def test_v25_line_checkpoint(self):
        lead, q = self.login('lead-p'), self.login('lead-q')
        cp = self.call('checkpoint', {}, lead)[1]
        self.assertEqual(cp['stats']['checked'], 47)
        self.assertIsNone(cp['pending'])
        self.assertEqual(self.call('checkpoint/next', {}, q)[0], 403)                    # only the line lead runs it
        self.assertIsNone(self.call('checkpoint/next', {}, lead)[1]['pending'])           # both pass
        cp = self.call('checkpoint/next', {}, lead)[1]
        self.assertEqual(cp['pending']['serial'], 'P5-61182')
        self.assertEqual(self.call('checkpoint/next', {}, lead)[0], 400)                  # decide the flagged unit first
        self.assertEqual(self.call('checkpoint/decide', {'id': cp['pending']['id'], 'decision': 'hold', 'note': ''}, lead)[0], 200)
        unit = self.call('units/detail', {'unit': 'P5-61182'}, q)[1]
        self.assertTrue(any(d['source'] == 'checkpoint' and d['status'] == 'open' for d in unit['defects']))
        self.call('checkpoint/next', {}, lead)
        cp = self.call('checkpoint/next', {}, lead)[1]
        self.assertEqual(cp['pending']['serial'], 'P5-61184')                             # camera flags, inspector passes
        st, r = self.call('checkpoint/decide', {'id': cp['pending']['id'], 'decision': 'run', 'note': 'ok'}, lead)
        self.assertEqual((st, set(r['fields'])), (400, {'cpNote'}))                         # going against the camera needs a reason
        self.assertEqual(self.call('checkpoint/decide', {'id': cp['pending']['id'], 'decision': 'run',
                                                         'note': 'Checked by hand: reflection from the hook, no run'}, lead)[0], 200)
        cp = self.call('checkpoint/next', {}, lead)[1]
        self.assertEqual(cp['pending']['kind'], 'fit')
        self.assertEqual(cp['stats']['fit_missed'], 3)

    def test_v25_lockout_and_pilot_review(self):
        t, m, r_ = self.login('tech-t'), self.login('manager'), self.login('tech-r')
        inc = next(x for x in self.call('state', token=t)[1]['incidents'] if x['truck'] == 'T-1042')
        self.assertEqual(self.call('incident/clear', {'id': inc['id'], 'in_person': True}, m)[0], 400)   # not inspected yet
        self.assertEqual(self.call('incident/inspect', {'id': inc['id'], 'result': 'ok', 'note': 'Horn replaced and tested'}, r_)[0], 403)
        st, r = self.call('incident/inspect', {'id': inc['id']}, t)
        self.assertEqual(set(r['fields']), {'incResult', 'incNote'})
        self.assertEqual(self.call('incident/inspect', {'id': inc['id'], 'result': 'ok', 'note': 'Horn relay reseated, horn tested twice'}, t)[0], 200)
        self.assertEqual(self.call('incident/clear', {'id': inc['id']}, m)[0], 400)           # must confirm the check
        self.assertEqual(self.call('incident/clear', {'id': inc['id'], 'in_person': True}, m)[0], 200)
        self.assertEqual(self.call('override', {'agent': 'companion', 'subject': 'T-1042 E-27', 'reason': 'no'}, t)[0], 400)
        self.assertEqual(self.call('override', {'agent': 'companion', 'subject': 'T-1042 E-27', 'recommendation': 'Replace pump',
                                                'reason': 'Pump was replaced last month; relief valve is sticking'}, t)[0], 200)
        pv = self.call('pilots', {}, m)[1]
        f2f = next(p for p in pv['pilots'] if p['id'] == 'f2f')
        self.assertEqual(len(f2f['overrides']), 1)
        self.assertEqual(next(k for k in f2f['kpis'] if 'inspection' in k['name'])['current'], 100.0)
        self.assertEqual(self.call('pilots', {}, t)[0], 403)
        self.assertEqual(self.call('pilot/decide', {'id': 'checkpoint', 'decision': 'expand'}, m)[0], 403)   # owned by the plant
        st, r = self.call('pilot/decide', {'id': 'f2f', 'decision': 'expand', 'unmet': True, 'note': ''}, m)
        self.assertEqual((st, set(r['fields'])), (400, {'plNote'}))
        self.assertEqual(self.call('pilot/decide', {'id': 'f2f', 'decision': 'hold', 'note': 'First-time fix still below 80 percent'}, m)[0], 200)
        req = pv['level_requests'][0]
        self.assertEqual(self.call('level/decide', {'id': req['id'], 'decision': 'declined', 'note': ''}, m)[0], 400)
        self.assertEqual(self.call('level/decide', {'id': req['id'], 'decision': 'approved'}, m)[0], 200)
        levels = {x['id']: x['level'] for x in self.call('state', token=m)[1]['agents']}
        self.assertEqual(levels['triage'], 'L1')

    def test_old_database_is_replaced(self):
        import sqlite3
        from contextlib import closing
        with closing(sqlite3.connect(app.DB)) as c:
            c.execute('PRAGMA user_version=1')
        app.init()
        with closing(sqlite3.connect(app.DB)) as c:
            self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], app.SCHEMA_VERSION)



    def test_v30_agent_thread(self):
        """One thread across three accounts: Marcus files a finding, Build Trace calls Rosa, her watch lets Paint check
        catch the next unit, and Morgan sees every hop with who decided."""
        tech, lead, admin = self.login('tech-t'), self.login('lead-p'), self.login('admin')
        st, th = self.call('thread', {}, admin)
        self.assertEqual(st, 200)
        self.assertEqual([h['key'] for h in th['hops']], ['triage', 'companion', 'parts', 'approval', 'finding', 'trace', 'decision', 'paintcheck', 'loop'])
        self.assertEqual(th['link']['serial'], 'P5-60972')
        self.assertEqual(th['done'], 1)
        # only the technician on the job files a finding, and it needs the details
        self.assertEqual(self.call('finding', {'truck': 'T-1042', 'area': 'paint', 'text': 'x' * 30, 'photo': True}, lead)[0], 403)
        bad = self.call('finding', {'truck': 'T-1042', 'area': '', 'text': 'short', 'photo': False}, tech)
        self.assertEqual((bad[0], set(bad[1]['fields'])), (400, {'ffArea', 'ffText', 'ffPhoto'}))
        # a part within limits, then the finding
        st, r = self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'DC-C100-0001', 'step3': True, 'diag_confirmed': True,
                                    'diag_note': 'Pump motor current 31 A, limit 22 A'}, tech)
        self.assertEqual((st, r['tier']), (200, 2))
        self.assertEqual(next(h for h in self.call('thread', {}, admin)[1]['hops'] if h['key'] == 'approval')['status'], 'skipped')
        st, f = self.call('finding', {'truck': 'T-1042', 'area': 'paint', 'photo': True,
                                      'text': 'Top coat chipping in flakes along the overhead guard weld seam, both sides.'}, tech)
        self.assertEqual((st, f['serial'], f['out']), (200, 'P5-60972', 2))
        self.assertEqual(self.call('finding', {'truck': 'T-1042', 'area': 'paint', 'photo': True, 'text': 'y' * 30}, tech)[0], 400)
        # Build Trace called the line lead; the technician cannot decide it
        call = next(x for x in self.call('plant', {}, lead)[1]['calls'] if x['agent'] == 'buildtrace')
        self.assertEqual((call['status'], call['evidence']['chain'][1][1]), ('open', 'EC30-41042'))
        self.assertEqual(self.call('plant/decide', {'id': call['id'], 'option': 'watch'}, tech)[0], 403)
        st, r = self.call('plant/decide', {'id': call['id'], 'option': 'watch'}, lead)
        self.assertEqual((st, r['thread']['released']), (200, 'PC-1187'))
        pc = next(x for x in self.call('plant', {}, lead)[1]['calls'] if x['id'] == 'PC-1187')
        self.assertEqual((pc['status'], pc['evidence']['because']['finding']), ('open', f['id']))
        self.assertEqual(self.call('plant/decide', {'id': 'PC-1187', 'option': 'touchup'}, lead)[0], 200)
        th = self.call('thread', {}, admin)[1]
        self.assertEqual(th['done'], th['total'])
        self.assertEqual(th['plant']['follow_decision'], 'touchup')
        self.assertGreater(len(th['graph']['nodes']), 10)
        # the technician's state carries the result back to his job
        self.assertEqual(self.call('state', token=tech)[1]['thread']['plant']['decision'], 'watch')
        with app.connect() as c:
            actions = [r['action'] for r in c.execute('SELECT action FROM audit')]
        self.assertTrue({'finding', 'trace', 'watch'} <= set(actions))

    def test_v30_thread_manager_approval(self):
        """Over the agent's limits (another technician's van) the thread waits for the service manager, four eyes."""
        tech, mgr, admin = self.login('tech-t'), self.login('manager'), self.login('admin')
        st, r = self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS', 'step3': True, 'diag_confirmed': True,
                                    'diag_note': 'Pump motor current 31 A, limit 22 A'}, tech)
        self.assertEqual((st, r['tier']), (200, 3))
        hop = lambda k: next(h for h in self.call('thread', {}, admin)[1]['hops'] if h['key'] == k)
        self.assertEqual(hop('approval')['status'], 'now')
        o = next(x for x in self.call('state', token=mgr)[1]['orders'] if x['truck'] == 'T-1042')
        marcus = next(t['id'] for t in o['suggested'] if t['name'] == 'Marcus Lee')
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': marcus}, tech)[0], 403)   # a technician cannot approve
        self.assertEqual(self.call('approve', {'id': o['id'], 'tech': marcus}, mgr)[0], 200)
        h = hop('approval')
        self.assertEqual((h['status'], h['name']), ('done', 'Dana Brooks'))
        self.assertIn('Marcus Lee', h['gave'])
        self.assertTrue(self.call('state', token=mgr)[1]['thread']['approval']['order'])

    def test_v28_plant_calls_and_assistant(self):
        lead = self.login('lead-p')
        st, v = self.call('plant', {}, lead)
        self.assertEqual(st, 200)
        self.assertEqual(v['line']['status'], 'running')
        self.assertFalse(any(x['id'] == 'KC-0412' for x in v['calls']))   # v30: queued behind the paint call
        # the next call arrives, the lead stops the line, and only a person restarts it with the checks
        st, r = self.call('plant/next', {}, lead)
        self.assertEqual((st, r['id']), (200, 'PC-1187'))
        st, r = self.call('plant/decide', {'id': 'PC-1187', 'option': 'stop', 'note': 'Saw runs on the right rail too'}, lead)
        self.assertEqual(st, 200)
        self.assertEqual(self.call('plant', {}, lead)[1]['line']['status'], 'stopped')
        self.assertEqual(self.call('plant/restart', {'rsClear': True}, lead)[0], 400)
        self.assertEqual(self.call('plant/restart', {'rsClear': True, 'rsFixed': True, 'rsGuards': True}, lead)[0], 200)
        # then the kit call; going against the suggestion needs a note
        st, r = self.call('plant/next', {}, lead)
        self.assertEqual((st, r['id']), (200, 'KC-0412'))
        self.assertEqual(self.call('plant/decide', {'id': 'KC-0412', 'option': 'send'}, lead)[0], 400)
        st, r = self.call('plant/decide', {'id': 'KC-0412', 'option': 'hold'}, lead)
        self.assertEqual((st, r['decision_text']), (200, 'Held the cart'))
        # unit record shows the checks so far
        st, u = self.call('plant/unit', {'serial': '61184'}, lead)
        self.assertEqual(st, 200)
        self.assertEqual(u['where']['step'], 'paint')
        # QA: cannot sign off before the manual checks, and only the inspector decides
        qa = self.login('lead-q')
        self.assertEqual(self.call('plant/next', {}, qa)[1]['id'], 'QA-0331')   # v30: queued behind the paint and kit calls
        self.assertEqual(self.call('plant/decide', {'id': 'QA-0331', 'option': 'rework'}, lead)[0], 403)
        st, r = self.call('plant/decide', {'id': 'QA-0331', 'option': 'signoff', 'note': 'Tilt rechecked by hand at 5.9'}, qa)
        self.assertEqual(st, 400)
        for item in ('Horn, lights and alarms', 'Test drive and lift'):
            self.assertEqual(self.call('plant/qacheck', {'unit': '61158', 'item': item, 'result': 'ok'}, qa)[0], 200)
        self.assertEqual(self.call('plant/decide', {'id': 'QA-0331', 'option': 'signoff', 'note': 'Tilt rechecked by hand at 5.9'}, qa)[0], 200)
        # assistant answers from facts, proposes only allowed actions, and the action needs the right role
        st, a = self.call('assistant', {'q': 'Has kitting missed this before?', 'view': 'call', 'call': 'KC-0412'}, lead)
        self.assertEqual(st, 200)
        self.assertIn('Nov 21', a['answer'])
        self.assertEqual(a['action']['key'], 'tugger')
        # hosted pilot: the viewer's Claude answers in plain text; an ACTION line outside the role's list is dropped
        st, a = self.call('assistant', {'q': 'anything', 'view': 'call', 'call': 'KC-0412', 'llm_text': 'Two times.\nACTION: mast_lead'}, lead)
        self.assertEqual((a['by'], a['answer'], a['action']), ('claude', 'Two times.', None))
        self.assertIn('Plant calls (Columbus main assembly)', a['sources'])
        self.assertEqual(self.call('plant/action', {'action': 'mast_lead'}, lead)[0], 403)
        self.assertEqual(self.call('plant/action', {'action': 'tugger'}, lead)[0], 200)
        tech = self.login('tech-r')
        self.assertEqual(self.call('plant', {}, tech)[0], 403)

    # ---------- Ask Service Twin with Claude: tool loop, role-scoped lookups, history, actions, server lock ----------
    def fake_claude(self, script):
        """script: list of responses; each is ('tools', [(name, input), ...]) or ('text', str). Records payloads."""
        import integration.assist as AS
        self.sent, steps = [], list(script)

        def call_api(payload):
            self.sent.append(json.loads(json.dumps(payload)))
            if self.during:
                self.during()
            kind, body = steps.pop(0)
            if kind == 'text':
                return {'model': 'claude-test', 'stop_reason': 'end_turn', 'content': [{'type': 'text', 'text': body}]}
            return {'model': 'claude-test', 'stop_reason': 'tool_use',
                    'content': [{'type': 'tool_use', 'id': f'tu{i}', 'name': n, 'input': inp} for i, (n, inp) in enumerate(body)]}
        self.during = None
        self.old = (AS.call_api, AS.provider)
        AS.call_api, AS.provider = call_api, lambda: 'claude'
        self.addCleanup(lambda: setattr(AS, 'call_api', self.old[0]) or setattr(AS, 'provider', self.old[1]))

    def test_tool_loop_role_scoped(self):
        tech = self.login('tech-t')
        self.fake_claude([('tools', [('get_agent_thread', {}), ('get_parts_stock', {'part': '100-2345B'}), ('search_event_log', {})]),
                          ('tools', [('propose_action', {'key': 'draft_update'})]),
                          ('text', 'The part is on **Luis Ortega\'s van**.\n- Ask your manager to approve it.')])
        st, a = self.call('assistant', {'q': 'Where can I get the pump motor?', 'view': 'squint', 'truck': 'T-1042',
                                        'history': [{'role': 'user', 'text': 'hi'}, {'role': 'assistant', 'text': 'Hello Marcus.'}]}, tech)
        self.assertEqual(st, 200)
        self.assertEqual((a['by'], a['model']), ('claude', 'claude-test'))
        self.assertIn('Luis Ortega', a['answer'])
        self.assertEqual(a['action']['key'], 'draft_update')
        self.assertEqual(a['sources'], ['Agent thread (EIL, MES, SAP, Squint)', 'Stock (SAP ECC, Dynamics 365 inventory)'])
        first = self.sent[0]
        names = {t['name'] for t in first['tools']}
        self.assertNotIn('search_event_log', names)           # an admin lookup is not offered to a technician
        self.assertIn('Marcus Lee', first['system'])
        self.assertEqual([m['role'] for m in first['messages']], ['user', 'assistant', 'user'])   # history kept
        results = self.sent[1]['messages'][-1]['content']
        self.assertIn('not available for this role', results[2]['content'])   # and refused if Claude asks anyway
        self.assertIn('Luis Ortega', results[1]['content'])
        self.assertIn('"hops"', results[0]['content'])

    def test_disallowed_action_dropped_and_lock_released(self):
        lead, mgr = self.login('lead-p'), self.login('manager')
        self.fake_claude([('tools', [('propose_action', {'key': 'remind_tech'}), ('list_plant_calls', {})]), ('text', 'The line is running.')])
        seen = {}
        # while "Claude is thinking", another person's request must still be served (the server lock is released)
        self.during = lambda: seen.setdefault('state', self.raw('state', token=mgr)[0])
        st, a = self.call('assistant', {'q': 'What needs me?', 'view': 'plantflow'}, lead)
        self.assertEqual((st, a['action'], seen['state']), (200, None, 200))
        self.assertEqual(a['sources'], ['Plant calls (Columbus main assembly)'])

    def test_free_provider_tool_loop(self):
        """Groq or Gemini through the OpenAI-compatible API: same tools, same role limits, labelled as not Claude."""
        import os
        import integration.assist as AS
        keys = ('ANTHROPIC_API_KEY', 'GROQ_API_KEY', 'GEMINI_API_KEY', 'ASSISTANT_PROVIDER', 'ASSISTANT_MODEL')
        saved = {k: os.environ.pop(k, None) for k in keys}
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in keys] and [os.environ.__setitem__(k, v) for k, v in saved.items() if v is not None])
        self.assertIsNone(AS.provider())
        os.environ['GEMINI_API_KEY'] = 'g'; os.environ['GROQ_API_KEY'] = 'q'
        self.assertEqual(AS.provider(), 'groq')                 # first free provider by default
        os.environ['ASSISTANT_PROVIDER'] = 'gemini'
        self.assertEqual(AS.provider(), 'gemini')               # chosen explicitly
        os.environ['ANTHROPIC_API_KEY'] = 'a'; os.environ['ASSISTANT_PROVIDER'] = ''
        self.assertEqual(AS.provider(), 'claude')               # Claude wins when its key is set
        del os.environ['ANTHROPIC_API_KEY']; os.environ['ASSISTANT_PROVIDER'] = 'groq'
        sent, steps = [], [
            {'choices': [{'message': {'content': None, 'tool_calls': [
                {'id': 'c1', 'type': 'function', 'function': {'name': 'list_parts_requests', 'arguments': '{}'}},
                {'id': 'c2', 'type': 'function', 'function': {'name': 'search_event_log', 'arguments': '{"limit": 3}'}},
                {'id': 'c3', 'type': 'function', 'function': {'name': 'get_parts_stock', 'arguments': 'not json'}}]}}]},
            {'choices': [{'message': {'content': 'Nothing is waiting for you.'}}]}]
        old = AS.call_compat
        AS.call_compat = lambda p, payload: sent.append((p, json.loads(json.dumps(payload)))) or steps.pop(0)
        self.addCleanup(lambda: setattr(AS, 'call_compat', old))
        mgr = self.login('manager')
        st, a = self.call('assistant', {'q': 'What needs me?', 'view': 'overview', 'history': [{'role': 'user', 'text': 'hi'}, {'role': 'assistant', 'text': 'Hi Dana.'}]}, mgr)
        self.assertEqual((st, a['by'], a['model']), (200, 'llm', 'llama-3.3-70b-versatile via Groq'))
        self.assertEqual(a['sources'], ['Parts requests (EIL)'])
        p0, first = sent[0]
        self.assertEqual(p0, 'groq')
        self.assertEqual([m['role'] for m in first['messages']], ['system', 'user', 'assistant', 'user'])
        self.assertNotIn('search_event_log', {t['function']['name'] for t in first['tools']})
        tool_msgs = [m for m in sent[1][1]['messages'] if m['role'] == 'tool']
        self.assertEqual([m['tool_call_id'] for m in tool_msgs], ['c1', 'c2', 'c3'])
        self.assertIn('not available for this role', tool_msgs[1]['content'])
        self.assertEqual(self.call('assistant/suggest', {'view': 'overview'}, mgr)[1]['provider'], 'Groq')

    def test_raymond_tech_on_sign_in_and_own_suggestions(self):
        st, acc = self.call('accounts')
        main = [a['email'] for a in acc['accounts'] if a['main']]
        self.assertEqual(main[:2], ['marcus.lee@tmhna-demo.example', 'sofia.ramirez@tmhna-demo.example'])
        sofia = self.login('tech-r')
        sug = self.call('assistant/suggest', {'view': 'jobs'}, sofia)[1]['suggestions']
        self.assertIn('Which of my trucks are locked out?', sug)
        st, a = self.call('assistant', {'q': 'Which of my trucks are locked out?', 'view': 'jobs'}, sofia)
        self.assertIn('R-2088', a['answer'])

    def test_offline_rules_use_live_data(self):
        mgr, admin = self.login('manager'), self.login('admin')
        tech = self.login('tech-t')
        self.call('draft', {'truck': 'T-1042', 'qty': 1, 'location': 'VAN-LUIS', 'step3': True, 'diag_confirmed': True,
                            'diag_note': 'Pump motor current 31 A, limit 22 A'}, tech)
        st, a = self.call('assistant', {'q': 'What is waiting for my approval?', 'view': 'overview'}, mgr)
        self.assertEqual((st, a['by']), (200, 'rules'))
        self.assertIn('T-1042', a['answer'])
        st, a = self.call('assistant', {'q': 'Walk me through the agent thread', 'view': 'thread'}, admin)
        self.assertIn('steps done', a['answer'])
        st, p = self.call('assistant/prompt', {'q': 'hi', 'history': [{'role': 'user', 'text': 'a'}, {'role': 'assistant', 'text': 'b'}]}, admin)
        self.assertEqual([m['role'] for m in p['messages']], ['user', 'assistant', 'user'])
        self.assertIn('Event log', p['messages'][-1]['content'])


if __name__ == '__main__':
    unittest.main()
