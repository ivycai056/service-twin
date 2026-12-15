"""Connectors, loader and query helpers for the TMHNA knowledge graph (demo).

Production shape (from the TMHNA Knowledge Graph spec): source systems feed the EIL through the integration
tools TMHNA already runs; the graph is stored as node and edge tables (or a graph database, product to be chosen);
every record keeps its lineage; writes go back to systems of record only through governed APIs, after a person
approves. This demo reads file extracts from ./sources and stores the graph in SQLite with the same tables.
"""
import csv
import json
import math
from datetime import datetime, timezone
from pathlib import Path

SOURCES = Path(__file__).parent / 'sources'

# How each source connects in production. Squint and telematics payload contracts are assumptions to confirm.
SYSTEMS = {
    'SAP_ECC': dict(name='SAP ECC (shared instance)', prod='SAP BTP Integration Suite (BAPI / OData); change events into Kafka',
                    refresh='Batch daily; stock and reservations as change events'),
    'ISERIES': dict(name='iSeries (AS400) plant systems', prod='Nightly extract (DB2 for i) through SAP Cloud Connector',
                    refresh='Nightly; flagged as up to 24 h old'),
    'DYN_FS': dict(name='Dealer systems: Dynamics 365 Field Service', prod='Dataverse Web API through SAP BTP Integration Suite',
                   refresh='Change events; work orders on close'),
    'MDM': dict(name='TMHNA MDM and engineering', prod='Master data tables owned by engineering and MDM',
                refresh='On approval'),
    'MYINSIGHTS': dict(name='Toyota MyInsights telematics', prod='Faults, impacts and checklists into the merged Kafka topic truck.events',
                       refresh='Near real time (events only)'),
    'IWAREHOUSE': dict(name='Raymond iWAREHOUSE telematics', prod='Faults, impacts and checklists into the merged Kafka topic truck.events',
                       refresh='Near real time (events only)'),
    'PLANT_OT': dict(name='Plant OT alarms (PLC via OPC UA)', prod='Edge gateway at each plant (OPC UA, read only) → Kafka topic plant.events',
                     refresh='Near real time (alarms only; read only, nothing is written to PLCs)'),
    'SQUINT': dict(name='Squint', prod='Squint REST API (contract to confirm with Squint)',
                   refresh='Knowledge items on approval; procedures daily'),
    'ENTRA': dict(name='Microsoft Entra ID', prod='Microsoft Graph; SSO with MFA', refresh='On sign-in'),
}

DDL = '''
CREATE TABLE IF NOT EXISTS node(id TEXT PRIMARY KEY, type TEXT, key TEXT, props TEXT,
                                src_system TEXT, src_object TEXT, src_key TEXT, loaded_at TEXT);
CREATE TABLE IF NOT EXISTS edge(src TEXT, rel TEXT, dst TEXT, props TEXT, src_system TEXT, src_object TEXT,
                                PRIMARY KEY(src, rel, dst));
CREATE INDEX IF NOT EXISTS edge_dst ON edge(dst, rel);
CREATE TABLE IF NOT EXISTS source_run(system TEXT, object TEXT, file TEXT, records INTEGER, loaded_at TEXT,
                                      PRIMARY KEY(system, object));
CREATE TABLE IF NOT EXISTS quarantine(id INTEGER PRIMARY KEY, system TEXT, object TEXT, record TEXT, rule TEXT, loaded_at TEXT);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, ts TEXT, target TEXT, operation TEXT, payload TEXT,
                                  status TEXT, ref TEXT);
'''

BRAND = {'TM': 'T', 'RY': 'R'}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _csv(rel):
    with open(SOURCES / rel, newline='', encoding='utf-8') as f:
        return list(csv.DictReader(f))


def _json(rel):
    return json.loads((SOURCES / rel).read_text(encoding='utf-8'))


class Loader:
    def __init__(self, c):
        self.c, self.ts = c, _now()

    def node(self, type_, key, props, system, obj, src_key=None):
        nid = f'{type_}:{key}'
        old = self.c.execute('SELECT props FROM node WHERE id=?', (nid,)).fetchone()
        merged = (json.loads(old[0]) if old else {}) | props   # identity resolution: later sources enrich the node
        self.c.execute('INSERT OR REPLACE INTO node VALUES (?,?,?,?,?,?,?,?)',
                       (nid, type_, key, json.dumps(merged), system, obj, src_key or key, self.ts))
        return nid

    def edge(self, src, rel, dst, props, system, obj):
        self.c.execute('INSERT OR REPLACE INTO edge VALUES (?,?,?,?,?,?)', (src, rel, dst, json.dumps(props or {}), system, obj))

    def run(self, system, obj, file, n):
        self.c.execute('INSERT OR REPLACE INTO source_run VALUES (?,?,?,?,?)', (system, obj, file, n, self.ts))

    def quarantine(self, system, obj, record, rule):
        self.c.execute('INSERT INTO quarantine(system,object,record,rule,loaded_at) VALUES (?,?,?,?,?)',
                       (system, obj, json.dumps(record), rule, self.ts))


