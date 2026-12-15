"""Enterprise Integration Layer (EIL) configuration for the demo (Rec 1: decouple the ERP behind one EIL).

- CONNECTIONS: every system is connected once and reused. Each says how it authenticates: a person's own
  token carried through (principal propagation) or a machine credential for system-to-system feeds.
- TOOLS: the tools an agent may call through the EIL, each with the autonomy level it needs.
- Autonomy levels (shown as L0-L3 and Never). Internally an action keeps a risk number 0-4:
    0 read only            -> L0 Reads only
    1 draft                -> L1 Drafts or recommends, a person acts
    3 named approver       -> L2 Prepares, a person approves
    2 within set limits    -> L3 Acts alone within set limits
    4 off-limits           -> Never
- Routing by company: TMH and Raymond on SAP ECC today, THD on S/4HANA Public Cloud (confirmed by TMHNA).
- Reservation payloads for SAP ECC and SAP S/4HANA behind the same EIL API.
Field-level mappings are illustrative and must be validated against TMHNA's systems and api.sap.com.
"""

AGENT_ID = 'agent:service-twin-companion'   # the agent's own registered (machine) identity

LEVEL = {0: 'L0', 1: 'L1', 2: 'L3', 3: 'L2', 4: 'Never'}
LEVEL_NAME = {0: 'Reads only', 1: 'Drafts or recommends, a person acts', 2: 'Acts alone within set limits',
              3: 'Prepares, a person approves', 4: 'Not open to any agent'}
TIERS = {k: f'{LEVEL[k]} · {LEVEL_NAME[k]}' for k in LEVEL}   # kept as TIERS: the rest of the code labels actions with it

TIER2_LIMIT_USD = 500   # what the Parts agent may reserve alone: one part, value at or under this amount

CONNECTIONS = [
    dict(id='sap-erp', name='SAP ERP (parts, stock, reservations)', system='Per company: TMH and Raymond on ECC, THD on S/4HANA Public Cloud',
         auth='Person\'s token, propagated (SAP Cloud Identity + Entra ID)', kind='user',
         via='SAP BTP Integration Suite (API management)', used_by='Squint, dealer service, plant maintenance, agents',
         ecc='RFC/BAPI through SAP Cloud Connector (BAPI_RESERVATION_CREATE1, BAPI_MATERIAL_AVAILABILITY)',
         s4='Released OData APIs only for writes (API_RESERVATION_DOCUMENT_SRV); custom CDS views read only'),
    dict(id='dealer-dms', name='Dealer systems (Dynamics 365 Field Service)', system='Each dealer\'s own system',
         auth='Person\'s token, propagated (federated dealer identity in Entra ID)', kind='user',
         via='SAP BTP Integration Suite', used_by='Dealer service, agents',
         ecc='Dataverse Web API: msdyn_inventoryjournals, bookableresourcebookings', s4='Unchanged by the SAP move'),
    dict(id='knowledge-graph', name='TMHNA knowledge graph', system='Inside the EIL (graph store to be chosen)',
         auth='Person\'s token; rows filtered by dealer, plant and customer', kind='user',
         via='EIL read API', used_by='Squint, customer portal, dealer service, agents',
         ecc='Kept current by ECC events and extracts', s4='Kept current by S/4HANA events'),
    dict(id='squint', name='Squint', system='Squint cloud (third party)',
         auth='Person\'s token if Squint supports it (to confirm); fallback: Squint machine credential + signed user ID',
         kind='user', via='EIL read API (Squint reads); Squint REST API (approved tips pushed)', used_by='Technicians',
         ecc='Reads the EIL only; never writes to SAP or dealer systems', s4='Unchanged by the SAP move'),
    dict(id='telematics', name='Truck telematics: one merged feed (MyInsights + iWAREHOUSE)', system='Toyota and Raymond telematics platforms',
         auth='Machine credential (managed identity, key vault, rotated)', kind='machine',
         via='Kafka topic truck.events: faults, impacts and failed checklists from both brands in one format', used_by='Knowledge graph, fault-to-fix and impact-to-incident loops',
         ecc='Summaries to ECC', s4='Summaries to S/4HANA'),
    dict(id='plant-edge', name='Plant edge: vision station and PLC alarms', system='Edge computer at the Columbus checkpoint; OPC UA gateway',
         auth='Machine credential (device certificate); read only', kind='machine',
         via='Decides at the line; sends results only (no video) to Kafka topic plant.events', used_by='Unit build record, Line Watch agent',
         ecc='Alarms raise SAP PM notifications', s4='Alarms raise S/4HANA maintenance notifications; nothing is ever written to a PLC or the conveyor'),
    dict(id='iseries', name='iSeries (AS400) plant systems', system='On premises (Columbus, Greene)',
         auth='Machine credential through SAP Cloud Connector', kind='machine',
         via='Nightly extract; store-and-forward queue', used_by='Knowledge graph (as-built)',
         ecc='Nightly sync', s4='Nightly sync; the frozen build schedule is respected'),
    dict(id='events', name='Kafka event stream', system='EIL', auth='Machine credential (client certificate)', kind='machine',
         via='Publish once, many subscribers', used_by='SAP, dealer systems, graph, analytics',
         ecc='Events from the EIL', s4='S/4HANA business events forwarded into the same stream'),
    dict(id='ai', name='AI models', system='Joule Studio for SAP-side agents; models called through the EIL',
         auth='Machine credential; prompts masked for personal data', kind='machine', via='EIL AI runtime', used_by='All agents',
         ecc='Most answers in this demo are database summaries', s4='Same'),
]