def build(c):
    """Rebuild the graph from the source extracts. Operational tables (orders, tips, outbox) are untouched."""
    c.executescript(DDL)
    for t in ('node', 'edge', 'source_run', 'quarantine'):
        c.execute(f'DELETE FROM {t}')
    L = Loader(c)

    # --- SAP ECC: materials, follow-up materials, BOMs, stock, equipment ---
    mara = _csv('sap_ecc/MARA.csv')
    for r in mara:
        b = BRAND[r['SPART']]
        L.node('Brand', b, {'name': {'T': 'Toyota', 'R': 'Raymond'}[b]}, 'MDM', 'brand')
        if r['MTART'] == 'FERT':
            n = L.node('TruckModel', r['MATNR'], {'name': f"{('Toyota' if b == 'T' else 'Raymond')} {r['MAKTX']}",
                                                  'brand': b}, 'SAP_ECC', 'MARA', r['MATNR'])
        elif r['MTART'] in ('HALB', 'IBAU'):   # truck assemblies, and maintenance assemblies of plant machines
            n = L.node('Assembly', r['MATNR'], {'name': r['MAKTX'], 'brand': b}, 'SAP_ECC', 'MARA', r['MATNR'])
        else:
            n = L.node('Component', r['MATNR'], {'name': r['MAKTX'], 'brand': b, 'family': r['MATKL'],
                                                 'status': 'superseded' if r['MSTAE'] == 'DS' else 'active'},
                       'SAP_ECC', 'MARA', r['MATNR'])
        L.edge(n, 'OF_BRAND', f'Brand:{b}', {}, 'SAP_ECC', 'MARA')
    L.run('SAP_ECC', 'MARA / MAKT', 'sap_ecc/MARA.csv', len(mara))
    mbew = _csv('sap_ecc/MBEW.csv')   # material valuation: standard price per unit
    for r in mbew:
        nid = f"Component:{r['MATNR']}"
        props = json.loads(c.execute('SELECT props FROM node WHERE id=?', (nid,)).fetchone()[0])
        L.node('Component', r['MATNR'], props | {'price': float(r['STPRS']) / int(r['PEINH'])}, 'SAP_ECC', 'MARA')
    L.run('SAP_ECC', 'MBEW (standard price)', 'sap_ecc/MBEW.csv', len(mbew))
    marc = _csv('sap_ecc/MARC.csv')
    for r in marc:
        if r['NFMAT']:
            L.edge(f"Component:{r['MATNR']}", 'SUPERSEDED_BY', f"Component:{r['NFMAT']}", {'plant': r['WERKS']}, 'SAP_ECC', 'MARC')
    L.run('SAP_ECC', 'MARC (NFMAT)', 'sap_ecc/MARC.csv', len(marc))
    stko = {r['STLNR']: r['MATNR'] for r in _csv('sap_ecc/STKO.csv')}
    stpo = _csv('sap_ecc/STPO.csv')
    for r in stpo:
        parent = stko[r['STLNR']]
        ptype = c.execute("SELECT type FROM node WHERE key=? AND type IN ('TruckModel','Assembly')", (parent,)).fetchone()[0]
        ctype = c.execute("SELECT type FROM node WHERE key=? AND type IN ('Assembly','Component')", (r['IDNRK'],)).fetchone()[0]
        rel = 'HAS_BOM_ITEM' if ptype == 'TruckModel' else 'CONTAINS'
        L.edge(f'{ptype}:{parent}', rel, f"{ctype}:{r['IDNRK']}", {'position': r['POSNR'], 'qty': r['MENGE']}, 'SAP_ECC', 'STPO')
    L.run('SAP_ECC', 'STKO / STPO (BOM)', 'sap_ecc/STPO.csv', len(stpo))
    plants = {r['WERKS']: r for r in _csv('mdm/plants.csv')}
    for r in plants.values():
        L.node('Plant', r['WERKS'], {'name': r['NAME'], 'brands': ''.join(BRAND[x] for x in r['BRANDS'].split(',')),
                                     'lat': float(r['LAT']), 'lon': float(r['LON'])}, 'MDM', 'plants')
    L.run('MDM', 'plants', 'mdm/plants.csv', len(plants))

    def sloc(werks, lgort):   # parts DC storage locations, and plant maintenance (MRO) storerooms
        return f'MRO-{werks}' if lgort.startswith('MRO') else f'DC-{werks}-{lgort}'
    for r in _csv('sap_ecc/T001L.csv'):
        mro = r['LGORT'].startswith('MRO')
        loc = L.node('Location', sloc(r['WERKS'], r['LGORT']), {
            'name': r['LGOBE'], 'kind': 'storeroom' if mro else 'dc', 'dealer': None,
            'eta': plants[r['WERKS']]['STOREROOM_ETA'] if mro else 'Next day', 'sap_plant': r['WERKS'], 'sap_sloc': r['LGORT']},
            'SAP_ECC', 'T001L')
        if mro:
            L.edge(loc, 'AT_PLANT', f"Plant:{r['WERKS']}", {}, 'SAP_ECC', 'T001L')
    mard = _csv('sap_ecc/MARD.csv')
    for r in mard:
        loc = f"Location:{sloc(r['WERKS'], r['LGORT'])}"
        n = L.node('InventoryPosition', f"{r['MATNR']}@{sloc(r['WERKS'], r['LGORT'])}", {'on_hand': int(r['LABST'])}, 'SAP_ECC', 'MARD')
        L.edge(n, 'OF_PART', f"Component:{r['MATNR']}", {}, 'SAP_ECC', 'MARD')
        L.edge(n, 'HELD_AT', loc, {}, 'SAP_ECC', 'MARD')
    L.run('SAP_ECC', 'MARD (stock)', 'sap_ecc/MARD.csv', len(mard))
    equi_all = _csv('sap_ecc/EQUI.csv')
    equi = {r['SERGE']: r for r in equi_all if r['EQTYP'] == 'S'}   # customer trucks
    L.run('SAP_ECC', 'EQUI (equipment)', 'sap_ecc/EQUI.csv', len(equi_all))

    # --- MDM: dealers, fault code dictionary, platform code map, cross-brand equivalences ---
    dealers = _csv('mdm/dealers.csv')
    for r in dealers:
        L.node('Dealer', r['DEALER_ID'], {'name': r['NAME'], 'ownership': r['OWNERSHIP'],
                                          'brands': ''.join(BRAND[x] for x in r['BRANDS'].split(','))}, 'MDM', 'dealers')
    L.run('MDM', 'dealers', 'mdm/dealers.csv', len(dealers))
    codes = _csv('mdm/fault_codes.csv')
    cmap = _csv('mdm/fault_code_map.csv')
    for r in codes:
        fc = L.node('FaultCode', r['CODE'], {'text': r['TEXT'], 'family': r['MATKL'], 'likelihood': float(r['LIKELIHOOD']),
                                             'safety': r['SAFETY'] == 'Y', 'hazard_level': r['HAZARD_LEVEL'],
                                             'hazard': r['HAZARD_TEXT'],
                                             'platform_codes': {m['PLATFORM']: m['PLATFORM_CODE'] for m in cmap if m['CODE'] == r['CODE']}},
                    'MDM', 'fault_codes')
        for comp in c.execute("SELECT id, props FROM node WHERE type='Component'").fetchall():
            if json.loads(comp[1])['family'] == r['MATKL']:
                L.edge(fc, 'INDICATES', comp[0], {'likelihood': float(r['LIKELIHOOD'])}, 'MDM', 'fault_codes')
    L.run('MDM', 'fault code dictionary', 'mdm/fault_codes.csv', len(codes))
    L.run('MDM', 'platform code map', 'mdm/fault_code_map.csv', len(cmap))
    eq = _csv('mdm/part_equivalence.csv')
    for r in eq:
        if not r['APPROVED_BY']:
            L.quarantine('MDM', 'part_equivalence', r, 'Every EQUIVALENT_TO link has an engineering approver')
            continue
        L.edge(f"Component:{r['MATNR_A']}", 'EQUIVALENT_TO', f"Component:{r['MATNR_B']}",
               {'direction': r['DIRECTION'], 'approved_by': r['APPROVED_BY'], 'approved_on': r['APPROVED_ON']}, 'MDM', 'part_equivalence')
    L.run('MDM', 'part equivalence', 'mdm/part_equivalence.csv', len(eq))

    # --- Dynamics 365 Field Service: customers, assets, warehouses, stock, technicians, work orders ---
    accts = _json('dynamics_fs/accounts.json')['value']
    for a in accts:
        L.node('Customer', a['accountid'], {'name': a['name'], 'golden_id': a['tmh_goldenid']}, 'DYN_FS', 'account')
    L.run('DYN_FS', 'account', 'dynamics_fs/accounts.json', len(accts))
    assets = _json('dynamics_fs/msdyn_customerassets.json')['value']
    asbuilt = _csv('iseries/ASBLTP.csv')
    for a in assets:
        serial, b = a['tmh_serial'], BRAND[a['tmh_brand']]
        e = equi.get(serial)
        built = [r for r in asbuilt if r['SERNO'] == serial]
        if not e or not built:   # identity resolution by brand + serial across SAP, iSeries and the dealer system
            L.quarantine('DYN_FS', 'msdyn_customerasset', a, 'Every truck has exactly one model, brand and as-built configuration')
            continue
        t = L.node('Truck', a['msdyn_name'], {
            'serial': serial, 'brand': b, 'model': e['MATNR'], 'sap_equnr': e['EQUNR'], 'hours': a['tmh_hourmeter'],
            'site': a['tmh_site'], 'lat': a['tmh_lat'], 'lon': a['tmh_lon'], 'customer': a['_msdyn_account_value'],
            'dealer': a['tmh_dealer'], 'config': built[0]['CONFIG'], 'ec': built[0]['ECLVL'], 'plant': built[0]['PLANT'],
            'built': built[0]['BLDDT']}, 'DYN_FS', 'msdyn_customerasset', a['msdyn_customerassetid'])
        L.edge(t, 'INSTANCE_OF', f"TruckModel:{e['MATNR']}", {}, 'SAP_ECC', 'EQUI')
        L.edge(t, 'OWNED_BY', f"Customer:{a['_msdyn_account_value']}", {}, 'DYN_FS', 'msdyn_customerasset')
        L.edge(t, 'SERVED_BY', f"Dealer:{a['tmh_dealer']}", {}, 'DYN_FS', 'msdyn_customerasset')
        for r in built:
            L.edge(t, 'INCLUDES', f"Component:{r['COMPNT']}", {'assembly': r['ASMBLY']}, 'ISERIES', 'ASBLTP')
    L.run('DYN_FS', 'msdyn_customerasset', 'dynamics_fs/msdyn_customerassets.json', len(assets))
    L.run('ISERIES', 'ASBLTP (as-built)', 'iseries/ASBLTP.csv', len(asbuilt))
    whs = _json('dynamics_fs/msdyn_warehouses.json')['value']
    for w in whs:
        L.node('Location', w['msdyn_warehouseid'], {'name': w['msdyn_name'], 'kind': w['tmh_kind'], 'dealer': w['tmh_dealer'],
                                                    'eta': w['tmh_eta'], 'tech': w.get('tmh_resource')}, 'DYN_FS', 'msdyn_warehouse')
    L.run('DYN_FS', 'msdyn_warehouse', 'dynamics_fs/msdyn_warehouses.json', len(whs))
    inv = _json('dynamics_fs/msdyn_productinventories.json')['value']
    for r in inv:
        n = L.node('InventoryPosition', f"{r['tmh_matnr']}@{r['_msdyn_warehouse_value']}", {'on_hand': r['msdyn_qtyonhand']},
                   'DYN_FS', 'msdyn_productinventory')
        L.edge(n, 'OF_PART', f"Component:{r['tmh_matnr']}", {}, 'DYN_FS', 'msdyn_productinventory')
        L.edge(n, 'HELD_AT', f"Location:{r['_msdyn_warehouse_value']}", {}, 'DYN_FS', 'msdyn_productinventory')
    L.run('DYN_FS', 'msdyn_productinventory', 'dynamics_fs/msdyn_productinventories.json', len(inv))
    res = _json('dynamics_fs/bookableresources.json')['value']
    for r in res:
        t = L.node('Technician', r['bookableresourceid'], {'name': r['name'], 'dealer': r['tmh_dealer'], 'upn': r.get('tmh_userupn'),
                                                           'lat': r['msdyn_startlocationlatitude'], 'lon': r['msdyn_startlocationlongitude']},
                   'DYN_FS', 'bookableresource')
        L.edge(t, 'WORKS_AT', f"Dealer:{r['tmh_dealer']}", {}, 'DYN_FS', 'bookableresource')
    L.run('DYN_FS', 'bookableresource', 'dynamics_fs/bookableresources.json', len(res))
    chars = _json('dynamics_fs/bookableresourcecharacteristics.json')['value']
    for r in chars:
        L.edge(f"Technician:{r['_resource_value']}", 'CERTIFIED_ON', f"TruckModel:{r['tmh_model']}", {'expires': r['tmh_expires']},
               'DYN_FS', 'bookableresourcecharacteristic')
    L.run('DYN_FS', 'bookableresourcecharacteristic', 'dynamics_fs/bookableresourcecharacteristics.json', len(chars))
    for w in whs:
        if w.get('tmh_resource'):
            L.edge(f"Technician:{w['tmh_resource']}", 'HAS_VAN', f"Location:{w['msdyn_warehouseid']}", {}, 'DYN_FS', 'msdyn_warehouse')
    wos = _json('dynamics_fs/msdyn_workorders.json')['value']
    for w in wos:
        parts = [p['tmh_matnr'] for p in w['msdyn_workorderproducts']]
        fam = json.loads(c.execute('SELECT props FROM node WHERE id=?', (f'Component:{parts[0]}',)).fetchone()[0])['family'] if parts else w['tmh_cause']
        so = L.node('ServiceOrder', w['msdyn_name'], {'dealer': w['tmh_dealer'], 'model': w['tmh_model'], 'brand': BRAND[w['tmh_brand']],
                                                      'minutes': w['msdyn_totalestimatedduration'], 'closed': w['msdyn_timeclosed'][:10],
                                                      'part': parts[0] if parts else w['tmh_cause'], 'family': fam},
                    'DYN_FS', 'msdyn_workorder')
        L.edge(so, 'OF_FAULT', f"FaultCode:{w['msdyn_primaryincidenttype']}", {}, 'DYN_FS', 'msdyn_workorder')
        L.edge(so, 'FOR_MODEL', f"TruckModel:{w['tmh_model']}", {}, 'DYN_FS', 'msdyn_workorder')
        L.edge(so, 'AT_DEALER', f"Dealer:{w['tmh_dealer']}", {}, 'DYN_FS', 'msdyn_workorder')
        for p in parts:
            L.edge(so, 'REPLACED', f'Component:{p}', {}, 'DYN_FS', 'msdyn_workorderproduct')
    L.run('DYN_FS', 'msdyn_workorder (closed)', 'dynamics_fs/msdyn_workorders.json', len(wos))

    # --- SAP PM: plant machines (equipment category M), their installed parts, history, technicians ---
    models = {r['TYPBZ']: r for r in _csv('mdm/machine_models.csv')}
    for r in models.values():
        L.node('MachineModel', r['TYPBZ'], {'name': r['NAME'], 'maker': r['MAKER']}, 'MDM', 'machine models')
    L.run('MDM', 'machine models', 'mdm/machine_models.csv', len(models))
    floc = {r['TPLNR']: r['PLTXT'] for r in _csv('sap_ecc/IFLOT.csv')}
    for tplnr, text in floc.items():   # line-level functional locations (plant-line) are the plant's work areas
        if tplnr.count('-') == 1 and tplnr.split('-')[0] in plants:
            wa = L.node('WorkArea', tplnr, {'name': text, 'plant': tplnr.split('-')[0]}, 'SAP_ECC', 'IFLOT')
            L.edge(wa, 'IN_PLANT', f"Plant:{tplnr.split('-')[0]}", {}, 'SAP_ECC', 'IFLOT')
    hours = {r['EQUNR']: int(r['READG']) for r in _csv('sap_ecc/IMRG.csv') if r['POINT'] == 'OPHRS'}
    eqst = _csv('sap_ecc/EQST.csv')
    machines = [r for r in equi_all if r['EQTYP'] == 'M']
    for r in machines:
        if r['TYPBZ'] not in models or r['SWERK'] not in plants or r['TPLNR'] not in floc:
            L.quarantine('SAP_ECC', 'EQUI', r, 'Every machine has a known model, plant and functional location')
            continue
        p_ = plants[r['SWERK']]
        m = L.node('Machine', f"M-{r['EQUNR'][-4:]}", {
            'serial': r['SERGE'], 'brand': BRAND[r['SPART']], 'model': r['TYPBZ'], 'sap_equnr': r['EQUNR'],
            'hours': hours.get(r['EQUNR'], 0), 'site': f"{floc[r['TPLNR']]} · {p_['NAME'].split(' (')[0]}",
            'floc': r['TPLNR'], 'name': r['EQKTX'], 'maker': r['HERST'], 'lat': float(p_['LAT']), 'lon': float(p_['LON']),
            'customer': 'TMHNA', 'dealer': r['SWERK'], 'config': r['EQKTX'], 'ec': '', 'plant': r['SWERK'],
            'built': f"{r['BAUJJ']}0101"}, 'SAP_ECC', 'EQUI', r['EQUNR'])
        L.edge(m, 'INSTANCE_OF', f"MachineModel:{r['TYPBZ']}", {}, 'SAP_ECC', 'EQUI')
        L.edge(m, 'MAINTAINED_BY', f"Plant:{r['SWERK']}", {}, 'SAP_ECC', 'IFLOT')
        for b in eqst:
            if b['EQUNR'] == r['EQUNR']:
                L.edge(m, 'INCLUDES', f"Component:{b['COMPONENT']}", {'assembly': b['ASSEMBLY'], 'installed': b['INSTALLED']},
                       'SAP_ECC', 'EQST')
    L.run('SAP_ECC', 'EQUI / IFLOT / IMRG (machines)', 'sap_ecc/EQUI.csv', len(machines))
    L.run('SAP_ECC', 'EQST (installed parts)', 'sap_ecc/EQST.csv', len(eqst))
    afih = _csv('sap_ecc/AFIH.csv')
    for r in afih:
        fam = json.loads(c.execute('SELECT props FROM node WHERE id=?', (f"Component:{r['MATNR']}",)).fetchone()[0])['family']
        so = L.node('ServiceOrder', r['AUFNR'], {'dealer': r['WERKS'], 'model': r['TYPBZ'], 'brand': BRAND[r['SPART']],
                                                 'minutes': int(r['ISMNW']), 'part': r['MATNR'], 'family': fam,
                                                 'closed': f"{r['IDAT2'][:4]}-{r['IDAT2'][4:6]}-{r['IDAT2'][6:]}"},
                    'SAP_ECC', 'AFIH')
        L.edge(so, 'OF_FAULT', f"FaultCode:{r['FECOD']}", {}, 'SAP_ECC', 'AFIH')
        L.edge(so, 'FOR_MODEL', f"MachineModel:{r['TYPBZ']}", {}, 'SAP_ECC', 'AFIH')
        L.edge(so, 'AT_PLANT', f"Plant:{r['WERKS']}", {}, 'SAP_ECC', 'AFIH')
        L.edge(so, 'REPLACED', f"Component:{r['MATNR']}", {}, 'SAP_ECC', 'AFIH')
    L.run('SAP_ECC', 'AFIH (closed maintenance orders)', 'sap_ecc/AFIH.csv', len(afih))
    crhd = _csv('sap_ecc/CRHD.csv')
    for r in crhd:
        t = L.node('Technician', f"PM-{r['PERNR']}", {'name': r['NAME'], 'dealer': r['WERKS'], 'employer': 'plant',
                                                      'work_center': r['ARBPL'], 'upn': r['UPN'] or None,
                                                      'lat': float(r['LAT']), 'lon': float(r['LON'])}, 'SAP_ECC', 'CRHD')
        L.edge(t, 'WORKS_AT', f"Plant:{r['WERKS']}", {}, 'SAP_ECC', 'CRHD')
    for r in _csv('sap_ecc/PA0024.csv'):
        L.edge(f"Technician:PM-{r['PERNR']}", 'CERTIFIED_ON', f"MachineModel:{r['QUALI']}", {'expires': r['EXPIRES']},
               'SAP_ECC', 'PA0024')
    L.run('SAP_ECC', 'CRHD / PA0024 (technicians, qualifications)', 'sap_ecc/CRHD.csv', len(crhd))

    # --- Telematics: device registry, then events from two platforms, normalized to one code dictionary ---
    by_serial = {json.loads(p)['serial']: i for i, p in c.execute("SELECT id, props FROM node WHERE type='Truck'")}
    devices = _csv('telematics/device_registry.csv')
    for r in devices:
        sysk = 'MYINSIGHTS' if r['PLATFORM'] == 'MyInsights' else 'IWAREHOUSE'
        if r['SERIAL'] not in by_serial:
            L.quarantine(sysk, 'device registry', r, 'Every active telematics device maps to exactly one truck')
            continue
        d = L.node('TelematicsDevice', r['DEVICE_ID'], {'platform': r['PLATFORM']}, sysk, 'device registry')
        L.edge(by_serial[r['SERIAL']], 'HAS_DEVICE', d, {'valid_from': r['VALID_FROM']}, sysk, 'device registry')
    L.run('MYINSIGHTS', 'device registry', 'telematics/device_registry.csv', len(devices))
    to_code = {(m['PLATFORM'], m['PLATFORM_CODE']): m['CODE'] for m in cmap}
    events = [('MyInsights', 'MYINSIGHTS', e['vehicleId'], e['eventCode'], e['occurredAt'], e['severity'], e)
              for e in _json('telematics/myinsights_events.json')]
    events += [('iWAREHOUSE', 'IWAREHOUSE', e['device']['id'], e['alarm']['code'], e['time'], 'HIGH', e)
               for e in _json('telematics/iwarehouse_events.json')['alarms']]
    for i, (pf, sysk, dev, code, ts, sev, raw) in enumerate(events, 1):
        norm = to_code.get((pf, code))
        if not norm:
            L.quarantine(sysk, 'fault events', raw, 'Every fault event has a fault code in the normalized dictionary')
            continue
        if not c.execute('SELECT 1 FROM node WHERE id=?', (f'TelematicsDevice:{dev}',)).fetchone():
            L.quarantine(sysk, 'fault events', raw, 'Every fault event comes from a registered device')
            continue
        fe = L.node('FaultEvent', f'FE-{i:05d}', {'ts': ts, 'severity': sev, 'platform': pf, 'platform_code': code}, sysk, 'fault events')
        L.edge(f'TelematicsDevice:{dev}', 'EMITTED', fe, {}, sysk, 'fault events')
        L.edge(fe, 'OF_TYPE', f'FaultCode:{norm}', {}, 'MDM', 'fault_code_map')
    L.run('MYINSIGHTS', 'fault events', 'telematics/myinsights_events.json', sum(1 for e in events if e[1] == 'MYINSIGHTS'))
    L.run('IWAREHOUSE', 'fault events', 'telematics/iwarehouse_events.json', sum(1 for e in events if e[1] == 'IWAREHOUSE'))

    # --- Plant OT: PLC alarms through each plant's OPC UA gateway, normalized to the same code dictionary ---
    by_equnr = {json.loads(p)['sap_equnr']: i for i, p in c.execute("SELECT id, props FROM node WHERE type='Machine'")}
    amap = _csv('plant_ot/asset_map.csv')
    by_opc = {}
    for r in amap:
        if r['EQUNR'] not in by_equnr:
            L.quarantine('PLANT_OT', 'asset map', r, 'Every PLC maps to exactly one machine')
            continue
        d = L.node('Controller', r['CONTROLLER_ID'], {'platform': 'OPC UA', 'opcua_node': r['OPCUA_NODE']}, 'PLANT_OT', 'asset map')
        L.edge(by_equnr[r['EQUNR']], 'HAS_DEVICE', d, {'valid_from': r['VALID_FROM']}, 'PLANT_OT', 'asset map')
        by_opc[r['OPCUA_NODE']] = d
    L.run('PLANT_OT', 'asset map', 'plant_ot/asset_map.csv', len(amap))
    alarms = _json('plant_ot/opcua_alarms.json')['events']
    for i, e in enumerate(alarms, 1):
        norm, dev = to_code.get(('OPC UA', e['ConditionName'])), by_opc.get(e['SourceNode'])
        if not norm or not dev:
            L.quarantine('PLANT_OT', 'alarms', e, 'Every alarm has a mapped code and a registered PLC')
            continue
        fe = L.node('FaultEvent', f'AL-{i:05d}', {'ts': e['Time'], 'severity': e['Severity'], 'platform': 'OPC UA',
                                                 'platform_code': e['ConditionName']}, 'PLANT_OT', 'alarms')
        L.edge(dev, 'EMITTED', fe, {}, 'PLANT_OT', 'alarms')
        L.edge(fe, 'OF_TYPE', f'FaultCode:{norm}', {}, 'MDM', 'fault_code_map')
    L.run('PLANT_OT', 'alarms', 'plant_ot/opcua_alarms.json', len(alarms))

    # --- Squint: procedures and knowledge items, linked to TMHNA IDs (Squint never creates those IDs) ---
    procs = _json('squint/procedures.json')['procedures']
    for p in procs:
        rp = L.node('RepairProcedure', p['id'], {'title': p['title'], 'doc': p['source_document'], 'steps': p['steps'],
                                                 'diag_label': p['diag_label'], 'diag_example': p['diag_example'],
                                                 'assistant_sample': p['assistant_sample'], 'notes': p['notes']}, 'SQUINT', 'procedures')
        L.edge(rp, 'COVERS', f"Assembly:{p['tmh_assembly']}", {}, 'SQUINT', 'procedures')
        mtype = 'TruckModel' if c.execute('SELECT 1 FROM node WHERE id=?', (f"TruckModel:{p['tmh_model']}",)).fetchone() else 'MachineModel'
        L.edge(rp, 'FOR_MODEL', f"{mtype}:{p['tmh_model']}", {}, 'SQUINT', 'procedures')
    L.run('SQUINT', 'procedures', 'squint/procedures.json', len(procs))
    kis = _json('squint/knowledge_items.json')['items']
    for k in kis:
        if not c.execute('SELECT 1 FROM node WHERE id=?', (f"FaultCode:{k['tmh_fault_code']}",)).fetchone():
            L.quarantine('SQUINT', 'knowledge_items', k, 'Every knowledge item links to an existing TMHNA ID')
            continue
        ki = L.node('KnowledgeItem', k['id'], {'body': k['body'], 'author': k['author'], 'dealer': k['tmh_dealer'],
                                               'brand': BRAND[k['tmh_brand']], 'status': k['status'], 'reviewer': k['reviewed_by'],
                                               'family': k['tmh_matkl'], 'fault': k['tmh_fault_code']}, 'SQUINT', 'knowledge_items')
        L.edge(ki, 'ADDRESSES', f"FaultCode:{k['tmh_fault_code']}", {}, 'SQUINT', 'knowledge_items')
    L.run('SQUINT', 'knowledge items', 'squint/knowledge_items.json', len(kis))

    quality_checks(c, L)
    return stats(c)


def quality_checks(c, L):
    """Rules from the spec that need the whole graph. Failing records are quarantined, not loaded."""
    for (nid,) in c.execute("SELECT id FROM node WHERE type='Component'").fetchall():
        seen, cur = set(), nid
        while True:
            nxt = c.execute("SELECT dst FROM edge WHERE src=? AND rel='SUPERSEDED_BY'", (cur,)).fetchone()
            if not nxt:
                break
            if nxt[0] in seen:
                L.quarantine('SAP_ECC', 'MARC', {'MATNR': nid}, 'Supersession chains never loop')
                c.execute("DELETE FROM edge WHERE src=? AND rel='SUPERSEDED_BY'", (nid,))
                break
            seen.add(nxt[0])
            cur = nxt[0]
        if cur != nid and json.loads(c.execute('SELECT props FROM node WHERE id=?', (cur,)).fetchone()[0])['status'] != 'active':
            L.quarantine('SAP_ECC', 'MARC', {'MATNR': nid}, 'Supersession chains end in an active part')


def stats(c):
    return dict(nodes=c.execute('SELECT COUNT(*) FROM node').fetchone()[0],
                edges=c.execute('SELECT COUNT(*) FROM edge').fetchone()[0],
                quarantined=c.execute('SELECT COUNT(*) FROM quarantine').fetchone()[0])