TOOLS = [  # tools an agent may call through the EIL: name, risk number (see LEVEL), connection, who may invoke
    ('get_asset_record', 0, 'knowledge-graph', 'Technician, manager or supervisor (truck data plate or machine record)'),
    ('get_fix_history', 0, 'knowledge-graph', 'Technician, manager'),
    ('get_stock_by_location', 0, 'sap-erp, dealer-dms', 'Technician, manager'),
    ('draft_customer_update', 1, 'dealer-dms', 'Technician (trucks); production update for machines'),
    ('draft_field_tip', 1, 'squint', 'Technician'),
    ('draft_service_report', 1, 'dealer-dms', 'Technician'),
    ('reserve_part', 2, 'sap-erp, dealer-dms', 'Technician (within set limits)'),
    ('reserve_part_with_approval', 3, 'sap-erp, dealer-dms', 'Service manager or maintenance supervisor approves'),
    ('clear_safety_lockout', 4, '(none)', 'Nobody through an agent: a supervisor in person after inspection'),
]

# ---------------------------------------------------------------------------------------------
# Routing by company. Confirmed current state (TMHNA, Dec 2026): TMH and Raymond run SAP ECC, THD runs
# SAP S/4HANA Public Cloud. TMH and Raymond move to S/4HANA one at a time behind the same EIL API;
# the target edition is not decided. Pattern adapted from teammate build v23.
# ---------------------------------------------------------------------------------------------
ENTITIES = [
    dict(id='TMH', name='Toyota Material Handling', current='ECC', movable=True,
         note='SAP ECC with about 20 years of customization; iSeries (AS400) for some manufacturing'),
    dict(id='RAY', name='The Raymond Corporation', current='ECC', movable=True,
         note='SAP ECC; iSeries (AS400) for some manufacturing'),
    dict(id='THD', name='Toyota Heavy Duty (THD)', current='S4PC', movable=False,
         note='Already on S/4HANA Public Cloud'),
    dict(id='NEW', name='Acquired business (example)', current='OWN', movable=True,
         note='Connects once to the EIL: keep its own ERP, or move onto SAP later'),
]
ENTITY_NAMES = {e['id']: e['name'] for e in ENTITIES}
ERP_NAMES = {'ECC': 'SAP ECC', 'S4': 'SAP S/4HANA (target)', 'S4PC': 'SAP S/4HANA Public Cloud', 'OWN': 'Its own ERP'}
ERP_NEXT = {'TMH': {'ECC': 'S4', 'S4': 'ECC'}, 'RAY': {'ECC': 'S4', 'S4': 'ECC'}, 'NEW': {'OWN': 'S4', 'S4': 'OWN'}}
BRAND_ENTITY = {'T': 'TMH', 'R': 'RAY'}            # truck brand -> owning company
PLANT_ENTITY = {'C100': 'TMH', 'G200': 'RAY'}      # SAP plant -> owning company (Columbus = TMH, Greene = Raymond)