# ------------------------------- query helpers -------------------------------
def node(c, nid):
    r = c.execute('SELECT * FROM node WHERE id=?', (nid,)).fetchone()
    if not r:
        return None
    return json.loads(r['props']) | {'id': r['key'], 'node': r['id'], 'type': r['type'],
                                     'source': f"{SYSTEMS[r['src_system']]['name']} · {r['src_object']}"}


def nodes(c, type_):
    return [node(c, r[0]) for r in c.execute('SELECT id FROM node WHERE type=? ORDER BY key', (type_,))]


def _node_or_stub(c, nid):
    """A link can point at a record not in the extracts (e.g. a certification on a model not loaded yet)."""
    return node(c, nid) or {'id': nid.split(':', 1)[1], 'node': nid, 'type': nid.split(':', 1)[0], 'source': 'not loaded'}


def out(c, nid, rel):
    return [(_node_or_stub(c, r['dst']), json.loads(r['props']))
            for r in c.execute('SELECT dst, props FROM edge WHERE src=? AND rel=?', (nid, rel))]


def inn(c, nid, rel):
    return [(_node_or_stub(c, r['src']), json.loads(r['props']))
            for r in c.execute('SELECT src, props FROM edge WHERE dst=? AND rel=?', (nid, rel))]


def miles(lat1, lon1, lat2, lon2):
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return round(2 * r * math.asin(math.sqrt(a)))