# S/4HANA Public Cloud API rules (confirmed by TMHNA): writes only through SAP-released APIs; custom CDS-based
# APIs are read only; configuration is done in Fiori. API names are illustrative until checked on api.sap.com.
S4_OPERATIONS = [
    dict(id='reserve', name='Create a parts reservation', method='POST', kind='Released write API',
         api='API_RESERVATION_DOCUMENT_SRV', allowed=True),
    dict(id='stock', name='Look up material stock', method='GET', kind='Released read API',
         api='API_MATERIAL_STOCK_SRV', allowed=True),
    dict(id='cds_read', name='Read a custom CDS inventory view', method='GET', kind='Custom CDS view (read)',
         api='ZC_SERVICE_INVENTORY (custom)', allowed=True),
    dict(id='cds_write', name='Update stock through a custom CDS-based API', method='POST', kind='Custom API (write)',
         api='ZC_SERVICE_INVENTORY (custom)', allowed=False,
         why='Public Cloud does not allow writes through custom APIs. Use an SAP-released API, or build the logic on BTP.'),
    dict(id='output_rules', name='Change output management rules', method='PATCH', kind='Configuration',
         api='(none)', allowed=False,
         why='Configuration is done by an administrator in the Fiori apps, not by an agent or an API.'),
]


def asset_entity(asset):
    """The company that owns a truck (by brand) or a plant machine (by plant)."""
    if asset.get('kind') == 'machine':
        return PLANT_ENTITY.get(asset.get('plant'), PLANT_ENTITY.get(asset.get('dealer')))
    return BRAND_ENTITY.get(asset.get('brand'))


LIMIT_TEXT = f'one part, ${TIER2_LIMIT_USD} or less, from your own stock'


def classify(qty, value, loc, requester_tech, certified, home_plant=None, owner=None):
    """Autonomy for a parts reservation, with the reason: 2 = the agent may act alone (L3), 3 = a person approves (L2).
    owner is the company that owns the truck or machine; another company's stock is an intercompany transfer."""
    if qty > 1 or value > TIER2_LIMIT_USD:
        return 3, f'Over the set limit ({LIMIT_TEXT}), so a manager approves'
    stock_owner = PLANT_ENTITY.get(loc.get('plant')) if loc['kind'] in ('dc', 'storeroom') else None
    if owner and stock_owner and stock_owner != owner:
        return 3, f'Stock belongs to {ENTITY_NAMES[stock_owner]}, so this is an intercompany transfer and a person approves it'
    if loc['kind'] == 'van' and loc.get('tech') != requester_tech:
        return 3, "Uses another technician's van stock, so the job is reassigned"
    if loc['kind'] == 'storeroom' and home_plant and loc.get('plant') != home_plant:
        return 3, 'Moves a spare from another plant, so a supervisor approves the transfer'
    if not certified:
        return 3, 'You are not certified on this model'
    if loc['kind'] == 'storeroom':
        return 2, f"One part, ${value:,.0f}, from your plant's storeroom, within the set limit; you keep the job"
    return 2, f'One part, ${value:,.0f}, within the set limit; you keep the job'


def envelope(principal, approver, body, requested_by=None):
    """What travels to the system of record: the person's identity, the agent's identity and the payload.
    The token is the person who authorizes the write (the requester when the agent acts within limits, the approver otherwise)."""
    return {
        'headers': {
            'Authorization': f'Bearer <Entra ID token for {principal}, propagated by SAP BTP>',
            'X-Agent-Id': AGENT_ID,
        },
        'audit': {'human_user': principal, 'requested_by': requested_by or principal, 'approved_by': approver,
                  'agent': AGENT_ID},
        'body': body,
    }


def order_ref(order, prefix='SVC'):
    return f"{prefix}{order['id']:07d}"