# ------------------------------- identity (Entra ID export) -------------------------------
def load_identity():
    users = _json('entra/users.json')['value']
    roles = _json('entra/role_mapping.json')
    out_ = {}
    for u in users:
        maps = [roles[g] for g in u['groups'] if g in roles]
        if not maps:
            continue
        role = maps[0]['role']
        out_[u['employeeId']] = dict(
            email=u['userPrincipalName'].lower(), name=u['displayName'], title=u['jobTitle'], org=u['companyName'],
            role=role, realm=maps[0]['realm'], scope=maps[0]['scope'], groups=u['groups'],
            brands=''.join(b for b in 'TR' if any(b in m['brands'] for m in maps)))
    return out_


# ------------------------------- outbox (write-back through governed APIs) -------------------------------
def queue(c, target, operation, payload, ref):
    c.execute("INSERT INTO outbox(ts,target,operation,payload,status,ref) VALUES (?,?,?,?,'queued',?)",
              (_now(), target, operation, json.dumps(payload, indent=2), ref))


def queue_reservation(c, order, truck, location, tech, erp, principal, approver, tier, requested_by=None):
    """After the tier rule is met: reserve stock where it sits, book the technician, publish the event."""
    from . import eil
    loc = node(c, f'Location:{location}')
    ref = f"order {order['id']} · {eil.TIERS[tier]}"
    machine = truck.get('kind') == 'machine'
    prefix = 'PM' if machine else 'SVC'
    if loc['kind'] in ('dc', 'storeroom'):
        target, body = (eil.reservation_s4 if erp == 'S4' else eil.reservation_ecc)(order, loc, _now()[:10], prefix)
        queue(c, target, 'Create reservation', eil.envelope(principal, approver, body, requested_by), ref)
    else:
        queue(c, 'Dynamics 365 Field Service · msdyn_inventoryjournals', 'Reserve dealer or van stock', eil.envelope(principal, approver, {
            'msdyn_name': f"Reserve {order['part']} for {truck['id']}", 'msdyn_transactiontype': 'Allocated',
            'msdyn_warehouse@odata.bind': f"/msdyn_warehouses({location})", 'tmh_matnr': order['part'],
            'msdyn_quantity': order['qty']}, requested_by), ref)
    if machine:
        target, body = (eil.pm_assignment_s4 if erp == 'S4' else eil.pm_assignment_ecc)(order, truck, tech)
        queue(c, target, 'Assign technician to maintenance order', eil.envelope(principal, approver, body, requested_by), ref)
    else:
        queue(c, 'Dynamics 365 Field Service · bookableresourcebookings', 'Book technician', eil.envelope(principal, approver, {
            'Resource@odata.bind': f'/bookableresources({tech})', 'msdyn_workorder': f"SVC{order['id']:07d}",
            'tmh_customerasset': truck['id'], 'BookingStatus': 'Scheduled'}, requested_by), ref)
    queue(c, 'SAP Event Mesh · topic tmhna/service/parts.reserved', 'Publish event', {
        'specversion': '1.0', 'type': 'tmhna.service.parts.reserved', 'source': 'eil/service-twin',
        'data': {'order': order['id'], 'asset': truck['id'], 'asset_type': truck.get('kind', 'truck'), 'part': order['part'],
                 'qty': order['qty'], 'location': location, 'technician': tech, 'tier': tier, 'human_user': principal,
                 'agent': eil.AGENT_ID}}, ref)


def publish_tip(c, tip):
    """An approved field tip becomes a KnowledgeItem in the graph and is pushed to Squint."""
    key = f"KI-T{tip['id']:05d}"
    c.execute('INSERT OR REPLACE INTO node VALUES (?,?,?,?,?,?,?,?)', (
        f'KnowledgeItem:{key}', 'KnowledgeItem', key,
        json.dumps({'body': tip['body'], 'author': tip['author'], 'dealer': tip['dealer'], 'brand': tip['brand'],
                    'status': 'approved', 'reviewer': tip['reviewer'], 'family': tip['family'], 'fault': tip['fault']}),
        'SQUINT', 'knowledge_items', key, _now()))
    c.execute("INSERT OR REPLACE INTO edge VALUES (?,?,?,'{}','SQUINT','knowledge_items')",
              (f'KnowledgeItem:{key}', 'ADDRESSES', f"FaultCode:{tip['fault']}"))
    from . import eil
    queue(c, 'Squint REST API · knowledge items (contract to confirm)', 'Publish approved tip', eil.envelope(
        tip['reviewer_upn'], tip['reviewer'], {
            'type': 'tip', 'body': tip['body'], 'author': tip['author'],
            'links': {'tmh_fault_code': tip['fault'], 'tmh_matkl': tip['family']}, 'visibility': 'all TMHNA dealers'}),
        f'{key} · {eil.TIERS[3]}')