def reservation_ecc(order, loc, today, prefix='SVC'):
    return 'SAP ECC · BAPI_RESERVATION_CREATE1 (RFC via SAP Cloud Connector)', {
        'RESERVATIONHEADER': {'RES_DATE': today.replace('-', ''), 'MOVE_TYPE': '261', 'PLANT': loc['sap_plant'],
                              'ORDERID': order_ref(order, prefix)},
        'RESERVATIONITEMS': [{'MATERIAL': order['part'], 'PLANT': loc['sap_plant'], 'STGE_LOC': loc['sap_sloc'],
                              'ENTRY_QNT': order['qty'], 'ENTRY_UOM': 'EA'}],
        'TESTRUN': ''}


def reservation_s4(order, loc, today, prefix='SVC'):
    return 'SAP S/4HANA · API_RESERVATION_DOCUMENT_SRV (released OData API)', {
        'method': 'POST', 'path': '/sap/opu/odata/sap/API_RESERVATION_DOCUMENT_SRV/A_ReservationDocumentHeader',
        'json': {'ReservationDate': today, 'GoodsMovementType': '261', 'OrderID': order_ref(order, prefix),
                 'to_ReservationDocumentItem': [{'Material': order['part'], 'Plant': loc['sap_plant'],
                                                 'StorageLocation': loc['sap_sloc'],
                                                 'ResvnItmRequiredQtyInEntryUnit': str(order['qty']), 'EntryUnit': 'EA'}]}}


def pm_assignment_ecc(order, machine, tech):
    """Plant machines: the job is a maintenance (PM) order in SAP, so the technician is assigned there, not in Dynamics."""
    return 'SAP ECC · BAPI_ALM_ORDER_MAINTAIN (RFC via SAP Cloud Connector)', {
        'IT_METHODS': [{'REFNUMBER': '000001', 'OBJECTTYPE': 'OPERATION', 'METHOD': 'CHANGE', 'OBJECTKEY': order_ref(order, 'PM') + '0010'},
                       {'METHOD': 'SAVE'}],
        'IT_OPERATION': [{'ACTIVITY': '0010', 'PERS_NO': tech.replace('PM-', ''), 'EQUIPMENT': machine['sap_equnr'],
                          'PLANT': machine['plant']}]}


def pm_assignment_s4(order, machine, tech):
    return 'SAP S/4HANA · API_MAINTENANCEORDER (released OData API)', {
        'method': 'PATCH', 'path': f"/sap/opu/odata/sap/API_MAINTENANCEORDER/MaintenanceOrderOperation(MaintenanceOrder='{order_ref(order, 'PM')}',MaintenanceOrderOperation='0010')",
        'json': {'PersonResponsible': tech.replace('PM-', ''), 'Equipment': machine['sap_equnr'], 'MaintenancePlant': machine['plant']}}


# The AI agents people see in the front end. Each one says what it may do alone, where a person decides and
# what it never does. level is where the agent sits today on the L0-L3 scale; agents start at L0 or L1 and move
# up only after a pilot review shows evidence (Rec 3). The AI Empowered Group, with Legal and IT, reviews each one.
REVIEW = 'Approved for pilot by the AI Empowered Group, with Legal and IT'
AGENTS = [
    dict(id='triage', name='Fault Triage agent', icon='bell', users='Technicians, managers', level='L0',
         does='Reads telematics faults, impacts, failed pre-shift checklists and plant alarms from the merged feed, opens the job, matches the asset in the knowledge graph and shows the hazard before work starts.',
         alone='Reads and opens the job (L0)', person='The technician confirms the job; a supervisor clears any lockout in person',
         never='Clear an alarm or a safety lockout', review=REVIEW),
    dict(id='companion', name='Service Companion (Squint)', icon='wrench', users='Technicians', level='L0',
         does="Answers from the manufacturer's procedures with this truck or machine's own parts, history and reviewed tips.",
         alone='Reads and explains (L0)', person='The technician verifies the fault on site and can override the answer with a reason',
         never='Skip a procedure step', review=REVIEW),
    dict(id='parts', name='Parts agent', icon='box', users='Technicians, managers', level='L3',
         does='Finds the right current part and every place it is in stock, then drafts the reservation.',
         alone=f'Reserves alone within set limits (L3): {LIMIT_TEXT}', person='Anything else: a manager approves (L2); no one approves their own request',
         never='Spend beyond its limits', review=REVIEW,
         history='Started at L2. Moved to L3 for one part up to $500 after the parts pilot review (example evidence).'),
    dict(id='buildtrace', name='Build Trace agent', icon='link', users='Technicians, line leads', level='L1',
         does="When a technician reports something the factory should know, follows the truck from its fleet ID to its equipment serial in SAP and its plant serial in the MES, pulls the readings from the step that built that part, and calls the line lead who owns that step.",
         alone='Links the finding to the build record and calls a person (L1)', person='The line lead decides whether a plant agent starts watching for it',
         never='Change a station limit, a recipe or the build schedule', review=REVIEW),
    dict(id='vision', name='Checkpoint Vision agent', icon='camera', users='Line leads, quality', level='L1',
         does='Runs on the edge computer at the Frame Paint exit checkpoint. Checks each unit in under a second for paint coverage, runs, missing parts and labels, and sends only the result to the unit build record. Video stays at the plant.',
         alone='Flags a unit and recommends hold (L1)', person='The line lead decides hold or keep running; today it runs in shadow mode next to the inspector',
         never='Stop or start the conveyor, or touch a safety system', review='Approved for shadow mode only by the AI Empowered Group'),
    dict(id='linewatch', name='Line Watch agent', icon='eye', users='Line leads', level='L1',
         does='Watches booth air, paint thickness, carrier gaps and drive current on the Frame Paint line and recommends hold or keep running with the evidence.',
         alone='Watches and recommends (L1)', person='The line lead decides hold or keep running, and restarts with a safety checklist',
         never='Stop or start the conveyor itself, or touch emergency stops and guards', review=REVIEW),
    dict(id='briefing', name='Breakdown Briefing agent', icon='report', users='Managers, line leads', level='L1',
         does='Summarizes a broken machine or truck for management: what broke, impact on output or the customer, fix time, cost at risk and decisions needed.',
         alone='Drafts (L1)', person='The manager reviews and edits before sharing', never='Send it without review', review=REVIEW),
    dict(id='update', name='Update agent', icon='send', users='Technicians', level='L1',
         does='Drafts the customer update (trucks) or production update (machines) from the service report.',
         alone='Drafts (L1)', person='The technician edits and sends', never='Promise times the plan does not support', review=REVIEW),
    dict(id='curator', name='Knowledge Curator', icon='chat', users='Technicians, managers', level='L1',
         does='Turns field tips into Squint knowledge linked to the fault code and part family, for both brands.',
         alone='Drafts (L1)', person='A reviewer approves each tip, and the technician who shared it gets credit', never='Publish an unreviewed tip', review=REVIEW),
    dict(id='mapping', name='Mapping agent', icon='plug', users='Integration administrators', level='L1',
         does='When a new system is plugged into the EIL, drafts how its fields map to the TMHNA contracts and explains each match.',
         alone='Drafts a mapping (L1)', person='An integration administrator approves every field; a manager approves go-live',
         never='Publish records, approve its own mapping or give a connection write access', review=REVIEW),
    dict(id='changepoint', name='Change Point agent', icon='flag', users='Quality lead, line leads', level='L0',
         does='When a method, material, machine or staffing change is logged, flags the next 3 units through that area for an extra check and keeps them from shipping until the check is recorded.',
         alone='Flags units (L0)', person='The quality lead records pass or fail', never='Change the schedule, the route or a machine setting', review=REVIEW),
    dict(id='coverage', name='Coverage agent', icon='people', users='Quality lead', level='L0',
         does="Crosses today's absences with the skills matrix and warns before the shift when a safety-critical process is short of trained people.",
         alone='Warns (L0)', person='The team leader decides who covers', never='Rate or rank people, or feed performance reviews', review=REVIEW),
    dict(id='causefinder', name='Cause Finder agent', icon='search', users='Quality lead', level='L1',
         does="Ranks likely causes of a defect from the unit's build record (readings out of spec, andon stops, change points) and cites every item it used.",
         alone='Suggests (L1)', person='The quality lead confirms one cause or rejects them all', never='Blame a person or act on a cause without confirmation', review=REVIEW),
]
